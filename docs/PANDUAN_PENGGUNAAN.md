# Panduan Penggunaan Lengkap — StegoLab Edu

Panduan ini disusun untuk membantu mahasiswa, asisten laboratorium, dan dosen dalam mengoperasikan seluruh fitur **StegoLab Edu** (Fase 1, Fase 2, dan Fase 3) pada praktikum maupun presentasi mata kuliah **Kriptografi & Keamanan Informasi**.

---

## 1. Instalasi & Menjalankan Aplikasi Secara Lokal

### Prasyarat
- Python **3.10+**
- `pip`

### Cara Cepat di Windows (Klik Ganda `run.bat`)
Untuk pengguna Windows, cukup **klik ganda (double-click)** berkas `run.bat` di folder proyek `stegolab`. Skrip ini akan otomatis:
- Mencari instalasi Python (`.venv`, `venv`, `PATH`, atau `py -3`),
- Memasang paket dari `requirements.txt` jika Flask belum terpasang,
- Menjalankan server Flask dan membuka `http://127.0.0.1:5000` secara otomatis di peramban.

### Langkah Instalasi Manual (Terminal)
1. Masuk ke direktori proyek `stegolab`:
   ```bash
   cd stegolab
   ```
2. Pasang seluruh dependensi:
   ```bash
   pip install -r requirements.txt
   ```
3. (Opsional) Jalankan pengujian otomatis untuk memastikan lingkungan siap:
   ```bash
   pytest -v
   ```
4. Jalankan server Flask:
   ```bash
   python app.py
   ```
5. Buka peramban dan akses `http://127.0.0.1:5000`.

> **Catatan Arsitektur:** Seluruh proses dilakukan di memori (`io.BytesIO` atau `TemporaryDirectory` sementara per-request untuk OpenCV). Aplikasi tidak menyimpan gambar, audio, video, atau kata sandi pengguna di server.

---

## 2. Panduan Langkah demi Langkah per Fitur

### Fitur 1 — Gambar: LSB (Spatial) & DCT 8x8 (Frequency)
Tab: **1. Gambar & File &rarr; Sisipkan / Ekstrak**

1. Pilih tipe payload **Pesan Teks (UTF-8)**.
2. Unggah **Gambar Cover** (maks. 5 MB; PNG/JPEG/BMP/WEBP). Aplikasi otomatis mengonversi ke RGB dan menghitung **Kapasitas Maksimal** secara langsung (*live capacity bar*).
3. Pilih metode:
   - **LSB:** Kapasitas sangat besar (`(W * H * 3) // 8 - 13` byte) dan PSNR sangat tinggi (&gt; 45 dB), namun rentan kompresi JPEG.
   - **DCT 8x8:** Menyisipkan 1 bit per blok 8x8 pada kanal luminansi `Y`, kapasitas lebih kecil, namun tahan kompresi JPEG moderat (misal Q=85).
4. Masukkan **Pesan Rahasia**.
5. *(Opsional)* Centang **Enkripsi AES-256 sebelum Embed** dan isi **Kata Sandi / Kunci**:
   - Tanpa kunci: bit disisipkan berurutan (mode sekuensial).
   - Dengan kunci saja: indeks piksel/blok diacak via `SHA-256` + PRNG.
   - Dengan kunci + centang AES-256: pesan dienkripsi terlebih dahulu memakai **PBKDF2-HMAC-SHA256 + AES-256-GCM** (menambah overhead 44 byte: 16B salt + 12B nonce + 16B tag), lalu posisinya diacak.
6. Klik **Sisipkan ke Gambar & Hitung Metrik**. Periksa nilai **MSE** dan **PSNR**, klik **Lihat LSB Bit-Plane** untuk mengamati bit ke-0, lalu klik **Unduh Stego PNG (Lossless)**.
7. Untuk membaca kembali pesan, buka sub-tab **Ekstrak** (atau klik **Kirim ke Sub-Tab Ekstrak &rarr;**), unggah PNG stego, pilih metode &amp; masukkan kunci yang sama, lalu klik **Ekstrak dari Gambar**.

---

### Fitur 2 — Sembunyikan File di dalam Gambar
Tab: **1. Gambar & File &rarr; Sisipkan / Ekstrak**

1. Pada tipe payload, pilih **File Rahasia (.txt/.pdf/.zip)**.
2. Unggah **Gambar Cover** beresolusi cukup besar (misal 1024x1024 mendukung ~393 KB).
3. Pilih **File Rahasia** (maks. 2 MB dan tidak melebihi kapasitas gambar LSB). Nama file akan disanitasi otomatis untuk mencegah *path traversal*.
4. *(Disarankan)* Aktifkan **Enkripsi AES-256 sebelum Embed** dan masukkan kata sandi.
5. Klik **Sisipkan ke Gambar & Hitung Metrik**, lalu unduh hasil **Lossless PNG**.
6. Untuk mengekstrak, buka sub-tab **Ekstrak**, pilih tipe payload **File Rahasia (LSB)**, unggah gambar stego PNG, masukkan kata sandi, dan klik **Unduh Berkas Rahasia**.

---

### Fitur 3 — Teks Steganography (Zero-Width Unicode)
Tab: **2. Teks (Zero-Width)**

1. Pada panel kiri, isi **Teks Cover Normal** (misalnya kalimat pengumuman jadwal kuliah).
2. Isi **Pesan Rahasia** yang akan disembunyikan.
3. *(Opsional)* Centang **Enkripsi AES-256-GCM sebelum Embed** dan isi kata sandi.
4. Klik **Buat Teks Stego Zero-Width**. Bit paket `STG1` akan disisipkan secara tak terlihat menggunakan `\u200B` (bit `0`), `\u200C` (bit `1`), dan penanda `\u200D`.
5. Klik **Salin Teks Stego** (atau **Uji ke Ekstrak &rarr;**), lalu pada panel kanan tempelkan teks tersebut, isi kata sandi bila terenkripsi, dan klik **Ekstrak Pesan dari Teks**.

---

### Fitur 4 — Audio Steganography (WAV PCM 16-bit LSB)
Tab: **3. Audio (WAV)**

1. Klik **Gunakan Sample WAV Langsung** (atau **Unduh Sample WAV (3 detik)**) jika tidak memiliki berkas audio uji, atau unggah berkas `.wav` PCM 16-bit tanpa kompresi (maks. 20 MB). Format MP3 atau WAV terkompresi akan ditolak dengan pesan galat yang jelas.
2. Periksa kapasitas dan durasi audio, ketik **Pesan Rahasia**, dan aktifkan **AES-256-GCM** + kata sandi bila diperlukan.
3. Klik **Sisipkan ke Audio WAV**.
4. Bandingkan suara asli vs stego melalui pemutar `<audio controls>`, amati nilai **MSE** dan **SNR (dB)** (umumnya &gt; 70 dB — tidak terdengar oleh telinga manusia), lalu unduh `.wav` atau klik **Kirim ke Sub-Tab Ekstrak WAV &rarr;** untuk memverifikasi ekstraksi.

---

### Fitur 5 — Video Steganography (Lossless Frame LSB)
Tab: **4. Video (Lossless)**

1. Klik **Gunakan Sample Video Langsung** (2 detik, 320x240, 15 FPS) atau unggah klip video pendek (maks. 20 MB).
2. Ketik **Pesan Rahasia** (bisa pendek dalam 1 frame maupun panjang hingga melintasi beberapa frame), atur opsi kunci/AES-256-GCM, lalu klik **Sisipkan ke Video Lossless (.avi)**.
3. Aplikasi menyisipkan bit mulai dari Frame 0 dan berlanjut ke frame berikutnya bila dibutuhkan, sementara frame yang tidak tersentuh tetap utuh. Output dikodekan menggunakan codec **Lossless** (`FFV1` / `HFYU`) di dalam kontainer `.avi` karena format `.mp4` (H.264) bersifat lossy dan akan merusak bit LSB.
4. Klik **Kirim ke Sub-Tab Ekstrak Video &rarr;** atau unduh `.avi` untuk menguji ekstraksi kembali.

---

### Fitur 6 — Watermarking (Patchwork & Invisible Logo 48x48)
Tab: **5. Watermarking**

#### A. Sub-Tab Patchwork (Statistik 1-Bit)
1. Unggah gambar host pada form **Sisipkan Watermark Patchwork**.
2. Atur **Jumlah Pasangan (N)** (default `10000`) dan **Delta (&delta;)** (default `3`), serta masukkan **Kunci Rahasia Patchwork** (wajib).
3. Klik **Sisipkan Patchwork & Visualisasikan Patch**. Aplikasi menampilkan gambar ber-watermark beserta peta visual pasangan **Patch A (hijau, +&delta;)** dan **Patch B (merah, -&delta;)**.
4. Klik **Kirim ke Verifikasi &rarr;**, lalu klik **Verifikasi Keberadaan Watermark**.
   - Kunci benar: `Mean(A - B) >= 0.85 * delta` &rarr; **Terdeteksi**.
   - Kunci salah atau gambar bersih: `Mean(A - B)` mendekati `0` &rarr; **Tidak Terdeteksi**.

#### B. Sub-Tab Logo Watermark (Invisible 48x48)
1. Unggah gambar host. Anda dapat langsung menggunakan **Sample Logo ("W")** bawaan atau mengunggah logo kustom sendiri (otomatis diubah ke biner `48x48` = 2.304 bit).
2. *(Opsional)* Isi kata sandi untuk mengacak sebaran bit logo.
3. Klik **Sisipkan Logo Watermark**, lalu klik **Kirim ke Ekstrak &rarr;** untuk mengekstrak kembali logo `48x48` beserta metrik **BER** (*Bit Error Rate*, ideal `0.0000`) dan **NC** (*Normalized Correlation*, ideal `1.0000`).

---

### Fitur 7 — Steganalysis LSB (Bit-Plane & Chi-Square PoV)
Tab: **6. Steganalysis**

1. Unggah gambar yang ingin diperiksa (misal: gambar asli bersih, stego LSB **tanpa kunci**, dan stego LSB **dengan kunci acak SHA-256**).
2. Klik **Analisis Bit-Plane & Chi-Square PoV**.
3. Amati 4 panel visualisasi **LSB Bit-Plane** (`Combined RGB`, `Red`, `Green`, `Blue`) dan metrik **Top 15% p-value** vs **Full-Image p-value**:
   - **LSB Berurutan (tanpa kunci)** dengan payload cukup besar akan membentuk pita noise kontras di bagian atas bit-plane dan menghasilkan `Top 15% p-value` tinggi (&rarr; **Indikasi Kuat LSB Berurutan**).
   - **LSB Acak Kunci (SHA-256 PRNG)** menyebarkan bit secara seragam sehingga tidak menumpuk di bagian atas, memperlihatkan pentingnya acak kunci dalam aspek **Security**.

---

### Fitur 8 — Lab Uji Serangan (Robustness)
Tab: **7. Lab Uji Serangan**

1. Unggah gambar stego atau watermarked (PNG).
2. Pilih **Jenis Serangan**:
   - **Kompresi JPEG** (`quality` 10–95%)
   - **Derau Gaussian / Noise** (`sigma` 1–25)
   - **Pergeseran Kecerahan / Brightness** (`shift` -50 s.d. +50)
   - **Skala Ulang / Resize** (`scale` 50–95%)
3. Pilih **Metode pada Gambar** (`LSB`, `DCT 8x8`, `Patchwork`, atau `Logo 48x48`) dan isi kunci jika diperlukan.
4. Klik **Jalankan Serangan & Uji Robustness** untuk membandingkan gambar sebelum vs sesudah serangan, nilai **MSE/PSNR pasca-serangan**, dan status ketahanan (*Survive* vs *Rusak*).

---

## 3. Skenario Demo Kuliah Kriptografi (Fidelity, Robustness, Security)

Untuk presentasi kelas (~10 menit), jalankan urutan skenario berikut:

1. **Demo Fidelity (Kualitas Visual & Audio):**
   - Sisipkan pesan ke gambar lewat **LSB** (PSNR &gt; 45 dB) dan ke sample **WAV** (SNR &gt; 70 dB). Tunjukkan bahwa mata dan telinga tidak dapat membedakan cover vs stego.
2. **Demo Security (Kerangka Kriptografi & Steganalysis):**
   - Sisipkan pesan panjang ke gambar menggunakan **LSB tanpa kunci**, lalu kirim ke **Steganalysis** &rarr; terlihat pita atas pada Bit-Plane dan *p-value* PoV tinggi.
   - Ulangi dengan **LSB + Kunci + Enkripsi AES-256-GCM**, kirim ke **Steganalysis** &rarr; distribusi seragam, tidak memicu deteksi baris atas, dan ekstraksi dengan kata sandi salah ditolak oleh `STG1`/CRC32/`InvalidTag`.
3. **Demo Robustness (Perbandingan Domain Spasial vs Frekuensi vs Statistik):**
   - Uji stego **LSB** di **Lab Uji Serangan** dengan **JPEG Quality = 70%** &rarr; **Gagal**.
   - Uji stego **DCT 8x8** dengan **JPEG Quality = 85%** &rarr; **Bertahan (Survive)**.
   - Uji watermark **Patchwork** terhadap **Brightness Shift = +20** &rarr; **Tetap Terdeteksi** karena pergeseran seragam saling meniadakan dalam selisih `mean(A - B)`.
   - Uji **Logo 48x48** terhadap distorsi ringan (misal **Brightness Shift genap = +2** vs **Noise Sigma = 1**) untuk mengamati perbedaan antara bit-0 yang tetap utuh (`BER = 0`) dengan bit-0 yang sebagian terbalik (`BER > 0`, `NC` menurun) namun dapat diamati langsung secara visual.
