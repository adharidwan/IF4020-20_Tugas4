import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import httpx

from scripts.local_process import uvicorn_process
from shop.client import show_balance


class LocalClientTests(unittest.TestCase):
    def test_negative_balance_warning_uses_unrounded_value(self):
        wallet = Mock()
        for amount, is_negative in ((-0.00499, True), (-0.0001, False), (0.00499, False)):
            with self.subTest(amount=amount):
                wallet.decrypt.return_value = [amount]
                balance = show_balance(wallet, "ciphertext")
                self.assertEqual(balance["value"], 0.0)
                self.assertEqual(balance["is_negative"], is_negative)

    def test_gui_endpoints_persist_after_both_processes_restart(self):
        with TemporaryDirectory() as directory:
            data = Path(directory)
            user = {"user_id": "gui-extended"}
            database = data / "test.db"
            with uvicorn_process("shop.server:app", "/catalog", SHOP_DB=database) as upstream:
                with uvicorn_process("shop.client:app", "/", SHOP_SERVER_URL=upstream,
                                     SHOP_KEY_DIR=data / "initial-keys") as client:
                    with httpx.Client(base_url=client, timeout=30, trust_env=False) as http:
                        self.assertIn("Toko CKKS", http.get("/").text)
                        self.assertIn('id="purchase"', http.get("/toko").text)
                        self.assertEqual(http.get("/assets/shop.js").status_code, 200)
                        self.assertEqual(http.get("/local/catalog").status_code, 200)
                        self.assertEqual(http.post("/local/topup", json={**user, "amount": 1},
                                                   headers={"Origin": "http://example.net"}).status_code, 403)
                        active = http.post("/local/activate", json={**user, "profile": "extended"})
                        self.assertEqual(active.status_code, 201, active.text[:300])
                        self.assertEqual(active.json()["balance"]["value"], 0)
                        self.assertEqual(http.post("/local/topup", json={**user, "amount": 100_000}).status_code, 200)
                        batch = http.post("/local/bills/batch", json={**user, "items": [
                            {"product_id": 1, "discount_id": 3, "quantity": 2},
                            {"product_id": 2, "discount_id": 0, "quantity": 1},
                        ]})
                        self.assertEqual(batch.status_code, 200, batch.text[:300])
                        self.assertEqual(batch.json()["count"], 2)
                        self.assertAlmostEqual(batch.json()["totals"][0], 22000, delta=0.005)
                        self.assertAlmostEqual(batch.json()["totals"][1], 17000, delta=0.005)
                        self.assertIn("…", batch.json()["ciphertext_preview"])
                        purchase = http.post("/local/transact", json={**user, "product_id": 1,
                                             "discount_id": 3, "quantity": 2})
                        self.assertEqual(purchase.status_code, 201, purchase.text[:300])
                        self.assertEqual(purchase.json()["balance"]["value"], 78000)
                        self.assertEqual(purchase.json()["total"]["value"], 22000)
                        self.assertIn("…", purchase.json()["total"]["ciphertext_preview"])
                        exported = http.get("/local/keys/gui-extended")
                        self.assertEqual(exported.status_code, 200)
                        self.assertIn("attachment", exported.headers["content-disposition"])
                        self.assertEqual(exported.headers["cache-control"], "no-store")

            with uvicorn_process("shop.server:app", "/catalog", SHOP_DB=database) as upstream:
                with uvicorn_process("shop.client:app", "/", SHOP_SERVER_URL=upstream,
                                     SHOP_KEY_DIR=data / "imported-keys") as client:
                    with httpx.Client(base_url=client, timeout=30, trust_env=False) as http:
                        self.assertEqual(http.get("/local/balance", params=user).status_code, 404)
                        imported = http.post("/local/keys/import", content=exported.content,
                                             headers={"Content-Type": "application/json"})
                        self.assertEqual(imported.status_code, 200, imported.text[:300])
                        balance = http.get("/local/balance", params=user).json()["balance"]
                        self.assertEqual(balance["value"], 78000)
                        history = http.get("/local/transactions", params=user).json()["transactions"]
                        self.assertEqual(len(history), 1)
                        self.assertEqual(history[0]["quantity"], 2)
                        self.assertEqual(history[0]["total"]["value"], 22000)


if __name__ == "__main__":
    unittest.main()
