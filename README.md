# Clipper Studio

Clipper Studio adalah editor video lokal untuk Windows. Impor video, pilih momen, atur komposisi 9:16, 16:9, 1:1, atau 4:5, lalu unduh MP4 dan SRT dari browser. FFmpeg, transkripsi, dan terjemahan berjalan di laptop host.

## Jalankan di Windows

Siapkan Python **3.11 x64**, Node.js **22.12+**, serta FFmpeg dan ffprobe pada `PATH`. Pilih build FFmpeg dengan encoder `libx264` dan filter `subtitles` dari libass. Salah satu pilihan di Windows adalah `winget install --id Gyan.FFmpeg -e`. Buka kembali PowerShell setelah instalasi agar `PATH` diperbarui. Lokasi `.tools\ffmpeg\bin` juga dikenali jika kedua biner disiapkan di folder proyek.

Di PowerShell dari direktori proyek, jalankan setup pertama saat terhubung ke internet.

```powershell
.\setup.ps1
```

Setup membangun frontend, menyiapkan backend, dan mengambil Whisper `base`. `-SkipModels` memungkinkan setup untuk trim dan ekspor manual. Tambahkan model `small` atau terjemahan saat dibutuhkan. Paket PyTorch CPU dan dua model terjemahan memerlukan beberapa GB ruang untuk unduhan, instalasi, dan cache.

```powershell
.\setup.ps1 -ModelsOnly -Models small
.\setup.ps1 -ModelsOnly -Models id-en,en-id
```

Untuk pemakaian harian, mulai API dan worker dengan satu perintah.

```powershell
.\start-local.ps1
```

Buka [http://127.0.0.1:8000](http://127.0.0.1:8000) di browser. Tekan **Ctrl+C** untuk menutup API dan worker. Jika kebijakan PowerShell memblokir skrip, jalankan masing-masing dengan `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1` atau `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-local.ps1`. Pengaturan itu berlaku pada proses yang menjalankan skrip.

Setelah pemasangan model, transkripsi dan terjemahan memuat bobot dari disk. Clipper memilih Whisper `small` jika tersedia. Pilih `base` di **Pengaturan analisis** untuk memproses video lebih cepat. Terjemahan menggunakan MarianMT OPUS-MT dan mulai memuat model saat sebuah track diterjemahkan. [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [OPUS-MT ID→EN](https://huggingface.co/Helsinki-NLP/opus-mt-id-en) · [OPUS-MT EN→ID](https://huggingface.co/Helsinki-NLP/opus-mt-en-id)

## Alur editor

1. Pilih **Impor video**. Unggah MP4, MOV, atau WebM, atau gunakan tautan YouTube `watch`, `youtu.be`, atau `shorts`. Untuk YouTube, pilih **Proses Video**, **Buat Top 5 Lucu**, atau **Buat Top 5 Random**. Clipper mengambil file di laptop host, membuka editor, dan meneruskan pekerjaan yang dipilih. Lihat status impor di **Riwayat**. Jika video tidak bisa diambil, pilih **Pasangkan file lokal**. Aktifkan **Pakai file ini untuk proyek baru dengan tautan yang sama** hanya untuk file yang sesuai.
2. Setelah file terpasang, klip awal sampai 30 detik siap diedit. Atur batas, komposisi, atau rasio, lalu simpan atau ekspor. **Tambah klip manual** bisa dipakai untuk membuat klip dari posisi playhead. Buka **Kandidat** untuk mendengar usulan momen dan menambahkannya. Geser kedua ujung klip di timeline atau isi waktu dalam detik. Gunakan tombol naik/turun pada daftar klip untuk mengatur urutan.
3. Di **Layout**, pilih **Rasio video** dan atur **Crop**, **Fit**, **Split**, atau **PiP**. Pada **Split**, **Area atas** dan **Area bawah** punya pemilih sumber, Zoom, fokus horizontal/vertikal, dan crop dasar masing-masing. Pilih **Video proyek** di kedua area untuk mengambil dua bagian dari satu rekaman, atau klik **Tambah video area atas** atau **Tambah video area bawah** untuk menambahkan file lain. Offset `0` memulai video tambahan bersamaan dengan awal klip. Offset positif menunda masuknya video tambahan. PiP membolehkan posisi dan ukuran webcam diubah. Pilih sumber audio yang ingin dipertahankan.
4. Di **Caption**, ubah teks atau waktu dan simpan perubahan. Waktu di editor mengikuti video sumber. **Ambil dari transkrip** memakai hasil analisis yang tersedia. **Transkrip ulang klip** membaca lagi audio sumber di rentang klip, memakai Whisper `small` jika terpasang. Pilih **Pakai caption baru** untuk memasukkan hasil ke editor, lalu **Simpan perubahan**. Terjemahan membuat track tersendiri. Pilihan track aktif berlaku untuk preview dan ekspor.
5. **Render preview** menghasilkan pemeriksaan FFmpeg pada rasio klip. Pilih klip, rasio, dan resolusi di **Ekspor**. Jika klip digabung, semuanya dikomposisikan ke rasio ekspor yang dipilih. **Riwayat** menampilkan progres, pembatalan, percobaan ulang, dan tautan unduh. Hasil MP4 memakai H.264 30 fps dan AAC bila ada audio. Waktu SRT mengikuti urutan dan posisi klip pada keluaran.
6. Klik **Beranda** di kiri atas untuk menyimpan perubahan dan kembali ke daftar proyek. Pekerjaan yang sudah masuk antrean lanjut berjalan di laptop dan muncul di **Riwayat** saat proyek dibuka lagi.

Di **Sumber & klip**, pilih **Ganti file** untuk mengunggah sumber baru, atau **Hapus file** untuk melepas sumber aktif dari proyek. File di penyimpanan lokal dipertahankan untuk klip dan ekspor lama. Pilih **File sebelumnya** untuk membuka kembali sumber yang punya klip tersimpan. Ekspor yang sedang berjalan menggunakan file pada saat ekspor itu dimulai.

Kandidat bergantung pada kecukupan ucapan. Impor YouTube memerlukan internet di laptop host dan video yang dapat diakses publik. Tampilan referensi mengikuti izin embed pemilik video. Klip manual dan ekspor tetap tersedia untuk video lokal tanpa audio.

**Buat Top 5 Lucu** mencari setup dan punchline sebelum tawa, lalu memasukkan reaksi ke akhir klip. **Buat Top 5 Random** mengutamakan momen nyeleneh dengan hook yang terdengar di tiga detik awal dan diikuti reaksi tawa. Kedua mode membuat klip yang bisa diedit serta kompilasi vertikal MP4 dan SRT. Jumlah klip mengikuti jumlah momen yang lolos pemilihan, hingga lima.

### Berbagi momen dan impor dari link

- **YouTube.** Di bawah pemutar referensi, isi **Mulai video pada** dengan detik atau waktu seperti `01:20`, lalu pilih **Salin link momen**. Setelah file lokal dipasangkan, buka **Bagikan momen YouTube** di bawah editor untuk memakai kontrol yang sama. Penerima membuka video di YouTube dari waktu tersebut. [Panduan berbagi YouTube](https://support.google.com/youtube/answer/57741)
- **Link MP4.** Buka **Impor video → Link MP4**, tempel URL HTTPS langsung ke file MP4 yang boleh diakses, isi waktu mulai dan akhir pada sumber, lalu pilih **Impor potongan**. Server sumber perlu mendukung HTTP Range. Clipper membaca metadata file, keyframe, dan bagian media yang dibutuhkan, lalu menyimpan potongan di proyek. **Riwayat** menampilkan transfer media dan tombol **Buka klip**. Timeline editor dimulai dari awal potongan, kemudian klip bisa diatur dan diekspor seperti biasa. URL disimpan di antrean lokal untuk percobaan ulang. [HTTP pada FFmpeg](https://ffmpeg.org/ffmpeg-protocols.html)

## Akses privat dari HP atau komputer lain

1. Siapkan akun NetBird dan hubungkan laptop host serta perangkat yang akan membuka editor. Catat IPv4 NetBird host dan klien dari dashboard atau `netbird status`. Dalam NetBird, buat kelompok klien dan host. Buat kebijakan TCP dari kelompok klien ke host pada port `8080`, lalu hapus kebijakan bawaan semua-peer setelah aturan terbatas tersebut aktif. [Instalasi NetBird](https://docs.netbird.io/get-started/install) · [Kebijakan akses NetBird](https://docs.netbird.io/manage/access-control/manage-network-access)
2. Instal Caddy. Contoh di bawah memakai IP host `100.100.10.2` dan klien `100.100.10.3`. Ganti keduanya sesuai perangkat. Di PowerShell administrator, batasi firewall pada IP host dan peer yang dipilih. Jika ada klien lain, tambahkan IP yang memang perlu akses sebagai daftar `-RemoteAddress`.

   ```powershell
   New-NetFirewallRule -DisplayName 'Clipper NetBird' -Direction Inbound `
     -Protocol TCP -LocalPort 8080 -LocalAddress 100.100.10.2 `
     -RemoteAddress 100.100.10.3 -Action Allow
   ```

3. Di PowerShell biasa, daftarkan origin privat dan mulai API. FastAPI tetap mendengarkan di loopback.

   ```powershell
   $env:CLIPPER_ORIGINS = 'http://100.100.10.2:8080'
   .\start-local.ps1
   ```

4. Di PowerShell kedua, jalankan reverse proxy. Caddy bind pada alamat NetBird host saja. Gunakan **Ctrl+C** di jendela proxy untuk menghentikannya. Koneksi antarperangkat melewati VPN NetBird. [Direktif bind Caddy](https://caddyserver.com/docs/caddyfile/directives/bind)

   ```powershell
   .\start-private.ps1 -NetBirdIp 100.100.10.2
   ```

5. Buka `http://100.100.10.2:8080` dari browser peer. Laptop host harus menyala, API dan worker berjalan, dan kedua perangkat terhubung ke NetBird. Gunakan jaringan data seluler pada HP untuk menguji dari luar Wi-Fi. Clipper memakai kebijakan peer NetBird sebagai batas akses perangkat.

Jika halaman gagal dimuat, periksa `http://127.0.0.1:8000/api/health` di laptop, status kedua peer, lalu Caddy dan firewall. Jika API lokal bekerja, uji `Test-NetConnection 100.100.10.2 -Port 8080` dari peer Windows. Antrean tersimpan di laptop dan terus berjalan saat browser klien ditutup atau koneksi klien terputus.

## Penyimpanan dan backup

| Pengaturan | Nilai bawaan |
| --- | --- |
| `CLIPPER_DATA` | `data/` untuk database, video sumber, cache preview, ekspor, dan file sementara |
| `CLIPPER_MODELS` | `data/models/` |
| `CLIPPER_FFMPEG`, `CLIPPER_FFPROBE` | Biner di `PATH` atau `.tools/ffmpeg/bin/` |
| `CLIPPER_UPLOAD_BYTES` | 8 GiB per file |
| `CLIPPER_THREADS` | Paling banyak empat thread CPU secara bawaan |
| `CLIPPER_ORIGINS` | Origin tambahan dipisahkan koma. Origin loopback selalu tersedia. |

Ikon penyimpanan menampilkan ruang disk dan penggunaan per kategori. **Bersihkan preview** menghapus render FFmpeg yang bisa dibuat ulang. Worker menangani satu pekerjaan berat pada satu waktu dan membersihkan file sementara per percobaan. Untuk backup, tutup API dan worker, lalu salin direktori data beserta SQLite, sumber, dan ekspor ke lokasi backup. Salin direktori model bila model disimpan di luar direktori data. Kembalikan salinan ke lokasi yang dikonfigurasi untuk pemulihan.

## Pengembangan

- `frontend/src/` berisi ruang kerja React, klien API, pratinjau canvas, timeline, dan editor caption.
- `backend/api.py`, `projects.py`, `schema.py`, dan `database.py` menangani HTTP, validasi, migrasi, dan penyimpanan SQLite.
- `backend/worker.py` menjalankan antrean terpisah dengan lease, pembatalan, dan retry. `media.py` menyusun graf FFmpeg yang dipakai preview dan ekspor. `inference.py` menjalankan model di proses tersendiri agar memori dilepas saat pekerjaan selesai.

Untuk pengembangan frontend, tambahkan origin Vite sebelum memulai API. Jalankan Vite dari `frontend/` di PowerShell lain. API dan media memakai rute relatif melalui proxy Vite.

```powershell
$env:CLIPPER_ORIGINS = 'http://127.0.0.1:5173'
.\start-local.ps1
```

```powershell
Set-Location frontend
npm.cmd run dev
npm.cmd run build
```

Pengujian integrasi membuat media sintetis sendiri, memakai port loopback sementara, dan memeriksa keluaran media sungguhan dengan ffprobe.

```powershell
.\.venv\Scripts\python.exe -m backend.tests.smoke
.\.venv\Scripts\python.exe -m unittest backend.tests.test_remote
```

## Verifikasi Windows

Detail konfigurasi, angka performa, dan cakupan uji dicatat di [hasil pengujian](TESTING.md).
