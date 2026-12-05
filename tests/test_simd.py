import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from scripts.benchmark_simd import LINES
from shop.crypto import PROFILES, decode_artifact
from shop.server import create_app
from shop.wallet import KeyBundle, Wallet


EXPECTED = [22_000, 17_000, 32_400, 5_750, 22_500, 45_900, 15_625, 22_450]
TOLERANCE = 0.005


class SIMDBillingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = {profile: KeyBundle.generate(f"simd-{profile}", profile) for profile in PROFILES}

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.http = self.enterContext(TestClient(create_app(Path(directory) / "simd.db")))

    def activate(self, wallet):
        response = self.http.post("/activate", json=wallet.activation())
        self.assertEqual(response.status_code, 201)

    def quote(self, wallet, lines):
        response = self.http.post("/bills/batch", json=wallet.batch_bills(lines))
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertTrue(response.headers["Server-Timing"].startswith("ckks;dur="))
        result = response.json()
        self.assertEqual(result["count"], len(lines))
        self.assertEqual(result["user_id"], wallet.keys.user_id)
        self.assertIsInstance(result["totals"], str)
        ciphertext = wallet.crypto.ciphertext(decode_artifact(result["totals"]))
        self.assertEqual(ciphertext.coeff_modulus_size(), len(wallet.crypto.profile.modulus_bits) - 3)
        return wallet.decode(ciphertext)

    def test_two_and_eight_bills_match_single_slot_reference(self):
        for profile, keys in self.keys.items():
            wallet = Wallet(keys)
            self.activate(wallet)
            for size in (2, 8):
                with self.subTest(profile=profile, size=size):
                    lines = LINES[:size]
                    vector = self.quote(wallet, lines)
                    for slot, line in enumerate(lines):
                        single = self.quote(wallet, [line])[0]
                        self.assertAlmostEqual(vector[slot], EXPECTED[slot], delta=TOLERANCE)
                        self.assertAlmostEqual(single, EXPECTED[slot], delta=TOLERANCE)
                        self.assertAlmostEqual(vector[slot], single, delta=TOLERANCE)
                    self.assertLess(max(abs(value) for value in vector[size:]), TOLERANCE)

    def test_quote_preserves_existing_balance_and_purchases(self):
        wallet = Wallet(self.keys["standard"])
        self.activate(wallet)
        self.assertEqual(self.http.post("/topup", json=wallet.topup(100_000)).status_code, 200)
        self.assertEqual(self.http.post("/transact", json=wallet.purchase(1, 3, 2)).status_code, 201)
        params = {"user_id": wallet.keys.user_id}
        expect_balance = self.http.get("/balance", params=params).json()
        expect_history = self.http.get("/transactions", params=params).json()
        self.quote(wallet, LINES)
        self.assertEqual(self.http.get("/balance", params=params).json(), expect_balance)
        self.assertEqual(self.http.get("/transactions", params=params).json(), expect_history)

    def test_profile_capacity_and_invalid_requests(self):
        standard = Wallet(self.keys["standard"])
        self.activate(standard)
        full = [LINES[0]] * standard.crypto.encoder.slot_count()
        vector = self.quote(standard, full)
        self.assertEqual(len(vector), len(full))
        self.assertLess(max(abs(value - EXPECTED[0]) for value in vector), TOLERANCE)

        valid = standard.batch_bills(LINES[:2])
        first = valid["items"][0]
        wrong_context = Wallet(self.keys["extended"]).batch_bills(LINES[:2])["quantities"]
        for invalid in (
            {**valid, "items": []},
            {**valid, "items": [first] * (len(full) + 1)},
            {**valid, "items": [{**first, "discount_id": 1000}]},
            {**valid, "quantities": [valid["quantities"]]},
            {**valid, "quantities": "bad!"},
            {**valid, "quantities": wrong_context},
        ):
            response = self.http.post("/bills/batch", json=invalid)
            self.assertEqual(response.status_code, 400)
        missing = self.http.post("/bills/batch", json={**valid, "user_id": "unregistered"})
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
