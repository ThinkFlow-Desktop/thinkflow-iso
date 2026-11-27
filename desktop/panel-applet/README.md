# FlowMint Clock Hub (`flowmint-clock@flowmint`)

Applet panel atas terpadu untuk FlowMint di Linux Mint 22.1 Cinnamon 6.4 (maksimal tinggi panel `30 px`, tanpa latar kaca di panel atas):
- **Panel:** tombol daya `[⏻]`, jam & tanggal bertumpuk (`10 pt` / `7 pt`), serta badge notifikasi `[🔔 badge]` yang hanya muncul saat ada pemberitahuan.
- **Popup Kapsul 3 Halaman:** Kalender & Jam (+ agenda 14 hari) → Media Putar (MPRIS + lirik `~/.cache/flowmint/now.json`) → Notifikasi (`Main.messageTray` + Jangan Ganggu).

## Pemasangan & Rollback

```bash
# Pasang applet, atur tinggi panel2 <= 30 px, bersihkan Conky agenda/media, & ganti applet bawaan:
bash install.sh

# Kembalikan applet calendar@cinnamon.org & notifications@cinnamon.org:
bash uninstall.sh
```

## Pemulihan Manual Jika Panel Bermasalah

1. Pulihkan seluruh pengaturan Cinnamon dari cadangan:
   ```bash
   dconf load /org/cinnamon/ < ~/cinnamon-backup.dconf
   ```
2. Atau buka **Pengaturan Sistem → Applet**, hapus *FlowMint Clock Hub*, lalu aktifkan kembali *Calendar* dan *Notifications* di zona tengah panel atas.
