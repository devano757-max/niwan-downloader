# NIWAN DOWNLOADER v0.7

Website downloader lokal dengan antarmuka responsif berbahasa Indonesia. Backend menggunakan Python standard library sehingga tidak memerlukan instalasi paket tambahan melalui pip.

## Menjalankan di Windows

1. Ekstrak ZIP ke folder pilihan.
2. Pastikan Python 3.10 atau lebih baru terpasang dan perintah `py -3` tersedia.
3. Klik dua kali `run.bat`.
4. Browser akan membuka `http://127.0.0.1:8765`.
5. Untuk menghentikan server, tekan `Ctrl+C` pada jendela server, kemudian konfirmasi jika diminta.

Alternatif melalui PowerShell:

```powershell
py -3 server.py
```

Kemudian buka `http://127.0.0.1:8765` di browser.

## Fitur

- Tampilan gelap responsif untuk desktop dan ponsel.
- Halaman informasi: Panduan, Tentang, Privasi, Ketentuan, Hak Cipta, dan Kontak.
- Navigasi utama dan footer yang saling terhubung.
- Header keamanan HTTP dasar dan cache no-store.
- Input tautan, Paste Link, dan Clear.
- Analisis URL melalui `POST /api/analyze`.
- Pengenalan domain TikTok, Instagram, Facebook, dan YouTube.
- Pengunduhan file audio/video langsung yang dapat diakses publik dan memang boleh diunduh.
- Batas ukuran unduhan 200 MB.
- Hasil unduhan disimpan dalam folder `downloads/` yang dibuat otomatis.
- Status server melalui `GET /api/health`.

## Batasan fitur

- Pengenalan domain bukan kemampuan mengekstrak media dari halaman platform.
- TikTok, Instagram, Facebook, dan YouTube hanya dikenali. Pengambilan media dari halaman platform tidak dilakukan.
- Aplikasi saat ini mengunduh file audio/video langsung yang didukung.
- MP3 belum mengonversi video menjadi audio.
- HD belum memilih resolusi atau meningkatkan kualitas; kualitas mengikuti file sumber.
- Iklan belum terintegrasi.
- Tidak ada akun pengguna, dashboard admin, atau database pada versi ini.
- Paket ini belum diterbitkan sebagai layanan publik.

Fitur lanjutan membutuhkan sumber/API yang sah, layanan konversi yang sesuai, akun penyedia iklan, serta verifikasi sisi server. Reward atau akses fitur premium tidak boleh diberikan tanpa verifikasi tepercaya.

## Keamanan

- `run.bat` mengunci server lokal ke `127.0.0.1:8765`.
- Hanya HTTP/HTTPS pada port standar yang diterima untuk sumber unduhan.
- Semua jawaban DNS diperiksa; jika satu alamat saja privat atau lokal, URL ditolak.
- Koneksi keluar memakai IP yang sudah diperiksa (IP pinning), dengan validasi sertifikat TLS dan SNI hostname.
- Proxy lingkungan dinonaktifkan untuk koneksi unduhan agar tidak melewati pemeriksaan IP.
- Redirect HTTP ditolak.
- Hanya MIME audio/video yang diterima dan ukuran dibatasi 200 MB.
- Permintaan API dibatasi 30 per menit per alamat klien.
- Maksimal dua unduhan bersamaan dan 32 handler/koneksi aktif.
- Waktu tunggu koneksi masuk 10 detik dan koneksi sumber 15 detik.
- File hasil yang lebih lama dari 30 menit dibersihkan.
- Penyimpanan hasil dibatasi sekitar 450 MB.
- Nama file dibersihkan dan file baru dibuat tanpa menimpa file sebelumnya.

Catatan: kontrol ini mengurangi risiko umum, tetapi bukan sertifikasi keamanan atau jaminan tahan terhadap semua serangan. Sebelum digunakan sebagai layanan publik, diperlukan pemantauan, pengujian keamanan independen, kebijakan penggunaan, serta perlindungan tambahan di tingkat infrastruktur.

## Endpoint API

- `POST /api/analyze` dengan JSON `{"url":"https://..."}`.
- `POST /api/download` dengan JSON `{"url":"https://..."}`.
- `GET /api/health` untuk status server.

## Halaman informasi

- `/panduan.html`
- `/tentang.html`
- `/privasi.html`
- `/ketentuan.html`
- `/hak-cipta.html`
- `/kontak.html`

Informasi kontak pengelola tersedia pada halaman Kontak: niwandownloader@gmail.com.

## Struktur paket rilis

```text
NIWAN_DOWNLOADER_v0.7_RELEASE/
├── README.md
├── run.bat
├── server.py
├── VERSI.txt
└── static/
    ├── app.js
    ├── hak-cipta.html
    ├── index.html
    ├── ketentuan.html
    ├── kontak.html
    ├── panduan.html
    ├── privasi.html
    ├── robots.txt
    ├── style.css
    └── tentang.html
```

## Catatan hosting

Versi ini disiapkan untuk tahap uji coba hosting Render Free. Pengaturan host dan port dapat mengikuti lingkungan hosting saat dijalankan langsung melalui Python. Namun, `run.bat` secara khusus mengunci alamat server lokal untuk penggunaan Windows.

Render Free menggunakan penyimpanan sementara yang dapat hilang saat layanan dimulai ulang dan memiliki keterbatasan sumber daya. Paket ini belum boleh dianggap sebagai layanan produksi terbuka.

## Catatan versi

v0.7 menambahkan koneksi IP-pinned untuk mitigasi DNS rebinding, pembatasan laju dan konkurensi, batas handler aktif, timeout koneksi, serta pembersihan penyimpanan sementara.

Kontrak dua endpoint utama tetap dipertahankan.
