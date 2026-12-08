import math
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .contracts import MAX_BATCH_ITEMS, BillItem, StrictModel, UserId, install_error_handlers
from .crypto import PROFILES, InvalidCrypto
from .wallet import KeyBundle, KeyVault, Wallet


WEB = Path(__file__).with_name("web")
# Ignore approximation noise near zero without using the display rounding threshold.
BALANCE_ZERO_TOLERANCE = 0.001  # rupiah


class LocalActivation(StrictModel):
    user_id: UserId
    profile: str = "standard"


class LocalTopup(StrictModel):
    user_id: UserId
    amount: Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]


class LocalBillItem(BillItem):
    quantity: Annotated[float, Field(gt=0, le=10, allow_inf_nan=False)]


class LocalPurchase(LocalBillItem):
    user_id: UserId


class LocalBatchBill(StrictModel):
    user_id: UserId
    items: Annotated[list[LocalBillItem], Field(min_length=1, max_length=MAX_BATCH_ITEMS)]


def preview(value: str) -> str:
    return f"{value[:36]}…{value[-12:]}"


def show_money(wallet: Wallet, ciphertext: str) -> dict:
    return format_money(wallet.decrypt(ciphertext)[0], ciphertext)


def show_balance(wallet: Wallet, ciphertext: str) -> dict:
    amount = wallet.decrypt(ciphertext)[0]
    return {
        **format_money(amount, ciphertext),
        "is_negative": amount < -BALANCE_ZERO_TOLERANCE,
    }


def format_money(amount: float, ciphertext: str) -> dict:
    if not math.isfinite(amount):
        raise InvalidCrypto("Nilai hasil dekripsi berada di luar rentang.")
    shown = round(amount, 2)
    return {"value": shown if shown else 0.0, "ciphertext_preview": preview(ciphertext)}


def create_app(server_url: str | None = None, key_directory: Path | str | None = None):
    upstream = server_url or os.environ.get("SHOP_SERVER_URL", "http://127.0.0.1:8000")
    vault = KeyVault(Path(key_directory or os.environ.get("SHOP_KEY_DIR", "client-data")).resolve())

    @asynccontextmanager
    async def lifespan(app):
        with httpx.Client(base_url=upstream, timeout=45, trust_env=False) as client:
            app.state.upstream = client
            yield

    app = FastAPI(title="Klien Lokal Toko CKKS", lifespan=lifespan, docs_url=None, redoc_url=None)
    install_error_handlers(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])
    app.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @app.middleware("http")
    async def protect_local_requests(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            return Response(status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/local/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def call_server(method: str, endpoint: str, **kwargs):
        try:
            response = app.state.upstream.request(method, endpoint, **kwargs)
        except httpx.RequestError as error:
            raise HTTPException(status_code=502, detail="Server toko tidak dapat dihubungi.") from error
        if response.status_code >= 500:
            raise HTTPException(status_code=502, detail="Server toko gagal memproses permintaan.")
        try:
            body = response.json()
        except ValueError as error:
            raise HTTPException(status_code=502, detail="Respons server toko tidak valid.") from error
        if not response.is_success:
            raise HTTPException(status_code=response.status_code, detail=body.get("detail", "Permintaan ditolak."))
        return body

    def load_wallet(user_id: str):
        try:
            return Wallet(vault.load(user_id))
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail="Kunci lokal belum tersedia. Aktifkan akun atau impor kunci.") from error

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "landing.html")

    @app.get("/toko", include_in_schema=False)
    def shop_page():
        return FileResponse(WEB / "index.html")

    @app.get("/local/catalog")
    def catalog():
        return call_server("GET", "/catalog")

    @app.post("/local/activate", status_code=201)
    def activate(body: LocalActivation):
        if body.profile not in PROFILES:
            raise HTTPException(status_code=400, detail="Profil CKKS tidak dikenal.")
        wallet = Wallet(vault.get_or_generate(body.user_id, body.profile))
        if wallet.crypto.profile_name != body.profile:
            raise HTTPException(status_code=400, detail="Profil yang dipilih berbeda dari kunci lokal akun ini.")
        result = call_server("POST", "/activate", json=wallet.activation())
        return {"user_id": body.user_id, "balance": show_balance(wallet, result["balance"])}

    @app.get("/local/balance")
    def balance(user_id: UserId):
        wallet = load_wallet(user_id)
        result = call_server("GET", "/balance", params={"user_id": user_id})
        return {"user_id": user_id, "balance": show_balance(wallet, result["balance"])}

    @app.post("/local/topup")
    def topup(body: LocalTopup):
        wallet = load_wallet(body.user_id)
        result = call_server("POST", "/topup", json=wallet.topup(body.amount))
        return {"user_id": body.user_id, "balance": show_balance(wallet, result["balance"])}

    @app.post("/local/transact", status_code=201)
    def transact(body: LocalPurchase):
        wallet = load_wallet(body.user_id)
        request = wallet.purchase(body.product_id, body.discount_id, body.quantity)
        result = call_server("POST", "/transact", json=request)
        return {
            "transaction_id": result["transaction_id"],
            "total": show_money(wallet, result["total"]),
            "balance": show_balance(wallet, result["balance"]),
        }

    @app.post("/local/bills/batch")
    def batch_bill(body: LocalBatchBill):
        wallet = load_wallet(body.user_id)
        lines = [(item.product_id, item.discount_id, item.quantity) for item in body.items]
        result = call_server("POST", "/bills/batch", json=wallet.batch_bills(lines))
        totals = wallet.decrypt(result["totals"])[:len(lines)]
        if not all(math.isfinite(total) for total in totals):
            raise InvalidCrypto("Nilai hasil dekripsi berada di luar rentang.")
        return {
            "user_id": body.user_id,
            "count": len(lines),
            "totals": totals,
            "ciphertext_preview": preview(result["totals"]),
        }

    @app.get("/local/transactions")
    def transactions(user_id: UserId):
        wallet = load_wallet(user_id)
        result = call_server("GET", "/transactions", params={"user_id": user_id})
        items = []
        for record in result["transactions"]:
            product, quantity, discount = wallet.decrypt(record["metadata"])[:3]
            product_id, discount_id = round(product), round(discount)
            if abs(product - product_id) > 0.001 or abs(discount - discount_id) > 0.001:
                raise InvalidCrypto("ID hasil dekripsi berada di luar toleransi.")
            items.append({
                "transaction_id": record["transaction_id"],
                "product_id": product_id,
                "quantity": round(quantity, 4),
                "discount_id": discount_id,
                "metadata_preview": preview(record["metadata"]),
                "total": show_money(wallet, record["total"]),
            })
        return {"transactions": items}

    @app.get("/local/keys/{user_id}")
    def export_keys(user_id: UserId):
        try:
            keys = vault.load(user_id)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail="Kunci lokal untuk akun ini tidak ditemukan.") from error
        return Response(
            keys.model_dump_json(),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="account-{user_id}.ckks.json"'},
        )

    @app.post("/local/keys/import")
    def import_keys(keys: KeyBundle):
        vault.import_keys(keys)
        return {"user_id": keys.user_id}

    return app


app = create_app()
