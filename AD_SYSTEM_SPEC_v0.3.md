# NIWAN DOWNLOADER — Rancangan Monetisasi Aman

Dokumen ini adalah rancangan, bukan integrasi iklan aktif.

## Prinsip penempatan iklan
1. Jangan memasang iklan pada area yang dapat disangka tombol Tempel, Hapus, Analisis, atau Unduh.
2. Jangan meminta pengguna mengeklik iklan, jangan membuat klik otomatis, dan jangan menyamarkan iklan sebagai tombol tindakan.
3. Jangan menampilkan iklan yang menghalangi penggunaan alat atau mengarahkan pengguna ke halaman yang tidak diminta.
4. Jangan menampilkan iklan pada halaman kosong, halaman peringatan, atau halaman yang tidak memiliki konten penerbit yang layak.
5. Jangan memaksa pengguna menonton iklan display AdSense untuk membuka Standard atau MP3.
6. Jangan menganggap timer lokal sebagai bukti impresi, penayangan, atau reward.
7. Jangan membuat klaim bahwa iklan aktif atau pendapatan diterima sebelum akun dan penyedia benar-benar mengonfirmasi.

## Tahapan integrasi
- Tahap persiapan: selesaikan konten, kebijakan, kontak, domain publik, HTTPS, dan pemeriksaan kepatuhan.
- Tahap pendaftaran: pemilik mendaftarkan situs pada akun Google AdSense sendiri dan menyelesaikan verifikasi.
- Tahap pemasangan: setelah disetujui, pasang kode resmi dan publisher ID yang benar. Tempatkan unit iklan terpisah dari kontrol utama.
- Tahap persetujuan pengguna: bila teknologi iklan/cookie memerlukan pemberitahuan atau persetujuan di wilayah tertentu, pasang mekanisme yang sesuai.
- Tahap evaluasi: pantau kebijakan dan laporan akun secara berkala.

## Rewarded ads
Jangan mengasumsikan bahwa unit iklan AdSense biasa dapat digunakan sebagai rewarded ad. Jika kelak memakai produk iklan yang secara resmi mendukung rewarded inventory untuk web dan akun pemilik memenuhi syarat, ikuti dokumentasi penyedia, gunakan verifikasi server-side tepercaya, dan buka fitur hanya setelah reward dikonfirmasi penyedia. Jika dukungan tersebut tidak tersedia, jangan tampilkan alur reward.

## Status versi 0.5
- Iklan belum terintegrasi.
- Publisher ID belum diberikan.
- ads.txt belum dibuat karena memerlukan ID penerbit resmi dari akun pemilik.
- Standard/MP3/HD belum memakai sistem iklan atau reward.
