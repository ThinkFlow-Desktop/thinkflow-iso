# ThinkFlow

Lapisan desktop *liquid glass* merah-hitam dan rangkaian aplikasi sistem (*ThinkFlow Suite*) untuk seluruh distribusi berbasis **Debian / Ubuntu** (Debian Bookworm/Trixie, Ubuntu 24.04+, Linux Mint, Pop!_OS, Zorin OS, dan turunannya).

## Arsitektur Paket (`.deb`)

ThinkFlow dipaketkan secara modular agar dapat dipasang penuh di atas Cinnamon maupun hanya aplikasi/HUD-nya di lingkungan desktop lain (GNOME, XFCE, KDE, MATE):

| Paket / Repo | Deskripsi |
|---|---|
| `thinkflow-shell` | Tema *liquid glass* gelap/terang, applet Start Menu, Control Center, ikon *Monochrome Line*, kursor, suara, dan lockscreen (untuk Cinnamon, opsional `thinkflow-install-cinnamon-minimal`). |
| `thinkflow-hud` | Clock Hub panel atas, Conky HUD, Cava Audio Visualizer, ThinkFlow Lyrics, dan Mode Hemat (`thinkflow-eco`). |
| `thinkflow-files` | Pengelola berkas GTK3 multi-tab & *dual-pane* dengan Grid/List/Miller Columns. |
| `thinkflow-store` | Toko aplikasi terkurasi (APT, Flathub, Wine, APK). |
| `thinkflow-taskmanager` | Pemantau proses, grafik CPU/RAM/Disk/Jaringan, layanan systemd, dan port jaringan. |
| `thinkflow-settings` | Pusat pengaturan sistem GTK3 (otomatis kompatibel skema `org.cinnamon.*` dan fallback `org.gnome.*`) & manajemen daya. |
| `thinkflow-drivers` | Detektor perangkat keras (`lspci`), firmware (`fwupd`), dan driver tambahan Debian/Ubuntu. |
| `thinkflow-update` | Pembaru sistem APT + Flatpak beserta riwayat & pembersih cache. |
| `thinkflow-runtime` | Lapisan kompatibilitas aplikasi Linux, Windows (Wine), dan Android (Waydroid + Weston). |
| **`thinkflow-desktop-full`** | Meta-package untuk memasang seluruh komponen + `thinkflow-shell`. |
| **`thinkflow-suite-only`** | Meta-package untuk memasang seluruh aplikasi & HUD di GNOME/XFCE/KDE tanpa memasang Cinnamon. |

## Build `.deb` Lokal

```bash
./packaging/build-debs.sh all 1.0.1 ./dist
```

Atau bangun satu komponen saja:

```bash
./packaging/build-debs.sh thinkflow-files 1.0.1 ./dist
```

## Sinkronisasi Multi-Repo GitHub (`@jaiz-lana`)

```bash
# Sinkronkan cabang main ke repo induk (thinkflow-iso) dan 9 repo komponen
./sync-repos.sh

# Sinkronkan + buat & push tag rilis (otomatis memicu build .deb di GitHub Releases)
./sync-repos.sh --tag v1.0.1
```

## Lisensi

Kode sumber ThinkFlow berlisensi **GPL-3.0-or-later**. Lihat berkas [LICENSE](LICENSE).
