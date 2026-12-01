#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F6 Task Manager — Windows 11-inspired layout in pure GTK3 + Cairo."""

from collections import deque
import json
import os
import pathlib
import platform
import pwd
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time

POLICY_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/taskmanager-policies.json"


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


_CLK_TCK = os.sysconf("SC_CLK_TCK") or 100
_PAGE_MIB = (os.sysconf("SC_PAGE_SIZE") or 4096) / 1048576.0
_MAX_CPU_PCT = 100.0 * (os.cpu_count() or 1)
_PROC_PREV_SAMPLES: dict[int, tuple[int, int]] = {}  # pid -> (starttime, ticks)
_PROC_PREV_TIME: float = 0.0
_PROC_CMD_CACHE: dict[tuple[int, int], str] = {}
_UID_NAME_CACHE: dict[int, str] = {}


def _uid_to_name(uid: int) -> str:
    name = _UID_NAME_CACHE.get(uid)
    if name is None:
        try:
            name = pwd.getpwuid(uid).pw_name
        except KeyError:
            name = str(uid)
        _UID_NAME_CACHE[uid] = name
    return name


def list_process_records() -> list[dict]:
    """Return rich process dicts directly from /proc with delta CPU% (no ps subprocess)."""
    global _PROC_PREV_TIME
    now = time.monotonic()
    dt = now - _PROC_PREV_TIME if _PROC_PREV_TIME > 0 else 0.0
    _PROC_PREV_TIME = now

    items: list[dict] = []
    seen_keys: set[tuple[int, int]] = set()
    new_samples: dict[int, tuple[int, int]] = {}

    try:
        entries = list(os.scandir("/proc"))
    except OSError:
        return items

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        pdir = f"/proc/{pid}"
        try:
            st_info = os.stat(pdir)
            with open(f"{pdir}/stat", encoding="utf-8", errors="replace") as fh:
                stat_txt = fh.read()
        except OSError:
            continue

        lp = stat_txt.find("(")
        rp = stat_txt.rfind(")")
        if lp < 0 or rp <= lp:
            continue
        comm = stat_txt[lp + 1 : rp]
        rest = stat_txt[rp + 2 :].split()
        if len(rest) < 22:
            continue

        try:
            stat_ch = rest[0]
            ppid = int(rest[1])
            utime = int(rest[11])
            stime = int(rest[12])
            nice = int(rest[16])
            starttime = int(rest[19])
            rss_pages = int(rest[21])
        except (ValueError, IndexError):
            continue

        total_ticks = utime + stime
        new_samples[pid] = (starttime, total_ticks)
        prev = _PROC_PREV_SAMPLES.get(pid)
        if prev is not None and prev[0] == starttime and dt > 0.05:
            delta_ticks = max(0, total_ticks - prev[1])
            cpu = min(_MAX_CPU_PCT, round((delta_ticks / _CLK_TCK) / dt * 100.0, 1))
        else:
            cpu = 0.0

        cache_key = (pid, starttime)
        seen_keys.add(cache_key)
        args = _PROC_CMD_CACHE.get(cache_key)
        if args is None:
            try:
                with open(f"{pdir}/cmdline", "rb") as cfh:
                    raw_cmd = cfh.read().replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
                args = raw_cmd or comm
            except OSError:
                args = comm
            _PROC_CMD_CACHE[cache_key] = args

        items.append({
            "pid": pid,
            "ppid": ppid,
            "name": comm,
            "cpu": cpu,
            "rss_mib": round(rss_pages * _PAGE_MIB, 1),
            "stat": stat_ch,
            "nice": nice,
            "user": _uid_to_name(st_info.st_uid),
            "args": args,
        })

    _PROC_PREV_SAMPLES.clear()
    _PROC_PREV_SAMPLES.update(new_samples)
    for k in [k for k in _PROC_CMD_CACHE if k not in seen_keys]:
        del _PROC_CMD_CACHE[k]

    items.sort(key=lambda r: r["cpu"], reverse=True)
    return items


def list_processes() -> list[tuple[int, str, float, float, str, str, str]]:
    """Return list of (pid, name, cpu_pct, rss_mib, state, user, cmdline)."""
    return [
        (r["pid"], r["name"], r["cpu"], r["rss_mib"], r["stat"], r["user"], r["args"])
        for r in list_process_records()
    ]


def build_process_tree_rows(records: list[dict]) -> list[tuple[int, str, float, float, str, str, str]]:
    """Order process records as an indented hierarchy for tree display."""
    by_pid = {r["pid"]: r for r in records}
    children: dict[int, list[dict]] = {}
    roots: list[dict] = []
    for r in records:
        if r["ppid"] in by_pid and r["ppid"] != r["pid"]:
            children.setdefault(r["ppid"], []).append(r)
        else:
            roots.append(r)

    ordered: list[tuple[int, str, float, float, str, str, str]] = []

    def walk(node: dict, depth: int) -> None:
        prefix = ("  " * max(0, depth - 1) + "├─ ") if depth > 0 else ""
        ordered.append((
            node["pid"],
            f"{prefix}{node['name']}",
            node["cpu"],
            node["rss_mib"],
            node["stat"],
            node["user"],
            node["args"],
        ))
        for ch in children.get(node["pid"], []):
            walk(ch, depth + 1)

    for rt in roots:
        walk(rt, 0)
    return ordered


def parse_ss_ports(output: str) -> list[tuple[str, str, int, str]]:
    """Parse `ss -tulnp` output into (proto, local_addr, pid, proc_name)."""
    ports: list[tuple[str, str, int, str]] = []
    for line in output.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 5:
            continue
        proto = cols[0]
        local_addr = cols[4]
        rest = " ".join(cols[5:])
        m = re.search(r'"([^"]+)",pid=(\d+)', rest)
        proc_name = m.group(1) if m else "—"
        pid = int(m.group(2)) if m else 0
        ports.append((proto, local_addr, pid, proc_name))
    return ports


def list_open_ports() -> list[tuple[str, str, int, str]]:
    if not shutil.which("ss"):
        return []
    res = subprocess.run(["ss", "-tulnp"], capture_output=True, text=True, check=False)
    return parse_ss_ports(res.stdout)


def read_cpu_temperature() -> float | None:
    """Return highest CPU/package thermal zone temperature in Celsius, or None."""
    temps: list[float] = []
    for z in sorted(pathlib.Path("/sys/class/thermal").glob("thermal_zone*/temp")):
        try:
            val = int(z.read_text(encoding="utf-8").strip())
            if val > 1000:
                temps.append(val / 1000.0)
        except (OSError, ValueError):
            continue
    return max(temps) if temps else None


def load_policies(path: pathlib.Path = POLICY_FILE) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_policies(policies: list[dict], path: pathlib.Path = POLICY_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(policies, indent=2), encoding="utf-8")
    tmp.replace(path)


def set_process_priority(pid: int, nice: int) -> None:
    os.setpriority(os.PRIO_PROCESS, pid, max(-20, min(19, int(nice))))


def set_process_affinity(pid: int, cpus: list[int]) -> None:
    if cpus:
        os.sched_setaffinity(pid, set(cpus))


def toggle_freeze_process(pid: int, freeze: bool) -> None:
    os.kill(pid, signal.SIGSTOP if freeze else signal.SIGCONT)


def evaluate_policies(records: list[dict], policies: list[dict], dry_run: bool = True) -> list[dict]:
    """Evaluate (and optionally enforce) RustWTM-style process policies."""
    decisions: list[dict] = []
    for pol in policies:
        if not pol.get("enabled", True):
            continue
        pattern = str(pol.get("pattern", "")).strip().lower()
        if not pattern:
            continue
        target_nice = pol.get("nice")
        affinity_raw = str(pol.get("affinity", "")).strip()
        cpus = [int(x) for x in affinity_raw.split(",") if x.strip().isdigit()] if affinity_raw else []
        for rec in records:
            if pattern not in rec["name"].lower() and pattern not in rec["args"].lower():
                continue
            pid = rec["pid"]
            actions: list[str] = []
            if target_nice is not None and rec.get("nice") != int(target_nice):
                actions.append(f"nice={int(target_nice)}")
                if not dry_run:
                    try:
                        set_process_priority(pid, int(target_nice))
                    except (PermissionError, ProcessLookupError, OSError):
                        pass
            if cpus:
                actions.append(f"cores={','.join(str(c) for c in cpus)}")
                if not dry_run:
                    try:
                        set_process_affinity(pid, cpus)
                    except (PermissionError, ProcessLookupError, OSError):
                        pass
            if actions:
                decisions.append({
                    "pid": pid,
                    "name": rec["name"],
                    "mode": "dry-run" if dry_run else "applied",
                    "action": ", ".join(actions),
                })
    return decisions


def find_pid_by_x11_click() -> int | None:
    """Wait for user click on an X11 window via xprop and return its _NET_WM_PID."""
    if not shutil.which("xprop"):
        return None
    res = subprocess.run(["xprop", "_NET_WM_PID"], capture_output=True, text=True, check=False)
    m = re.search(r"_NET_WM_PID\(CARDINAL\)\s*=\s*(\d+)", res.stdout)
    return int(m.group(1)) if m else None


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
    import cairo
    import math
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    CSS = b"""
    window.tm-win {
        background-color: #08080B;
        color: #F2F2F5;
    }
    headerbar.tm-header {
        background-color: #0D0D12;
        background-image: none;
        border-bottom: 1px solid rgba(255, 255, 255, 0.06);
        padding: 4px 10px;
    }
    .tm-search {
        border-radius: 999px;
        background-color: rgba(255, 255, 255, 0.06);
        border: 1px solid rgba(255, 255, 255, 0.09);
        padding: 4px 12px;
        color: #F2F2F5;
    }
    .tm-search:focus {
        border-color: rgba(226, 35, 26, 0.75);
    }
    .tm-pill-btn {
        border-radius: 999px;
        padding: 5px 13px;
        border: 1px solid rgba(255, 255, 255, 0.10);
        background-color: rgba(255, 255, 255, 0.05);
        background-image: none;
        color: #F2F2F5;
        box-shadow: none;
    }
    .tm-pill-btn:hover {
        background-color: rgba(255, 255, 255, 0.11);
    }
    .tm-danger-btn {
        border-radius: 999px;
        padding: 5px 14px;
        border: 1px solid rgba(226, 35, 26, 0.55);
        background-color: rgba(226, 35, 26, 0.22);
        background-image: none;
        color: #FFE4E6;
        font-weight: 600;
        box-shadow: none;
    }
    .tm-danger-btn:hover {
        background-color: rgba(226, 35, 26, 0.38);
    }
    .tm-nav {
        background-color: #0B0B10;
        padding: 12px 8px;
        border-right: 1px solid rgba(255, 255, 255, 0.06);
    }
    .tm-nav-btn {
        border-radius: 8px;
        padding: 9px 12px;
        border: 1px solid transparent;
        background-image: none;
        background-color: transparent;
        color: #B4B4BE;
        box-shadow: none;
    }
    .tm-nav-btn:hover {
        background-color: rgba(255, 255, 255, 0.06);
        color: #F2F2F5;
    }
    .tm-nav-active {
        background-color: rgba(226, 35, 26, 0.16);
        border: 1px solid rgba(226, 35, 26, 0.38);
        color: #FFFFFF;
        font-weight: 600;
    }
    .tm-kpi-card {
        border-radius: 10px;
        padding: 10px 14px;
        background-color: rgba(255, 255, 255, 0.035);
        border: 1px solid rgba(255, 255, 255, 0.07);
    }
    .tm-perf-card {
        border-radius: 10px;
        padding: 10px 12px;
        border: 1px solid rgba(255, 255, 255, 0.07);
        background-color: rgba(255, 255, 255, 0.03);
        background-image: none;
        box-shadow: none;
    }
    .tm-perf-card:hover {
        background-color: rgba(255, 255, 255, 0.07);
    }
    .tm-perf-card-active {
        background-color: rgba(226, 35, 26, 0.15);
        border-color: rgba(226, 35, 26, 0.65);
    }
    .tm-summary-bar {
        padding: 12px 16px;
        background-color: transparent;
    }
    treeview.view {
        background-color: #09090D;
        color: #E8E8EE;
    }
    treeview.view:selected {
        background-color: rgba(226, 35, 26, 0.28);
        color: #FFFFFF;
    }
    treeview.view header button {
        background-color: #101016;
        background-image: none;
        border: none;
        border-bottom: 1px solid rgba(255, 255, 255, 0.08);
        padding: 7px 10px;
        color: #9CA3AF;
        font-weight: 600;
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
            self._spike_notes: deque | None = None
            self.set_size_request(62 if mini else 360, 34 if mini else 210)
            self.connect("draw", self._on_draw)
            if not mini:
                self.set_has_tooltip(True)
                self.connect("query-tooltip", self._on_query_tooltip)

        def set_source(self, history: deque, color: tuple[float, float, float], max_val: float = 100.0, spike_notes: deque | None = None):
            self._history = history
            self._color = color
            self._max_val = max_val
            self._spike_notes = spike_notes
            self.queue_draw()

        def _on_query_tooltip(self, _w, x, _y, _kb, tooltip):
            pts = list(self._history)
            alloc = self.get_allocation()
            if len(pts) < 2 or alloc.width <= 0:
                return False
            idx = max(0, min(len(pts) - 1, int(round((x / alloc.width) * (len(pts) - 1)))))
            val = pts[idx]
            note = ""
            if self._spike_notes is not None:
                notes = list(self._spike_notes)
                if idx < len(notes) and notes[idx]:
                    note = f"\nPuncak proses: {notes[idx]}"
            unit = "%" if self._max_val == 100.0 else " KB/s"
            tooltip.set_text(f"Nilai: {val:.1f}{unit}{note}")
            return True

        def _on_draw(self, _widget, cr):
            alloc = self.get_allocation()
            w, h = float(alloc.width), float(alloc.height)
            r, g, b = self._color
            rad = 8.0 if self._mini else 12.0

            def rounded_path() -> None:
                cr.new_sub_path()
                cr.arc(w - rad, rad, rad, -math.pi / 2, 0)
                cr.arc(w - rad, h - rad, rad, 0, math.pi / 2)
                cr.arc(rad, h - rad, rad, math.pi / 2, math.pi)
                cr.arc(rad, rad, rad, math.pi, 3 * math.pi / 2)
                cr.close_path()

            cr.save()
            rounded_path()
            cr.clip()

            # Background
            cr.set_source_rgba(0.06, 0.06, 0.09, 0.85)
            cr.rectangle(0, 0, w, h)
            cr.fill()

            # Subtle dashed gridlines
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.06 if not self._mini else 0.05)
            cr.set_line_width(1.0)
            cr.set_dash([3.0, 4.0])
            steps = 4 if self._mini else 8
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
            cr.set_dash([])

            pts = list(self._history)
            if len(pts) >= 2:
                peak = max(self._max_val, max(pts) * 1.15) if self._max_val <= 0 else self._max_val
                peak = max(peak, 1.0)
                n = len(pts)

                # Smooth vertical gradient fill
                grad = cairo.LinearGradient(0, 0, 0, h)
                grad.add_color_stop_rgba(0.0, r, g, b, 0.36)
                grad.add_color_stop_rgba(1.0, r, g, b, 0.02)
                cr.move_to(0, h)
                last_x, last_y = 0.0, h
                for idx, val in enumerate(pts):
                    x = w * idx / (n - 1)
                    y = h - (min(val, peak) / peak) * (h - 6.0) - 3.0
                    cr.line_to(x, y)
                    last_x, last_y = x, y
                cr.line_to(w, h)
                cr.close_path()
                cr.set_source(grad)
                cr.fill()

                # Stroke curve
                cr.set_source_rgba(r, g, b, 0.95)
                cr.set_line_width(1.6 if self._mini else 2.2)
                for idx, val in enumerate(pts):
                    x = w * idx / (n - 1)
                    y = h - (min(val, peak) / peak) * (h - 6.0) - 3.0
                    if idx == 0:
                        cr.move_to(x, y)
                    else:
                        cr.line_to(x, y)
                cr.stroke()

                if not self._mini:
                    cr.set_source_rgba(r, g, b, 0.25)
                    cr.arc(last_x, last_y, 7.0, 0, 2 * math.pi)
                    cr.fill()
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.95)
                    cr.arc(last_x, last_y, 3.0, 0, 2 * math.pi)
                    cr.fill()

            cr.restore()

            # Rounded border
            cr.set_source_rgba(r, g, b, 0.38 if self._mini else 0.48)
            cr.set_line_width(1.1)
            rounded_path()
            cr.stroke()

    class Win11TaskManager(Gtk.Window):
        def __init__(self):
            super().__init__(title="ThinkFlow Task Manager")
            self.get_style_context().add_class("tm-win")
            self.set_default_size(1100, 700)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("utilities-system-monitor")
            self.connect("map-event", lambda *_: self._ensure_on_monitor())

            self._prev_cpu = read_cpu_times()
            self._prev_disk = read_disk_sectors()
            self._prev_net = read_net_bytes()
            self._prev_time = time.monotonic()
            self._cpu_model = read_cpu_model()

            self._hist_cpu = deque([0.0] * 60, maxlen=60)
            self._hist_ram = deque([0.0] * 60, maxlen=60)
            self._hist_disk = deque([0.0] * 60, maxlen=60)
            self._hist_net = deque([0.0] * 60, maxlen=60)
            self._hist_cpu_top = deque([""] * 60, maxlen=60)
            self._hist_ram_top = deque([""] * 60, maxlen=60)
            self._session_cpu: dict[tuple[int, str], tuple[float, float]] = {}
            self._active_perf = "cpu"
            self._filter_text = ""
            self._tree_mode = False
            self._policies = load_policies()
            self._gov_dry_run = True
            self._gov_log: list[dict] = []

            # HeaderBar (OLED liquid-glass top bar with search + Bidik Jendela + Run + End Task)
            hb = Gtk.HeaderBar()
            hb.get_style_context().add_class("tm-header")
            hb.set_show_close_button(True)
            hb.set_title("ThinkFlow Task Manager")

            self._search = Gtk.SearchEntry()
            self._search.get_style_context().add_class("tm-search")
            self._search.set_placeholder_text("Cari proses atau PID...")
            self._search.set_size_request(280, -1)
            self._search.connect("search-changed", self._on_search_changed)
            hb.set_custom_title(self._search)

            pick_btn = Gtk.Button()
            pick_btn.get_style_context().add_class("tm-pill-btn")
            pick_box = Gtk.Box(spacing=6)
            pick_box.pack_start(Gtk.Image.new_from_icon_name("find-location-symbolic", Gtk.IconSize.MENU), False, False, 0)
            pick_box.pack_start(Gtk.Label(label="Bidik Jendela"), False, False, 0)
            pick_btn.add(pick_box)
            pick_btn.set_tooltip_text("Klik jendela di layar untuk menemukan prosesnya")
            pick_btn.connect("clicked", self._on_pick_window)
            hb.pack_start(pick_btn)

            run_btn = Gtk.Button()
            run_btn.get_style_context().add_class("tm-pill-btn")
            run_box = Gtk.Box(spacing=6)
            run_box.pack_start(Gtk.Image.new_from_icon_name("system-run-symbolic", Gtk.IconSize.MENU), False, False, 0)
            run_box.pack_start(Gtk.Label(label="Jalankan"), False, False, 0)
            run_btn.add(run_box)
            run_btn.set_tooltip_text("Jalankan tugas baru")
            run_btn.connect("clicked", self._on_run_new_task)
            hb.pack_end(run_btn)

            self._end_btn = Gtk.Button()
            self._end_btn.get_style_context().add_class("tm-danger-btn")
            end_box = Gtk.Box(spacing=6)
            end_box.pack_start(Gtk.Image.new_from_icon_name("process-stop-symbolic", Gtk.IconSize.MENU), False, False, 0)
            end_box.pack_start(Gtk.Label(label="Akhiri Tugas"), False, False, 0)
            self._end_btn.add(end_box)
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
                ("ports", "network-workgroup-symbolic", "Port Jaringan"),
                ("governor", "preferences-system-time-symbolic", "Governor"),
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
            self._stack.add_named(self._build_ports_page(), "ports")
            self._stack.add_named(self._build_governor_page(), "governor")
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
            elif page_id == "ports":
                self._refresh_ports()
            elif page_id == "governor":
                self._refresh_governor()
            elif page_id == "processes" and hasattr(self, "_last_rows"):
                self._sync_proc_store(self._last_rows)
            elif page_id == "history" and hasattr(self, "_last_rows"):
                self._refresh_history(self._last_rows)
            elif page_id == "users" and hasattr(self, "_last_rows"):
                self._refresh_users(self._last_rows)
            elif page_id == "performance":
                for mg in self._mini_graphs.values():
                    mg.queue_draw()
                self._main_graph.queue_draw()
                self._update_perf_stats_text()

        def _build_processes_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

            summary = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            summary.get_style_context().add_class("tm-summary-bar")

            def kpi_card(title: str) -> Gtk.Label:
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                card.get_style_context().add_class("tm-kpi-card")
                tl = Gtk.Label(xalign=0)
                tl.set_markup(f"<span size='small' alpha='65%'>{title}</span>")
                vl = Gtk.Label(xalign=0)
                card.pack_start(tl, False, False, 0)
                card.pack_start(vl, False, False, 0)
                summary.pack_start(card, True, True, 0)
                return vl

            self._sum_cpu = kpi_card("CPU TOTAL")
            self._sum_ram = kpi_card("MEMORI TERPAKAI")
            self._sum_cnt = kpi_card("PROSES &amp; SUHU")

            tree_btn = Gtk.ToggleButton(label="Pohon Proses")
            tree_btn.get_style_context().add_class("tm-pill-btn")
            tree_btn.set_valign(Gtk.Align.CENTER)
            tree_btn.set_tooltip_text("Tampilkan hierarki induk-anak proses")
            tree_btn.connect("toggled", lambda w: (setattr(self, "_tree_mode", w.get_active()), self._tick()))
            summary.pack_end(tree_btn, False, False, 0)
            box.pack_start(summary, False, False, 0)

            # Store: pid, name, cpu, rss, stat, user, args
            self._proc_store = Gtk.ListStore(int, str, float, float, str, str, str)
            self._proc_filter = self._proc_store.filter_new()
            self._proc_filter.set_visible_func(self._filter_proc_row)
            self._proc_sort = Gtk.TreeModelSort(model=self._proc_filter)

            self._proc_view = Gtk.TreeView(model=self._proc_sort)
            self._proc_view.connect("button-press-event", self._on_proc_button_press)

            def _fmt_cpu(_col, cell, model, it, _data):
                val = float(model[it][2])
                cell.set_property("text", f"{val:.1f}%")
                cell.set_property("foreground", "#FF6B6B" if val >= 25.0 else ("#FBBF24" if val >= 5.0 else "#D1D5DB"))

            def _fmt_mem(_col, cell, model, it, _data):
                val = float(model[it][3])
                cell.set_property("text", f"{val:.1f} MiB")

            for title, idx, width, fmt in [
                ("Nama Proses", 1, 270, None),
                ("Status", 4, 80, None),
                ("CPU", 2, 95, _fmt_cpu),
                ("Memori", 3, 120, _fmt_mem),
                ("PID", 0, 80, None),
            ]:
                rend = Gtk.CellRendererText(ypad=6, xpad=10)
                col = Gtk.TreeViewColumn(title, rend, text=idx)
                if fmt is not None:
                    col.set_cell_data_func(rend, fmt)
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
            self._detail_view.connect("button-press-event", self._on_proc_button_press)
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
                "cpu": (self._hist_cpu, (0.90, 0.12, 0.18), 100.0, "CPU", self._cpu_model, self._hist_cpu_top),
                "ram": (self._hist_ram, (0.58, 0.35, 0.92), 100.0, "Memori", "RAM Sistem", self._hist_ram_top),
                "disk": (self._hist_disk, (0.18, 0.72, 0.45), 0.0, "Disk", "Aktivitas Baca/Tulis (KB/s)", None),
                "net": (self._hist_net, (0.20, 0.62, 0.96), 0.0, "Jaringan", "Lalu Lintas Kirim/Terima (KB/s)", None),
            }
            hist, col, mx, title, hw, spikes = mapping[key]
            self._perf_title.set_markup(f"<span size='x-large' weight='bold'>{title}</span>")
            self._perf_hw.set_text(hw)
            self._main_graph.set_source(hist, col, mx, spikes)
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
            self._history_store = Gtk.ListStore(int, str, float, float, float)
            view = Gtk.TreeView(model=self._history_store)
            for title, idx, width in [
                ("Nama", 1, 220),
                ("PID", 0, 80),
                ("Waktu CPU sesi (detik)", 2, 170),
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

        def _build_ports_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_border_width(12)
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            top.pack_start(Gtk.Label(label="Port Jaringan Terbuka (TCP/UDP)", xalign=0), True, True, 0)
            btn_ref = Gtk.Button(label="Segarkan")
            btn_ref.connect("clicked", lambda *_: self._refresh_ports())
            top.pack_end(btn_ref, False, False, 0)
            box.pack_start(top, False, False, 0)

            self._ports_store = Gtk.ListStore(str, str, int, str)
            view = Gtk.TreeView(model=self._ports_store)
            for title, idx, width in [("Protokol", 0, 80), ("Alamat & Port Lokal", 1, 260), ("PID", 2, 80), ("Proses", 3, 200)]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_sort_column_id(idx)
                col.set_min_width(width)
                col.set_resizable(True)
                view.append_column(col)
            sw = Gtk.ScrolledWindow()
            sw.add(view)
            box.pack_start(sw, True, True, 0)
            return box

        def _refresh_ports(self) -> None:
            self._ports_store.clear()
            for proto, addr, pid, pname in list_open_ports():
                self._ports_store.append([proto, addr, pid, pname])

        def _build_governor_page(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_border_width(12)

            bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            chk_dry = Gtk.CheckButton(label="Mode Dry-Run (hanya pantau, tidak mengubah proses)")
            chk_dry.set_active(self._gov_dry_run)
            chk_dry.connect("toggled", lambda w: setattr(self, "_gov_dry_run", w.get_active()))
            bar.pack_start(chk_dry, True, True, 0)

            btn_add = Gtk.Button(label="Tambah Aturan")
            btn_add.connect("clicked", lambda *_: self._add_policy_dialog())
            btn_del = Gtk.Button(label="Hapus Aturan")
            btn_del.connect("clicked", lambda *_: self._delete_selected_policy())
            bar.pack_end(btn_del, False, False, 0)
            bar.pack_end(btn_add, False, False, 0)
            box.pack_start(bar, False, False, 0)

            self._pol_store = Gtk.ListStore(bool, str, int, str)
            self._pol_view = Gtk.TreeView(model=self._pol_store)
            rtog = Gtk.CellRendererToggle()
            rtog.connect("toggled", self._on_policy_toggled)
            self._pol_view.append_column(Gtk.TreeViewColumn("Aktif", rtog, active=0))
            for title, idx, w in [("Pola Nama/Perintah", 1, 220), ("Target Nice", 2, 100), ("Core CPU", 3, 120)]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_min_width(w)
                self._pol_view.append_column(col)
            sw1 = Gtk.ScrolledWindow()
            sw1.set_min_content_height(180)
            sw1.add(self._pol_view)
            box.pack_start(sw1, True, True, 0)

            box.pack_start(Gtk.Label(label="Log Keputusan Governor:", xalign=0), False, False, 0)
            self._gov_log_store = Gtk.ListStore(str, str, int, str)
            log_view = Gtk.TreeView(model=self._gov_log_store)
            for title, idx, w in [("Mode", 0, 90), ("Proses", 1, 180), ("PID", 2, 80), ("Tindakan", 3, 240)]:
                log_view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx))
            sw2 = Gtk.ScrolledWindow()
            sw2.set_min_content_height(150)
            sw2.add(log_view)
            box.pack_start(sw2, True, True, 0)
            return box

        def _refresh_governor(self) -> None:
            self._pol_store.clear()
            for pol in self._policies:
                self._pol_store.append([
                    bool(pol.get("enabled", True)),
                    str(pol.get("pattern", "")),
                    int(pol.get("nice", 10)),
                    str(pol.get("affinity", "")),
                ])
            self._gov_log_store.clear()
            for dec in reversed(self._gov_log[-40:]):
                self._gov_log_store.append([dec["mode"], dec["name"], dec["pid"], dec["action"]])

        def _on_policy_toggled(self, _r, path_str: str) -> None:
            idx = int(path_str)
            if 0 <= idx < len(self._policies):
                self._policies[idx]["enabled"] = not self._policies[idx].get("enabled", True)
                save_policies(self._policies)
                self._refresh_governor()

        def _delete_selected_policy(self) -> None:
            model, it = self._pol_view.get_selection().get_selected()
            if it is None:
                return
            idx = model.get_path(it).get_indices()[0]
            if 0 <= idx < len(self._policies):
                self._policies.pop(idx)
                save_policies(self._policies)
                self._refresh_governor()

        def _add_policy_dialog(self, default_pattern: str = "") -> None:
            dlg = Gtk.Dialog(title="Tambah Aturan Governor", transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Simpan", Gtk.ResponseType.OK)
            box = dlg.get_content_area()
            box.set_border_width(12)
            box.set_spacing(8)
            e_pat = Gtk.Entry()
            e_pat.set_text(default_pattern)
            e_pat.set_placeholder_text("contoh: chrome, code, ffmpeg")
            e_nice = Gtk.SpinButton.new_with_range(-20, 19, 1)
            e_nice.set_value(10)
            e_aff = Gtk.Entry()
            e_aff.set_placeholder_text("kosong = semua core, atau mis. 0,1")
            for lbl_t, w in (("Nama / pola proses:", e_pat), ("Prioritas Nice (-20..19):", e_nice), ("Batasi Core CPU:", e_aff)):
                box.pack_start(Gtk.Label(label=lbl_t, xalign=0), False, False, 0)
                box.pack_start(w, False, False, 0)
            dlg.show_all()
            if dlg.run() == Gtk.ResponseType.OK:
                pat = e_pat.get_text().strip()
                if pat:
                    self._policies.append({
                        "enabled": True,
                        "pattern": pat,
                        "nice": int(e_nice.get_value()),
                        "affinity": e_aff.get_text().strip(),
                    })
                    save_policies(self._policies)
                    self._refresh_governor()
            dlg.destroy()

        def _ensure_on_monitor(self) -> None:
            disp = Gdk.Display.get_default()
            win = self.get_window()
            if not disp or not win:
                return
            mon = disp.get_monitor_at_window(win)
            if not mon:
                return
            wa = mon.get_workarea()
            x, y = self.get_position()
            w, h = self.get_size()
            nx = max(wa.x, min(x, wa.x + max(0, wa.width - w)))
            ny = max(wa.y, min(y, wa.y + max(0, wa.height - h)))
            if (nx, ny) != (x, y):
                self.move(nx, ny)

        def _on_pick_window(self, _btn) -> None:
            self.iconify()

            def worker() -> None:
                pid = find_pid_by_x11_click()

                def done() -> bool:
                    self.present()
                    self._ensure_on_monitor()
                    if pid:
                        self._switch_page("processes")
                        self._search.set_text(str(pid))
                    return False

                GLib.idle_add(done)

            threading.Thread(target=worker, daemon=True).start()

        def _on_proc_button_press(self, view: Gtk.TreeView, event: Gdk.EventButton) -> bool:
            if event.button != 3:
                return False
            hit = view.get_path_at_pos(int(event.x), int(event.y))
            if not hit:
                return False
            tp = hit[0]
            sel = view.get_selection()
            sel.select_path(tp)
            model, it = sel.get_selected()
            if it is None:
                return False
            pid, name, stat = int(model[it][0]), str(model[it][1]).lstrip("├─ "), str(model[it][4])

            menu = Gtk.Menu()

            def add_mi(label: str, cb):
                mi = Gtk.MenuItem(label=label)
                mi.connect("activate", lambda *_: cb())
                menu.append(mi)

            add_mi("Akhiri Tugas (SIGTERM)", lambda: self._kill_pid(pid, signal.SIGTERM))
            add_mi("Paksa Hentikan (SIGKILL)", lambda: self._kill_pid(pid, signal.SIGKILL))
            is_stopped = "T" in stat
            add_mi(
                "Lanjutkan Proses (SIGCONT)" if is_stopped else "Bekukan Sementara (SIGSTOP)",
                lambda: self._safe_proc_op(lambda: toggle_freeze_process(pid, not is_stopped)),
            )
            menu.append(Gtk.SeparatorMenuItem())

            prio_mi = Gtk.MenuItem(label="Atur Prioritas (Nice)")
            prio_sub = Gtk.Menu()
            for lbl_p, nv in (("Sangat Tinggi (-10)", -10), ("Tinggi (-5)", -5), ("Normal (0)", 0), ("Rendah (10)", 10), ("Sangat Rendah (19)", 19)):
                pi = Gtk.MenuItem(label=lbl_p)
                pi.connect("activate", lambda _w, v=nv: self._safe_proc_op(lambda: set_process_priority(pid, v)))
                prio_sub.append(pi)
            prio_mi.set_submenu(prio_sub)
            menu.append(prio_mi)

            ncpu = os.cpu_count() or 1
            aff_mi = Gtk.MenuItem(label="Batas Core CPU (Affinity)")
            aff_sub = Gtk.Menu()
            ai_all = Gtk.MenuItem(label=f"Semua Core (0-{ncpu - 1})")
            ai_all.connect("activate", lambda *_: self._safe_proc_op(lambda: set_process_affinity(pid, list(range(ncpu)))))
            aff_sub.append(ai_all)
            if ncpu >= 2:
                ai_half = Gtk.MenuItem(label="Hanya Core 0-1 (Hemat)")
                ai_half.connect("activate", lambda *_: self._safe_proc_op(lambda: set_process_affinity(pid, [0, 1])))
                aff_sub.append(ai_half)
            for c_idx in range(ncpu):
                ci = Gtk.MenuItem(label=f"Hanya Core {c_idx}")
                ci.connect("activate", lambda _w, c=c_idx: self._safe_proc_op(lambda: set_process_affinity(pid, [c])))
                aff_sub.append(ci)
            aff_mi.set_submenu(aff_sub)
            menu.append(aff_mi)

            menu.append(Gtk.SeparatorMenuItem())
            add_mi("Tambah ke Aturan Governor...", lambda: (self._switch_page("governor"), self._add_policy_dialog(name)))
            menu.show_all()
            menu.popup_at_pointer(event)
            return True

        def _safe_proc_op(self, fn) -> None:
            try:
                fn()
                self._tick()
            except (PermissionError, ProcessLookupError, OSError) as err:
                dlg = Gtk.MessageDialog(
                    transient_for=self, flags=0, message_type=Gtk.MessageType.ERROR,
                    buttons=Gtk.ButtonsType.OK, text=f"Gagal mengubah proses: {err}",
                )
                dlg.run()
                dlg.destroy()

        def _kill_pid(self, pid: int, sig: int) -> None:
            self._safe_proc_op(lambda: os.kill(pid, sig))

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
            box.pack_start(Gtk.Label(label="ThinkFlow Task Manager · GTK3 · data proses lokal, tanpa telemetry.", xalign=0), False, False, 0)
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
                self._history_store.append([pid, name, total, cpu, memory])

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
            records = list_process_records()
            rows = build_process_tree_rows(records) if self._tree_mode else [
                (r["pid"], r["name"], r["cpu"], r["rss_mib"], r["stat"], r["user"], r["args"]) for r in records
            ]
            self._last_proc_count = len(rows)
            self._last_cpu_pct = cpu_pct
            self._last_rows = rows
            if records:
                top_cpu = max(records, key=lambda r: r["cpu"])
                top_ram = max(records, key=lambda r: r["rss_mib"])
                self._hist_cpu_top.append(f"{top_cpu['name']} ({top_cpu['cpu']:.1f}%)")
                self._hist_ram_top.append(f"{top_ram['name']} ({top_ram['rss_mib']:.0f} MiB)")
            else:
                self._hist_cpu_top.append("")
                self._hist_ram_top.append("")

            visible_page = self._stack.get_visible_child_name()
            if self._policies:
                decs = evaluate_policies(records, self._policies, dry_run=self._gov_dry_run)
                if decs:
                    self._gov_log.extend(decs)
                    self._gov_log = self._gov_log[-60:]
                    if visible_page == "governor":
                        self._refresh_governor()

            if visible_page == "processes":
                self._sync_proc_store(rows)
            elif visible_page == "history":
                self._refresh_history(rows)
            elif visible_page == "users":
                self._refresh_users(rows)

            # Summary KPI cards & mini cards
            temp = read_cpu_temperature()
            self._last_temp = temp
            temp_s = f"  •  {temp:.0f}°C" if temp is not None else ""
            self._sum_cpu.set_markup(f"<span size='large' weight='bold'>{cpu_pct:.1f}%</span>")
            self._sum_ram.set_markup(
                f"<span size='large' weight='bold'>{mem['mem_used_mib']/1024:.1f} / {mem['mem_total_mib']/1024:.1f} GiB</span> "
                f"<span alpha='70%'>({mem['mem_pct']:.0f}%)</span>"
            )
            self._sum_cnt.set_markup(f"<span size='large' weight='bold'>{len(rows)}</span> <span alpha='75%'>{temp_s}</span>")

            if visible_page == "performance":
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

        def _sync_proc_store(self, rows: list[tuple[int, str, float, float, str, str, str]]) -> None:
            sel = self._proc_view.get_selection()
            selected_pid = None
            model, tree_iter = sel.get_selected()
            if tree_iter is not None:
                selected_pid = model[tree_iter][0]

            if self._tree_mode:
                self._proc_store.clear()
                for r in rows:
                    self._proc_store.append(list(r))
            else:
                row_by_pid = {r[0]: r for r in rows}
                existing_pids: set[int] = set()
                it = self._proc_store.get_iter_first()
                while it is not None:
                    pid = self._proc_store.get_value(it, 0)
                    new_r = row_by_pid.get(pid)
                    if new_r is None:
                        if not self._proc_store.remove(it):
                            it = None
                        continue
                    existing_pids.add(pid)
                    for col_idx, val in enumerate(new_r):
                        if self._proc_store.get_value(it, col_idx) != val:
                            self._proc_store.set_value(it, col_idx, val)
                    it = self._proc_store.iter_next(it)
                for r in rows:
                    if r[0] not in existing_pids:
                        self._proc_store.append(list(r))

            if selected_pid is not None:
                for i, r in enumerate(self._proc_sort):
                    if r[0] == selected_pid:
                        sel.select_path(Gtk.TreePath(i))
                        break

        def _update_perf_stats_text(self):
            mem = getattr(self, "_last_mem", read_memory_info())
            cpu_pct = getattr(self, "_last_cpu_pct", 0.0)
            proc_cnt = getattr(self, "_last_proc_count", 0)
            l1, l5, l15 = os.getloadavg()
            if self._active_perf == "cpu":
                temp = getattr(self, "_last_temp", None)
                if temp is None:
                    temp = read_cpu_temperature()
                temp_txt = f"     <b>Suhu:</b> {temp:.0f}°C" if temp is not None else ""
                self._perf_stats.set_markup(
                    f"<b>Utilisasi:</b> {cpu_pct:.1f}%     <b>Proses:</b> {proc_cnt}     "
                    f"<b>Thread logis:</b> {os.cpu_count() or 1}{temp_txt}\n"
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
