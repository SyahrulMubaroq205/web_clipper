# Verifikasi Clipper Studio

Pengujian dilakukan pada 2 Desember 2026 di Windows 11 25H2 build 26200, AMD Ryzen 5 7640HS, dan 7,19 GiB RAM yang dilaporkan Windows. Pengujian model memakai empat thread CPU. Media berisi pola atau warna buatan FFmpeg dan ucapan sintetis eSpeak NG 1.52.0 dengan teks uji buatan proyek.

| Komponen | Versi yang diuji |
| --- | --- |
| Python, SQLite | 3.11.18, 3.54.1 |
| Backend | FastAPI 0.142.2, Starlette 1.9.0, Uvicorn 0.35.0 |
| Node.js, npm, Vite | 22.17.0, 10.9.2, 7.3.1 |
| Media | FFmpeg 7.1 Gyan essentials, ffprobe Gyan build 2023-02-13 |
| Model | faster-whisper 1.2.0, CTranslate2 4.6.0, Whisper `base` CPU INT8, Transformers 4.55.4, PyTorch 2.8.0 CPU, OPUS-MT dua arah |
| Browser, proxy | Chrome 158.0.8127.37, Caddy 2.11.9 |

## Pengukuran

| Sampel | Ukuran sumber | Transkripsi dan analisis | Kandidat | Perkiraan puncak RAM proses Python |
| --- | ---: | ---: | ---: | ---: |
| Indonesia, 183,67 detik | 1,98 MiB | 33,94 detik | 5 | 541 MiB |
| Inggris, 31,87 detik | 0,33 MiB | 8,66 detik | 1 | 529 MiB |

Pada klip 8 detik dari masing-masing sampel, terjemahan ID→EN selesai dalam 27,95 detik dan EN→ID dalam 10,91 detik. Waktu dihitung dari permintaan hingga status selesai dan mencakup waktu antre, inisialisasi, dan polling. RAM adalah `PeakWorkingSet64` yang disampling tiap 350 ms untuk proses Python yang baru berjalan pada interval transkripsi. Transkrip dipakai ulang saat opsi dan file sumber sama. Klip tersimpan tetap tersedia setelah analisis ulang.

Preview, dua ekspor, dan proxy WebM dari rangkaian uji media sintetis memerlukan sekitar 7–9 detik. Ekspor gabungan 720×1280 berisi sekitar 7,07 detik video H.264 30 fps dengan AAC. Ekspor 1080×1920 berisi 2 detik video tanpa audio. Cache sementara kembali kosong setelah pekerjaan. Bobot ketiga model terpasang memakai sekitar 702 MiB. Ukuran paket PyTorch dan cache pemasangan berada di luar angka model tersebut.

## Pemeriksaan yang dijalankan

- `setup.ps1 -SkipModels`, build produksi Vite, pemeriksaan TypeScript, dan `pip check`. Startup lokal melalui `start-local.ps1` pada proses PowerShell dengan kebijakan eksekusi lokal.
- Chrome desktop mengimpor video, membuat klip, menyimpan trim dan caption, memutar preview FFmpeg, lalu mengunduh MP4 dan SRT. Halaman dimuat ulang setelah ekspor masuk antrean. Riwayat memuat pekerjaan yang sama hingga unduhan siap, dan teks caption tetap tersimpan. MP4 720×1280 berdurasi 4 detik diputar dari disk. Emulasi sentuh Pixel 7 membuka proyek yang sama, menggeser ujung klip, dan menyimpan perubahan.
- Uji HTTP dengan worker asli memeriksa URL YouTube baru, pasangan ulang dari ID yang sama, URL playlist dan live yang salah, file sumber hilang, unggahan rusak, byte-range, dan penolakan Host atau Origin asing.
- FFmpeg merender Split dengan webcam terpisah dan offset, serta PiP. Pemeriksaan piksel mengonfirmasi area webcam kosong sebelum offset dan terisi sesudahnya. ffprobe memeriksa ukuran, codec, audio, dan 30 fps. SRT diperiksa pada sambungan urutan klip. Video WebM tanpa audio dibuatkan proxy dan diekspor. Riwayat dan proyek dapat dibuka setelah API dimulai ulang.
- Antrean menggabungkan permintaan aktif yang sama. Uji membatalkan ekspor yang menunggu dan yang berjalan, lalu mencoba ulang kegagalan akibat file sumber hilang setelah file tersebut dipulihkan. Render preview dapat dibersihkan dan ekspor tetap dapat diunduh.
- Transkripsi dan terjemahan menyelesaikan pekerjaan dengan Hugging Face Hub dan Transformers dalam mode offline serta proxy internet proses diarahkan ke port lokal yang tidak melayani permintaan. Pengujian memakai dua bahasa dan kedua arah terjemahan. Track terjemahan mempertahankan waktu caption.
- Caddy memvalidasi konfigurasi. Hasil adaptasi memastikan satu listener pada `100.100.10.2:8080` dan upstream `127.0.0.1:8000`.

## Fitur link

- Chrome mengubah `01:20` menjadi tautan YouTube dengan `t=80s` dan menyalinnya ke clipboard. Browser juga menguji penolakan input waktu yang keliru, impor rentang dari tab **Link MP4**, pemilihan klip yang dihasilkan, dan pengunduhan MP4 vertikal.
- Uji HTTP Range dengan video sintetis memastikan worker mengambil adegan dari posisi yang dipilih dan menyimpan klip hasil. Pengujian juga memeriksa penolakan host yang memetakan ke IP privat, pengalihan ke alamat lokal, dan respons `200` yang menawarkan file utuh.
- Uji HTTPS publik menggunakan sampel dari W3C. Rentang `00:18`–`00:22` membutuhkan transfer media 3.958.873 byte dari sumber 11.053.871 byte dalam 10,73 detik. Hasil sumber lokal berdurasi 4 detik dan berhasil diekspor ulang ke MP4 720×1280. Jumlah data termasuk metadata, keyframe, dan buffer yang dibaca FFmpeg saat seek. [Sampel W3C](https://media.w3.org/2010/05/bunny/trailer.mp4)

## Beranda, rasio, dan Split

- Chrome menguji alur Beranda, impor file lokal, pengaturan Split, lalu kembali ke Beranda dengan perubahan yang belum disimpan. Rasio dan Split tetap terpilih setelah halaman dimuat ulang dan proyek dibuka kembali. Emulasi Pixel 7 menguji tombol Beranda dan kanvas 4:5.
- Preview FFmpeg menghasilkan 540×960 untuk klip lama, 540×540 untuk 1:1, dan 536×670 untuk 4:5. Ekspor horizontal diuji pada 1280×720. Dua klip berbeda rasio digabung dengan rasio ekspor 4:5 dan menghasilkan 720×900.
- Satu video sintetis berisi dua area warna. Crop webcam mengambil area merah dan crop utama mengambil area biru. Sampel piksel di Chrome dan hasil FFmpeg memastikan area merah tampil di atas dan area biru tampil di bawah. Uji Split dengan file webcam terpisah dan offset tetap lulus.

## Referensi YouTube dan klip pertama

- Chrome menguji pemutar YouTube sebagai tampilan awal untuk proyek yang memiliki file lokal, perpindahan ke **Editor**, dan unggahan yang hanya berlaku untuk proyek aktif. Pemakaian ulang harus diaktifkan untuk tautan yang sama. Melepas file dari proyek duplikat menghentikan pemakaian ulang dan mempertahankan file di proyek asal.
- Di proyek yang memiliki file sumber dan nol klip tersimpan, Chrome mengubah rasio ke 4:5 dan komposisi ke **Split**, lalu mengekspor tanpa memilih **Tambah klip manual**. ffprobe memverifikasi MP4 720×900 berdurasi 4 detik. Klip yang dihasilkan menyimpan kedua pengaturan tersebut.

## Ganti dan hapus file sumber

- Chrome menguji **Ganti file** dan **Hapus file** di proyek lokal dan YouTube. File pengganti yang rusak meninggalkan sumber sebelumnya aktif. Setelan klip yang diedit sebelum penggantian tersimpan dan kembali saat sumber dipilih melalui **File sebelumnya**. Klip hasil pemulihan dapat diekspor dan diunduh.
- Uji API memastikan klip mengikuti sumber aktif setelah penggantian atau pelepasan, sementara ekspor yang telah dijadwalkan tetap menghasilkan MP4 dari sumber semula. Uji juga mencakup pelepasan dengan ID sumber yang sudah berubah dan pemulihan klip beserta caption.
- Salinan database workspace versi 1 dimigrasikan ke versi 2 di direktori uji. Pemeriksaan integritas, foreign key, jumlah data, dan pengisian ID sumber untuk klip lama lulus.

## Pemeriksaan tersisa

- Pairing akun dan peer NetBird, akses HP fisik lewat data seluler, putus-sambung VPN saat job berjalan, serta penolakan perangkat luar berdasarkan kebijakan NetBird. Pemeriksaan browser seluler memakai emulasi Chrome di laptop dan memerlukan peer nyata untuk pengujian jaringan privat.
- Inferensi model `small` membutuhkan unduhan model tambahan. Model `base` dan kedua model terjemahan tersedia di workspace ini.
