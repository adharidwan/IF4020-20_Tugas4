import argparse
import csv
import json
import math
import os
import platform
import statistics
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import httpx
import tenseal

from scripts.local_process import uvicorn_process
from shop.crypto import PROFILES, decode_artifact, encode_artifact, profile_primes, serialize
from shop.server import DISCOUNTS, PRODUCTS
from shop.wallet import KeyBundle, Wallet, generate_key_material


WARMUPS = 5
SAMPLES = 30
TOLERANCE = Decimal("0.005")
SEQUENCES = [
    [("topup", "100000"), ("transact", 1, 0, "2"), ("transact", 1, 3, "2"), ("topup", "10.75")],
    [("topup", "50000.25"), ("transact", 2, 0, "1"), ("transact", 1, 1, "1.5")],
    [("topup", "80000"), ("transact", 3, 0, "2"), ("topup", "25.50"), ("transact", 2, 2, "2")],
    [("transact", 1, 0, "1"), ("topup", "10000.75"), ("transact", 3, 3, "1")],
    [("topup", "90000"), ("transact", 2, 1, "1"), ("transact", 3, 0, "2.25"), ("transact", 1, 2, "2")],
]


def milliseconds(start):
    return (perf_counter_ns() - start) / 1_000_000


def activate(http, wallet):
    response = http.post("/activate", json=wallet.activation())
    response.raise_for_status()
    return response.json()["balance"]


def run_operation(http, wallet, operation):
    name, *inputs = operation
    user_id = wallet.keys.user_id
    if name == "topup":
        values = {"amount": [float(inputs[0])]}
        body = {"user_id": user_id}
    else:
        product, discount, quantity = inputs
        values = {
            "quantity": [float(quantity)],
            "metadata": [float(product), float(quantity), float(discount)],
        }
        body = {"user_id": user_id, "product_id": product, "discount_id": discount}

    start = perf_counter_ns()
    encrypted = {field: wallet.crypto.encrypt(slots) for field, slots in values.items()}
    encrypt_ms = milliseconds(start)
    body.update({field: encode_artifact(serialize(cipher)) for field, cipher in encrypted.items()})
    response = http.post(f"/{name}", json=body)
    response.raise_for_status()
    result = response.json()
    fields = ["balance", "total"] if name == "transact" else ["balance"]
    results = {field: wallet.crypto.ciphertext(decode_artifact(result[field])) for field in fields}
    decrypt_start = perf_counter_ns()
    clear = {field: wallet.decode(cipher)[0] for field, cipher in results.items()}
    decrypt_ms = milliseconds(decrypt_start)
    times = {
        "encrypt_ms": encrypt_ms,
        "decrypt_ms": decrypt_ms,
        "server_eval_ms": float(response.headers["Server-Timing"].split("dur=", 1)[1]),
        "end_to_end_ms": milliseconds(start),
    }
    artifacts = {field: body[field] for field in values} | {field: result[field] for field in fields}
    return clear, times, artifacts


def accuracy_row(profile, sequence, step, operation, field, expected, decoded):
    absolute = abs(expected - Decimal(str(decoded)))
    if absolute >= TOLERANCE:
        raise AssertionError(f"{profile}/{sequence}/{step}: galat {absolute} pada {field}")
    return {
        "profile": profile, "sequence": sequence, "sequence_length": len(SEQUENCES[sequence - 1]),
        "step": step, "operation": operation, "field": field, "reference": expected,
        "decrypted": repr(decoded), "absolute_error": absolute,
        "relative_error": absolute / abs(expected) if expected else "",
    }


def run_sequences(http, profile):
    rows = []
    for number, sequence in enumerate(SEQUENCES, start=1):
        wallet = Wallet(KeyBundle.generate(f"accuracy-{profile}-{number}", profile))
        initial = activate(http, wallet)
        balance = Decimal(0)
        rows.append(accuracy_row(profile, number, 0, "activate", "balance", balance, wallet.decrypt(initial)[0]))
        for step, operation in enumerate(sequence, start=1):
            name, *inputs = operation
            result, _, _ = run_operation(http, wallet, operation)
            if name == "topup":
                balance += Decimal(inputs[0])
            else:
                product, discount, quantity = inputs
                rule = DISCOUNTS[discount]
                total = PRODUCTS[product]["price"] * Decimal(quantity) * (1 - Decimal(str(rule["rate"]))) - rule["deduction"]
                balance -= total
                rows.append(accuracy_row(profile, number, step, name, "total", total, result["total"]))
            rows.append(accuracy_row(profile, number, step, name, "balance", balance, result["balance"]))
    return rows


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(columns, rows):
    result = {}
    for column in columns:
        values = sorted(row[column] for row in rows if not row["warmup"])
        stats = {"median": statistics.median(values)}
        if column != "keygen_ms":
            stats["p95"] = values[math.ceil(0.95 * len(values)) - 1]
        result[column] = stats
    return result


def benchmark(output: Path):
    keygen_rows, latency_rows, sizes, accuracy = [], [], [], []
    summary = {
        "python": platform.python_version(), "tenseal": tenseal.__version__,
        "system": platform.platform(), "cpu": platform.processor(), "logical_cores": os.cpu_count(),
        "samples": SAMPLES, "warmups": WARMUPS, "p95_method": "nearest-rank",
        "absolute_tolerance_rupiah": str(TOLERANCE), "profiles": {},
    }
    with TemporaryDirectory() as directory:
        with uvicorn_process("shop.server:app", "/catalog", SHOP_DB=Path(directory) / "benchmark.db") as url:
            with httpx.Client(base_url=url, timeout=45, trust_env=False) as http:
                for profile in PROFILES:
                    print(f"Mengukur profil {profile}…", flush=True)
                    profile_keygen, profile_latency = [], []
                    for trial in range(1, SAMPLES + WARMUPS + 1):
                        profile_primes.cache_clear()
                        start = perf_counter_ns()
                        material = generate_key_material(profile)
                        profile_keygen.append({
                            "profile": profile, "trial": trial, "warmup": trial <= WARMUPS,
                            "keygen_ms": milliseconds(start),
                        })
                    keys = KeyBundle.from_material(f"timing-{profile}", *material)
                    wallet = Wallet(keys)
                    artifacts = {name: getattr(keys, name) for name in ("params", "secret_key", "public_key", "relin_keys")}
                    artifacts["initial_balance"] = activate(http, wallet)
                    for trial in range(1, SAMPLES + WARMUPS + 1):
                        for operation in (("topup", "10000.75"), ("transact", 1, 3, "1")):
                            _, times, encrypted = run_operation(http, wallet, operation)
                            artifacts.update(encrypted)
                            profile_latency.append({
                                "profile": profile, "trial": trial, "warmup": trial <= WARMUPS,
                                "operation": operation[0], **times,
                            })
                    for name, artifact in artifacts.items():
                        sizes.append({"profile": profile, "artifact": name,
                                      "binary_bytes": len(decode_artifact(artifact)), "base64_bytes": len(artifact)})
                    summary["profiles"][profile] = {"keygen": summarize(["keygen_ms"], profile_keygen)}
                    columns = ["encrypt_ms", "decrypt_ms", "server_eval_ms", "end_to_end_ms"]
                    for name in ("topup", "transact"):
                        selected = [row for row in profile_latency if row["operation"] == name]
                        summary["profiles"][profile][name] = summarize(columns, selected)
                    keygen_rows.extend(profile_keygen)
                    latency_rows.extend(profile_latency)
                    accuracy.extend(run_sequences(http, profile))
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("keygen", keygen_rows), ("latency", latency_rows), ("sizes", sizes), ("accuracy", accuracy)):
        write_csv(output / f"{name}.csv", rows)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Hasil pengujian tersimpan di {output}")


def main():
    parser = argparse.ArgumentParser(description="Ukur dua profil CKKS melalui server HTTP dan SQLite terisolasi.")
    parser.add_argument("--output", type=Path, default=Path("test-results/benchmark"))
    args = parser.parse_args()
    benchmark(args.output)


if __name__ == "__main__":
    main()
