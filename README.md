# Toko CKKS

Open the [landing page preview](https://adharidwan.github.io/IF4020-20_Tugas4/demo/) on GitHub Pages. The preview runs without a backend.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/landing-dark.webp">
  <img src="docs/screenshots/landing-light.webp" alt="The Toko CKKS landing page. The headline sits beside a portrait of Aemeath, drawn on one side and written in Base64 characters on the other.">
</picture>

Toko CKKS is an online shop simulation for the IF4020 cryptography course. It uses Cheon–Kim–Kim–Song (CKKS) encryption. CKKS lets the server calculate with encrypted numbers. The client decrypts the results on the user's device.

The shop sells three drinks. The server computes each bill and updates the balance without seeing either amount. Only the browser on the user's device shows the decrypted numbers.

## How it works

The application runs as two processes. The local client runs on the user's device. It holds the secret key, encrypts input, and decrypts results. The shop server stores and computes ciphertexts.

```mermaid
flowchart LR
  subgraph device["User's device"]
    browser["Browser"] <--> client["Local client :8001<br/>secret key"]
  end
  subgraph store["Shop server :8000"]
    server["CKKS evaluation<br/>public key, relinearization keys"] <--> db[("SQLite<br/>ciphertexts")]
  end
  client -- "encrypted amount, quantity and metadata" --> server
  server -- "encrypted bill and balance" --> client
```

| Data | Who can read it |
| --- | --- |
| Secret key | The user's device only |
| Public key and relinearization keys | The device and the server |
| Balance, top-up amount, quantity, bill, and purchase metadata | The device only. The server stores them as ciphertexts and computes the bill and balance without decrypting. |
| Account ID, product ID, discount code, catalog, and request timing and size | The device and the server |

## Requirements

- Python 3.12 (64-bit)
- A web browser

The application uses FastAPI for HTTP, Uvicorn to run the two processes, HTTPX to send requests, Pydantic to check data types, and SQLite to store data. It uses HTML, CSS, and JavaScript for the web interface. See [the dependency file](requirements.txt) for package versions.

## Install and start

Run these commands from the repository root. Use two terminals to run the server and client.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
# Terminal 1
.\.venv\Scripts\python.exe -m uvicorn shop.server:app --host 127.0.0.1 --port 8000

# Terminal 2
.\.venv\Scripts\python.exe -m uvicorn shop.client:app --host 127.0.0.1 --port 8001
```

### Linux and macOS

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

```sh
# Terminal 1
.venv/bin/python -m uvicorn shop.server:app --host 127.0.0.1 --port 8000

# Terminal 2
.venv/bin/python -m uvicorn shop.client:app --host 127.0.0.1 --port 8001
```

## Use the shop

1. Open the browser on the device that runs the client. Go to port 8001 on `127.0.0.1`. The landing page explains the flow. Click **Open the shop** to open the shop at `/toko`. The sun or moon button in the header switches between the light and dark themes.
2. Enter a new user ID. Select a profile. Click **Activate**.
3. Enter `100000`. Click **Top up**.
4. Select **Kopi Susu**. Enter a quantity of `2`. Select **KOMBO**. Click **Pay with encrypted balance**. The bill is approximately Rp22,000. The remaining balance is approximately Rp78,000.
5. Click **Refresh** next to the balance to read the current balance. Click **Load history** to read purchase history. The client shows decrypted values and excerpts of the encrypted data.

![The shop after the purchase. The balance shows Rp 78.000. The receipt shows Kopi Susu × 2 with KOMBO, a Rp 22.000 charge, and the ciphertexts that the server sees.](docs/screenshots/shop-light.webp)

The receipt on the right shows two views. The top shows the decrypted values on the device. The bottom shows the Base64 ciphertexts that the server stores. The report uses the same state as Figure 4.1 ([`test-results/gui-transaksi.png`](test-results/gui-transaksi.png)).

Click **Export keys** to save a backup. The file name is `account-<user_id>.ckks.json`. Keep this file on your device because it contains the secret key. Click **Import keys** to restore the account from that file. Each account has its own keys.

The client accepts up to Rp100,000 per deposit and up to 10 units per purchase. A purchase can make the balance negative. The client shows the negative-balance warning if the decrypted result is below −Rp0.001. The displayed amount uses two decimal places.

| Variable | Default | Function |
| --- | --- | --- |
| `SHOP_KEY_DIR` | `client-data/` | Directory for client keys |
| `SHOP_DB` | `server-data/shop.db` | File for the server database |
| `SHOP_SERVER_URL` | `http://127.0.0.1:8000` | Server address used by the client |

The server reads the [catalog and discounts](shop/catalog.json) and creates the database from the [SQLite schema](shop/schema.sql).

## Screenshots

The web interface uses English and has light and dark themes. The theme follows the system setting until the user picks one. All motion stops when the system requests reduced motion.

| Shop, dark theme | Phone views |
| --- | --- |
| ![The shop after the same purchase in the dark theme](docs/screenshots/shop-dark.webp) | ![The landing page and the shop on a phone](docs/screenshots/phones.webp) |

![The landing page sections: three steps that explain the encryption flow, and the drink menu with illustrated tiles](docs/screenshots/landing-sections.webp)

Every few seconds, one artwork or headline glitches for less than half a second. Slices shift sideways with a cyan and pink channel split. The image below shows one frame of that effect.

![One frame of the glitch effect on the landing page](docs/screenshots/glitch.webp)

## Server API

The [API reference](docs/api/index.html) gives the data types, examples, and error responses. To open the interactive Swagger reference, start the server and open `/docs` on its address.

| Service | Method and path | Input | Success response |
| --- | --- | --- | --- |
| Activate | `POST /activate` | `user_id`, `params`, `public_key`, `relin_keys`, `balance` | `201`: `user_id`, `status`, `balance` |
| CheckBalance | `GET /balance` | Query parameter `user_id` | `200`: `user_id`, `balance` |
| Topup | `POST /topup` | `user_id`, `amount` | `200`: `user_id`, `balance` |
| Transact | `POST /transact` | `user_id`, `product_id`, `discount_id`, `quantity`, `metadata` | `201`: `transaction_id`, `total`, `balance` |
| GetTransact | `GET /transactions` | Query parameter `user_id` | `200`: `user_id`, list of purchases with `transaction_id`, `metadata`, and `total` |
| Catalog | `GET /catalog` | None | `200`: `products`, `discounts` |
| Batch billing | `POST /bills/batch` | `user_id`, `items`, `quantities` | `200`: `user_id`, `count`, `totals` |

For POST requests, send JSON. Use standard Base64 strings for the serialized SEAL keys, parameters, and encrypted data. The three positions in the encrypted `metadata` vector contain the product ID, quantity, and discount ID, in that order. Discount ID `0` means no discount.

The API returns `400` for invalid input, `404` for an inactive account, and `409` for a duplicate activation. The server stores encrypted data in binary form. Each successful purchase writes the new balance and the history record in one database transaction.

## CKKS parameters and calculation

The application uses [TenSEAL 0.3.18](https://pypi.org/project/tenseal/0.3.18/). The `tenseal.sealapi` module gives Python access to [Microsoft SEAL](https://github.com/microsoft/SEAL). The library uses the Number Theoretic Transform (NTT). Both profiles use SEAL's `TC128` security check. See the [profile configuration](shop/ckks_profiles.json).

| Profile | Polynomial degree | Modulus sizes (bits) | Scale | Initial level → bill level |
| --- | ---: | --- | ---: | --- |
| `standard` | 8192 | 60, 40, 40, 60 | 2⁴⁰ | 2 → 0 |
| `extended` | 16384 | 60, 45, 45, 45, 60 | 2⁴⁵ | 3 → 1 |

The server calculates **unit price × quantity × (1 − discount rate) − fixed deduction**. It encrypts the three catalog values under the account's public key. For each multiplication it calls `multiply_inplace`, `relinearize_inplace`, and `rescale_to_next_inplace`. Relinearization reduces the size of the multiplication result. Rescaling reduces its scale and removes one modulus prime. The price and discount factor use that prime as their scale so each result returns to the profile scale. The server calls `mod_switch_to_inplace` to put operands at the same level before it combines them. See the [SEAL CKKS example](https://github.com/microsoft/SEAL/blob/main/native/examples/5_ckks_basics.cpp).

The backup file uses `format_version: 1` and `library: "tenseal-0.3.18"`. The application uses SEAL's native `save` and `load` functions. Use the pinned version to read existing backup files. The client rounds decrypted IDs to the nearest integer and checks an absolute tolerance of 0.001. For the `standard` demonstration, keep amounts well below Rp524,288 as a conservative margin at the final modulus level.

The server uses the public key and the relinearization key. The secret key stays with the client. The server can see account IDs, product IDs, discount codes, the catalog, and request counts, timing, and sizes. The simulation assumes that the server follows the calculation rules. A valid data format alone gives no guarantee of the correct key or unchanged data. The API uses IDs to select account data in a trusted demonstration environment. A repeated request can repeat a change. Restoring an old database can restore old account data.

<a id="pengujian-dan-benchmark"></a>

## Run the tests

Use the same Python executable that you used to start the shop. In these commands, `python` refers to that executable.

```sh
python -m unittest discover -s tests -v
python -m scripts.benchmark --output test-results/benchmark
python -m scripts.benchmark_simd --profile standard
```

The tests cover U01–U10, restarts, key import, simultaneous deposits, and database rollback. The benchmark uses a separate server and a temporary database. It uses five warm-up runs and 30 measured runs for each profile. It records key generation, client encryption and decryption, server evaluation, total request time, and serialized data sizes. The 95th percentile (P95) is the sample at position `ceil(0.95 × number of samples)` in sorted order.

Each profile has five accuracy sequences. The benchmark compares decrypted values with exact decimal calculations before display rounding. The absolute tolerance is Rp0.005. The relative error is undefined when the reference is zero. See the [test files](tests/), [functional test log](test-results/functional.txt), and [raw measurements](test-results/benchmark/).

## Batch billing

`POST /bills/batch` packs multiple quantities into one ciphertext. Each slot is one position in the encrypted vector. Slot order follows the `items` list. Each slot uses the same two multiplications as a regular bill. The batch operation leaves the balance and history unchanged.

The `standard` profile has 4096 slots. The `extended` profile has 8192 slots. The encoder fills unused slots with zeros. Read only the first `count` results. The server returns `400` for an empty batch or a batch that exceeds the account's capacity. The [API reference](docs/api/index.html#batch) gives the request and response example.

The benchmark compares one batch with the same bills sent one at a time. It uses the same account, inputs, and timing method for both. The [SIMD results](test-results/simd/standard/) give the raw measurements, median, P95, transferred sizes, and error per slot. To repeat the benchmark on the other profile, use `--profile extended`.

## Project layout

| Path | Contents |
| --- | --- |
| [`shop/server.py`](shop/server.py) | Shop server API and SQLite storage |
| [`shop/client.py`](shop/client.py) | Local client API that serves the web interface |
| [`shop/crypto.py`](shop/crypto.py) | CKKS evaluation, serialization, and backup files |
| [`shop/wallet.py`](shop/wallet.py) | Client-side key handling, encryption, and decryption |
| [`shop/web/`](shop/web/) | Landing page (`/`), shop (`/toko`), styles, scripts, fonts, and artwork |
| [`scripts/`](scripts/) | Benchmarks |
| [`tests/`](tests/) | Functional, client, and SIMD tests |
| [`test-results/`](test-results/) | Test log, benchmark data, and the GUI figure |
| [`docs/`](docs/) | API reference and screenshots |

## Documentation and artwork

The [GitHub Pages site](https://adharidwan.github.io/IF4020-20_Tugas4/) has the public API reference and a [shop preview](https://adharidwan.github.io/IF4020-20_Tugas4/demo/). Use the preview to browse the catalog and try the price estimate. Run the local client to use accounts, keys, and payments. The store API returns Indonesian error messages. The web interface shows them in English.

The interface uses four Aemeath wallpapers: the portrait, the festival night, the stage, and the glitch stage. Aemeath and *Wuthering Waves* belong to Kuro Games. The artwork is used as fan art. The drink illustrations were drawn for this project. The interface uses [DM Sans](shop/web/fonts/OFL-DMSans.txt) and [DM Mono](shop/web/fonts/OFL-DMMono.txt) under the SIL Open Font License.
