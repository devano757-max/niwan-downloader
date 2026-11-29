# NIWAN DOWNLOADER v0.7

Website downloader lokal dengan antarmuka responsif berbahasa Indonesia. Backend menggunakan Python standard library sehingga tidak memerlukan `pip install`.

## Menjalankan di Windows

1. Ekstrak ZIP ke folder pilihan.
2. Pastikan Python 3.10 atau lebih baru terpasang dan perintah `py -3` tersedia.
3. Klik dua kali `run.bat`.
4. Browser akan membuka `http://127.0.0.1:8765`.
5. Untuk menghentikan server, tekan `Ctrl+C` pada jendela server.

Alternatif melalui PowerShell:

```powershell
py -3 server.py
```

Lalu buka `http://127.0.0.1:8765`.

## Fitur yang tersedia

- Tampilan gelap responsif untuk desktop dan ponsel.
- Halaman informasi: Panduan, Tentang, Privasi, Ketentuan, Hak Cipta, dan Kontak.
- Navigasi utama dan footer yang saling terhubung.
- Header keamanan HTTP dasar dan cache no-store.
- Dokumen persiapan AdSense tanpa kode iklan atau publisher ID palsu.
- Status server melalui `GET /api/health`.
- Input tautan, Paste Link, dan Clear.
- Analisis URL melalui `POST /api/analyze`.
- Pengenalan domain TikTok, Instagram, Facebook, dan YouTube.
- Pengunduhan file audio/video langsung yang dapat diakses publik dan memang boleh diunduh melalui `POST /api/download`.
- Batas ukuran unduhan 200 MB.
- Hasil disimpan di folder `downloads/` yang dibuat otomatis.

## Batasan fitur (jujur dan disengaja)

- Pengenalan domain bukan kemampuan mengekstrak media dari halaman platform.
- TikTok, Instagram, Facebook, dan YouTube hanya dikenali. Pengambilan media dari halaman platform tidak dilakukan.
- Standard saat ini mengunduh file audio/video langsung yang didukung.
- MP3 belum mengonversi video menjadi audio; tautan file audio langsung dapat diproses sebagai unduhan standar.
- HD belum memilih resolusi atau meningkatkan kualitas; kualitas mengikuti file sumber.
- Iklan belum terintegrasi. Tidak ada timer iklan palsu atau klaim reward.
- Tidak ada akun, dashboard admin, database, hosting publik, atau pendapatan iklan pada versi ini.

Fitur lanjutan tersebut membutuhkan sumber/API yang sah, layanan konversi yang sesuai, akun penyedia iklan, serta verifikasi sisi server. Reward HD tidak boleh dibuka tanpa verifikasi tepercaya.

## Keamanan

- Server memakai `HOST` dan `PORT` dari lingkungan hosting; default lokal tetap `127.0.0.1:8765`.
- Hanya HTTP/HTTPS pada port standar yang diterima.
- Semua jawaban DNS diperiksa; jika satu alamat saja privat/lokal, URL ditolak.
- Koneksi keluar memakai IP yang sudah diperiksa (IP pinning), dengan validasi sertifikat TLS dan SNI hostname.
- Proxy lingkungan dinonaktifkan untuk koneksi unduhan agar tidak melewati pemeriksaan IP.
- Redirect HTTP ditolak.
- Hanya MIME audio/video yang diterima dan ukuran dibatasi 200 MB.
- Permintaan API dibatasi 30 per menit per alamat klien.
- Maksimal dua unduhan bersamaan dan 32 handler/koneksi aktif.
- Waktu tunggu koneksi masuk 10 detik dan koneksi sumber 15 detik.
- File hasil yang lebih lama dari 30 menit dibersihkan; penyimpanan hasil dibatasi sekitar 450 MB.
- Nama file dibersihkan dan file baru dibuat tanpa menimpa file sebelumnya.

Catatan penting: kontrol ini mengurangi risiko umum, tetapi bukan sertifikasi keamanan atau jaminan tahan serangan. Render Free memakai penyimpanan sementara yang dapat hilang saat layanan dimulai ulang dan memiliki keterbatasan sumber daya. Untuk layanan produksi tetap diperlukan pemantauan, pengujian keamanan independen, kebijakan penggunaan, serta perlindungan tambahan di tingkat infrastruktur.

## Endpoint API

Kontrak lama dipertahankan:

- `POST /api/analyze` dengan JSON `{"url":"https://..."}`.
- `POST /api/download` dengan JSON `{"url":"https://..."}`.

Endpoint tambahan:

- `GET /api/health` untuk status server.

## Persiapan monetisasi

Lihat `ADSENSE_READINESS.md`. Paket ini belum memasang iklan. Sebelum pengajuan, situs harus dipublikasikan pada domain HTTPS, informasi kontak dan privasi harus dilengkapi, konten orisinal harus memadai, dan publisher ID harus berasal dari akun AdSense pemilik sendiri. Persetujuan tidak dapat dijamin.

## Halaman informasi

- `/panduan.html`
- `/tentang.html`
- `/privasi.html`
- `/ketentuan.html`
- `/hak-cipta.html`
- `/kontak.html`

Kontak pengelola sengaja belum diisi karena alamat yang benar harus diberikan pemilik.

## Struktur

```text
NIWAN_DOWNLOADER/
├── server.py
├── run.bat
├── README.md
├── AD_SYSTEM_SPEC_v0.3.md
├── ADSENSE_READINESS.md
├── static/
│   ├── index.html
│   ├── style.css
│   └── app.js
└── tests/
    └── test_server.py
```

## Hosting gratis

Lihat `PANDUAN_HOSTING_GRATIS.md` untuk konfigurasi Render. Paket ini disiapkan untuk uji coba, belum diterbitkan ke internet dan belum siap dianggap sebagai layanan produksi terbuka.

## Pengujian

Jalankan:

```powershell
py -3 -m unittest discover -s tests -v
```

Pengujian ini memeriksa pengenalan platform, contoh tautan dari empat platform, penolakan unduhan halaman platform, halaman informasi, validasi URL, penolakan DNS campuran publik/privat, pembatasan laju, pembersihan file lama, dan sanitasi nama file. Pengujian otomatis bukan pengganti uji browser langsung maupun audit keamanan independen.

## Catatan versi

v0.7 menambahkan koneksi IP-pinned untuk mitigasi DNS rebinding, pembatasan laju dan konkurensi, batas handler aktif, timeout koneksi, serta pembersihan penyimpanan sementara. Kontrak dua endpoint utama tetap dipertahankan.
