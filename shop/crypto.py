import base64
import binascii
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from tenseal import sealapi as seal


class InvalidCrypto(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    degree: int
    modulus_bits: tuple[int, ...]
    scale_bits: int

    @property
    def scale(self) -> float:
        return float(2**self.scale_bits)


with Path(__file__).with_name("ckks_profiles.json").open(encoding="utf-8") as config:
    PROFILES = {
        name: Profile(values["degree"], tuple(values["modulus_bits"]), values["scale_bits"])
        for name, values in json.load(config).items()
    }

MAX_ARTIFACT_BYTES = 16 * 1024 * 1024


def encode_artifact(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode_artifact(value: str) -> bytes:
    if not value or len(value) > 4 * ((MAX_ARTIFACT_BYTES + 2) // 3):
        raise InvalidCrypto("Ukuran artefak CKKS tidak valid.")
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise InvalidCrypto("Artefak CKKS harus berupa Base64 standar.") from error
    if len(data) > MAX_ARTIFACT_BYTES or encode_artifact(data) != value:
        raise InvalidCrypto("Artefak CKKS harus berupa Base64 standar.")
    return data


def serialize(obj) -> bytes:
    # The TenSEAL 0.3.18 low-level binding exposes file-based SEAL serialization.
    with TemporaryDirectory() as directory:
        path = Path(directory) / "seal.bin"
        obj.save(str(path))
        return path.read_bytes()


def deserialize(obj, data: bytes, context=None):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "seal.bin"
        path.write_bytes(data)
        try:
            if context is None:
                obj.load(str(path))
            else:
                obj.load(context, str(path))
        except (RuntimeError, ValueError) as error:
            raise InvalidCrypto("Artefak CKKS gagal dimuat atau konteksnya tidak sesuai.") from error
    return obj


@lru_cache(maxsize=len(PROFILES))
def profile_primes(profile: Profile) -> tuple[int, ...]:
    return tuple(
        modulus.value() for modulus in seal.CoeffModulus.Create(profile.degree, list(profile.modulus_bits))
    )


def build_parameters(profile: Profile):
    params = seal.EncryptionParameters(seal.SCHEME_TYPE.CKKS)
    params.set_poly_modulus_degree(profile.degree)
    params.set_coeff_modulus([seal.Modulus(prime) for prime in profile_primes(profile)])
    return params


def build_context(params):
    context = seal.SEALContext(params, True, seal.SEC_LEVEL_TYPE.TC128)
    if not context.parameters_set() or not context.using_keyswitching():
        raise InvalidCrypto("Parameter CKKS gagal melewati pemeriksaan keamanan SEAL.")
    return context


class EvaluationContext:
    def __init__(self, params: bytes, public_key: bytes, relin_keys: bytes):
        parameters = deserialize(seal.EncryptionParameters(seal.SCHEME_TYPE.CKKS), params)
        primes = tuple(modulus.value() for modulus in parameters.coeff_modulus())
        for name, profile in PROFILES.items():
            if (
                parameters.scheme() == seal.SCHEME_TYPE.CKKS
                and parameters.poly_modulus_degree() == profile.degree
                and primes == profile_primes(profile)
            ):
                self.profile_name = name
                self.profile = profile
                break
        else:
            raise InvalidCrypto("Parameter CKKS tidak cocok dengan profil aplikasi.")

        self.context = build_context(parameters)
        self.pk = deserialize(seal.PublicKey(), public_key, self.context)
        self.rk = deserialize(seal.RelinKeys(), relin_keys, self.context)
        if not self.rk.has_key(2):
            raise InvalidCrypto("Relinearization key tidak memuat kunci yang diperlukan.")
        self.encoder = seal.CKKSEncoder(self.context)
        self.encryptor = seal.Encryptor(self.context, self.pk)
        self.evaluator = seal.Evaluator(self.context)
        self.primes = primes

    def ciphertext(self, data: bytes, *, fresh: bool = False):
        ciphertext = deserialize(seal.Ciphertext(), data, self.context)
        if (
            ciphertext.size() != 2
            or ciphertext.scale != self.profile.scale
            or not ciphertext.is_ntt_form()
            or (fresh and ciphertext.parms_id() != self.context.first_parms_id())
        ):
            raise InvalidCrypto("Level, skala, atau bentuk ciphertext tidak sesuai.")
        return ciphertext

    def encrypt(self, values: list[float], *, scale: float | None = None):
        plain = seal.Plaintext()
        self.encoder.encode(values, self.profile.scale if scale is None else scale, plain)
        cipher = seal.Ciphertext()
        self.encryptor.encrypt(plain, cipher)
        return cipher

    def bill_operands(self, terms: list[tuple[float, float, float]]):
        # Each constant uses the prime that the corresponding rescale removes.
        # The two products therefore return to the input scale exactly.
        return (
            self.encrypt([float(price) for price, _, _ in terms], scale=float(self.primes[-2])),
            self.encrypt([1.0 - rate for _, rate, _ in terms], scale=float(self.primes[-3])),
            self.encrypt([float(deduction) for _, _, deduction in terms]),
        )

    def multiply(self, left, right):
        self.evaluator.multiply_inplace(left, right)
        self.evaluator.relinearize_inplace(left, self.rk)
        self.evaluator.rescale_to_next_inplace(left)
        if left.scale != self.profile.scale:
            raise InvalidCrypto("Skala hasil rescaling berbeda dari skala profil.")

    def topup(self, balance, amount):
        self.evaluator.mod_switch_to_inplace(amount, balance.parms_id())
        self.evaluator.add_inplace(balance, amount)

    def evaluate_bill(self, quantity, operands):
        price, factor, deduction = operands
        self.multiply(price, quantity)
        self.evaluator.mod_switch_to_inplace(factor, price.parms_id())
        self.multiply(price, factor)
        self.evaluator.mod_switch_to_inplace(deduction, price.parms_id())
        self.evaluator.sub_inplace(price, deduction)
        return price

    def transact(self, balance, quantity, operands):
        total = self.evaluate_bill(quantity, operands)
        self.evaluator.mod_switch_to_inplace(balance, total.parms_id())
        self.evaluator.sub_inplace(balance, total)
        return total
