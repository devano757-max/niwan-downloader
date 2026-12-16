# NIWAN DOWNLOADER v0.7

NIWAN Downloader adalah aplikasi pengunduh media dengan antarmuka web responsif berbahasa Indonesia. Aplikasi berjalan menggunakan Python dan yt-dlp untuk mendukung pengambilan media dari sumber serta platform yang didukung.

## Menjalankan di Windows

### Persyaratan

- Windows 10 atau lebih baru.
- Python 3.10 atau lebih baru.
- Python Launcher (`py`) tersedia di PATH.
- Koneksi internet untuk pemasangan dependensi dan pengunduhan media.

FFmpeg dan FFprobe bersifat opsional, tetapi diperlukan untuk konversi tertentu, termasuk penanganan video AV1 dengan audio Opus menjadi MP4 dengan audio AAC.

### Cara menjalankan

1. Ekstrak paket aplikasi ke folder pilihan.
2. Pastikan Python 3.10 atau lebih baru sudah terpasang.
3. Klik dua kali `run.bat`.
4. Tunggu sampai lingkungan Python dan dependensi selesai disiapkan.
5. Browser akan membuka `http://127.0.0.1:8765`.
6. Untuk menghentikan aplikasi, tekan `Ctrl+C` pada jendela server.

Pada penggunaan pertama, `run.bat` membuat lingkungan virtual `.venv` dan memasang dependensi dari `requirements.txt`. Proses pemasangan membutuhkan koneksi internet.

Jika FFmpeg atau FFprobe tidak ditemukan, aplikasi tetap dapat berjalan. Namun, konversi media tertentu tidak tersedia dan hasil unduhan dapat tetap menggunakan format sumbernya.

### Menjalankan secara manual

Buka PowerShell di folder aplikasi, kemudian jalankan:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe server.py
```

Kemudian buka `http://127.0.0.1:8765`.

## Fitur

- Antarmuka gelap dan responsif untuk desktop maupun ponsel.
- Halaman Panduan, Tentang, Privasi, Ketentuan, Hak Cipta, dan Kontak.
- Input tautan, Paste Link, dan Clear.
- Analisis tautan melalui `POST /api/analyze`.
- Dukungan pengunduhan media dari TikTok, Instagram, Facebook, dan YouTube yang kompatibel.
- Pengunduhan file media langsung yang dapat diakses dan memang boleh diunduh.
- Penanganan format video dan audio berdasarkan ketersediaan sumber.
- Konversi tertentu dari WebM AV1 + Opus menjadi MP4 AV1 + AAC jika FFmpeg dan FFprobe tersedia.
- Batas ukuran hasil unduhan 200 MiB.
- Penyimpanan hasil unduhan di folder `downloads/`.
- Pemeriksaan status server melalui `GET /api/health`.

## Batasan fitur

- Keberhasilan pengunduhan bergantung pada ketersediaan media, perubahan sistem platform, dan dukungan yt-dlp.
- Tidak semua tautan atau format dijamin dapat diunduh.
- Fitur unduhan foto Instagram dan Facebook belum tersedia pada rilis ini.
- Fitur foto yang tersedia saat ini difokuskan pada TikTok dan tetap bergantung pada dukungan extractor serta akses sumber.
- Konten privat, konten yang memerlukan login, konten berbayar, DRM, dan pembatasan akses tidak boleh dilewati.
- Konversi video ke MP3 jika sumber mendukung dan format audio dapat diproses.
- Pilihan kualitas HD mengikuti format dan kualitas yang tersedia dari sumber.
- Fitur foto TikTok: pratinjau, pemilihan satu atau beberapa foto, dan unduhan sebagai file terpisah.
- Konversi AV1 + Opus ke MP4 + AAC hanya dilakukan pada kondisi format yang sesuai dan jika FFmpeg serta FFprobe tersedia.
- Konversi tersebut tidak meningkatkan resolusi atau kualitas gambar; aliran video dipertahankan tanpa pengodean ulang.
- Fitur HD belum meningkatkan kualitas di atas sumber asli.
- Iklan belum terintegrasi.
- Tidak tersedia akun pengguna atau dashboard admin.
- Pengaturan hosting dan penerapan versi publik dikelola secara terpisah dari paket Windows ini.

Penggunaan aplikasi harus mematuhi ketentuan platform, hak cipta, dan hukum yang berlaku. Pengguna bertanggung jawab memastikan bahwa media yang diunduh memang boleh diakses dan disimpan.

## Keamanan

Aplikasi menerapkan sejumlah perlindungan, antara lain:

- Peluncur Windows mengikat server ke `127.0.0.1:8765`.
- Validasi protokol HTTP/HTTPS dan port sumber.
- Pemeriksaan alamat DNS untuk menolak alamat privat, lokal, dan alamat yang tidak diizinkan.
- Koneksi keluar menggunakan IP yang telah diperiksa.
- Validasi sertifikat TLS dan nama host.
- Proxy lingkungan tidak digunakan untuk koneksi pengunduhan.
- Redirect HTTP ditolak pada jalur koneksi yang menerapkan kebijakan tersebut.
- Validasi hasil unduhan, lokasi penyimpanan, dan batas ukuran.
- Pembatasan laju permintaan API.
- Pembatasan jumlah unduhan dan koneksi aktif.
- Timeout koneksi.
- Pembersihan file sementara dan file unduhan lama.
- Nama file dibersihkan dan file baru tidak menimpa file yang sudah ada.

Catatan: perlindungan tersebut mengurangi sejumlah risiko umum, tetapi bukan sertifikasi keamanan dan tidak menjamin aplikasi bebas dari semua kerentanan. Penggunaan sebagai layanan publik membutuhkan audit independen, pemantauan, kebijakan penggunaan, serta perlindungan infrastruktur tambahan.

## Batas ukuran dan penyimpanan

- Ukuran maksimum satu hasil unduhan: 200 MiB.
- Penyimpanan hasil unduhan menggunakan folder `downloads/`.
- Kapasitas penyimpanan aplikasi dibatasi sekitar 450 MB.
- File lama dapat dibersihkan secara otomatis sesuai kebijakan pembersihan aplikasi.

## Endpoint API

- `POST /api/analyze` menerima JSON `{"url":"https://..."}`.
- `POST /api/download` menerima JSON `{"url":"https://..."}`.
- `POST /api/photo/prepare` menyiapkan sesi dan pratinjau foto.
- `POST /api/photo/download-selected` mengunduh foto terpilih sebagai file terpisah.
- `POST /api/photo/release` mengakhiri sesi foto.
- `GET /photo-preview/{token}/{index}` menyajikan pratinjau foto dari sesi aktif.
- `GET /api/health` menyediakan informasi status server.

## Halaman informasi

- `/panduan.html`
- `/tentang.html`
- `/privasi.html`
- `/ketentuan.html`
- `/hak-cipta.html`
- `/kontak.html`

Kontak pengelola: niwandownloader@gmail.com.

## Catatan hosting

Paket Windows ini ditujukan untuk penggunaan lokal. Konfigurasi hosting server dikelola secara terpisah.

Jika aplikasi diterapkan pada layanan hosting, ketersediaan FFmpeg, FFprobe, kapasitas penyimpanan, batas sumber daya, dan konfigurasi jaringan harus diperiksa pada lingkungan hosting tersebut.

Penyimpanan sementara pada layanan hosting tertentu dapat hilang ketika layanan dimulai ulang. Karena itu, penyimpanan lokal aplikasi tidak boleh dianggap sebagai penyimpanan permanen atau cadangan.

## Catatan versi

NIWAN Downloader v0.7 mencakup pengunduhan video dan audio, konversi MP3, pilihan kualitas berdasarkan ketersediaan sumber, serta fitur pratinjau dan unduhan foto TikTok secara terpisah. Aplikasi juga menerapkan pengamanan koneksi jaringan, pembatasan permintaan dan konkurensi, validasi hasil unduhan, serta penanganan konversi AV1 + Opus ke MP4 + AAC jika perangkat pendukung tersedia.

Kontrak dua endpoint utama, yaitu `/api/analyze` dan `/api/download`, tetap dipertahankan.
