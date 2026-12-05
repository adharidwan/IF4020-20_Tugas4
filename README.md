# Toko CKKS

Simulasi toko daring IF4020. Klien mengenkripsi saldo awal, topup, kuantitas, dan metadata. Server menghitung tagihan dan memperbarui saldo langsung pada ciphertext. Peramban menampilkan hasil dekripsi beserta potongan Base64 melalui klien lokal.

## Menjalankan di Windows

Gunakan Python 3.12 64-bit. Buat lingkungan lokal dan pasang dependensi.

```powershell
uv venv --python 3.12 .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
```

Jalankan server toko dan proses klien di dua terminal dari akar repositori.

```powershell
# Terminal 1
.\.venv\Scripts\python.exe -m uvicorn shop.server:app --host 127.0.0.1 --port 8000

# Terminal 2
.\.venv\Scripts\python.exe -m uvicorn shop.client:app --host 127.0.0.1 --port 8001
```

Buka [GUI klien](http://127.0.0.1:8001/). Dokumentasi Swagger dapat dibuka di [server toko](http://127.0.0.1:8000/docs).

1. Masukkan ID baru, pilih profil, lalu klik **Aktifkan akun**.
2. Topup Rp100.000. Pilih Kopi Susu, kuantitas 2, dan diskon `KOMBO`, lalu klik **Beli**. Tagihan sekitar Rp22.000 dan saldo sekitar Rp78.000.
3. Klik **Cek saldo** atau **Muat riwayat** untuk membaca data yang tersimpan di server.
4. Gunakan **Ekspor kunci** untuk mencadangkan berkas `account-<user_id>.ckks.json`. Gunakan **Impor kunci** saat membuka akun dari klien baru. Berkas ekspor memuat secret key lokal.

Klien menyimpan kunci di `client-data/` dan server menyimpan SQLite di `server-data/shop.db`. Atur `SHOP_KEY_DIR`, `SHOP_DB`, atau `SHOP_SERVER_URL` untuk memilih lokasi lain. Aplikasi mendukung beberapa akun dengan pasangan kunci terpisah. GUI menerima topup hingga Rp100.000 per pengisian dan kuantitas hingga 10 per pembelian untuk skenario demo. Simulasi menerima pembelian dengan saldo negatif dan menampilkannya setelah dekripsi.

## Kontrak REST server toko

Body berupa JSON. Parameter, public key, relin key, dan ciphertext berupa string Base64 standar dari serialisasi biner SEAL. `user_id` adalah string 1–64 karakter dari huruf ASCII, angka, `_`, atau `-`. ID produk dan diskon berupa bilangan bulat katalog. Diskon `0` berarti tanpa diskon.

| Metode dan rute | Permintaan | Respons berhasil |
|---|---|---|
| `POST /activate` | `user_id`, `params`, `public_key`, `relin_keys`, `balance` | `201`, `user_id`, `status`, `balance` |
| `GET /balance` | Query `user_id` | `200`, `user_id`, `balance` |
| `POST /topup` | `user_id`, `amount` | `200`, `user_id`, `balance` |
| `POST /transact` | `user_id`, `product_id`, `discount_id`, `quantity`, `metadata` | `201`, `transaction_id`, `total`, `balance` |
| `GET /transactions` | Query `user_id` | `200`, `user_id`, `transactions` berisi `transaction_id`, `metadata`, `total` |
| `GET /catalog` | — | `200`, produk, harga, serta aturan diskon publik |

`amount`, `quantity`, `metadata`, `total`, dan `balance` adalah ciphertext. Metadata menyimpan tiga slot `[product_id, quantity, discount_id]`. Perubahan saldo, catatan topup, kuantitas, metadata, dan tagihan disimpan sebagai BLOB. Perubahan saldo dan penulisan catatan dilakukan dalam satu transaksi SQLite. Skema disiapkan saat server mulai dari [`shop/schema.sql`](shop/schema.sql) dan katalog dimuat dari [`shop/catalog.json`](shop/catalog.json).

Contoh bentuk body `POST /transact` dengan dua nilai Base64 disingkat untuk dibaca.

```json
{
  "user_id": "demo-gui",
  "product_id": 1,
  "discount_id": 3,
  "quantity": "<Base64 ciphertext kuantitas>",
  "metadata": "<Base64 ciphertext metadata>"
}
```

Masukan rusak menghasilkan `400`, akun yang belum aktif `404`, dan aktivasi ulang `409`. Topup dan pembelian menyertakan `Server-Timing: ckks;dur=...` untuk durasi evaluasi homomorfik dalam milidetik.

## Profil dan evaluasi CKKS

Implementasi menggunakan [TenSEAL 0.3.18](https://pypi.org/project/tenseal/0.3.18/) melalui binding [`tenseal.sealapi`](https://github.com/OpenMined/TenSEAL) ke Microsoft SEAL. Kedua profil memakai NTT bawaan, key switching, dan validasi keamanan `TC128`. Konfigurasinya terdapat di [`shop/ckks_profiles.json`](shop/ckks_profiles.json).

| Profil | N | Bit modulus koefisien | Skala | Level data awal → level tagihan |
|---|---:|---|---:|---|
| `standard` | 8192 | 60, 40, 40, 60 | 2⁴⁰ | 2 → 0 |
| `extended` | 16384 | 60, 45, 45, 45, 60 | 2⁴⁵ | 3 → 1 |

Server melakukan `encrypt(p) × encrypt(q)`, lalu `× encrypt(1 − d)`, kemudian mengurangi `encrypt(k)`. Keduanya memanggil `multiply_inplace`, `relinearize_inplace`, dan `rescale_to_next_inplace`. Skala harga dan faktor diskon dipilih sama dengan prima yang dibuang pada tahap rescale terkait. Ini mengembalikan skala hasil ke skala profil. `mod_switch_to_inplace` menyamakan level faktor diskon, potongan tetap, saldo, dan topup saat diperlukan. Alurnya mengikuti aturan level dan skala dari [contoh CKKS Microsoft SEAL](https://github.com/microsoft/SEAL/blob/main/native/examples/5_ckks_basics.cpp).

Berkas kunci JSON memakai `format_version: 1` dan `library: "tenseal-0.3.18"`. Bindings menyimpan serta memuat artefak dengan `save` dan `load` bawaan SEAL. Gunakan versi TenSEAL yang dipatok untuk membuka artefak. GUI memulihkan ID ke integer terdekat dengan toleransi `0,001` dan membulatkan tampilan uang ke dua desimal. Untuk profil `standard`, satu prima 60-bit di level akhir dan skala 2⁴⁰ membatasi magnitudo saldo. Gunakan saldo dan tagihan jauh di bawah Rp524.288 pada rangkaian demo profil tersebut.

Server diasumsikan *honest-but-curious*. ID akun, produk, kode diskon, katalog, jumlah permintaan, waktu, dan ukuran payload bisa diamati. Secret key dibuat dan dibuka pada klien lokal. Validasi konteks memeriksa parameter dan bentuk ciphertext. Relin key yang keliru masih mungkin lolos validasi format dan menghasilkan angka keliru. Kerahasiaan CKKS dan keutuhan hasil memerlukan jaminan yang berbeda. Simulasi memakai ID akun untuk pemisahan data dan mengandalkan lingkungan demo tepercaya untuk akses. Replay dapat mengulangi mutasi dan rollback dapat memulihkan versi riwayat lama. Penanganannya memerlukan identitas permintaan atau urutan dan status tepercaya di klien.

## Pengujian dan benchmark

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m scripts.benchmark --output test-results/benchmark
```

Pengujian U01–U10 mencakup kedua tingkat skala saat evaluasi, akun ganda, input tidak valid, saldo negatif, dan persistensi. Uji tambahan meluncurkan dua layanan HTTP, melakukan restart, mengimpor kunci dari cadangan, dan memuat saldo beserta riwayat. Uji SQLite mencakup topup paralel dan rollback saat penulisan riwayat gagal.

Benchmark menjalankan server tersendiri dengan database sementara. Setiap profil memakai 5 putaran pemanasan dan 30 putaran pengukuran dengan masukan yang sama. Keygen menghitung pembentukan parameter, konteks, dan tiga jenis kunci. `encrypt_ms` menghitung encoding dan enkripsi masukan, `decrypt_ms` menghitung dekripsi dan decoding hasil, `server_eval_ms` menghitung operasi homomorfik, dan `end_to_end_ms` mencakup serialisasi, HTTP, dan penyimpanan. P95 menggunakan *nearest rank*. `accuracy.csv` membandingkan nilai dekripsi sebelum pembulatan dengan acuan `Decimal` pada 5 rangkaian tiap profil. Entri galat relatif dikosongkan saat acuan nol. Data mentah dan ringkasan pengukuran tersimpan di [`test-results/benchmark/`](test-results/benchmark/).
