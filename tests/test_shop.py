import base64
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from shop.crypto import PROFILES, EvaluationContext, decode_artifact, encode_artifact, serialize
from shop.server import create_app
from shop.wallet import KeyBundle, KeyVault, Wallet


TOLERANCE = 0.005


class ShopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.alice_keys = KeyBundle.generate("alice", "standard")
        cls.bob_keys = KeyBundle.generate("bob", "standard")

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.directory = Path(directory)
        self.database = self.directory / "shop.db"
        self.http = self.enterContext(TestClient(create_app(self.database), raise_server_exceptions=False))
        self.alice = Wallet(self.alice_keys)

    def activate(self, wallet):
        response = self.http.post("/activate", json=wallet.activation())
        self.assertEqual(response.status_code, 201, response.text[:500])
        return response.json()

    def post(self, route, payload, status=200):
        response = self.http.post(route, json=payload)
        self.assertEqual(response.status_code, status, response.text[:500])
        return response.json()

    def read(self, path, user_id="alice"):
        response = self.http.get(path, params={"user_id": user_id})
        self.assertEqual(response.status_code, 200, response.text[:500])
        return response.json()

    def assert_money(self, wallet, artifact, value):
        self.assertAlmostEqual(wallet.decrypt(artifact)[0], float(value), delta=TOLERANCE)

    def test_u01_activation_and_balance(self):
        activated = self.activate(self.alice)
        self.assertEqual(activated["status"], "active")
        self.assert_money(self.alice, activated["balance"], 0)
        self.assert_money(self.alice, self.read("/balance")["balance"], 0)
        self.post("/activate", self.alice.activation(), status=409)

    def test_u02_restart_and_import(self):
        self.activate(self.alice)
        self.post("/topup", self.alice.topup(100_000))
        self.post("/transact", self.alice.purchase(1, 3, 2), status=201)
        exported = KeyBundle.model_validate_json(self.alice_keys.model_dump_json())
        KeyVault(self.directory / "restored").import_keys(exported)
        restored = Wallet(KeyVault(self.directory / "restored").load("alice"))
        self.http.close()
        with TestClient(create_app(self.database)) as restarted:
            balance = restarted.get("/balance", params={"user_id": "alice"}).json()
            history = restarted.get("/transactions", params={"user_id": "alice"}).json()
        self.assert_money(restored, balance["balance"], 78_000)
        self.assert_money(restored, history["transactions"][0]["total"], 22_000)

    def test_u03_account_isolation(self):
        bob = Wallet(self.bob_keys)
        self.activate(self.alice)
        self.activate(bob)
        self.post("/topup", bob.topup(70_000))
        self.post("/topup", self.alice.topup(100_000))
        self.post("/transact", self.alice.purchase(1, 3, 2), status=201)
        alice_balance = self.read("/balance")["balance"]
        self.assert_money(bob, self.read("/balance", "bob")["balance"], 70_000)
        self.assert_money(self.alice, alice_balance, 78_000)
        self.assertEqual(self.read("/transactions", "bob")["transactions"], [])
        try:
            wrong_value = bob.decrypt(alice_balance)[0]
        except (RuntimeError, ValueError):
            return
        self.assertNotAlmostEqual(wrong_value, 78_000, delta=TOLERANCE)

    def test_u04_repeated_topup_including_decimals(self):
        self.activate(self.alice)
        expected = Decimal("0")
        for amount in map(Decimal, ("100000", "12.75", "0.25", "40.75")):
            expected += amount
            result = self.post("/topup", self.alice.topup(float(amount)))
            self.assert_money(self.alice, result["balance"], expected)

    def test_u05_discounts_and_history(self):
        self.activate(self.alice)
        self.post("/topup", self.alice.topup(100_000))
        expected_balance = Decimal("100000")
        expected_totals = [25_000, 22_500, 24_500, 22_000]
        for discount, total in enumerate(expected_totals):
            result = self.post("/transact", self.alice.purchase(1, discount, 2), status=201)
            expected_balance -= total
            self.assert_money(self.alice, result["total"], total)
            self.assert_money(self.alice, result["balance"], expected_balance)
        history = self.read("/transactions")["transactions"]
        self.assertEqual(len(history), 4)
        for discount, record in enumerate(reversed(history)):
            self.assert_money(self.alice, record["total"], expected_totals[discount])
            for decoded, expected in zip(self.alice.decrypt(record["metadata"])[:3], [1, 2, discount]):
                self.assertAlmostEqual(decoded, expected, delta=0.001)

    def test_u06_negative_balance(self):
        self.activate(self.alice)
        result = self.post("/transact", self.alice.purchase(1, 0, 1), status=201)
        self.assert_money(self.alice, result["balance"], -12_500)
        self.assertEqual(len(self.read("/transactions")["transactions"]), 1)

    def test_u07_multiplication_depth(self):
        for name, profile in PROFILES.items():
            with self.subTest(profile=name):
                wallet = self.alice if name == "standard" else Wallet(KeyBundle.generate("extended", name))
                crypto = wallet.crypto
                value = crypto.encrypt([1.25])
                depth = len(profile.modulus_bits) - 2
                trace = [(value.coeff_modulus_size() - 1, value.scale)]
                for step in range(depth):
                    factor = crypto.encrypt([1.25], scale=float(crypto.primes[-step - 2]))
                    crypto.evaluator.mod_switch_to_inplace(factor, value.parms_id())
                    crypto.multiply(value, factor)
                    trace.append((value.coeff_modulus_size() - 1, value.scale))
                    self.assertAlmostEqual(wallet.decode(value)[0], 1.25 ** (step + 2), delta=TOLERANCE)
                self.assertEqual(trace[-1], (0, profile.scale))
                factor = crypto.encrypt([1.25])
                crypto.evaluator.mod_switch_to_inplace(factor, value.parms_id())
                with self.assertRaises((RuntimeError, ValueError)) as failure:
                    crypto.multiply(value, factor)
                print(f"\nU07 {name}, (level, scale) = {trace}, ditolak: {failure.exception}")

    def test_u08_invalid_input_and_valid_ciphertext_change(self):
        self.activate(self.alice)
        original = self.read("/balance")["balance"]
        response = self.http.post("/topup", content=b"{", headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 400)
        for amount in (12, "%%%", base64.b64encode(b"bad SEAL bytes").decode("ascii")):
            self.post("/topup", {"user_id": "alice", "amount": amount}, status=400)
        purchase = self.alice.purchase(1, 0, 1)
        purchase["metadata"] = "bad!"
        self.post("/transact", purchase, status=400)
        self.assertEqual(self.read("/balance")["balance"], original)
        self.assertEqual(self.read("/transactions")["transactions"], [])
        crypto = self.alice.crypto
        before = crypto.encrypt([5.0])
        crypto.evaluator.add_inplace(before, crypto.encrypt([1.0]))
        modified = encode_artifact(serialize(before))
        accepted = self.post("/topup", {"user_id": "alice", "amount": modified})
        self.assert_money(self.alice, accepted["balance"], 6)

    def test_u09_wrong_evaluation_key(self):
        wrong = EvaluationContext(
            decode_artifact(self.alice_keys.params),
            decode_artifact(self.alice_keys.public_key),
            decode_artifact(self.bob_keys.relin_keys),
        )
        value = wrong.encrypt([7.0])
        factor = wrong.encrypt([3.0], scale=float(wrong.primes[-2]))
        try:
            wrong.multiply(value, factor)
            actual = self.alice.decode(value)[0]
        except (RuntimeError, ValueError) as error:
            print(f"\nU09 Relinearization dengan kunci berbeda ditolak: {error}")
            return
        print(f"\nU09 Relinearization dengan kunci berbeda menghasilkan {actual!r}, acuan 21.0")
        self.assertNotAlmostEqual(actual, 21.0, delta=TOLERANCE)

    def test_u10_unknown_account(self):
        self.assertEqual(self.http.get("/balance", params={"user_id": "alice"}).status_code, 404)
        self.post("/topup", self.alice.topup(20), status=404)
        self.post("/transact", self.alice.purchase(1, 0, 1), status=404)

    def test_parallel_topups_do_not_lose_updates(self):
        self.activate(self.alice)
        payloads = [self.alice.topup(amount) for amount in (10.5, 20.25, 40)]
        with ThreadPoolExecutor() as executor:
            results = list(executor.map(lambda body: self.post("/topup", body), payloads))
        self.assertEqual(len(results), 3)
        self.assert_money(self.alice, self.read("/balance")["balance"], 70.75)

    def test_purchase_update_rolls_back_when_history_write_fails(self):
        self.activate(self.alice)
        original = self.read("/balance")["balance"]
        with closing(sqlite3.connect(self.database)) as db:
            db.executescript("""CREATE TRIGGER reject_purchase BEFORE INSERT ON purchases
                BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END;""")
        self.assertEqual(self.http.post("/transact", json=self.alice.purchase(1, 3, 2)).status_code, 500)
        self.assertEqual(self.read("/balance")["balance"], original)
        self.assertEqual(self.read("/transactions")["transactions"], [])


if __name__ == "__main__":
    unittest.main()
