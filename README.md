# FlowMint

Lapisan desktop *liquid glass* merah-hitam untuk Linux Mint 22.1 Cinnamon, dirancang ringan untuk layar 1366×768 dan CPU dual-core (ThinkPad T440p).

## Komponen
- **Shell Cinnamon (JS + CSS):** tema glass merah-hitam (dengan Blur Cinnamon Dual Kawase sebagai dependensi terpisah), top bar, dock, Start menu, Control Center, Launchpad, dan lock screen.
- **Aplikasi Native (GTK3 + Python / PyGObject):** Task Manager, Settings, Files, Flow Store, Drivers, dan Update.
- **Tiga Dunia Aplikasi:** Linux (`apt`/Flatpak), Windows (Wine, prefix per aplikasi), dan Android (Waydroid).

## Desktop Look
Jalankan `bash desktop/install.sh` untuk menerapkan tema, wallpaper, panel/dock, tiga widget Conky, dan profil terminal FlowMint. Gunakan `flowmint-eco on|off` untuk menghemat efek desktop; `bash desktop/uninstall.sh` memulihkan setelan awal yang masih belum diubah pengguna. Installer membuat backup di `~/.config/flowmint/backups/` dan tidak memerlukan `sudo`.

## Lisensi
Kode sumber FlowMint berlisensi **GPL-3.0-or-later**. Lihat berkas [LICENSE](LICENSE).
