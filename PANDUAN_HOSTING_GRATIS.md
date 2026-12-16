# Panduan Hosting Gratis NIWAN Downloader (Render)

## Status paket
Paket ini telah disiapkan untuk uji coba pada Render Free. Belum ada situs publik yang dibuat karena akun Render dan repositori GitHub harus dimiliki serta disetujui oleh pemilik.

## Batasan penting
- Render Free tidur setelah 15 menit tanpa aktivitas dan biasanya memerlukan sekitar satu menit untuk bangun.
- Sistem berkas layanan gratis bersifat sementara. Berkas unduhan dapat hilang saat layanan tidur, restart, atau diterapkan ulang.
- Paket ini belum boleh dianggap siap untuk layanan produksi terbuka. Sebelum dipublikasikan luas, lakukan audit keamanan tambahan khususnya perlindungan SSRF/DNS rebinding, pembatasan laju dan penyalahgunaan bandwidth, serta pemantauan.
- Jangan masukkan kata sandi, token, atau kunci akun ke dalam kode atau repositori.

## Langkah penerbitan
1. Buat akun GitHub dan Render menggunakan email milik sendiri.
2. Buat repositori GitHub baru. Untuk menghindari membagikan kode secara publik, pilih Private bila akun Render dapat mengakses repositori privat.
3. Unggah seluruh isi folder `NIWAN_DOWNLOADER` ke repositori tersebut. Pastikan `render.yaml`, `.python-version`, `server.py`, `static/`, dan `tests/` berada di akar repositori.
4. Masuk ke Render, pilih **New > Blueprint**, lalu hubungkan repositori GitHub tadi.
5. Periksa konfigurasi yang dibaca dari `render.yaml`. Pastikan layanan bernama `niwan-downloader` memakai paket **Free**.
6. Jalankan penerapan. Render akan memberikan alamat `https://...onrender.com` setelah berhasil.
7. Uji `/api/health`, halaman utama, seluruh halaman informasi, analisis tautan empat platform, dan unduhan file media langsung yang memang diizinkan.

## Sebelum situs dipublikasikan untuk umum
- Isi alamat email dukungan dan laporan hak cipta yang aktif pada `static/kontak.html`.
- Perbarui kebijakan privasi sesuai layanan hosting, log, analitik, cookie, dan teknologi iklan yang benar-benar dipakai.
- Lengkapi konten orisinal yang berguna; halaman kebijakan saja tidak cukup untuk menjamin persetujuan AdSense.
- Jangan menambahkan ekstraksi atau pengunduhan dari halaman TikTok, Instagram, Facebook, atau YouTube tanpa dasar izin dan metode resmi yang sah.
- Lakukan audit keamanan produksi sebelum mengaktifkan fitur unduhan untuk publik.
- AdSense, domain khusus, dan `ads.txt` belum dikonfigurasi. Publisher ID harus berasal dari akun AdSense pemilik sendiri.

## Pengujian lokal
Jalankan dari folder proyek:

```powershell
py -3 -m unittest discover -s tests -v
```
