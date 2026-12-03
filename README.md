# Fotona by Gellona

Platform **Hybrid Photo Proofing & Event Photo Marketplace** berbasis Python — menggabungkan kemudahan galeri seleksi klien privat dengan etalase jual-beli foto event publik, **tanpa biaya upload ulang** (Zero-Upload Google Drive Sync) dan **watermark otomatis server-side (Python Pillow)**.

## Fitur Utama
- **Dua Mode Galeri dalam 1 Ekosistem:**
  - **Mode Privat Klien:** Link privat + PIN opsional, kuota min/max foto, masa aktif, catatan edit per foto, template pesan WhatsApp, dan **Halaman Editor + Sortir File Master** (Lightroom Classic, Capture One, skrip `.bat` Windows & `.command` macOS/Linux).
  - **Mode Event Publik (`/explore`):** Etalase pencarian event (Wisuda, Lari & Sport, Konser, Festival, Komunitas), keranjang beli foto satuan, **kalkulator diskon paket bundle otomatis**, halaman pesanan (`/order/{code}`), dan unduh file asli **tanpa watermark** setelah lunas.
- **Server-Side Watermark (Pillow):** Membakar teks watermark (*diagonal grid*, *center badge*, atau *bottom signature*) langsung ke piksel preview + disk cache (aman dari Inspect Element).
- **Zero-Upload Google Drive Sync:** Membaca folder & subfolder Google Drive publik (JPG & RAW: `CR2, CR3, NEF, ARW, DNG, RAF, MP4`) tanpa menyalin file ke server. Dilengkapi **Mode Demo Instan** agar langsung bisa dijalankan lokal tanpa API Key.

## Tech Stack
- **Backend:** Python 3.12 + FastAPI + Uvicorn
- **Database:** SQLAlchemy 2.0 + SQLite (`fotona.db`, siap upgrade ke PostgreSQL via `DATABASE_URL`)
- **Image Processing:** Pillow (`PIL`)
- **Frontend:** Jinja2 + Tailwind CSS + Alpine.js

## Menjalankan Secara Lokal

```powershell
# 1. Buat & aktifkan virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependensi
pip install -r requirements.txt

# 3. (Opsional) Salin .env.example ke .env dan isi GOOGLE_DRIVE_API_KEY
copy .env.example .env

# 4. Jalankan server
python run.py
```

## Rute Demo Bawaan
- **Landing Page:** `http://127.0.0.1:8000/`
- **Explore Event Publik:** `http://127.0.0.1:8000/explore`
- **Demo Event Publik (Jual Foto):** `http://127.0.0.1:8000/g/wisuda-untad-2026`
- **Demo Galeri Privat Klien:** `http://127.0.0.1:8000/g/demo-wisuda`
- **Login Fotografer Demo:** `demo@fotona.id` / `fotona123`
