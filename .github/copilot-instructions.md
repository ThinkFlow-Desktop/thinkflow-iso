# Instruksi Copilot — ThinkFlow

Baca dan patuhi penuh aturan proyek bersama di:
- `/home/lenovo/Documents/FlowOS/AGENTS.md`
- `/home/lenovo/Documents/FlowOS/prd/PRD.md`
- `/home/lenovo/Documents/FlowOS/memory/progress.md`
- `/home/lenovo/Documents/FlowOS/memory/decisions.md`
- `/home/lenovo/Documents/FlowOS/memory/tasks.json`

## Ringkasan Wajib
1. **Single Source of Truth:** Database (`db/flowmint.sqlite`), skill (`skills/`), dan memory (`memory/`) hanya disimpan di `/home/lenovo/Documents/FlowOS/`, tidak pernah di dalam repo ini.
2. **Nama Produk:** ThinkFlow adalah nama produk kanonis. Pertahankan `flowmint_*` dan path lama sebagai identifier internal/kompatibilitas kecuali tugas secara khusus meminta migrasi.
3. **Platform:** Targetnya distro berbasis Debian, bukan Linux Mint saja. Shell Cinnamon khusus Cinnamon; aplikasi suite GTK harus menghindari asumsi Cinnamon dan mengikuti matriks dukungan PRD.
4. **Lisensi:** Setiap file kode wajib memuat header `SPDX-License-Identifier: GPL-3.0-or-later`.
5. **Aset Pribadi:** Jangan masukkan aset berhak cipta/merek dagang (logo Windows, wallpaper Naruto) ke repo ini.
6. **Kinerja & UX:** Hindari beban CPU/RAM saat idle; transisi harus responsif, interruptible, dan tidak kehilangan input. Patuhi Mode Hemat/reduced motion.
7. **Akhir Sesi:** Perbarui `memory/progress.md`, `memory/tasks.json`, `memory/sessions.log`, dan sinkronkan ke `db/flowmint.sqlite`.
