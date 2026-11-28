#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""ThinkFlow Drivers (GTK3 + PyGObject): detects GPU/hardware & integrates Debian/Ubuntu driver/firmware tools."""

import shutil
import subprocess
import sys


def parse_lspci_k(raw: str) -> list[dict[str, str]]:
    """Parse `lspci -k` output into structured hardware/driver entries."""
    devices: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    for line in raw.splitlines():
        if not line.startswith(("\t", " ")):
            if cur:
                devices.append(cur)
            parts = line.split(" ", 1)
            slot = parts[0]
            rest = parts[1] if len(parts) > 1 else ""
            if ":" in rest:
                dev_type, name = rest.split(":", 1)
            else:
                dev_type, name = "Device", rest
            cur = {
                "slot": slot,
                "type": dev_type.strip(),
                "name": name.strip(),
                "driver": "-",
            }
        elif cur and "Kernel driver in use:" in line:
            cur["driver"] = line.split("Kernel driver in use:", 1)[1].strip()
    if cur:
        devices.append(cur)
    return devices


def detect_hardware_drivers() -> list[dict[str, str]]:
    res = subprocess.run(["lspci", "-k"], capture_output=True, text=True, check=False)
    all_devs = parse_lspci_k(res.stdout)
    interesting = ("vga", "3d", "display", "network", "ethernet", "audio", "wireless")
    filtered = [d for d in all_devs if any(k in d["type"].lower() for k in interesting)]
    return filtered or all_devs[:12]


def check_additional_drivers() -> str:
    """Read-only check for additional proprietary/optional drivers & firmware (never installs anything)."""
    notes: list[str] = []
    if shutil.which("ubuntu-drivers"):
        try:
            res = subprocess.run(["ubuntu-drivers", "devices"], capture_output=True, text=True, check=False, timeout=15)
            out = res.stdout.strip()
            notes.append(out if out else "Semua perangkat berjalan dengan driver bawaan kernel (ubuntu-drivers).")
        except (OSError, subprocess.SubprocessError):
            pass
    elif shutil.which("fwupdmgr"):
        notes.append("Driver bawaan kernel aktif. Gunakan `fwupdmgr get-updates` untuk memeriksa pembaruan firmware.")
    else:
        notes.append("Driver bawaan kernel aktif. Periksa repositori Debian/Ubuntu (non-free-firmware) bila memerlukan firmware tambahan.")
    return "\n".join(notes)


def run_gui() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    class DriversWindow(Gtk.Window):
        def __init__(self):
            super().__init__(title="ThinkFlow Drivers")
            self.set_default_size(840, 500)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("preferences-desktop-display")

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            root.set_border_width(14)
            self.add(root)

            hdr = Gtk.Label(xalign=0)
            hdr.set_markup("<span size='large' weight='bold'>Perangkat &amp; Driver Aktif</span>")
            root.pack_start(hdr, False, False, 0)

            note = Gtk.Label(
                label="ThinkFlow hanya mendeteksi perangkat dan tidak pernah memasang driver tanpa persetujuan Anda.",
                xalign=0,
            )
            note.set_line_wrap(True)
            root.pack_start(note, False, False, 0)

            self._store = Gtk.ListStore(str, str, str)
            view = Gtk.TreeView(model=self._store)
            for title, idx, width in [
                ("Kategori", 0, 175),
                ("Perangkat", 1, 420),
                ("Driver Aktif", 2, 130),
            ]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_min_width(width)
                col.set_resizable(True)
                view.append_column(col)

            scroll = Gtk.ScrolledWindow()
            scroll.add(view)
            root.pack_start(scroll, True, True, 0)

            self._extra_lbl = Gtk.Label(xalign=0)
            self._extra_lbl.set_line_wrap(True)
            root.pack_start(self._extra_lbl, False, False, 4)

            btns = Gtk.Box(spacing=8)
            refresh_btn = Gtk.Button(label="Pindai Ulang")
            refresh_btn.connect("clicked", lambda _w: self._refresh())
            dm_btn = Gtk.Button(label="Kelola Driver & Firmware")
            dm_btn.get_style_context().add_class("suggested-action")
            dm_btn.connect("clicked", self._open_driver_manager)
            btns.pack_start(refresh_btn, False, False, 0)
            btns.pack_end(dm_btn, False, False, 0)
            root.pack_start(btns, False, False, 0)

            self._refresh()

        def _refresh(self):
            self._store.clear()
            for dev in detect_hardware_drivers():
                self._store.append([dev["type"], dev["name"], dev["driver"]])
            self._extra_lbl.set_text(check_additional_drivers())

        def _open_driver_manager(self, _btn):
            for cmd in (
                ["software-properties-gtk", "--open-tab=4"],
                ["mintdrivers"],
                ["gnome-firmware"],
            ):
                if shutil.which(cmd[0]):
                    subprocess.Popen(cmd)
                    return
            dlg = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.OK,
                text="Alat driver grafis tidak ditemukan. Perangkat Anda menggunakan driver kernel Linux (lihat daftar di atas atau gunakan fwupdmgr / apt).",
            )
            dlg.run()
            dlg.destroy()

    win = DriversWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui())
