#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F6 Task Manager — Windows 11-inspired layout in pure GTK3 + Cairo."""

from collections import deque
import os
import pathlib
import platform
import re
import shlex
import signal
import subprocess
import sys
import time


def read_cpu_times() -> tuple[int, int]:
    """Return (idle_ticks, total_ticks) from /proc/stat."""
    with open("/proc/stat", encoding="utf-8") as fh:
        parts = fh.readline().split()[1:]
    nums = [int(x) for x in parts]
    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
    return idle, sum(nums)


def read_cpu_model() -> str:
    p = pathlib.Path("/proc/cpuinfo")
    if p.is_file():
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or "CPU"


def read_memory_info() -> dict[str, float]:
    """Return RAM, Cached, and Swap stats in MiB from /proc/meminfo."""
    raw: dict[str, int] = {}
    with open("/proc/meminfo", encoding="utf-8") as fh:
        for line in fh:
            if ":" in line:
                k, v = line.split(":", 1)
                raw[k.strip()] = int(v.strip().split()[0])
    mem_total = raw.get("MemTotal", 0) / 1024.0
    mem_avail = raw.get("MemAvailable", 0) / 1024.0
    mem_used = max(0.0, mem_total - mem_avail)
    cached = raw.get("Cached", 0) / 1024.0
    swap_total = raw.get("SwapTotal", 0) / 1024.0
    swap_free = raw.get("SwapFree", 0) / 1024.0
    swap_used = max(0.0, swap_total - swap_free)
    return {
        "mem_used_mib": mem_used,
        "mem_avail_mib": mem_avail,
        "mem_total_mib": mem_total,
        "cached_mib": cached,
        "mem_pct": (mem_used / mem_total * 100.0) if mem_total else 0.0,
        "swap_used_mib": swap_used,
        "swap_total_mib": swap_total,
        "swap_pct": (swap_used / swap_total * 100.0) if swap_total else 0.0,
    }


def read_disk_sectors() -> tuple[int, int]:
    """Return total (read_sectors, write_sectors) across physical disks from /proc/diskstats."""
    r_sec = 0
    w_sec = 0
    p = pathlib.Path("/proc/diskstats")
    if not p.is_file():
        return 0, 0
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) < 10:
            continue
        dev = parts[2]
        if dev.startswith(("sd", "nvme", "vd", "mmcblk")) and not any(ch.isdigit() for ch in dev[-1:]):
            r_sec += int(parts[5])
            w_sec += int(parts[9])
    return r_sec, w_sec


def read_net_bytes() -> tuple[int, int]:
    """Return total (rx_bytes, tx_bytes) across non-loopback interfaces from /proc/net/dev."""
    rx = 0
    tx = 0
    p = pathlib.Path("/proc/net/dev")
    if not p.is_file():
        return 0, 0
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines()[2:]:
        if ":" not in line:
            continue
        iface, data = line.split(":", 1)
        if iface.strip() == "lo":
            continue
        cols = data.split()
        if len(cols) >= 9:
            rx += int(cols[0])
            tx += int(cols[8])
    return rx, tx


def read_uptime_text() -> str:
    with open("/proc/uptime", encoding="utf-8") as fh:
        secs = int(float(fh.read().split()[0]))
    days, rem = divmod(secs, 86400)
    hrs, rem = divmod(rem, 3600)
    mins, s = divmod(rem, 60)
    return f"{days}:{hrs:02d}:{mins:02d}:{s:02d}"


def list_processes() -> list[tuple[int, str, float, float, str, str, str]]:
    """Return list of (pid, name, cpu_pct, rss_mib, state, user, cmdline)."""
    res = subprocess.run(
        ["ps", "-eo", "pid=,comm=,%cpu=,rss=,stat=,user=,args=", "--sort=-%cpu"],
        capture_output=True,
        text=True,
        check=False,
    )
    rows = []
    for line in res.stdout.splitlines():
        parts = line.strip().split(None, 6)
        if len(parts) < 6:
            continue
        try:
            pid = int(parts[0])
            name = parts[1]
            cpu = float(parts[2].replace(",", "."))
            rss_mib = round(int(parts[3]) / 1024.0, 1)
            stat = parts[4]
            user = parts[5]
            args = parts[6] if len(parts) > 6 else name
            rows.append((pid, name, cpu, rss_mib, stat, user, args))
        except ValueError:
            continue
    return rows


def read_process_cpu_seconds(pid: int) -> float | None:
    """Read cumulative user+system CPU time for one process from procfs."""
    try:
        fields = pathlib.Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
        ticks = int(fields[11]) + int(fields[12])
        return ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError):
        return None


def track_cpu_usage(history: dict, pid: int, name: str, cpu_seconds: float) -> float:
    key = (pid, name)
    previous, total = history.get(key, (cpu_seconds, 0.0))
    total += max(0.0, cpu_seconds - previous)
    history[key] = (cpu_seconds, total)
    return total


def aggregate_user_processes(rows: list[tuple[int, str, float, float, str, str, str]]) -> list[dict[str, object]]:
    users: dict[str, dict[str, object]] = {}
    for _pid, _name, cpu, memory, _state, user, _command in rows:
        item = users.setdefault(user, {"user": user, "processes": 0, "cpu": 0.0, "memory": 0.0})
        item["processes"] = int(item["processes"]) + 1
        item["cpu"] = float(item["cpu"]) + cpu
        item["memory"] = float(item["memory"]) + memory
    return sorted(users.values(), key=lambda item: str(item["user"]).lower())


def parse_user_services(output: str) -> list[tuple[str, str, str, str]]:
    services = []
    for line in output.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service"):
            services.append((parts[0], parts[2], parts[3], parts[4] if len(parts) > 4 else ""))
    return services


def list_user_services() -> list[tuple[str, str, str, str]]:
    result = subprocess.run(
        ["systemctl", "--user", "list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain"],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Tidak dapat membaca layanan pengguna.")
    return parse_user_services(result.stdout)


def control_user_service(unit: str, action: str) -> None:
    if action not in {"start", "stop", "restart"} or not unit.endswith(".service") or "/" in unit or unit.startswith("-"):
        raise ValueError("Aksi atau nama layanan tidak valid.")
    result = subprocess.run(
        ["systemctl", "--user", action, unit],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Gagal menjalankan {action} pada {unit}.")


def list_startup_apps() -> list[dict[str, object]]:
    """Read autostart .desktop entries (user overrides system)."""
    entries: dict[str, dict[str, object]] = {}
    for base in (pathlib.Path("/etc/xdg/autostart"), pathlib.Path.home() / ".config/autostart"):
        if not base.is_dir():
            continue
        for p in sorted(base.glob("*.desktop")):
            name = p.stem
            exec_cmd = ""
            disabled = False
            try:
                for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("Name="):
                        name = line.split("=", 1)[1].strip()
                    elif line.startswith("Exec="):
                        exec_cmd = line.split("=", 1)[1].strip()
                    elif line.startswith("X-GNOME-Autostart-enabled="):
                        disabled = line.split("=", 1)[1].strip().lower() == "false"
                    elif line.startswith("Hidden=") and line.split("=", 1)[1].strip().lower() == "true":
                        disabled = True
            except OSError:
                continue
            entries[p.name] = {
                "filename": p.name,
                "name": name,
                "exec": exec_cmd,
                "enabled": not disabled,
            }
    return sorted(entries.values(), key=lambda x: str(x["name"]).lower())


def toggle_startup_app(filename: str, enabled: bool) -> pathlib.Path:
    user_dir = pathlib.Path.home() / ".config/autostart"
    user_dir.mkdir(parents=True, exist_ok=True)
    target = user_dir / filename
    if not target.exists():
        sys_file = pathlib.Path("/etc/xdg/autostart") / filename
        if sys_file.is_file():
            target.write_text(sys_file.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8")
        else:
            target.write_text(f"[Desktop Entry]\nType=Application\nName={filename}\n", encoding="utf-8")
    lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
    out = [ln for ln in lines if not ln.startswith(("X-GNOME-Autostart-enabled=", "Hidden="))]
    out.append(f"X-GNOME-Autostart-enabled={'true' if enabled else 'false'}")
    target.write_text("\n".join(out) + "\n", encoding="utf-8")
    return target


def run_gui() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    CSS = b"""
    .tm-nav {
        background-color: rgba(255, 255, 255, 0.03);
        padding: 8px 6px;
    }
    .tm-nav-btn {
        border-radius: 6px;
        padding: 8px 12px;
        border: none;
        background-image: none;
        background-color: transparent;
        box-shadow: none;
    }
    .tm-nav-btn:hover {
        background-color: rgba(255, 255, 255, 0.08);
    }
    .tm-nav-active {
        background-color: rgba(230, 0, 18, 0.20);
        border-left: 3px solid #e60012;
        font-weight: bold;
    }
    .tm-perf-card {
        border-radius: 8px;
        padding: 8px 10px;
        border: 1px solid rgba(255, 255, 255, 0.08);
        background-color: rgba(255, 255, 255, 0.03);
        background-image: none;
        box-shadow: none;
    }
    .tm-perf-card:hover {
        background-color: rgba(255, 255, 255, 0.08);
    }
    .tm-perf-card-active {
        background-color: rgba(230, 0, 18, 0.16);
        border-color: rgba(230, 0, 18, 0.65);
    }
    .tm-summary-bar {
        padding: 8px 14px;
        background-color: rgba(255, 255, 255, 0.03);
    }
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    class AreaGraph(Gtk.DrawingArea):
        """Windows 11-style real-time scrolling area graph with gridlines."""

        def __init__(self, history: deque, color: tuple[float, float, float], max_val: float = 100.0, mini: bool = False):
            super().__init__()
            self._history = history
            self._color = color
            self._max_val = max_val
            self._mini = mini
            self.set_size_request(62 if mini else 360, 34 if mini else 210)
            self.connect("draw", self._on_draw)

        def set_source(self, history: deque, color: tuple[float, float, float], max_val: float = 100.0):
            self._history = history
            self._color = color
            self._max_val = max_val
            self.queue_draw()

        def _on_draw(self, _widget, cr):
            alloc = self.get_allocation()
            w, h = float(alloc.width), float(alloc.height)
            r, g, b = self._color

            # Background
            cr.set_source_rgba(0.08, 0.08, 0.11, 0.55)
            cr.rectangle(0, 0, w, h)
            cr.fill()

            # Gridlines
            cr.set_source_rgba(r, g, b, 0.22 if not self._mini else 0.15)
            cr.set_line_width(1.0)
            steps = 4 if self._mini else 10
            for i in range(1, steps):
                x = w * i / steps
                cr.move_to(x, 0)
                cr.line_to(x, h)
            v_steps = 2 if self._mini else 4
            for i in range(1, v_steps):
                y = h * i / v_steps
                cr.move_to(0, y)
                cr.line_to(w, y)
            cr.stroke()

            # Border
            cr.set_source_rgba(r, g, b, 0.65)
            cr.set_line_width(1.2)
            cr.rectangle(0.5, 0.5, w - 1.0, h - 1.0)
            cr.stroke()

            pts = list(self._history)
            if len(pts) < 2:
                return
            peak = max(self._max_val, max(pts) * 1.15) if self._max_val <= 0 else self._max_val
            peak = max(peak, 1.0)
            n = len(pts)

            # Filled area
            cr.move_to(0, h)
            for idx, val in enumerate(pts):
                x = w * idx / (n - 1)
                y = h - (min(val, peak) / peak) * (h - 2.0) - 1.0
                cr.line_to(x, y)
            cr.line_to(w, h)
            cr.close_path()
            cr.set_source_rgba(r, g, b, 0.24)
            cr.fill()

            # Stroke curve
            cr.set_source_rgba(r, g, b, 0.95)
            cr.set_line_width(1.5 if self._mini else 2.0)
            for idx, val in enumerate(pts):
                x = w * idx / (n - 1)
                y = h - (min(val, peak) / peak) * (h - 2.0) - 1.0
                if idx == 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
            cr.stroke()

    class Win11TaskManager(Gtk.Window):
        def __init__(self):
            super().__init__(title="Task Manager")
            self.set_default_size(1060, 680)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("utilities-system-monitor")

            self._prev_cpu = read_cpu_times()
            self._prev_disk = read_disk_sectors()
            self._prev_net = read_net_bytes()
            self._prev_time = time.monotonic()
            self._cpu_model = read_cpu_model()

            self._hist_cpu = deque([0.0] * 60, maxlen=60)
            self._hist_ram = deque([0.0] * 60, maxlen=60)
            self._hist_disk = deque([0.0] * 60, maxlen=60)
            self._hist_net = deque([0.0] * 60, maxlen=60)
            self._session_cpu: dict[tuple[int, str], tuple[float, float]] = {}
            self._active_perf = "cpu"
            self._filter_text = ""

            # HeaderBar (Windows 11 top bar with centered search + Run New Task + End Task)
            hb = Gtk.HeaderBar()
            hb.set_show_close_button(True)
            hb.set_title("Task Manager")

            self._search = Gtk.SearchEntry()
            self._search.set_placeholder_text("Cari proses atau PID...")
            self._search.set_size_request(290, -1)
            self._search.connect("search-changed", self._on_search_changed)
            hb.set_custom_title(self._search)

            run_btn = Gtk.Button(label="Jalankan tugas baru")
            run_btn.connect("clicked", self._on_run_new_task)
            hb.pack_end(run_btn)

            self._end_btn = Gtk.Button(label="Akhiri tugas")
            self._end_btn.get_style_context().add_class("destructive-action")
            self._end_btn.connect("clicked", self._on_end_process)
            hb.pack_end(self._end_btn)

            self.set_titlebar(hb)

            # Main body: Left Windows 11 Nav Rail + Right Content Stack
            body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            self.add(body)

            self._stack = Gtk.Stack()
            self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self._stack.set_transition_duration(100)

            nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            nav.get_style_context().add_class("tm-nav")
            nav.set_size_request(176, -1)
            self._nav_buttons: dict[str, Gtk.Button] = {}
            for page_id, icon_name, label in [
                ("processes", "view-list-symbolic", "Proses"),
                ("performance", "utilities-system-monitor-symbolic", "Performa"),
                ("history", "view-paged-symbolic", "Riwayat aplikasi"),
                ("startup", "system-run-symbolic", "Aplikasi startup"),
                ("users", "system-users-symbolic", "Pengguna"),
                ("details", "text-x-generic-symbolic", "Detail"),
                ("services", "emblem-system-symbolic", "Layanan"),
                ("settings", "preferences-system-symbolic", "Pengaturan"),
            ]:
                btn = Gtk.Button()
                btn.get_style_context().add_class("tm-nav-btn")
                btn.set_tooltip_text(label)
                row = Gtk.Box(spacing=10)
                row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
                row.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
                btn.add(row)
                btn.connect("clicked", lambda _w, pid=page_id: self._switch_page(pid))
                nav.pack_start(btn, False, False, 0)
                self._nav_buttons[page_id] = btn

            body.pack_start(nav, False, False, 0)
            body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
            body.pack_start(self._stack, True, True, 0)

            self._stack.add_named(self._build_processes_page(), "processes")
            self._stack.add_named(self._build_performance_page(), "performance")
            self._stack.add_named(self._build_history_page(), "history")
            self._stack.add_named(self._build_startup_page(), "startup")
            self._stack.add_named(self._build_users_page(), "users")
            self._stack.add_named(self._build_details_page(), "details")
            self._stack.add_named(self._build_services_page(), "services")
            self._stack.add_named(self._build_settings_page(), "settings")

            self._switch_page("processes")
            self._tick()
            self._timer_id = GLib.timeout_add(2000, self._tick)

        def _switch_page(self, page_id: str):
            self._stack.set_visible_child_name(page_id)
            self._end_btn.set_sensitive(page_id in {"processes", "history", "details"})
            for pid, btn in self._nav_buttons.items():
                ctx = btn.get_style_context()
                if pid == page_id:
                    ctx.add_class("tm-nav-active")
                else:
                    ctx.remove_class("tm-nav-active")
            if page_id == "services":
                self._refresh_services()

        def _build_processes_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

            summary = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
            summary.get_style_context().add_class("tm-summary-bar")
            self._sum_cpu = Gtk.Label(xalign=0)
            self._sum_ram = Gtk.Label(xalign=0)
            self._sum_cnt = Gtk.Label(xalign=0)
            for lbl in (self._sum_cpu, self._sum_ram, self._sum_cnt):
                summary.pack_start(lbl, False, False, 0)
            box.pack_start(summary, False, False, 0)
            box.pack_start(Gtk.Separator(), False, False, 0)

            # Store: pid, name, cpu, rss, stat, user, args
            self._proc_store = Gtk.ListStore(int, str, float, float, str, str, str)
            self._proc_filter = self._proc_store.filter_new()
            self._proc_filter.set_visible_func(self._filter_proc_row)
            self._proc_sort = Gtk.TreeModelSort(model=self._proc_filter)

            self._proc_view = Gtk.TreeView(model=self._proc_sort)
            for title, idx, width in [
                ("Nama", 1, 250),
                ("Status", 4, 80),
                ("CPU (%)", 2, 95),
                ("Memori (MiB)", 3, 120),
                ("PID", 0, 80),
            ]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_sort_column_id(idx)
                col.set_min_width(width)
                col.set_resizable(True)
                self._proc_view.append_column(col)

            scroll = Gtk.ScrolledWindow()
            scroll.add(self._proc_view)
            box.pack_start(scroll, True, True, 0)
            return box

        def _build_details_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self._detail_view = Gtk.TreeView(model=self._proc_sort)
            for title, idx, width in [
                ("PID", 0, 70),
                ("Nama", 1, 160),
                ("Pengguna", 5, 95),
                ("CPU (%)", 2, 80),
                ("Memori (MiB)", 3, 105),
                ("Perintah Lengkap", 6, 260),
            ]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_sort_column_id(idx)
                col.set_min_width(width)
                col.set_resizable(True)
                self._detail_view.append_column(col)
            scroll = Gtk.ScrolledWindow()
            scroll.add(self._detail_view)
            box.pack_start(scroll, True, True, 0)
            return box

        def _build_performance_page(self) -> Gtk.Box:
            split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)

            # Left resource cards with mini sparklines
            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            left.set_border_width(12)
            left.set_size_request(215, -1)

            self._perf_cards: dict[str, Gtk.Button] = {}
            self._mini_graphs: dict[str, AreaGraph] = {}
            self._card_sub: dict[str, Gtk.Label] = {}

            specs = [
                ("cpu", "CPU", self._hist_cpu, (0.90, 0.12, 0.18), 100.0),
                ("ram", "Memori", self._hist_ram, (0.58, 0.35, 0.92), 100.0),
                ("disk", "Disk", self._hist_disk, (0.18, 0.72, 0.45), 0.0),
                ("net", "Jaringan", self._hist_net, (0.20, 0.62, 0.96), 0.0),
            ]
            for key, title, hist, col, mx in specs:
                btn = Gtk.Button()
                btn.get_style_context().add_class("tm-perf-card")
                row = Gtk.Box(spacing=10)
                mg = AreaGraph(hist, col, mx, mini=True)
                row.pack_start(mg, False, False, 0)
                tcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                tlbl = Gtk.Label(xalign=0)
                tlbl.set_markup(f"<b>{title}</b>")
                slbl = Gtk.Label(label="...", xalign=0)
                tcol.pack_start(tlbl, False, False, 0)
                tcol.pack_start(slbl, False, False, 0)
                row.pack_start(tcol, True, True, 0)
                btn.add(row)
                btn.connect("clicked", lambda _w, k=key: self._select_perf(k))
                left.pack_start(btn, False, False, 0)
                self._perf_cards[key] = btn
                self._mini_graphs[key] = mg
                self._card_sub[key] = slbl

            split.pack_start(left, False, False, 0)
            split.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

            # Right main graph + stats grid
            right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            right.set_border_width(18)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self._perf_title = Gtk.Label(xalign=0)
            self._perf_hw = Gtk.Label(xalign=1)
            hdr.pack_start(self._perf_title, False, False, 0)
            hdr.pack_end(self._perf_hw, True, True, 0)
            right.pack_start(hdr, False, False, 0)

            self._main_graph = AreaGraph(self._hist_cpu, (0.90, 0.12, 0.18), 100.0, mini=False)
            right.pack_start(self._main_graph, True, True, 0)

            self._perf_stats = Gtk.Label(xalign=0)
            self._perf_stats.set_line_wrap(True)
            right.pack_start(self._perf_stats, False, False, 4)

            split.pack_start(right, True, True, 0)
            self._select_perf("cpu")
            return split

        def _select_perf(self, key: str):
            self._active_perf = key
            for k, btn in self._perf_cards.items():
                ctx = btn.get_style_context()
                if k == key:
                    ctx.add_class("tm-perf-card-active")
                else:
                    ctx.remove_class("tm-perf-card-active")
            mapping = {
                "cpu": (self._hist_cpu, (0.90, 0.12, 0.18), 100.0, "CPU", self._cpu_model),
                "ram": (self._hist_ram, (0.58, 0.35, 0.92), 100.0, "Memori", "RAM Sistem"),
                "disk": (self._hist_disk, (0.18, 0.72, 0.45), 0.0, "Disk", "Aktivitas Baca/Tulis (KB/s)"),
                "net": (self._hist_net, (0.20, 0.62, 0.96), 0.0, "Jaringan", "Lalu Lintas Kirim/Terima (KB/s)"),
            }
            hist, col, mx, title, hw = mapping[key]
            self._perf_title.set_markup(f"<span size='x-large' weight='bold'>{title}</span>")
            self._perf_hw.set_text(hw)
            self._main_graph.set_source(hist, col, mx)
            self._update_perf_stats_text()

        def _build_startup_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_border_width(12)
            self._startup_store = Gtk.ListStore(bool, str, str, str)
            view = Gtk.TreeView(model=self._startup_store)
            tr = Gtk.CellRendererToggle()
            tr.connect("toggled", self._on_startup_toggled)
            view.append_column(Gtk.TreeViewColumn("Aktif", tr, active=0))
            view.append_column(Gtk.TreeViewColumn("Nama Aplikasi", Gtk.CellRendererText(), text=1))
            view.append_column(Gtk.TreeViewColumn("Perintah", Gtk.CellRendererText(), text=2))
            scroll = Gtk.ScrolledWindow()
            scroll.add(view)
            box.pack_start(scroll, True, True, 0)
            for item in list_startup_apps():
                self._startup_store.append([
                    bool(item["enabled"]), str(item["name"]), str(item["exec"]), str(item["filename"])
                ])
            return box

        def _build_history_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_border_width(12)
            toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            toolbar.pack_start(Gtk.Label(label="Penggunaan CPU sejak Task Manager dibuka", xalign=0), True, True, 0)
            reset = Gtk.Button(label="Reset riwayat")
            reset.connect("clicked", self._on_reset_history)
            toolbar.pack_end(reset, False, False, 0)
            box.pack_start(toolbar, False, False, 0)
            self._history_store = Gtk.ListStore(int, str, str, float, float)
            view = Gtk.TreeView(model=self._history_store)
            for title, idx, width in [
                ("Nama", 1, 220),
                ("PID", 0, 80),
                ("Waktu CPU (sesi)", 2, 150),
                ("CPU (%)", 3, 100),
                ("Memori (MiB)", 4, 130),
            ]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_sort_column_id(idx)
                col.set_min_width(width)
                col.set_resizable(True)
                view.append_column(col)
            self._history_view = view
            scroll = Gtk.ScrolledWindow()
            scroll.add(view)
            box.pack_start(scroll, True, True, 0)
            box.pack_start(Gtk.Label(label="Riwayat hanya tersimpan di memori dan hilang saat aplikasi ditutup.", xalign=0), False, False, 0)
            return box

        def _build_users_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self._users_store = Gtk.ListStore(str, int, float, float)
            view = Gtk.TreeView(model=self._users_store)
            for title, idx, width in [
                ("Pengguna", 0, 180),
                ("Proses", 1, 100),
                ("CPU (%)", 2, 100),
                ("Memori (MiB)", 3, 130),
            ]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_sort_column_id(idx)
                col.set_min_width(width)
                col.set_resizable(True)
                view.append_column(col)
            scroll = Gtk.ScrolledWindow()
            scroll.add(view)
            box.pack_start(scroll, True, True, 0)
            return box

        def _build_services_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_border_width(12)
            self._service_store = Gtk.ListStore(str, str, str, str)
            view = Gtk.TreeView(model=self._service_store)
            for title, idx, width in [
                ("Layanan pengguna", 0, 250),
                ("Aktif", 1, 90),
                ("Status", 2, 100),
                ("Keterangan", 3, 350),
            ]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_sort_column_id(idx)
                col.set_min_width(width)
                col.set_resizable(True)
                view.append_column(col)
            self._service_view = view
            scroll = Gtk.ScrolledWindow()
            scroll.add(view)
            box.pack_start(scroll, True, True, 0)

            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            for label, action in [("Mulai", "start"), ("Hentikan", "stop"), ("Mulai ulang", "restart")]:
                button = Gtk.Button(label=label)
                button.connect("clicked", self._on_service_action, action)
                actions.pack_start(button, False, False, 0)
            self._service_status = Gtk.Label(xalign=0)
            actions.pack_start(self._service_status, True, True, 8)
            box.pack_start(actions, False, False, 0)
            box.pack_start(Gtk.Label(label="Hanya layanan systemd milik pengguna yang dapat dikelola di sini.", xalign=0), False, False, 0)
            return box

        def _build_settings_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            box.set_border_width(20)
            box.pack_start(Gtk.Label(label="Pengaturan Task Manager", xalign=0), False, False, 0)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.pack_start(Gtk.Label(label="Kecepatan pembaruan real-time", xalign=0), True, True, 0)
            self._refresh_rate = Gtk.ComboBoxText()
            for value, label in [
                ("1000", "Tinggi (1 detik)"),
                ("2000", "Normal (2 detik)"),
                ("5000", "Rendah (5 detik)"),
                ("0", "Dijeda"),
            ]:
                self._refresh_rate.append(value, label)
            self._refresh_rate.set_active_id("2000")
            self._refresh_rate.connect("changed", self._on_refresh_rate_changed)
            row.pack_start(self._refresh_rate, False, False, 0)
            box.pack_start(row, False, False, 0)

            keep_above = Gtk.CheckButton(label="Selalu di atas")
            keep_above.connect("toggled", lambda button: self.set_keep_above(button.get_active()))
            box.pack_start(keep_above, False, False, 0)
            box.pack_start(Gtk.Label(label="FlowMint Task Manager · GTK3 · data proses lokal, tanpa telemetry.", xalign=0), False, False, 0)
            return box

        def _refresh_services(self):
            try:
                services = list_user_services()
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                self._service_status.set_text(f"Gagal memuat layanan: {exc}")
                return
            self._service_store.clear()
            for unit, active, sub, description in services:
                self._service_store.append([unit, active, sub, description])
            self._service_status.set_text(f"{len(services)} layanan pengguna")

        def _on_service_action(self, _button, action: str):
            model, tree_iter = self._service_view.get_selection().get_selected()
            if tree_iter is None:
                self._service_status.set_text("Pilih layanan terlebih dahulu.")
                return
            unit = str(model[tree_iter][0])
            action_label = {"start": "Mulai", "stop": "Hentikan", "restart": "Mulai ulang"}[action]
            dialog = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.YES_NO,
                text=f"{action_label} layanan pengguna {unit}?",
            )
            response = dialog.run()
            dialog.destroy()
            if response != Gtk.ResponseType.YES:
                return
            try:
                control_user_service(unit, action)
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
                self._service_status.set_text(f"Gagal: {exc}")
                return
            self._refresh_services()

        def _on_reset_history(self, _button):
            self._session_cpu.clear()
            self._refresh_history([])

        def _on_refresh_rate_changed(self, combo):
            if self._timer_id:
                GLib.source_remove(self._timer_id)
            interval = int(combo.get_active_id() or "2000")
            self._timer_id = GLib.timeout_add(interval, self._tick) if interval else 0
            if interval:
                self._tick()

        def _on_startup_toggled(self, _widget, path):
            row = self._startup_store[path]
            new_state = not row[0]
            toggle_startup_app(row[3], new_state)
            row[0] = new_state

        def _on_search_changed(self, entry):
            self._filter_text = entry.get_text().strip().lower()
            self._proc_filter.refilter()

        def _filter_proc_row(self, model, tree_iter, _data):
            if not self._filter_text:
                return True
            return (
                self._filter_text in str(model[tree_iter][0])
                or self._filter_text in str(model[tree_iter][1]).lower()
            )

        def _refresh_history(self, rows):
            entries = []
            for pid, name, cpu, memory, _state, _user, _command in rows:
                if self._filter_text and self._filter_text not in name.lower() and self._filter_text not in str(pid):
                    continue
                cpu_seconds = read_process_cpu_seconds(pid)
                if cpu_seconds is None:
                    continue
                total = track_cpu_usage(self._session_cpu, pid, name, cpu_seconds)
                entries.append((pid, name, total, cpu, memory))
            self._history_store.clear()
            for pid, name, total, cpu, memory in sorted(entries, key=lambda item: item[2], reverse=True):
                self._history_store.append([pid, name, f"{total:.1f} s", cpu, memory])

        def _refresh_users(self, rows):
            self._users_store.clear()
            for item in aggregate_user_processes(rows):
                self._users_store.append([
                    item["user"], item["processes"], item["cpu"], item["memory"]
                ])

        def _tick(self):
            now = time.monotonic()
            dt = max(0.2, now - self._prev_time)
            self._prev_time = now

            # CPU
            ci, ct = read_cpu_times()
            pi, pt = self._prev_cpu
            cpu_pct = max(0.0, min(100.0, (1.0 - max(0, ci - pi) / max(1, ct - pt)) * 100.0))
            self._prev_cpu = (ci, ct)
            self._hist_cpu.append(cpu_pct)

            # RAM
            mem = read_memory_info()
            self._last_mem = mem
            self._hist_ram.append(mem["mem_pct"])

            # Disk KB/s (512B per sector)
            dr, dw = read_disk_sectors()
            pdr, pdw = self._prev_disk
            self._disk_r_kbs = max(0, dr - pdr) * 0.5 / dt
            self._disk_w_kbs = max(0, dw - pdw) * 0.5 / dt
            self._prev_disk = (dr, dw)
            self._hist_disk.append(self._disk_r_kbs + self._disk_w_kbs)

            # Net KB/s
            nr, nt = read_net_bytes()
            pnr, pnt = self._prev_net
            self._net_rx_kbs = max(0, nr - pnr) / 1024.0 / dt
            self._net_tx_kbs = max(0, nt - pnt) / 1024.0 / dt
            self._prev_net = (nr, nt)
            self._hist_net.append(self._net_rx_kbs + self._net_tx_kbs)

            # Processes
            rows = list_processes()
            self._last_proc_count = len(rows)
            self._last_cpu_pct = cpu_pct
            self._refresh_history(rows)
            self._refresh_users(rows)

            sel = self._proc_view.get_selection()
            selected_pid = None
            model, tree_iter = sel.get_selected()
            if tree_iter is not None:
                selected_pid = model[tree_iter][0]
            self._proc_store.clear()
            for r in rows:
                self._proc_store.append(list(r))
            if selected_pid is not None:
                for i, r in enumerate(self._proc_sort):
                    if r[0] == selected_pid:
                        sel.select_path(Gtk.TreePath(i))
                        break

            # Summary bar & mini cards
            self._sum_cpu.set_markup(f"<b>CPU:</b> {cpu_pct:.1f}%")
            self._sum_ram.set_markup(
                f"<b>Memori:</b> {mem['mem_used_mib']/1024:.1f} / {mem['mem_total_mib']/1024:.1f} GiB ({mem['mem_pct']:.0f}%)"
            )
            self._sum_cnt.set_markup(f"<b>Proses:</b> {len(rows)}")

            self._card_sub["cpu"].set_text(f"{cpu_pct:.0f}%  •  {os.cpu_count() or 1} thread")
            self._card_sub["ram"].set_text(
                f"{mem['mem_used_mib']/1024:.1f}/{mem['mem_total_mib']/1024:.1f} GiB ({mem['mem_pct']:.0f}%)"
            )
            self._card_sub["disk"].set_text(f"{self._disk_r_kbs + self._disk_w_kbs:.0f} KB/s")
            self._card_sub["net"].set_text(f"{self._net_rx_kbs + self._net_tx_kbs:.0f} KB/s")

            for mg in self._mini_graphs.values():
                mg.queue_draw()
            self._main_graph.queue_draw()
            self._update_perf_stats_text()
            return True

        def _update_perf_stats_text(self):
            mem = getattr(self, "_last_mem", read_memory_info())
            cpu_pct = getattr(self, "_last_cpu_pct", 0.0)
            proc_cnt = getattr(self, "_last_proc_count", 0)
            l1, l5, l15 = os.getloadavg()
            if self._active_perf == "cpu":
                self._perf_stats.set_markup(
                    f"<b>Utilisasi:</b> {cpu_pct:.1f}%     <b>Proses:</b> {proc_cnt}     "
                    f"<b>Thread logis:</b> {os.cpu_count() or 1}\n"
                    f"<b>Uptime:</b> {read_uptime_text()}     <b>Load average:</b> {l1:.2f}, {l5:.2f}, {l15:.2f}"
                )
            elif self._active_perf == "ram":
                self._perf_stats.set_markup(
                    f"<b>Digunakan:</b> {mem['mem_used_mib']/1024:.2f} GiB     "
                    f"<b>Tersedia:</b> {mem['mem_avail_mib']/1024:.2f} GiB     "
                    f"<b>Cached:</b> {mem['cached_mib']/1024:.2f} GiB\n"
                    f"<b>Swap:</b> {mem['swap_used_mib']:.0f} / {mem['swap_total_mib']:.0f} MiB ({mem['swap_pct']:.1f}%)"
                )
            elif self._active_perf == "disk":
                self._perf_stats.set_markup(
                    f"<b>Kecepatan Baca:</b> {getattr(self, '_disk_r_kbs', 0.0):.1f} KB/s     "
                    f"<b>Kecepatan Tulis:</b> {getattr(self, '_disk_w_kbs', 0.0):.1f} KB/s"
                )
            else:
                self._perf_stats.set_markup(
                    f"<b>Terima (Download):</b> {getattr(self, '_net_rx_kbs', 0.0):.1f} KB/s     "
                    f"<b>Kirim (Upload):</b> {getattr(self, '_net_tx_kbs', 0.0):.1f} KB/s"
                )

        def _on_run_new_task(self, _btn):
            dlg = Gtk.Dialog(title="Jalankan Tugas Baru", transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Jalankan", Gtk.ResponseType.OK)
            box = dlg.get_content_area()
            box.set_border_width(12)
            box.set_spacing(8)
            box.add(Gtk.Label(label="Masukkan perintah aplikasi yang ingin dijalankan:", xalign=0))
            entry = Gtk.Entry()
            entry.set_placeholder_text("contoh: flowmint-files, gnome-terminal, firefox")
            entry.set_activates_default(True)
            dlg.set_default_response(Gtk.ResponseType.OK)
            box.add(entry)
            dlg.show_all()
            if dlg.run() == Gtk.ResponseType.OK:
                cmd = entry.get_text().strip()
                if cmd:
                    try:
                        args = shlex.split(cmd)
                        if args:
                            subprocess.Popen(args, start_new_session=True)
                    except (OSError, ValueError) as exc:
                        error = Gtk.MessageDialog(
                            transient_for=self,
                            flags=0,
                            message_type=Gtk.MessageType.ERROR,
                            buttons=Gtk.ButtonsType.OK,
                            text=f"Tugas tidak dapat dijalankan: {exc}",
                        )
                        error.run()
                        error.destroy()
            dlg.destroy()

        def _on_end_process(self, _btn):
            page_id = self._stack.get_visible_child_name()
            view = {
                "processes": self._proc_view,
                "history": self._history_view,
                "details": self._detail_view,
            }.get(page_id)
            if view is None:
                return
            model, tree_iter = view.get_selection().get_selected()
            if tree_iter is None:
                return
            pid, name = int(model[tree_iter][0]), str(model[tree_iter][1])
            dlg = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.YES_NO,
                text=f"Akhiri tugas '{name}' (PID {pid})?",
            )
            dlg.format_secondary_text("Data yang belum disimpan pada aplikasi tersebut bisa hilang.")
            resp = dlg.run()
            dlg.destroy()
            if resp == Gtk.ResponseType.YES:
                try:
                    os.kill(pid, signal.SIGTERM)
                except PermissionError:
                    err = Gtk.MessageDialog(
                        transient_for=self, flags=0, message_type=Gtk.MessageType.ERROR,
                        buttons=Gtk.ButtonsType.OK, text=f"Tidak punya izin mengakhiri PID {pid} ({name}).",
                    )
                    err.run()
                    err.destroy()
                except ProcessLookupError:
                    pass

    win = Win11TaskManager()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui())
