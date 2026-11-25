# Instruksi Copilot — FlowMint

Baca dan patuhi penuh aturan proyek bersama di:
- `/home/lenovo/Documents/FlowOS/AGENTS.md`
- `/home/lenovo/Documents/FlowOS/prd/PRD.md`
- `/home/lenovo/Documents/FlowOS/memory/progress.md`
- `/home/lenovo/Documents/FlowOS/memory/decisions.md`
- `/home/lenovo/Documents/FlowOS/memory/tasks.json`

## Ringkasan Wajib
1. **Single Source of Truth:** Database (`db/flowmint.sqlite`), skill (`skills/`), dan memory (`memory/`) hanya disimpan di `/home/lenovo/Documents/FlowOS/`, tidak pernah di dalam repo ini.
2. **Lisensi:** Setiap file kode wajib memuat header `SPDX-License-Identifier: GPL-3.0-or-later`.
3. **Aset Pribadi:** Jangan masukkan aset berhak cipta/merek dagang (logo Windows, wallpaper Naruto) ke repo ini.
4. **Akhir Sesi:** Perbarui `memory/progress.md`, `memory/tasks.json`, `memory/sessions.log`, dan sinkronkan ke `db/flowmint.sqlite`.
