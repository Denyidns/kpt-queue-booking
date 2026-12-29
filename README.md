# Web Antrean Booking Ruang / Pengambilan Kuota Kelas

**Project KPT — Kelompok 12 (No. 16)**  
Materi: **Queue & Mutual Exclusion (Pertemuan 4, `queue_demo.py`)**

Aplikasi web interaktif untuk simulasi pengambilan kuota kursi ruang/kelas dengan mekanisme antrean **FIFO (`queue.Queue`)** dan **Mutual Exclusion (`threading.Lock`)** sehingga tidak pernah terjadi 2 orang mendapatkan nomor kursi yang sama atau melebihi kuota — bahkan ketika puluhan request masuk pada milidetik yang sama.

## Stack Teknologi

- **Backend**: Python + **Flask**
- **Concurrency & Synchronization**: `queue.Queue` + `threading.Lock` + `threading.Barrier`
- **Database**: **SQLite** (mode WAL, auto-seed 4 ruang/kelas awal)
- **Frontend**: HTML5, CSS3, Vanilla JavaScript (tanpa CDN eksternal — bisa jalan 100% offline di lab)

## Fitur Utama

1. **Daftar Ruang / Kelas dengan Kuota Kursi**  
   Sudah tersedia 4 ruang/kelas siap demo (`KPT-A` 5 kursi, `KPT-B` 5 kursi, `R-301` 4 kursi, `SEM-1` 6 kursi), lengkap dengan tombol **+ Tambah Ruang** untuk membuat kelas kustom.
2. **Visualisasi Denah Kursi Real-Time**  
   Menampilkan status tiap kursi (`KOSONG`, `TERISI`, atau `BENTROK ×N ORANG` bila race condition terjadi pada mode demo tanpa lock).
3. **Form Booking Kursi via Antrean FIFO**  
   Setiap permintaan diberi nomor tiket (`Q-0001`, `Q-0002`, ...) dan diproses berurutan oleh worker thread.
4. **Daftar Nama yang Berhasil Masuk & Ditolak**  
   Tab terpisah untuk melihat nama, NIM, nomor kursi, tiket antrean, mode proses, dan waktu konfirmasi.
5. **Tombol Tes Tabrakan Request (2 Mode Pembanding)**
   - **Queue + Lock (AMAN)**: Menembak `N` request serentak menggunakan `threading.Barrier` → semua masuk `queue.Queue` → diproses satu per satu dengan `threading.Lock` → **0 kursi bentrok**, sisa request ditolak rapi.
   - **Tanpa Lock (Demo Race Condition)**: Menembak `N` request langsung ke database tanpa Queue/Lock → memperlihatkan bug klasik **2+ orang mendapat nomor kursi yang sama / overbooking**.
6. **Live Log Aktivitas Queue & Lock**  
   Memantau urutan event `ENQUEUE → LOCK_ACQUIRE → BOOKED / REJECTED → LOCK_RELEASE` beserta nama thread dan tiket.

## Struktur Project

```text
Project-KPT/
├── app.py                    # Server Flask & REST API
├── queue_demo.py             # Modul inti KPT Pertemuan 4 (Queue + Lock + demo CLI)
├── database.py               # Inisialisasi & helper SQLite
├── requirements.txt          # Dependensi Python (Flask)
├── templates/
│   └── index.html            # Halaman dashboard utama
├── static/
│   ├── css/style.css         # Styling modern & responsif
│   └── js/app.js             # Logika UI, polling live status, stress test runner
└── tests/
    └── test_concurrency.py   # Automated pytest (uji anti-duplikat & race condition)
```

## Cara Menjalankan

### 1. Install dependensi (jika Flask belum terpasang)
```powershell
pip install -r requirements.txt
```

### 2. Jalankan Server Web Flask
```powershell
python app.py
```
Buka browser ke: **http://127.0.0.1:5000**

### 3. Jalankan Demo CLI `queue_demo.py` (Opsional)
```powershell
python queue_demo.py
```
Akan menampilkan perbandingan langsung di terminal antara mode **Tanpa Lock** vs **Queue + threading.Lock**.

### 4. Jalankan Pengujian Otomatis
```powershell
pytest -v
```

## Skenario Demo Presentasi ke Dosen

1. Buka `http://127.0.0.1:5000` dan pilih ruang **`KPT-A` (5 kursi)**.
2. Coba booking 1–2 mahasiswa secara manual lewat form untuk menunjukkan tiket `Q-0001`, kursi terisi, dan log `ENQUEUE → LOCK_ACQUIRE → BOOKED → LOCK_RELEASE`.
3. Pada panel **Tes Tabrakan Request**, pilih mode **Tanpa Lock (Demo Race Condition)** dengan **12 request**, lalu klik tombol merah → tunjukkan kursi bentrok (misalnya Kursi #1 terisi banyak orang!).
4. Pindah ke mode **Queue + Lock (Aman)** dengan **12 request**, lalu jalankan ulang → tunjukkan hasil **AMAN — 0 kursi bentrok**, tepat 5 kursi terisi unik (`#1` sampai `#5`) dan 7 request sisanya ditolak dengan rapi.

## Endpoint API

| Method | Endpoint | Fungsi |
| ------ | -------- | ------ |
| `GET` | `/api/status` | Status live worker, lock, antrean, dan ringkasan KPI |
| `GET` | `/api/rooms` | Daftar semua ruang/kelas beserta denah kursi |
| `GET` | `/api/rooms/<id>` | Detail ruang, daftar berhasil masuk & ditolak |
| `POST` | `/api/rooms` | Tambah ruang/kelas baru |
| `POST` | `/api/bookings` | Masukkan 1 permintaan booking ke `queue.Queue` |
| `POST` | `/api/test-collision` | Jalankan tes tabrakan `N` request (`safe` / `unsafe`) |
| `POST` | `/api/rooms/<id>/reset` | Reset booking 1 ruang |
| `POST` | `/api/reset-all` | Reset semua booking & log |
| `GET` | `/api/logs` | Ambil log aktivitas terbaru |

> **Catatan Arsitektur**: Tabel `bookings` sengaja tidak memasang `UNIQUE(room_id, seat_number)` agar mode demo *Tanpa Lock* dapat memperlihatkan bentrokan nomor kursi secara nyata. Pada mode produksi, `UNIQUE(room_id, seat_number)` di SQLite sebaiknya ditambahkan sebagai lapisan pengaman kedua (*defense-in-depth*) di samping `queue.Queue` dan `threading.Lock`.
