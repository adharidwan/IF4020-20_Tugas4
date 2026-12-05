import os
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal

from pydantic import ValidationError
from tenseal import sealapi as seal

from .contracts import Artifact, StrictModel, UserId
from .crypto import (
    PROFILES,
    EvaluationContext,
    InvalidCrypto,
    build_context,
    build_parameters,
    decode_artifact,
    deserialize,
    encode_artifact,
    serialize,
)


def generate_key_material(profile_name: str):
    params = build_parameters(PROFILES[profile_name])
    context = build_context(params)
    keygen = seal.KeyGenerator(context)
    public_key, relin_keys = seal.PublicKey(), seal.RelinKeys()
    keygen.create_public_key(public_key)
    keygen.create_relin_keys(relin_keys)
    return params, public_key, relin_keys, keygen.secret_key()


class KeyBundle(StrictModel):
    format_version: Literal[1]
    library: Literal["tenseal-0.3.18"]
    user_id: UserId
    params: Artifact
    public_key: Artifact
    relin_keys: Artifact
    secret_key: Artifact

    @classmethod
    def generate(cls, user_id: str, profile_name: str):
        return cls.from_material(user_id, *generate_key_material(profile_name))

    @classmethod
    def from_material(cls, user_id, params, public_key, relin_keys, secret_key):
        return cls(
            format_version=1,
            library="tenseal-0.3.18",
            user_id=user_id,
            params=encode_artifact(serialize(params)),
            public_key=encode_artifact(serialize(public_key)),
            relin_keys=encode_artifact(serialize(relin_keys)),
            secret_key=encode_artifact(serialize(secret_key)),
        )


class Wallet:
    def __init__(self, keys: KeyBundle):
        self.keys = keys
        self.crypto = EvaluationContext(
            decode_artifact(keys.params), decode_artifact(keys.public_key), decode_artifact(keys.relin_keys)
        )
        secret_key = deserialize(seal.SecretKey(), decode_artifact(keys.secret_key), self.crypto.context)
        self.decryptor = seal.Decryptor(self.crypto.context, secret_key)

    def decode(self, cipher) -> list[float]:
        plain = seal.Plaintext()
        self.decryptor.decrypt(cipher, plain)
        return self.crypto.encoder.decode_double(plain)

    def decrypt(self, value: str) -> list[float]:
        return self.decode(self.crypto.ciphertext(decode_artifact(value)))

    def encrypt(self, values: list[float]) -> str:
        return encode_artifact(serialize(self.crypto.encrypt(values)))

    def verify_keys(self):
        value = self.crypto.encrypt([7.0])
        multiplier = self.crypto.encrypt([3.0], scale=float(self.crypto.primes[-2]))
        self.crypto.multiply(value, multiplier)
        if not abs(self.decode(value)[0] - 21.0) < 0.001:
            raise InvalidCrypto("Kunci yang diimpor tidak membentuk satu pasangan yang cocok.")

    def activation(self) -> dict:
        return {
            "user_id": self.keys.user_id,
            "params": self.keys.params,
            "public_key": self.keys.public_key,
            "relin_keys": self.keys.relin_keys,
            "balance": self.encrypt([0.0]),
        }

    def topup(self, amount: float) -> dict:
        return {"user_id": self.keys.user_id, "amount": self.encrypt([amount])}

    def purchase(self, product_id: int, discount_id: int, quantity: float) -> dict:
        return {
            "user_id": self.keys.user_id,
            "product_id": product_id,
            "discount_id": discount_id,
            "quantity": self.encrypt([quantity]),
            "metadata": self.encrypt([float(product_id), quantity, float(discount_id)]),
        }

    def batch_bills(self, lines: list[tuple[int, int, float]]) -> dict:
        capacity = self.crypto.encoder.slot_count()
        if not 1 <= len(lines) <= capacity:
            raise InvalidCrypto(f"Batch harus berisi 1 sampai {capacity} item.")
        return {
            "user_id": self.keys.user_id,
            "items": [{"product_id": product, "discount_id": discount} for product, discount, _ in lines],
            "quantities": self.encrypt([float(quantity) for _, _, quantity in lines]),
        }


class KeyVault:
    def __init__(self, directory: Path):
        self.directory = directory
        self.lock = Lock()

    def load(self, user_id: str) -> KeyBundle:
        try:
            keys = KeyBundle.model_validate_json(self._path(user_id).read_bytes())
        except ValidationError as error:
            raise InvalidCrypto("Format berkas kunci lokal tidak valid.") from error
        if keys.user_id != user_id:
            raise InvalidCrypto("ID pada kunci lokal berbeda dari ID akun.")
        return keys

    def get_or_generate(self, user_id: str, profile_name: str) -> KeyBundle:
        with self.lock:
            try:
                return self.load(user_id)
            except FileNotFoundError:
                keys = KeyBundle.generate(user_id, profile_name)
                self._save(keys)
                return keys

    def import_keys(self, keys: KeyBundle):
        Wallet(keys).verify_keys()
        with self.lock:
            try:
                previous = self.load(keys.user_id)
            except FileNotFoundError:
                previous = None
            if previous is not None and previous.public_key != keys.public_key:
                raise InvalidCrypto("ID ini sudah memiliki kunci lokal dengan public key berbeda.")
            self._save(keys)

    def _save(self, keys: KeyBundle):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.directory, delete=False) as temporary:
            temporary.write(keys.model_dump_json().encode("utf-8"))
        path = Path(temporary.name)
        try:
            os.replace(path, self._path(keys.user_id))
        finally:
            path.unlink(missing_ok=True)

    def _path(self, user_id: str) -> Path:
        return self.directory / f"{sha256(user_id.encode('ascii')).hexdigest()}.json"
