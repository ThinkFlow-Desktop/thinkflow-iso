#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local-only system statistics for the FlowMint Conky widget."""

import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import time


DISK_DEVICE = re.compile(r"^(?:sd[a-z]+|vd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")


def read_cpu_counters(path: pathlib.Path = pathlib.Path("/proc/stat")) -> tuple[int, int]:
    fields = path.read_text(encoding="ascii").splitlines()[0].split()[1:]
    counters = [int(value) for value in fields]
    return sum(counters[3:5]), sum(counters)


def cpu_percent(previous: tuple[int, int] | None, current: tuple[int, int]) -> float:
    if previous is None:
        return 0.0
    idle_delta = max(0, current[0] - previous[0])
    total_delta = max(0, current[1] - previous[1])
    return max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)) if total_delta else 0.0


def read_disk_sectors(path: pathlib.Path = pathlib.Path("/proc/diskstats")) -> tuple[int, int]:
    read_total = write_total = 0
    for line in path.read_text(encoding="ascii").splitlines():
        fields = line.split()
        if len(fields) >= 10 and DISK_DEVICE.fullmatch(fields[2]):
            read_total += int(fields[5])
            write_total += int(fields[9])
    return read_total, write_total


def disk_kib_per_second(
    previous: tuple[int, int, float] | None,
    current: tuple[int, int],
    now: float,
) -> tuple[float, float]:
    if previous is None or now <= previous[2]:
        return 0.0, 0.0
    elapsed = now - previous[2]
    return tuple(max(0, value - old) * 0.5 / elapsed for old, value in zip(previous[:2], current))


def read_battery() -> tuple[str, str]:
    for battery in pathlib.Path("/sys/class/power_supply").glob("*"):
        try:
            if (battery / "type").read_text(encoding="ascii").strip() != "Battery":
                continue
            capacity = (battery / "capacity").read_text(encoding="ascii").strip()
            status = (battery / "status").read_text(encoding="ascii").strip().lower()
            return f"{capacity}%", status
        except OSError:
            continue
    return "N/A", "unknown"


def read_distro() -> str:
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except (OSError, AttributeError):
        return "Linux"


_DESKTOP_CACHE: str | None = None


def read_desktop() -> str:
    global _DESKTOP_CACHE
    if _DESKTOP_CACHE is not None:
        return _DESKTOP_CACHE
    xdg_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").strip()
    if "cinnamon" in xdg_desktop.lower() or (not xdg_desktop and shutil.which("cinnamon")):
        try:
            result = subprocess.run(
                ["cinnamon", "--version"], capture_output=True, text=True, timeout=1, check=False
            )
            if result.returncode == 0 and result.stdout.strip():
                _DESKTOP_CACHE = result.stdout.strip()
                return _DESKTOP_CACHE
        except (OSError, subprocess.TimeoutExpired):
            pass
    _DESKTOP_CACHE = xdg_desktop or "Linux Desktop"
    return _DESKTOP_CACHE


def _read_state(path: pathlib.Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_state(path: pathlib.Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.replace(path)


def collect_stats(
    state_path: pathlib.Path | None = None,
    now: float | None = None,
    proc_stat: pathlib.Path = pathlib.Path("/proc/stat"),
    diskstats: pathlib.Path = pathlib.Path("/proc/diskstats"),
) -> dict[str, object]:
    now = time.monotonic() if now is None else now
    if state_path is None:
        cache_home = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
        state_path = cache_home / "flowmint" / "desktop-stats.json"
    previous = _read_state(state_path)

    cpu_now = read_cpu_counters(proc_stat)
    cpu_old = previous.get("cpu")
    cpu_old = tuple(cpu_old) if isinstance(cpu_old, list) and len(cpu_old) == 2 else None
    cpu = cpu_percent(cpu_old, cpu_now)

    disk_now = read_disk_sectors(diskstats)
    disk_old = previous.get("disk")
    disk_old = (
        (int(disk_old[0]), int(disk_old[1]), float(previous["sample_time"]))
        if isinstance(disk_old, list) and len(disk_old) == 2 and "sample_time" in previous
        else None
    )
    disk_read, disk_write = disk_kib_per_second(disk_old, disk_now, now)
    _write_state(state_path, {"cpu": cpu_now, "disk": disk_now, "sample_time": now})

    memory: dict[str, int] = {}
    for line in pathlib.Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            memory[key] = int(value.split()[0])
    total_mib = memory["MemTotal"] / 1024
    used_mib = max(0, memory["MemTotal"] - memory.get("MemAvailable", 0)) / 1024

    disk = shutil.disk_usage("/")
    battery, charging = read_battery()
    return {
        "user": os.environ.get("USER", pathlib.Path.home().name),
        "cpu": cpu,
        "ram_used_gib": used_mib / 1024,
        "ram_total_gib": total_mib / 1024,
        "disk_read_kib": disk_read,
        "disk_write_kib": disk_write,
        "battery": battery,
        "charging": charging,
        "storage_used_gib": (disk.total - disk.free) / 1024**3,
        "storage_total_gib": disk.total / 1024**3,
        "desktop": read_desktop(),
        "distro": read_distro(),
    }


def format_rows(stats: dict[str, object]) -> str:
    is_id = (os.environ.get("LANGUAGE") or os.environ.get("LANG", "id")).lower().startswith("id")
    cpu = float(stats["cpu"])
    cpu_color = "#E2231A" if cpu > 80 else "#F2F2F2"
    battery = str(stats["battery"])
    battery_color = "#E2231A" if battery.endswith("%") and int(battery[:-1]) < 15 else "#F2F2F2"
    charging_raw = str(stats["charging"]).lower()
    charging_map = {
        "full": "PENUH",
        "charging": "MENGISI",
        "discharging": "BATERAI",
        "not charging": "TIDAK MENGISI",
    }
    charging_txt = charging_map.get(charging_raw, charging_raw.upper()) if is_id else charging_raw.upper()
    rows = [
        ("PENGGUNA" if is_id else "USER", str(stats["user"]), "#F2F2F2"),
        ("CPU", f"{cpu:.1f}%", cpu_color),
        ("RAM", f"{float(stats['ram_used_gib']):.1f}/{float(stats['ram_total_gib']):.1f} GiB", "#F2F2F2"),
        ("DISK", f"R {float(stats['disk_read_kib']):.0f} / W {float(stats['disk_write_kib']):.0f} KiB/s", "#F2F2F2"),
        ("BATERAI" if is_id else "BATTERY", f"{battery} · {charging_txt}", battery_color),
        ("ROOT", f"{float(stats['storage_used_gib']):.1f}/{float(stats['storage_total_gib']):.1f} GiB", "#F2F2F2"),
        ("DESKTOP", str(stats["desktop"]), "#F2F2F2"),
        ("DISTRO", str(stats["distro"]), "#F2F2F2"),
    ]
    return "\n${voffset 3}".join(
        f"${{color #9A9A9E}}| {label:<9}${{color {color}}}{value}${{color}}"
        for label, value, color in rows
    )


if __name__ == "__main__":
    print(format_rows(collect_stats()))
