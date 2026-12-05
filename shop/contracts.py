from typing import Annotated

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .crypto import MAX_ARTIFACT_BYTES, PROFILES, InvalidCrypto


UserId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Artifact = Annotated[str, StringConstraints(min_length=1, max_length=4 * ((MAX_ARTIFACT_BYTES + 2) // 3))]
MAX_BATCH_ITEMS = max(profile.degree // 2 for profile in PROFILES.values())


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Activation(StrictModel):
    user_id: UserId
    params: Artifact
    public_key: Artifact
    relin_keys: Artifact
    balance: Artifact


class Topup(StrictModel):
    user_id: UserId
    amount: Artifact


class BillItem(StrictModel):
    product_id: Annotated[int, Field(gt=0)]
    discount_id: Annotated[int, Field(ge=0)]


class Purchase(BillItem):
    user_id: UserId
    quantity: Artifact
    metadata: Artifact


class BalanceResult(StrictModel):
    user_id: UserId
    balance: Artifact


class ActivationResult(BalanceResult):
    status: str


class PurchaseResult(StrictModel):
    transaction_id: int
    total: Artifact
    balance: Artifact


class BatchBill(StrictModel):
    user_id: UserId
    items: Annotated[list[BillItem], Field(
        min_length=1, max_length=MAX_BATCH_ITEMS, description="Urutan item menentukan urutan slot.",
    )]
    quantities: Annotated[Artifact, Field(description="Satu ciphertext CKKS dengan satu kuantitas per slot.")]


class BatchBillResult(StrictModel):
    user_id: UserId
    count: int
    totals: Annotated[Artifact, Field(description="Satu ciphertext CKKS dengan tagihan menurut urutan items.")]


class HistoryItem(StrictModel):
    transaction_id: int
    metadata: Artifact
    total: Artifact


class HistoryResult(StrictModel):
    user_id: UserId
    transactions: list[HistoryItem]


def install_error_handlers(app: FastAPI):
    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse({"detail": "Struktur atau tipe data permintaan tidak valid."}, status_code=400)

    @app.exception_handler(InvalidCrypto)
    async def invalid_crypto(_request: Request, error: InvalidCrypto):
        return JSONResponse({"detail": str(error)}, status_code=400)
