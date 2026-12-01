# StegoLab Edu

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-23%20Passing-16A34A?logo=pytest&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue.svg)

**StegoLab Edu** adalah aplikasi web edukasi multi-media **Steganography, Watermarking & Steganalysis** yang dibangun untuk mata kuliah **Kriptografi & Keamanan Informasi**. Aplikasi ini mendemonstrasikan secara interaktif tiga pilar evaluasi penyembunyian informasi: **Fidelity** (MSE, PSNR, SNR), **Robustness** (ketahanan terhadap kompresi JPEG, noise, brightness, resize), dan **Security** (`SHA-256` PRNG permutation, `PBKDF2-HMAC-SHA256`, `AES-256-GCM`, dan integritas `CRC32`).

> **Panduan Pengguna Lengkap (Bahasa Indonesia):** Baca langkah demi langkah penggunaan seluruh modul beserta skenario demo kuliah di [docs/PANDUAN_PENGGUNAAN.md](docs/PANDUAN_PENGGUNAAN.md).

---

## Ringkasan Modul & Fitur

| No | Modul | Teknik & Algoritma | Sorotan Utama |
| :-: | --- | --- | --- |
| 1 | **Image Steganography** | Spatial **LSB** & 8x8 Block **DCT** (kanal Y YCbCr) | Kalkulasi kapasitas langsung, output wajib **Lossless PNG**, perbandingan PSNR &amp; MSE |
| 2 | **Hide File in Image** | `FLAG_FILE_PAYLOAD (0x04)` di Image LSB | Sembunyikan `.txt`, `.pdf`, `.zip` (maks. 2 MB) dengan sanitasi nama file anti *path traversal* |
| 3 | **Text Steganography** | **Zero-Width Unicode** (`\u200B`, `\u200C`, `\u200D`) | Sisip &amp; ekstrak pesan rahasia di dalam teks cover biasa + tombol salin satu klik |
| 4 | **Audio Steganography** | **WAV PCM 16-bit LSB** (`wave` + `numpy`) | Pemutar audio Cover vs Stego, metrik **SNR (dB)**, generator sample WAV 3 detik |
| 5 | **Video Steganography** | **Lossless Frame LSB** (`FFV1` / `HFYU` `.avi`) | Penyisipan lintas frame mulai Frame 0, preservasi frame tak tersentuh, generator sample 2 detik |
| 6 | **Digital Watermarking** | **Patchwork** (Statistik 1-bit) &amp; **Logo 48x48** | Peta visual Patch A/B, skor `mean(A-B)` vs threshold, serta metrik **BER** &amp; **NC** |
| 7 | **Basic Steganalysis** | **LSB Bit-Plane** (RGB/R/G/B) &amp; **Chi-Square PoV** | Deteksi anomali pemerataan `(2k, 2k+1)` pada 15% baris atas vs keseluruhan gambar |
| 8 | **Expanded Attack Lab** | **JPEG**, **Gaussian Noise**, **Brightness**, **Resize** | Uji ketahanan silang untuk metode `LSB`, `DCT`, `Patchwork`, dan `Logo` pasca-distorsi |

Seluruh payload steganografi menggunakan paket biner terpadu **13-byte `STG1`** (`Magic 4B` + `Flags bitmask 1B` + `Length >I 4B` + `CRC32 4B`) dengan opsi enkripsi **AES-256-GCM** (`16B salt + 12B nonce + ciphertext + 16B tag`) dan pemrosesan in-memory.

---

## Quick Start

### 1. Cara Tercepat di Windows (`run.bat`)
Klik ganda berkas [`run.bat`](run.bat) di folder proyek. Skrip akan otomatis mendeteksi Python (`.venv`, `venv`, `PATH`, atau `py -3`), memasang dependensi bila belum tersedia, menjalankan server Flask, dan membuka `http://127.0.0.1:5000` di peramban.

### 2. Menjalankan Manual via Terminal
```bash
pip install -r requirements.txt
pytest -v
python app.py
```
Lalu buka `http://127.0.0.1:5000` di peramban.

---

## Struktur Proyek

```text
stegolab/
├── app.py                     # Entry point Flask & REST API routes
├── run.bat                    # One-click launcher Windows
├── Dockerfile                 # Deployment container (port 7860, non-root UID 1000)
├── .dockerignore
├── .gitignore
├── LICENSE                    # Lisensi MIT
├── pytest.ini
├── requirements.txt
├── README.md
├── docs/
│   └── PANDUAN_PENGGUNAAN.md  # Panduan lengkap Bahasa Indonesia + skenario demo
├── stego/
│   ├── __init__.py
│   ├── crypto_layer.py        # Header STG1, CRC32, PBKDF2 + AES-256-GCM, PRNG
│   ├── image_lsb.py           # Image LSB & Hide File in Image
│   ├── image_dct.py           # 8x8 Block DCT kanal luminansi Y
│   ├── text_zwc.py            # Zero-Width Unicode text steganography
│   ├── audio_wav.py           # Uncompressed 16-bit PCM WAV LSB + SNR
│   ├── video_stego.py         # Lossless multi-frame Video LSB (FFV1)
│   ├── watermark.py           # Patchwork 1-bit & Invisible 48x48 Binary Logo
│   ├── steganalysis.py        # LSB Bit-Plane & Chi-Square Pair-of-Values (PoV)
│   └── metrics.py             # MSE, PSNR, JPEG/Noise/Brightness/Resize simulator
├── templates/
│   └── index.html             # Dashboard akademik collapsible icon-sidebar
├── static/
│   ├── css/style.css
│   └── js/app.js
└── tests/
    ├── test_phase1.py
    ├── test_phase2.py
    └── test_phase3.py
```

---

## Deployment Gratis ke Hugging Face Spaces (Docker)

1. Buat Space baru di [Hugging Face](https://huggingface.co/) dengan **Space SDK: Docker** (template *Blank*) dan hardware **CPU basic (Free)**.
2. Unggah/push seluruh file proyek ini ke repositori Space tersebut.
3. Hugging Face Spaces akan membangun image dari [`Dockerfile`](Dockerfile) (`python:3.11-slim`, user non-root UID `1000`) dan menjalankan `gunicorn` pada port `7860`.
