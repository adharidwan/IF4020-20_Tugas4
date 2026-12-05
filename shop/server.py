import json
import os
import sqlite3
from contextlib import asynccontextmanager, closing, contextmanager
from pathlib import Path
from time import perf_counter_ns

from fastapi import FastAPI, HTTPException, Response

from .contracts import (
    Activation,
    ActivationResult,
    BalanceResult,
    BatchBill,
    BatchBillResult,
    HistoryResult,
    Purchase,
    PurchaseResult,
    Topup,
    UserId,
    install_error_handlers,
)
from .crypto import EvaluationContext, decode_artifact, encode_artifact, serialize


HERE = Path(__file__).resolve().parent
CATALOG = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
PRODUCTS = {product["id"]: product for product in CATALOG["products"]}
DISCOUNTS = {discount["id"]: discount for discount in CATALOG["discounts"]}


def connect(path: Path):
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


@contextmanager
def write_transaction(path: Path):
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        with db:
            yield db


def find_account(db, user_id):
    account = db.execute("SELECT * FROM accounts WHERE user_id = ?", (user_id,)).fetchone()
    if account is None:
        raise HTTPException(status_code=404, detail="Akun belum diaktifkan.")
    return account


def bill_terms(product_id, discount_id):
    product = PRODUCTS.get(product_id)
    discount = DISCOUNTS.get(discount_id)
    if product is None or discount is None:
        raise HTTPException(status_code=400, detail="Produk atau kode diskon tidak dikenal.")
    return product["price"], discount["rate"], discount["deduction"]


def create_app(database_path: Path | str | None = None):
    path = Path(database_path or os.environ.get("SHOP_DB", "server-data/shop.db")).resolve()

    @asynccontextmanager
    async def lifespan(_app):
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(path)) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
        yield

    app = FastAPI(title="Toko CKKS", version="1.0.0", lifespan=lifespan)
    install_error_handlers(app)
    bad_request = {400: {"description": "Masukan atau artefak CKKS tidak valid"}}
    account_errors = {**bad_request, 404: {"description": "Akun tidak ditemukan"}}

    @app.get("/catalog", summary="Katalog publik")
    def catalog():
        return CATALOG

    @app.post("/activate", response_model=ActivationResult, status_code=201, responses={
        **bad_request, 409: {"description": "ID akun telah terdaftar"},
    }, summary="Activate")
    def activate(body: Activation):
        params = decode_artifact(body.params)
        public_key = decode_artifact(body.public_key)
        relin_keys = decode_artifact(body.relin_keys)
        balance = decode_artifact(body.balance)
        evaluation = EvaluationContext(params, public_key, relin_keys)
        evaluation.ciphertext(balance, fresh=True)
        with write_transaction(path) as db:
            try:
                db.execute(
                    "INSERT INTO accounts (user_id, params, public_key, relin_keys, balance) VALUES (?, ?, ?, ?, ?)",
                    (body.user_id, params, public_key, relin_keys, balance),
                )
            except sqlite3.IntegrityError as error:
                raise HTTPException(status_code=409, detail="ID akun telah diaktifkan.") from error
        return {"user_id": body.user_id, "status": "active", "balance": body.balance}

    @app.get("/balance", response_model=BalanceResult, responses=account_errors, summary="CheckBalance")
    def balance(user_id: UserId):
        with closing(connect(path)) as db:
            account = find_account(db, user_id)
        return {"user_id": user_id, "balance": encode_artifact(account["balance"])}

    @app.post("/topup", response_model=BalanceResult, responses=account_errors, summary="Topup")
    def topup(body: Topup, response: Response):
        with write_transaction(path) as db:
            account = find_account(db, body.user_id)
            evaluation = EvaluationContext(account["params"], account["public_key"], account["relin_keys"])
            encrypted_amount = decode_artifact(body.amount)
            amount = evaluation.ciphertext(encrypted_amount, fresh=True)
            balance = evaluation.ciphertext(account["balance"])
            start = perf_counter_ns()
            evaluation.topup(balance, amount)
            elapsed_ms = (perf_counter_ns() - start) / 1_000_000
            updated = serialize(balance)
            db.execute("UPDATE accounts SET balance = ? WHERE user_id = ?", (updated, body.user_id))
            db.execute("INSERT INTO topups (user_id, amount) VALUES (?, ?)", (body.user_id, encrypted_amount))
        response.headers["Server-Timing"] = f"ckks;dur={elapsed_ms:.6f}"
        return {"user_id": body.user_id, "balance": encode_artifact(updated)}

    @app.post("/transact", response_model=PurchaseResult, status_code=201, responses=account_errors, summary="Transact")
    def transact(body: Purchase, response: Response):
        with write_transaction(path) as db:
            account = find_account(db, body.user_id)
            terms = bill_terms(body.product_id, body.discount_id)
            evaluation = EvaluationContext(account["params"], account["public_key"], account["relin_keys"])
            encrypted_metadata = decode_artifact(body.metadata)
            encrypted_quantity = decode_artifact(body.quantity)
            evaluation.ciphertext(encrypted_metadata, fresh=True)
            quantity = evaluation.ciphertext(encrypted_quantity, fresh=True)
            balance = evaluation.ciphertext(account["balance"])
            operands = evaluation.bill_operands([terms])
            start = perf_counter_ns()
            total = evaluation.transact(balance, quantity, operands)
            elapsed_ms = (perf_counter_ns() - start) / 1_000_000
            updated, encrypted_total = serialize(balance), serialize(total)
            db.execute("UPDATE accounts SET balance = ? WHERE user_id = ?", (updated, body.user_id))
            purchase = db.execute(
                "INSERT INTO purchases (user_id, quantity, metadata, total) VALUES (?, ?, ?, ?)",
                (body.user_id, encrypted_quantity, encrypted_metadata, encrypted_total),
            )
        response.headers["Server-Timing"] = f"ckks;dur={elapsed_ms:.6f}"
        return {"transaction_id": purchase.lastrowid, "total": encode_artifact(encrypted_total), "balance": encode_artifact(updated)}

    @app.post(
        "/bills/batch",
        response_model=BatchBillResult,
        responses={**account_errors, "default": {"description": "Kesalahan lain saat memproses batch"}},
        summary="Hitung tagihan SIMD",
    )
    def batch_bill(body: BatchBill, response: Response):
        with closing(connect(path)) as db:
            account = find_account(db, body.user_id)
        evaluation = EvaluationContext(account["params"], account["public_key"], account["relin_keys"])
        count = len(body.items)
        capacity = evaluation.encoder.slot_count()
        if count > capacity:
            raise HTTPException(status_code=400, detail=f"Batch melebihi kapasitas akun ({capacity} slot).")
        terms = [bill_terms(item.product_id, item.discount_id) for item in body.items]
        quantities = evaluation.ciphertext(decode_artifact(body.quantities), fresh=True)
        operands = evaluation.bill_operands(terms)
        start = perf_counter_ns()
        totals = evaluation.evaluate_bill(quantities, operands)
        elapsed_ms = (perf_counter_ns() - start) / 1_000_000
        response.headers["Server-Timing"] = f"ckks;dur={elapsed_ms:.6f}"
        return {"user_id": body.user_id, "count": count, "totals": encode_artifact(serialize(totals))}

    @app.get("/transactions", response_model=HistoryResult, responses=account_errors, summary="GetTransact")
    def transactions(user_id: UserId):
        with closing(connect(path)) as db:
            find_account(db, user_id)
            purchases = db.execute(
                "SELECT id, metadata, total FROM purchases WHERE user_id = ? ORDER BY id DESC", (user_id,)
            ).fetchall()
        return {"user_id": user_id, "transactions": [
            {"transaction_id": purchase["id"], "metadata": encode_artifact(purchase["metadata"]),
             "total": encode_artifact(purchase["total"])}
            for purchase in purchases
        ]}

    return app


app = create_app()
