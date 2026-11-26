# FlowMint Wallpapers

Hitam pekat dengan satu titik merah (motif merek FlowMint). Lisensi: CC0-1.0 (domain publik), aman untuk repo GitHub.

Varian (nama untuk skrip):
- `default`: titik merah + cincin orbit + gelombang tipis (asli FlowMint).
- `minimal`: hanya titik merah kecil dan cahaya lembut; teks widget paling mudah dibaca.
- `flow`: garis-garis mengalir dengan satu garis merah dan satu titik di atasnya.
- `horizon`: matahari merah setengah terbit di garis cakrawala, dengan pantulan samar.
- `dots`: kisi titik-titik abu dengan satu titik merah yang menerangi titik sekitarnya.
- `eclipse`: lingkaran hitam dengan cahaya merah di tepinya.
- `monogram`: huruf F logo FlowMint sangat redup dengan titik merah.
- Ukuran: 1366x768 (layar T440p), 1920x1080, 2560x1440, 3840x2160.
- Area kiri-atas dan kanan-atas sengaja dibiarkan gelap untuk widget; bagian bawah tengah lebih gelap untuk dock.

## Pasang (ganti wallpaper bawaan Mint)
```
bash set-wallpaper.sh default 1366x768
bash set-wallpaper.sh eclipse 1366x768   # ganti varian kapan saja
```
Atau manual: Menu > Pengaturan > Latar Belakang > tambahkan folder `~/.local/share/backgrounds/FlowMint` setelah menjalankan skrip.

## Layar masuk (opsional, perlu sudo)
```
sudo mkdir -p /usr/share/backgrounds/flowmint
sudo cp flowmint-default-1366x768.jpg /usr/share/backgrounds/flowmint/login.jpg
sudo nano /etc/lightdm/slick-greeter.conf   # isi: background=/usr/share/backgrounds/flowmint/login.jpg
```
Bila berkas konfigurasi belum ada, buat dengan bagian `[Greeter]` di baris pertama. Buat cadangan berkas lama dulu.

## Buat ulang atau ubah ukuran
```
python3 make_wallpaper.py 1280 800 default
```
Butuh `python3-numpy` dan `python3-pil`.
