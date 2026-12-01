#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F7 Settings — standalone Windows 11-style Settings (GTK3 + Gio.Settings, no cinnamon-settings)."""

import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import threading

AUTOSTART_SYS = pathlib.Path("/etc/xdg/autostart")

# ----------------------------------------------------------------------------
# Declarative page spec: every control binds straight to a Gio.Settings key.
# Row: (kind, label, description, schema, key, extra)   kind: switch | combo | scale
# Page: (id, title, icon, [(section_title, [row, ...]), ...])
# Pages with hand-built sections (volume, wifi, apps, ...) get them from _extra_* in the GUI.
# ----------------------------------------------------------------------------
S_IF = "org.cinnamon.desktop.interface"
S_PWR = "org.cinnamon.settings-daemon.plugins.power"
S_MOUSE = "org.cinnamon.desktop.peripherals.mouse"
S_TP = "org.cinnamon.desktop.peripherals.touchpad"
S_KB = "org.cinnamon.desktop.peripherals.keyboard"
S_SCR = "org.cinnamon.desktop.screensaver"
S_SES = "org.cinnamon.desktop.session"
S_SND = "org.cinnamon.desktop.sound"
S_NOT = "org.cinnamon.desktop.notifications"
S_BG = "org.cinnamon.desktop.background"
S_PRIV = "org.cinnamon.desktop.privacy"
S_COLOR = "org.cinnamon.settings-daemon.plugins.color"
S_A11Y = "org.cinnamon.desktop.a11y.applications"

SCHEMA_FALLBACKS: dict[str, str] = {
    S_IF: "org.gnome.desktop.interface",
    S_PWR: "org.gnome.settings-daemon.plugins.power",
    S_MOUSE: "org.gnome.desktop.peripherals.mouse",
    S_TP: "org.gnome.desktop.peripherals.touchpad",
    S_KB: "org.gnome.desktop.peripherals.keyboard",
    S_SCR: "org.gnome.desktop.screensaver",
    S_SES: "org.gnome.desktop.session",
    S_SND: "org.gnome.desktop.sound",
    S_NOT: "org.gnome.desktop.notifications",
    S_BG: "org.gnome.desktop.background",
    S_PRIV: "org.gnome.desktop.privacy",
    S_COLOR: "org.gnome.settings-daemon.plugins.color",
    S_A11Y: "org.gnome.desktop.a11y.applications",
}


def resolve_gsettings_schema(schema: str, key: str, schema_src=None) -> tuple[str, str] | None:
    """Resolve Cinnamon schema or fallback to standard GNOME/freedesktop schema on non-Cinnamon DEs."""
    if schema_src is None:
        from gi.repository import Gio
        schema_src = Gio.SettingsSchemaSource.get_default()
    if schema_src is None:
        return None
    for candidate in (schema, SCHEMA_FALLBACKS.get(schema)):
        if not candidate:
            continue
        src = schema_src.lookup(candidate, True)
        if src is not None and src.has_key(key):
            return (candidate, key)
    return None

TIME_OPTS = [("Tidak pernah", 0), ("1 menit", 60), ("2 menit", 120), ("5 menit", 300), ("10 menit", 600), ("15 menit", 900), ("30 menit", 1800), ("1 jam", 3600)]
POWER_ACTIONS = [("Tidak melakukan apa-apa", "nothing"), ("Tidur (Suspend)", "suspend"), ("Hibernasi", "hibernate"), ("Matikan layar", "blank"), ("Matikan komputer", "shutdown")]

PAGES = [
    ("system", "Sistem", "preferences-desktop-display", [
        ("Layar", [
            ("switch", "Cahaya Malam", "Layar lebih hangat di malam hari", S_COLOR, "night-light-enabled", None),
            ("scale", "Suhu warna cahaya malam", "Semakin rendah semakin hangat (Kelvin)", S_COLOR, "night-light-temperature", (100, 1000, 10000)),
            ("combo", "Skala antarmuka", "Perbesar seluruh elemen (perlu login ulang)", S_IF, "scaling-factor", [("Otomatis", 0), ("100%", 1), ("200%", 2)]),
            ("scale", "Ukuran teks", "Skala font sistem (1.0 = normal)", S_IF, "text-scaling-factor", 0.05),
            ("switch", "Animasi jendela", "Matikan untuk performa lebih ringan", S_IF, "enable-animations", None),
        ]),
        ("Daya & Baterai", [
            ("combo", "Matikan layar (dicolokkan)", "", S_PWR, "sleep-display-ac", TIME_OPTS),
            ("combo", "Matikan layar (baterai)", "", S_PWR, "sleep-display-battery", TIME_OPTS),
            ("combo", "Tidur otomatis (dicolokkan)", "", S_PWR, "sleep-inactive-ac-timeout", TIME_OPTS),
            ("combo", "Tidur otomatis (baterai)", "", S_PWR, "sleep-inactive-battery-timeout", TIME_OPTS),
            ("combo", "Saat penutup laptop ditutup (dicolokkan)", "", S_PWR, "lid-close-ac-action", POWER_ACTIONS),
            ("combo", "Saat penutup laptop ditutup (baterai)", "", S_PWR, "lid-close-battery-action", POWER_ACTIONS),
            ("combo", "Saat tombol daya ditekan", "", S_PWR, "button-power", POWER_ACTIONS),
            ("switch", "Redupkan layar saat baterai", "Hemat daya ketika tidak aktif", S_PWR, "idle-dim-battery", None),
        ]),
        ("Notifikasi", [
            ("switch", "Tampilkan notifikasi", "", S_NOT, "display-notifications", None),
            ("switch", "Tampilkan di layar penuh", "", S_NOT, "fullscreen-notifications", None),
            ("switch", "Notifikasi di bagian bawah", "", S_NOT, "bottom-notifications", None),
        ]),
        ("Suara", [
            ("switch", "Suara peristiwa sistem", "Bunyi saat notifikasi, login, dll.", S_SND, "event-sounds", None),
            ("switch", "Izinkan volume di atas 100%", "", S_SND, "allow-amplified-volume", None),
        ]),
    ]),
    ("devices", "Perangkat", "input-keyboard", [
        ("Mouse", [
            ("scale", "Kecepatan pointer", "", S_MOUSE, "speed", 0.05),
            ("switch", "Tombol utama kiri-kanan dibalik", "", S_MOUSE, "left-handed", None),
            ("switch", "Gulir alami", "", S_MOUSE, "natural-scroll", None),
        ]),
        ("Touchpad", [
            ("switch", "Ketuk untuk klik", "", S_TP, "tap-to-click", None),
            ("switch", "Gulir dua jari", "", S_TP, "two-finger-scrolling-enabled", None),
            ("switch", "Gulir alami", "", S_TP, "natural-scroll", None),
            ("switch", "Nonaktifkan saat mengetik", "", S_TP, "disable-while-typing", None),
            ("scale", "Kecepatan touchpad", "", S_TP, "speed", 0.05),
        ]),
        ("Keyboard", [
            ("switch", "Ulangi tombol saat ditahan", "", S_KB, "repeat", None),
            ("scale", "Jeda sebelum mengulang (ms)", "", S_KB, "delay", (10, 100, 1500)),
            ("scale", "Interval pengulangan (ms)", "", S_KB, "repeat-interval", (1, 10, 200)),
            ("switch", "Ingat status Num Lock", "", S_KB, "remember-numlock-state", None),
        ]),
    ]),
    ("network", "Jaringan", "network-wireless", []),
    ("personal", "Personalisasi", "preferences-desktop-theme", [
        ("Latar & Kursor", [
            ("combo", "Penyesuaian wallpaper", "", S_BG, "picture-options", [("Isi (Zoom)", "zoom"), ("Pas", "scaled"), ("Tengah", "centered"), ("Rentang", "stretched"), ("Ubin", "wallpaper"), ("Span", "spanned")]),
            ("scale", "Ukuran kursor", "", S_IF, "cursor-size", (8, 16, 96)),
            ("switch", "Kursor berkedip", "", S_IF, "cursor-blink", None),
        ]),
        ("Jam di Panel", [
            ("switch", "Format 24 jam", "", S_IF, "clock-use-24h", None),
            ("switch", "Tampilkan detik", "", S_IF, "clock-show-seconds", None),
            ("switch", "Tampilkan tanggal", "", S_IF, "clock-show-date", None),
        ]),
    ]),
    ("apps", "Aplikasi", "preferences-desktop-default-applications", []),
    ("account", "Akun & Layar Kunci", "system-users", [
        ("Layar Kunci", [
            ("combo", "Mulai screensaver setelah tidak aktif", "", S_SES, "idle-delay", TIME_OPTS),
            ("switch", "Aktifkan screensaver saat tidak aktif", "", S_SCR, "idle-activation-enabled", None),
            ("switch", "Wajib kata sandi saat kembali", "", S_SCR, "lock-enabled", None),
            ("switch", "Tampilkan jam di layar kunci", "", S_SCR, "show-clock", None),
            ("switch", "Tampilkan notifikasi di layar kunci", "", S_SCR, "show-notifications", None),
        ]),
    ]),
    ("time", "Waktu & Bahasa", "preferences-system-time", []),
    ("privacy", "Privasi & Keamanan", "preferences-system-privacy", [
        ("Privasi", [
            ("switch", "Ingat file terbaru", "Dipakai menu 'Terbaru' di aplikasi", S_PRIV, "remember-recent-files", None),
            ("switch", "Bersihkan Sampah otomatis", "Hapus file lama di Sampah", S_PRIV, "remove-old-trash-files", None),
            ("switch", "Bersihkan file sementara otomatis", "", S_PRIV, "remove-old-temp-files", None),
            ("combo", "Usia file dianggap lama", "", S_PRIV, "old-files-age", [("1 hari", 1), ("7 hari", 7), ("30 hari", 30), ("90 hari", 90)]),
            ("switch", "Blokir mikrofon", "", S_PRIV, "disable-microphone", None),
            ("switch", "Blokir kamera", "", S_PRIV, "disable-camera", None),
        ]),
    ]),
    ("a11y", "Aksesibilitas", "preferences-desktop-accessibility", [
        ("Penglihatan", [
            ("scale", "Ukuran teks", "", S_IF, "text-scaling-factor", 0.05),
            ("scale", "Ukuran kursor", "", S_IF, "cursor-size", (8, 16, 96)),
            ("switch", "Kontras tinggi", "", S_IF, "high-contrast", None),
            ("switch", "Pembesar layar", "", S_A11Y, "screen-magnifier-enabled", None),
            ("switch", "Pembaca layar (Orca)", "", S_A11Y, "screen-reader-enabled", None),
        ]),
        ("Interaksi", [
            ("switch", "Keyboard layar", "", S_A11Y, "screen-keyboard-enabled", None),
        ]),
    ]),
    ("update", "Pembaruan & Tentang", "system-software-update", []),
]

DEFAULT_APP_GROUPS = [
    ("Browser web", ["x-scheme-handler/http", "x-scheme-handler/https", "text/html"]),
    ("Surel (Email)", ["x-scheme-handler/mailto"]),
    ("Pengelola file", ["inode/directory"]),
    ("Pemutar musik", ["audio/mpeg", "audio/flac", "audio/ogg"]),
    ("Pemutar video", ["video/mp4", "video/x-matroska", "video/webm"]),
    ("Penampil gambar", ["image/png", "image/jpeg", "image/gif"]),
    ("Penampil PDF", ["application/pdf"]),
    ("Editor teks", ["text/plain"]),
]

def resolve_first_command(candidates: list[list[str]]) -> list[str] | None:
    """Return the first command whose binary exists in PATH."""
    for cmd in candidates:
        if cmd and shutil.which(cmd[0]):
            return cmd
    return None


def _brightness_backend() -> tuple[str, list[str]] | None:
    """Return ('gdbus', base_cmd) for Cinnamon/GNOME Power, or ('brightnessctl', []) if installed."""
    for bus_name, obj_path, iface in (
        ("org.cinnamon.SettingsDaemon.Power", "/org/cinnamon/SettingsDaemon/Power", "org.cinnamon.SettingsDaemon.Power.Screen"),
        ("org.gnome.SettingsDaemon.Power", "/org/gnome/SettingsDaemon/Power", "org.gnome.SettingsDaemon.Power.Screen"),
    ):
        base = ["gdbus", "call", "--session", "--dest", bus_name, "--object-path", obj_path, "--method"]
        out = run_cmd(base + [f"{iface}.GetPercentage"], timeout=2)
        if re.search(r"(\d+)", out):
            return ("gdbus", base + [iface])
    if shutil.which("brightnessctl"):
        return ("brightnessctl", [])
    return None


def run_cmd(args: list[str], timeout: int = 4) -> str:
    try:
        res = subprocess.run(args, capture_output=True, text=True, check=False, timeout=timeout)
        return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def installed_app_version() -> str:
    return run_cmd(["dpkg-query", "-W", "-f=${Version}", "thinkflow-settings"]) or "Development build"


def collect_system_info() -> dict[str, str]:
    os_name = "Linux Mint"
    os_release = pathlib.Path("/etc/os-release")
    if os_release.is_file():
        for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip().strip('"')
                break
    cpu_model = platform.processor() or "Unknown CPU"
    cpuinfo = pathlib.Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break
    mem_total = "?"
    meminfo = pathlib.Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                mem_total = f"{kb / 1048576:.1f} GiB"
                break
    gpu = run_cmd(["bash", "-c", "lspci 2>/dev/null | grep -iE 'vga|3d|display' | head -n1 | cut -d: -f3-"])
    return {
        "os": os_name,
        "kernel": platform.release(),
        "cpu": f"{cpu_model} ({os.cpu_count() or 1} thread)",
        "ram": mem_total,
        "gpu": gpu or "Terintegrasi",
        "session": os.environ.get("XDG_SESSION_TYPE", "x11"),
        "host": platform.node(),
    }


def collect_network_info() -> dict[str, str]:
    wifi = run_cmd(["nmcli", "radio", "wifi"]) or "tidak diketahui"
    active = run_cmd(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"])
    ips = run_cmd(["hostname", "-I"])
    return {"wifi": wifi, "active": active or "Tidak ada koneksi aktif", "ip": ips or "-"}


def check_apt_updates_dry() -> str:
    """Read-only check of upgradable packages already known by apt cache (no sudo, no telemetry)."""
    out = run_cmd(["apt", "list", "--upgradable"])
    pkgs = [ln for ln in out.splitlines() if "/" in ln]
    if not pkgs:
        return "Sistem sudah mutakhir (0 paket menunggu pembaruan)."
    return f"Tersedia {len(pkgs)} pembaruan paket. Buka ThinkFlow Update untuk meninjau & memasang."


def split_nmcli(line: str) -> list[str]:
    """Split an `nmcli -t` line on unescaped colons."""
    return [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]


def parse_wifi_list(output: str) -> list[dict[str, object]]:
    nets: dict[str, dict[str, object]] = {}
    for line in output.splitlines():
        parts = split_nmcli(line)
        if len(parts) < 4 or not parts[1]:
            continue
        in_use, ssid, signal, security = parts[0] == "*", parts[1], int(parts[2] or 0), parts[3]
        cur = nets.get(ssid)
        if cur is None or in_use or (not cur["in_use"] and signal > int(cur["signal"])):
            nets[ssid] = {"ssid": ssid, "signal": signal, "secure": security not in ("", "--"), "in_use": in_use}
    return sorted(nets.values(), key=lambda n: (not n["in_use"], -int(n["signal"])))


def parse_pactl_volume(text: str) -> int:
    m = re.search(r"(\d+)%", text)
    return int(m.group(1)) if m else 0


def _desktop_value(text: str, key: str, default: str = "") -> str:
    for ln in text.splitlines():
        if ln.startswith(f"{key}="):
            return ln.split("=", 1)[1].strip()
    return default


def _desktop_set(text: str, key: str, value: str) -> str:
    lines, done = text.splitlines(), False
    for i, ln in enumerate(lines):
        if ln.startswith(f"{key}="):
            lines[i], done = f"{key}={value}", True
    if not done:
        idx = next((i + 1 for i, ln in enumerate(lines) if ln.strip() == "[Desktop Entry]"), len(lines))
        lines.insert(idx, f"{key}={value}")
    return "\n".join(lines) + "\n"


def list_autostart(user_dir: pathlib.Path | None = None, sys_dir: pathlib.Path | None = None) -> list[dict[str, object]]:
    udir = user_dir or (pathlib.Path.home() / ".config/autostart")
    sdir = sys_dir or AUTOSTART_SYS
    seen: dict[str, dict[str, object]] = {}
    for base in (sdir, udir):  # user entries override system entries
        if not base.is_dir():
            continue
        for f in sorted(base.glob("*.desktop")):
            text = f.read_text(encoding="utf-8", errors="ignore")
            hidden = _desktop_value(text, "Hidden").lower() == "true"
            gnome_off = _desktop_value(text, "X-GNOME-Autostart-enabled").lower() == "false"
            name = _desktop_value(text, "Name") or f.stem
            seen[f.name] = {"id": f.name, "name": name, "enabled": not (hidden or gnome_off), "path": f}
    return sorted(seen.values(), key=lambda a: str(a["name"]).lower())


def set_autostart_enabled(item: dict[str, object], enabled: bool, user_dir: pathlib.Path | None = None) -> pathlib.Path:
    udir = user_dir or (pathlib.Path.home() / ".config/autostart")
    udir.mkdir(parents=True, exist_ok=True)
    dst = udir / str(item["id"])
    src = dst if dst.is_file() else pathlib.Path(str(item["path"]))
    text = src.read_text(encoding="utf-8", errors="ignore")
    text = _desktop_set(text, "Hidden", "false" if enabled else "true")
    text = _desktop_set(text, "X-GNOME-Autostart-enabled", "true" if enabled else "false")
    dst.write_text(text, encoding="utf-8")
    return dst


def make_circle_avatar(src: pathlib.Path, dst: pathlib.Path, max_size: int = 512) -> None:
    """Crop an image to a centered circle PNG (lock screen ignores CSS border-radius)."""
    import math

    import cairo
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf

    pb = GdkPixbuf.Pixbuf.new_from_file(str(src))
    side = min(pb.get_width(), pb.get_height())
    sq = pb.new_subpixbuf((pb.get_width() - side) // 2, (pb.get_height() - side) // 2, side, side)
    if side > max_size:
        sq, side = sq.scale_simple(max_size, max_size, GdkPixbuf.InterpType.HYPER), max_size
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, side, side)
    cr = cairo.Context(surf)
    cr.arc(side / 2, side / 2, side / 2, 0, 2 * math.pi)
    cr.clip()
    Gdk.cairo_set_source_pixbuf(cr, sq, 0, 0)
    cr.paint()
    surf.write_to_png(str(dst))


def spec_rows():
    for pid, _title, _icon, sections in PAGES:
        for _sec, rows in sections:
            for row in rows:
                yield pid, row


# ----------------------------------------------------------------------------
# GUI
# ----------------------------------------------------------------------------


def run_gui(start_page: str | None = None) -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

    bin_dir = pathlib.Path.home() / ".local/bin"

    def resolve_flow_bin(name: str) -> str | None:
        local = bin_dir / name
        if local.is_file():
            return str(local)
        found = shutil.which(name) or shutil.which(name.replace("flowmint-", "thinkflow-"))
        if found:
            return found
        usr = pathlib.Path("/usr/bin") / name
        if usr.is_file():
            return str(usr)
        return None

    mode_bin = resolve_flow_bin("flowmint-mode") or str(bin_dir / "flowmint-mode")
    schema_src = Gio.SettingsSchemaSource.get_default()
    settings_cache: dict[str, object] = {}

    CSS = b"""
    .s-title { font-size: 17pt; font-weight: bold; }
    .s-section { font-weight: bold; font-size: 10pt; margin-top: 8px; }
    .s-card { border-radius: 8px; border: 1px solid rgba(255,255,255,0.10); background-color: rgba(255,255,255,0.045); }
    .s-card row { padding: 0; }
    .s-row { padding: 8px 14px; }
    .s-desc { font-size: 8.5pt; opacity: 0.65; }
    .s-nav row { border-radius: 7px; margin: 1px 6px; padding: 5px 8px; }
    .s-nav row:selected { background-color: rgba(226, 35, 26, 0.30); }
    .s-profile { padding: 12px 14px 6px 14px; }
    """
    prov = Gtk.CssProvider()
    prov.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def get_settings(schema: str):
        if schema not in settings_cache:
            settings_cache[schema] = Gio.Settings.new(schema) if schema_src.lookup(schema, True) else None
        return settings_cache[schema]

    def resolve_row_settings(schema: str, key: str):
        resolved = resolve_gsettings_schema(schema, key, schema_src)
        if not resolved:
            return None, None
        eff_schema, eff_key = resolved
        st = get_settings(eff_schema)
        src = schema_src.lookup(eff_schema, True)
        ki = src.get_key(eff_key) if src and src.has_key(eff_key) else None
        return st, ki

    def spawn(args: list[str]):
        try:
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    class SettingsWindow(Gtk.Window):
        def __init__(self):
            super().__init__(title="ThinkFlow Settings")
            self.set_default_size(980, 620)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("preferences-system")
            self._search_rows: list[tuple[str, Gtk.Widget, str]] = []
            self._sections: list[tuple[str, Gtk.Widget, list[Gtk.Widget]]] = []
            self._nav_rows: dict[str, Gtk.ListBoxRow] = {}
            self._page_titles: dict[str, str] = {}

            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            self.add(hbox)

            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            left.set_size_request(230, -1)
            left.pack_start(self._profile_header(), False, False, 0)
            self._search = Gtk.SearchEntry()
            self._search.set_placeholder_text("Cari pengaturan")
            self._search.set_margin_start(10)
            self._search.set_margin_end(10)
            self._search.connect("search-changed", self._on_search)
            left.pack_start(self._search, False, False, 0)
            self._nav = Gtk.ListBox()
            self._nav.get_style_context().add_class("s-nav")
            self._nav.connect("row-selected", self._on_nav_selected)
            nav_scroll = Gtk.ScrolledWindow()
            nav_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            nav_scroll.add(self._nav)
            left.pack_start(nav_scroll, True, True, 0)
            hbox.pack_start(left, False, False, 0)
            hbox.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

            self._stack = Gtk.Stack()
            self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self._stack.set_transition_duration(110)
            hbox.pack_start(self._stack, True, True, 0)

            builders = {"network": self._extra_network, "apps": self._extra_apps, "time": self._extra_time,
                        "account": self._extra_account, "update": self._extra_update, "system": self._extra_system,
                        "personal": self._extra_personal}
            for pid, title, icon, sections in PAGES:
                self._add_page(pid, title, icon, sections, builders.get(pid))

            first = self._nav_rows.get(start_page or "system") or self._nav_rows["system"]
            self._nav.select_row(first)

        # ---------- chrome ----------
        def _profile_header(self) -> Gtk.Widget:
            box = Gtk.Box(spacing=10)
            box.get_style_context().add_class("s-profile")
            self._avatar = Gtk.Image()
            self._load_avatar()
            box.pack_start(self._avatar, False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            name = Gtk.Label(xalign=0)
            name.set_markup(f"<b>{GLib.markup_escape_text(GLib.get_real_name() or GLib.get_user_name())}</b>")
            sub = Gtk.Label(label=platform.node(), xalign=0)
            sub.get_style_context().add_class("s-desc")
            col.pack_start(name, False, False, 0)
            col.pack_start(sub, False, False, 0)
            box.pack_start(col, True, True, 0)
            return box

        def _load_avatar(self):
            face = pathlib.Path.home() / ".face"
            try:
                self._avatar.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(face), 44, 44, True))
            except Exception:
                self._avatar.set_from_icon_name("avatar-default", Gtk.IconSize.DND)

        def _add_page(self, pid, title, icon, sections, extra):
            self._page_titles[pid] = title
            row = Gtk.ListBoxRow()
            row.pid = pid
            b = Gtk.Box(spacing=10)
            b.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
            b.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
            row.add(b)
            self._nav.add(row)
            self._nav_rows[pid] = row

            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            page.set_border_width(20)
            t = Gtk.Label(label=title, xalign=0)
            t.get_style_context().add_class("s-title")
            page.pack_start(t, False, False, 6)
            if extra:
                extra(page)
            for sec_title, rows in sections:
                card = self._new_section(pid, page, sec_title)
                for r in rows:
                    self._build_spec_row(pid, card, r)
            sc = Gtk.ScrolledWindow()
            sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            sc.add(page)
            self._stack.add_named(sc, pid)

        def _new_section(self, pid: str, page: Gtk.Box, title: str) -> Gtk.ListBox:
            wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            hdr = Gtk.Label(label=title, xalign=0)
            hdr.get_style_context().add_class("s-section")
            card = Gtk.ListBox()
            card.set_selection_mode(Gtk.SelectionMode.NONE)
            card.get_style_context().add_class("s-card")
            wrap.pack_start(hdr, False, False, 0)
            wrap.pack_start(card, False, False, 0)
            page.pack_start(wrap, False, False, 0)
            self._sections.append((pid, wrap, []))
            card._sec_index = len(self._sections) - 1
            return card

        def _add_row(self, pid: str, card: Gtk.ListBox, label: str, desc: str, widget: Gtk.Widget | None, extra_kw: str = "") -> Gtk.ListBoxRow:
            lrow = Gtk.ListBoxRow()
            lrow.set_activatable(False)
            box = Gtk.Box(spacing=12)
            box.get_style_context().add_class("s-row")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            lab = Gtk.Label(label=label, xalign=0)
            lab.set_line_wrap(True)
            col.pack_start(lab, False, False, 0)
            if desc:
                d = Gtk.Label(label=desc, xalign=0)
                d.set_line_wrap(True)
                d.get_style_context().add_class("s-desc")
                col.pack_start(d, False, False, 0)
            box.pack_start(col, True, True, 0)
            if widget is not None:
                widget.set_valign(Gtk.Align.CENTER)
                box.pack_end(widget, False, False, 0)
            lrow.add(box)
            card.add(lrow)
            self._search_rows.append((pid, lrow, f"{label} {desc} {extra_kw}".lower()))
            self._sections[card._sec_index][2].append(lrow)
            return lrow

        # ---------- spec-driven rows ----------
        def _build_spec_row(self, pid, card, r):
            kind, label, desc, schema, key, extra = r
            st, ki = resolve_row_settings(schema, key)
            if st is None or ki is None:
                return
            tstr = ki.get_value_type().dup_string()
            cur = st.get_value(key).unpack()
            if kind == "switch":
                w = Gtk.Switch()
                w.set_active(bool(cur))
                w.connect("notify::active", lambda sw, _p, s=st, k=key: s.set_boolean(k, sw.get_active()))
            elif kind == "combo":
                w = Gtk.ComboBoxText()
                opts = list(extra)
                if cur not in [v for _l, v in opts]:
                    opts.append((f"Kustom ({cur})", cur))
                for lbl, v in opts:
                    w.append(str(v), lbl)
                w.set_active_id(str(cur))

                def on_combo(cb, s=st, k=key, t=tstr):
                    raw = cb.get_active_id()
                    s.set_value(k, GLib.Variant(t, raw if t == "s" else int(raw)))

                w.connect("changed", on_combo)
            else:  # scale
                rng = ki.get_range().unpack()
                if isinstance(extra, tuple):  # keys without a schema range carry (step, lo, hi)
                    step, lo, hi = extra
                else:
                    step, (lo, hi) = extra, rng[1]
                w = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, float(lo), float(hi), float(step))
                w.set_draw_value(True)
                w.set_digits(2 if tstr == "d" else 0)
                w.set_size_request(230, -1)
                w.set_value(float(cur))

                def on_scale(sc, s=st, k=key, t=tstr):
                    v = sc.get_value()
                    s.set_value(k, GLib.Variant(t, v if t == "d" else int(round(v))))

                w.connect("value-changed", on_scale)
            self._add_row(pid, card, label, desc, w)

        # ---------- hand-built sections ----------
        def _btn(self, label: str, cb) -> Gtk.Button:
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            return b

        def _tool_btn(self, label: str, candidates: list[list[str]]) -> Gtk.Button:
            cmd = resolve_first_command(candidates)
            b = Gtk.Button(label=label)
            if cmd is None:
                b.set_sensitive(False)
                b.set_tooltip_text("Alat sistem tidak tersedia di lingkungan desktop ini")
            else:
                b.connect("clicked", lambda _w, c=cmd: spawn(c))
            return b

        def _extra_system(self, page):
            card = self._new_section("system", page, "Kecerahan & Volume")
            br_backend = _brightness_backend()
            if br_backend is not None:
                kind, data = br_backend
                cur_pct = None
                if kind == "gdbus":
                    m = re.search(r"(\d+)", run_cmd(data[:-1] + [f"{data[-1]}.GetPercentage"], timeout=2))
                    cur_pct = int(m.group(1)) if m else None
                elif kind == "brightnessctl":
                    cur_v = run_cmd(["brightnessctl", "get"], timeout=2)
                    max_v = run_cmd(["brightnessctl", "max"], timeout=2)
                    if cur_v.isdigit() and max_v.isdigit() and int(max_v) > 0:
                        cur_pct = max(1, min(100, round(int(cur_v) * 100 / int(max_v))))
                if cur_pct is not None:
                    sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 100, 1)
                    sc.set_size_request(230, -1)
                    sc.set_value(cur_pct)
                    if kind == "gdbus":
                        sc.connect("value-changed", lambda s, d=data: spawn(d[:-1] + [f"{d[-1]}.SetPercentage", str(int(s.get_value()))]))
                    else:
                        sc.connect("value-changed", lambda s: spawn(["brightnessctl", "set", f"{int(s.get_value())}%"]))
                    self._add_row("system", card, "Kecerahan layar", "", sc, "brightness")
            vs = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
            vs.set_size_request(230, -1)
            vs.set_value(parse_pactl_volume(run_cmd(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])))
            vs.connect("value-changed", lambda s: spawn(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{int(s.get_value())}%"]))
            self._add_row("system", card, "Volume keluaran", "", vs, "suara volume sound")
            mute_out = run_cmd(["pactl", "get-sink-mute", "@DEFAULT_SINK@"]).lower()
            ms = Gtk.Switch()
            ms.set_active(any(x in mute_out for x in ("yes", "ya")))
            ms.connect("notify::active", lambda sw, _p: spawn(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if sw.get_active() else "0"]))
            self._add_row("system", card, "Bisukan suara", "", ms, "mute")

            info = collect_system_info()
            card2 = self._new_section("system", page, "Tentang Perangkat")
            for k, lbl in [("host", "Nama perangkat"), ("os", "Sistem operasi"), ("kernel", "Kernel"), ("cpu", "Prosesor"), ("ram", "Memori"), ("gpu", "Grafis"), ("session", "Sesi")]:
                v = Gtk.Label(label=info[k], xalign=1)
                v.set_selectable(True)
                v.set_line_wrap(True)
                v.set_max_width_chars(48)
                self._add_row("system", card2, lbl, "", v, "tentang about")

        def _extra_personal(self, page):
            card = self._new_section("personal", page, "Tema & Mode")
            self._theme_lbl = Gtk.Label(xalign=1)
            self._refresh_theme()
            self._add_row("personal", card, "Status tema", "", self._theme_lbl, "dark light gelap terang")
            box = Gtk.Box(spacing=6)
            for lbl, act in [("Gelap", "dark"), ("Terang", "light"), ("Mode Hemat", "saver-toggle")]:
                box.pack_start(self._btn(lbl, lambda _w, a=act: self._mode(a)), False, False, 0)
            self._add_row("personal", card, "Mode tampilan", "Mode Hemat mematikan blur & animasi", box, "tema theme hemat blur")
            self._add_row("personal", card, "Wallpaper", "Pilih gambar latar desktop", self._btn("Pilih gambar…", self._pick_wallpaper), "background latar")

        def _refresh_theme(self):
            if pathlib.Path(mode_bin).exists():
                lines = dict(ln.split("=", 1) for ln in run_cmd([mode_bin, "status"]).splitlines() if "=" in ln)
                self._theme_lbl.set_text(f"{lines.get('theme', '?')} • hemat: {lines.get('saver_mode', '?')}")
            else:
                self._theme_lbl.set_text("flowmint-mode belum terpasang")

        def _mode(self, action: str):
            if pathlib.Path(mode_bin).exists():
                subprocess.run([mode_bin, action], check=False)
                self._refresh_theme()

        def _image_chooser(self, title: str):
            dlg = Gtk.FileChooserDialog(title=title, transient_for=self, action=Gtk.FileChooserAction.OPEN)
            dlg.add_buttons("Batal", Gtk.ResponseType.CANCEL, "Pilih", Gtk.ResponseType.OK)
            flt = Gtk.FileFilter()
            flt.set_name("Gambar")
            flt.add_pixbuf_formats()
            dlg.add_filter(flt)
            dlg.set_current_folder(str(pathlib.Path.home() / "Pictures"))
            path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
            dlg.destroy()
            return pathlib.Path(path) if path else None

        def _pick_wallpaper(self, _w):
            img = self._image_chooser("Pilih wallpaper")
            st = get_settings(S_BG)
            if img and st:
                st.set_string("picture-uri", img.as_uri())

        # ----- network -----
        def _extra_network(self, page):
            card = self._new_section("network", page, "Wi-Fi")
            sw = Gtk.Switch()
            sw.set_active(run_cmd(["nmcli", "radio", "wifi"]) == "enabled")

            def toggle(s, _p):
                subprocess.run(["nmcli", "radio", "wifi", "on" if s.get_active() else "off"], check=False)
                GLib.timeout_add(1500, self._scan_wifi)

            sw.connect("notify::active", toggle)
            self._add_row("network", card, "Wi-Fi", "", sw, "wifi nirkabel")
            self._net_info = Gtk.Label(xalign=1)
            self._net_info.set_line_wrap(True)
            self._add_row("network", card, "Koneksi aktif & IP", "", self._net_info, "ip alamat")
            self._wifi_card = self._new_section("network", page, "Jaringan Tersedia")
            self._add_row("network", self._wifi_card, "Pindai ulang", "", self._btn("Muat ulang", lambda _w: self._scan_wifi()), "scan")
            self._wifi_rows: list[Gtk.Widget] = []
            adv = self._new_section("network", page, "Lanjutan")
            self._add_row("network", adv, "Editor koneksi", "VPN, Ethernet, IP statis", self._btn("Buka", lambda _w: spawn(["nm-connection-editor"])), "vpn ethernet")
            self._scan_wifi()

        def _scan_wifi(self):
            info = collect_network_info()
            first = info["active"].splitlines()[0] if info["active"] else "-"
            self._net_info.set_text(f"{first} • {info['ip']}")

            def work():
                out = run_cmd(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list"], timeout=10)
                GLib.idle_add(self._fill_wifi, parse_wifi_list(out))

            threading.Thread(target=work, daemon=True).start()
            return False

        def _fill_wifi(self, nets):
            old = set(self._wifi_rows)
            for r in old:
                r.destroy()
            self._wifi_rows.clear()
            self._search_rows = [x for x in self._search_rows if x[1] not in old]
            self._sections = [(p, w, [r for r in rows if r not in old]) for p, w, rows in self._sections]
            for n in nets[:12]:
                label = f"{n['ssid']}" + ("  ✔ terhubung" if n["in_use"] else "")
                desc = f"Sinyal {n['signal']}%" + (" • terkunci" if n["secure"] else " • terbuka")
                btn = self._btn("Putuskan" if n["in_use"] else "Hubungkan", lambda _w, nn=n: self._wifi_action(nn))
                self._wifi_rows.append(self._add_row("network", self._wifi_card, label, desc, btn, "wifi"))
            self._wifi_card.show_all()
            return False

        def _wifi_action(self, n):
            ssid = str(n["ssid"])
            if n["in_use"]:
                threading.Thread(target=lambda: (run_cmd(["nmcli", "connection", "down", ssid], timeout=10), GLib.idle_add(self._scan_wifi)), daemon=True).start()
                return
            args = ["nmcli", "dev", "wifi", "connect", ssid]
            known = ssid in run_cmd(["nmcli", "-t", "-f", "NAME", "connection", "show"]).splitlines()
            if n["secure"] and not known:
                dlg = Gtk.Dialog(title=f"Kata sandi {ssid}", transient_for=self)
                dlg.add_buttons("Batal", Gtk.ResponseType.CANCEL, "Hubungkan", Gtk.ResponseType.OK)
                e = Gtk.Entry()
                e.set_visibility(False)
                e.set_activates_default(True)
                dlg.set_default_response(Gtk.ResponseType.OK)
                dlg.get_content_area().set_border_width(12)
                dlg.get_content_area().add(e)
                dlg.show_all()
                ok = dlg.run() == Gtk.ResponseType.OK
                pw = e.get_text()
                dlg.destroy()
                if not ok or not pw:
                    return
                args += ["password", pw]
            self._net_info.set_text("Menghubungkan…")
            threading.Thread(target=lambda: (run_cmd(args, timeout=30), GLib.idle_add(self._scan_wifi)), daemon=True).start()

        # ----- apps -----
        def _extra_apps(self, page):
            card = self._new_section("apps", page, "Aplikasi Bawaan")
            for label, mimes in DEFAULT_APP_GROUPS:
                apps = [a for a in Gio.AppInfo.get_all_for_type(mimes[0]) if a.should_show()]
                if not apps:
                    continue
                cb = Gtk.ComboBoxText()
                for a in apps:
                    cb.append(a.get_id(), a.get_display_name())
                cur = Gio.AppInfo.get_default_for_type(mimes[0], False)
                if cur and cur.get_id() in [a.get_id() for a in apps]:
                    cb.set_active_id(cur.get_id())

                def on_change(c, ms=mimes, al=apps):
                    sel = next((a for a in al if a.get_id() == c.get_active_id()), None)
                    for mt in (ms if sel else []):
                        try:
                            sel.set_as_default_for_type(mt)
                        except GLib.Error:
                            pass

                cb.connect("changed", on_change)
                self._add_row("apps", card, label, "", cb, "default bawaan mime")
            card2 = self._new_section("apps", page, "Aplikasi Startup")
            for item in list_autostart():
                sw = Gtk.Switch()
                sw.set_active(bool(item["enabled"]))
                sw.connect("notify::active", lambda s, _p, it=item: set_autostart_enabled(it, s.get_active()))
                self._add_row("apps", card2, str(item["name"]), "", sw, "startup autostart mulai")
            card3 = self._new_section("apps", page, "Kelola Aplikasi")
            store_bin = resolve_flow_bin("flowmint-store")
            store_btn = self._btn("Buka", lambda _w, b=store_bin: spawn([b]) if b else None)
            store_btn.set_sensitive(bool(store_bin))
            self._add_row("apps", card3, "ThinkFlow Store", "Pasang & copot aplikasi", store_btn, "store install")

        # ----- time & language -----
        def _extra_time(self, page):
            card = self._new_section("time", page, "Tanggal & Waktu")
            ntp = Gtk.Switch()
            ntp.set_active("yes" in run_cmd(["timedatectl", "show", "-p", "NTP", "--value"]).lower())
            ntp.connect("notify::active", lambda s, _p: spawn(["timedatectl", "set-ntp", "true" if s.get_active() else "false"]))
            self._add_row("time", card, "Atur waktu otomatis (NTP)", "", ntp, "ntp sinkron")
            tz_now = run_cmd(["timedatectl", "show", "-p", "Timezone", "--value"])
            cb = Gtk.ComboBoxText()
            for tz in run_cmd(["timedatectl", "list-timezones"]).splitlines():
                cb.append(tz, tz)
            cb.set_active_id(tz_now)
            cb.connect("changed", lambda c: spawn(["timedatectl", "set-timezone", c.get_active_id()]) if c.get_active_id() not in (None, tz_now) else None)
            self._add_row("time", card, "Zona waktu", "Perlu otorisasi administrator", cb, "timezone")
            card2 = self._new_section("time", page, "Bahasa & Keyboard")
            self._add_row("time", card2, "Bahasa sistem", "Diubah lewat pengaturan bahasa sistem", Gtk.Label(label=os.environ.get("LANG", "?")), "language locale")
            self._add_row("time", card2, "Tata letak keyboard", "Tambah/ubah layout", self._tool_btn("Buka", [["cinnamon-settings", "keyboard"], ["gnome-control-center", "keyboard"], ["xfce4-keyboard-settings"]]), "layout keyboard")
            self._add_row("time", card2, "Paket bahasa", "Pasang dukungan bahasa", self._tool_btn("Buka", [["mintlocale"], ["gnome-control-center", "region"]]), "bahasa language")

        # ----- account -----
        def _extra_account(self, page):
            card = self._new_section("account", page, "Profil")
            self._add_row("account", card, GLib.get_real_name() or GLib.get_user_name(), f"Pengguna: {GLib.get_user_name()} • {pathlib.Path.home()}", None, "pengguna user akun")
            self._add_row("account", card, "Foto profil", "Dipakai di layar kunci (otomatis dibulatkan)", self._btn("Ganti foto…", self._pick_avatar), "avatar foto")
            self._add_row("account", card, "Kata sandi", "Ubah kata sandi akun", self._btn("Ubah", lambda _w: spawn(["x-terminal-emulator", "-e", "passwd"])), "password sandi")
            self._add_row("account", card, "Kelola pengguna", "Tambah/hapus akun lain", self._tool_btn("Buka", [["cinnamon-settings-users"], ["gnome-control-center", "user-accounts"], ["users-admin"]]), "users")

        def _pick_avatar(self, _w):
            src = self._image_chooser("Pilih foto profil")
            if not src:
                return
            home = pathlib.Path.home()
            try:
                shutil.copy2(src, home / ".face.flowmint-orig")
                make_circle_avatar(src, home / ".face")
                self._load_avatar()
            except Exception as exc:
                print(f"Gagal mengganti foto: {exc}", file=sys.stderr)

        # ----- update & about -----
        def _extra_update(self, page):
            card = self._new_section("update", page, "Pembaruan")
            lbl = Gtk.Label(label=check_apt_updates_dry(), xalign=1)
            lbl.set_line_wrap(True)
            lbl.set_max_width_chars(46)
            self._add_row("update", card, "Status paket", "Pembaruan hanya dipasang atas pilihan Anda; tanpa telemetry", lbl, "update upgrade")
            upd_bin = resolve_flow_bin("flowmint-update")
            upd_btn = self._btn("Buka", lambda _w, b=upd_bin: spawn([b]) if b else None)
            upd_btn.set_sensitive(bool(upd_bin))
            self._add_row("update", card, "ThinkFlow Update", "Tinjau & pasang pembaruan", upd_btn, "update")
            card2 = self._new_section("update", page, "Alat Sistem")
            tm_bin = resolve_flow_bin("flowmint-taskmanager")
            tm_btn = self._btn("Buka", lambda _w, b=tm_bin: spawn([b]) if b else None)
            tm_btn.set_sensitive(bool(tm_bin))
            self._add_row("update", card2, "Task Manager", "Ctrl+Shift+Esc", tm_btn, "proses cpu")
            drv_bin = resolve_flow_bin("flowmint-drivers")
            drv_btn = self._btn("Buka", lambda _w, b=drv_bin: spawn([b]) if b else None)
            drv_btn.set_sensitive(bool(drv_bin))
            self._add_row("update", card2, "Driver", "Driver perangkat keras", drv_btn, "driver gpu")
            self._add_row("update", card2, "Resolusi & monitor", "Layar & multi-monitor", self._tool_btn("Buka", [["cinnamon-settings", "display"], ["gnome-control-center", "display"], ["xfce4-display-settings"], ["arandr"]]), "resolusi monitor display")
            card3 = self._new_section("update", page, "Tentang ThinkFlow")
            self._add_row(
                "update", card3, "ThinkFlow", "Lapisan desktop Linux dan rangkaian aplikasi GTK3",
                self._btn("Tentang", self._show_about), "about versi lisensi",
            )

        def _show_about(self, _widget=None):
            dlg = Gtk.AboutDialog(transient_for=self, modal=True)
            dlg.set_program_name("ThinkFlow")
            dlg.set_version(installed_app_version())
            dlg.set_comments("Lapisan desktop dan aplikasi GTK3 untuk distribusi berbasis Debian/Ubuntu.")
            dlg.set_website("https://github.com/ThinkFlow-Desktop/thinkflow-iso")
            dlg.set_website_label("Repositori ThinkFlow")
            dlg.set_license("GPL-3.0-or-later")
            dlg.set_wrap_license(True)
            dlg.set_logo_icon_name("preferences-system")
            dlg.run()
            dlg.destroy()

        # ---------- navigation & search ----------
        def _on_nav_selected(self, _lb, row):
            if row is not None:
                self._stack.set_visible_child_name(row.pid)

        def _on_search(self, entry):
            q = entry.get_text().strip().lower()
            counts: dict[str, int] = {}
            for pid, row, text in self._search_rows:
                vis = (not q) or q in text
                row.set_visible(vis)
                if vis:
                    counts[pid] = counts.get(pid, 0) + 1
            for _pid, wrap, rows in self._sections:
                wrap.set_visible(any(r.get_visible() for r in rows) if rows else True)
            first = None
            for pid, nav_row in self._nav_rows.items():
                match = (not q) or counts.get(pid, 0) > 0 or q in self._page_titles[pid].lower()
                nav_row.set_visible(match)
                if match and first is None:
                    first = nav_row
            cur = self._nav.get_selected_row()
            if first is not None and (cur is None or not cur.get_visible()):
                self._nav.select_row(first)

    win = SettingsWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui(sys.argv[1] if len(sys.argv) > 1 else None))
