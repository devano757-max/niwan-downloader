# NIWAN DOWNLOADER v0.6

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

- Server hanya bind ke `127.0.0.1`, bukan terbuka ke jaringan publik.
- Hanya HTTP/HTTPS pada port standar yang diterima.
- Host lokal dan alamat IP nonpublik ditolak sebagai perlindungan SSRF dasar.
- Redirect HTTP ditolak.
- Hanya MIME audio/video yang diterima.
- Ukuran unduhan dibatasi 200 MB.
- Nama file dibersihkan dan file baru dibuat tanpa menimpa file sebelumnya.

Catatan: validasi DNS/IP ini merupakan perlindungan dasar untuk aplikasi lokal, bukan jaminan keamanan yang cukup untuk layanan publik berhadapan dengan internet. Deployment publik memerlukan kontrol SSRF tingkat produksi, pembatasan laju, isolasi proses, pemantauan, dan peninjauan keamanan.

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

Pengujian ini memeriksa pengenalan platform, 8 contoh tautan dari empat platform melalui endpoint analisis lokal, penolakan 4 percobaan unduhan halaman platform, halaman informasi, validasi URL, batasan jaringan privat, dan sanitasi nama file. Pengujian otomatis bukan pengganti uji browser langsung pada semua perangkat.

## Catatan versi

v0.6 menambahkan konfigurasi Render, dukungan HOST/PORT dari lingkungan hosting, dan tautan unduhan hasil yang dapat diakses melalui server. Kontrak dua endpoint utama tetap dipertahankan.
