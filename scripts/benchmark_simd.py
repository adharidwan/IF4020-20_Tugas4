import argparse
import json
import platform
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import httpx
import tenseal

from scripts.benchmark import SAMPLES, TOLERANCE, WARMUPS, activate, milliseconds, summarize, write_csv
from scripts.local_process import uvicorn_process
from shop.crypto import PROFILES, decode_artifact
from shop.server import DISCOUNTS, PRODUCTS
from shop.wallet import KeyBundle, Wallet


LINES = [
    (1, 3, 2.0),
    (2, 0, 1.0),
    (3, 1, 4.0),
    (1, 2, 0.5),
    (3, 0, 2.5),
    (2, 1, 3.0),
    (1, 0, 1.25),
    (2, 3, 1.5),
]
METRICS = ["server_eval_ms", "end_to_end_ms", "request_json_bytes", "response_json_bytes",
           "ciphertext_binary_bytes", "ciphertext_base64_bytes"]


def reference(line):
    product, discount, quantity = line
    price = PRODUCTS[product]["price"]
    rule = DISCOUNTS[discount]
    return price * Decimal(str(quantity)) * (1 - Decimal(str(rule["rate"]))) - rule["deduction"]


def measure(http, wallet, groups):
    totals, exchanges = [], []
    elapsed_ms = 0.0
    for lines in groups:
        start = perf_counter_ns()
        payload = wallet.batch_bills(lines)
        response = http.post("/bills/batch", json=payload)
        response.raise_for_status()
        result = response.json()
        if result["count"] != len(lines) or result["user_id"] != wallet.keys.user_id:
            raise ValueError("Respons batch tidak sesuai dengan masukan.")
        totals.extend(wallet.decrypt(result["totals"])[:len(lines)])
        elapsed_ms += milliseconds(start)
        exchanges.append((response, payload["quantities"], result["totals"]))

    ciphertexts = [value for _, quantities, results in exchanges for value in (quantities, results)]
    metrics = {
        "requests": len(exchanges),
        "server_eval_ms": sum(float(response.headers["Server-Timing"].split("dur=", 1)[1])
                              for response, _, _ in exchanges),
        "end_to_end_ms": elapsed_ms,
        "request_json_bytes": sum(len(response.request.content) for response, _, _ in exchanges),
        "response_json_bytes": sum(len(response.content) for response, _, _ in exchanges),
        "ciphertext_binary_bytes": sum(len(decode_artifact(value)) for value in ciphertexts),
        "ciphertext_base64_bytes": sum(len(value) for value in ciphertexts),
    }
    return totals, metrics


def accuracy_row(trial, size, slot, line, batch_value, single_value):
    expected = reference(line)
    batch = Decimal(str(batch_value))
    single = Decimal(str(single_value))
    if any(abs(value) >= TOLERANCE for value in (expected - batch, expected - single, batch - single)):
        raise AssertionError(f"Batch {size}, slot {slot}: galat melampaui toleransi {TOLERANCE}.")
    product, discount, quantity = line
    return {
        "trial": trial, "batch_size": size, "slot": slot,
        "product_id": product, "discount_id": discount, "quantity": quantity,
        "reference": expected, "batch_decoded": batch, "single_decoded": single,
        "batch_absolute_error": abs(expected - batch), "single_absolute_error": abs(expected - single),
        "batch_vs_single_error": abs(batch - single),
    }


def benchmark(profile, output):
    latency, accuracy = [], []
    parameters = PROFILES[profile]
    summary = {
        "profile": profile, "degree": parameters.degree, "modulus_bits": parameters.modulus_bits,
        "scale_bits": parameters.scale_bits, "slots": parameters.degree // 2,
        "python": platform.python_version(), "tenseal": tenseal.__version__,
        "system": platform.platform(), "cpu": platform.processor(),
        "samples": SAMPLES, "warmups": WARMUPS, "p95_method": "nearest-rank",
        "absolute_tolerance_rupiah": str(TOLERANCE), "batches": {},
    }
    with TemporaryDirectory() as directory:
        with uvicorn_process("shop.server:app", "/catalog", SHOP_DB=Path(directory) / "simd.db") as url:
            with httpx.Client(base_url=url, timeout=45, trust_env=False) as http:
                wallet = Wallet(KeyBundle.generate("simd-benchmark", profile))
                activate(http, wallet)
                for size in (2, 8):
                    print(f"Mengukur {size} tagihan pada profil {profile}…", flush=True)
                    lines = LINES[:size]
                    workload = {"batch": [lines], "single": [[line] for line in lines]}
                    for trial in range(1, WARMUPS + SAMPLES + 1):
                        order = ("batch", "single") if trial % 2 else ("single", "batch")
                        results = {}
                        for mode in order:
                            totals, metrics = measure(http, wallet, workload[mode])
                            results[mode] = totals
                            latency.append({"batch_size": size, "trial": trial, "warmup": trial <= WARMUPS,
                                            "mode": mode, **metrics})
                        for slot, (line, batch_value, single_value) in enumerate(
                            zip(lines, results["batch"], results["single"], strict=True)
                        ):
                            row = accuracy_row(trial, size, slot, line, batch_value, single_value)
                            if trial > WARMUPS:
                                accuracy.append(row)

                    stats = {mode: summarize(METRICS, [row for row in latency if row["batch_size"] == size
                                                       and row["mode"] == mode]) for mode in workload}
                    stats["max_batch_absolute_error_rupiah"] = str(max(
                        row["batch_absolute_error"] for row in accuracy if row["batch_size"] == size
                    ))
                    summary["batches"][str(size)] = stats

    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "latency.csv", latency)
    write_csv(output / "accuracy.csv", accuracy)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Hasil SIMD tersimpan di {output}")


def main():
    parser = argparse.ArgumentParser(description="Bandingkan satu ciphertext SIMD dengan permintaan satu slot.")
    parser.add_argument("--profile", choices=PROFILES, default="standard")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    benchmark(args.profile, args.output or Path("test-results/simd") / args.profile)


if __name__ == "__main__":
    main()
