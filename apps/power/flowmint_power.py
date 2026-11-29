#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint Power Management — TLP controller, battery health analyzer & live power monitor."""

from collections import deque
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

PROFILES = ("full", "balance", "super_eco")
CONFIG_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/power.json"
LYRICS_CONFIG = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/lyrics.json"
ECO_BIN = pathlib.Path.home() / ".local/bin/flowmint-eco"
VIZ_BIN = pathlib.Path.home() / ".local/bin/flowmint-viz"
ICON_PATH = pathlib.Path.home() / ".local/share/icons/hicolor/scalable/apps/flowmint-power.svg"

PROFILE_META: dict[str, dict[str, str]] = {
    "full": {
        "title": "Performa",
        "short": "Maksimal (khusus AC)",
    },
    "balance": {
        "title": "Seimbang",
        "short": "Seimbang (AC & baterai)",
    },
    "super_eco": {
        "title": "Super Hemat",
        "short": "Hemat maksimal · Lirik & Visualizer hidup",
    },
}

_APP_NAME_MAP: dict[str, str] = {
    "brave": "Brave",
    "chrome": "Google Chrome",
    "chromium": "Chromium",
    "firefox": "Mozilla Firefox",
    "firefox-esr": "Mozilla Firefox",
    "antigravity": "Antigravity",
    "code": "VS Code",
    "cinnamon": "Cinnamon Desktop",
    "nemo": "Nemo",
    "nemo-desktop": "Nemo Desktop",
    "nautilus": "Files (GNOME)",
    "thunar": "Thunar",
    "dolphin": "Dolphin",
    "pcmanfm": "PCManFM",
    "flowmint-files": "ThinkFlow Files",
    "flowmint-power": "ThinkFlow Power",
    "flowmint-viz": "ThinkFlow Visualizer",
    "flowmint-lyrics": "ThinkFlow Lirik",
    "thinkflow-files": "ThinkFlow Files",
    "thinkflow-power": "ThinkFlow Power",
    "thinkflow-viz": "ThinkFlow Visualizer",
    "thinkflow-lyrics": "ThinkFlow Lirik",
    "xorg": "Xorg Display",
    "pulseaudio": "PulseAudio",
    "pipewire": "PipeWire",
    "wireplumber": "WirePlumber",
    "python3": "Python",
    "node": "Node.js",
    "java": "Java",
    "conky": "Conky Widgets",
    "gnome-terminal-": "Terminal",
    "language_serve": "Language Server",
}


def allowed_profiles_for_power_source(on_ac: bool) -> tuple[str, ...]:
    """Return allowed power profiles depending on AC connection."""
    return ("full", "balance", "super_eco") if on_ac else ("balance", "super_eco")


def auto_profile_for_power_source(on_ac: bool) -> str:
    """Return automatic default profile when AC is connected ('full') or disconnected ('super_eco')."""
    return "full" if on_ac else "super_eco"


def parse_uevent(text: str) -> dict[str, str]:
    """Parse key=value lines from a sysfs uevent file."""
    data: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip()
    return data


def _read_int(d: dict[str, str], key: str, default: int = 0) -> int:
    raw = d.get(key, "")
    try:
        return int(raw)
    except ValueError:
        return default


def _read_sysfs_int(path: pathlib.Path) -> int | None:
    try:
        if path.is_file():
            return int(path.read_text(encoding="utf-8", errors="ignore").strip())
    except (OSError, ValueError):
        pass
    return None


def read_power_telemetry(sysfs_root: pathlib.Path = pathlib.Path("/sys/class/power_supply")) -> dict[str, Any]:
    """Read live AC/Battery power telemetry and health details from sysfs power_supply."""
    ac_data: dict[str, str] = {}
    bat_data: dict[str, str] = {}
    bat_dir: pathlib.Path | None = None

    if sysfs_root.is_dir():
        for child in sorted(sysfs_root.iterdir()):
            uev = child / "uevent"
            if not uev.is_file():
                continue
            try:
                parsed = parse_uevent(uev.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
            ptype = parsed.get("POWER_SUPPLY_TYPE", "")
            name = parsed.get("POWER_SUPPLY_NAME", child.name)
            if ptype == "Mains" or name.startswith(("AC", "ADP")):
                ac_data = parsed
            elif (ptype == "Battery" or name.startswith("BAT")) and not bat_data:
                bat_data = parsed
                bat_dir = child

    on_ac = _read_int(ac_data, "POWER_SUPPLY_ONLINE", 0) == 1
    status = bat_data.get("POWER_SUPPLY_STATUS", "Charging" if on_ac else "Discharging")
    capacity_pct = max(0, min(100, _read_int(bat_data, "POWER_SUPPLY_CAPACITY", 0)))

    voltage_uv = _read_int(bat_data, "POWER_SUPPLY_VOLTAGE_NOW", 0)
    voltage_v = voltage_uv / 1_000_000.0
    voltage_min_v = _read_int(bat_data, "POWER_SUPPLY_VOLTAGE_MIN_DESIGN", 0) / 1_000_000.0

    power_uw = _read_int(bat_data, "POWER_SUPPLY_POWER_NOW", 0)
    if power_uw <= 0:
        cur_ua = _read_int(bat_data, "POWER_SUPPLY_CURRENT_NOW", 0)
        power_w = (abs(cur_ua) * voltage_uv) / 1e12 if (cur_ua > 0 and voltage_uv > 0) else 0.0
    else:
        power_w = power_uw / 1_000_000.0

    is_full = bool(on_ac and (status in ("Full", "Not charging") or capacity_pct >= 99))
    power_in_w = power_w if (on_ac and status == "Charging") else 0.0
    power_out_w = power_w if (not on_ac or status == "Discharging") else 0.0

    if is_full:
        status_label = "Penuh · tersambung AC"
    elif on_ac and status == "Charging":
        status_label = "Tersambung AC · Mengisi"
    elif on_ac:
        status_label = "Tersambung AC"
    else:
        status_label = f"Memakai baterai · {capacity_pct}%"

    energy_now_wh = _read_int(bat_data, "POWER_SUPPLY_ENERGY_NOW", 0) / 1_000_000.0
    energy_full_wh = _read_int(bat_data, "POWER_SUPPLY_ENERGY_FULL", 0) / 1_000_000.0
    energy_design_wh = _read_int(bat_data, "POWER_SUPPLY_ENERGY_FULL_DESIGN", 0) / 1_000_000.0
    health_source = "sysfs (energy_full / energy_full_design)"

    if energy_full_wh <= 0 or energy_design_wh <= 0:
        chg_now = _read_int(bat_data, "POWER_SUPPLY_CHARGE_NOW", 0)
        chg_full = _read_int(bat_data, "POWER_SUPPLY_CHARGE_FULL", 0)
        chg_design = _read_int(bat_data, "POWER_SUPPLY_CHARGE_FULL_DESIGN", 0)
        # Use voltage_min_design (nominal voltage), NOT voltage_now, when converting Ah to Wh
        v_design = voltage_min_v if voltage_min_v > 0 else voltage_v
        if v_design > 0 and chg_full > 0 and chg_design > 0:
            energy_now_wh = (chg_now / 1_000_000.0) * v_design
            energy_full_wh = (chg_full / 1_000_000.0) * v_design
            energy_design_wh = (chg_design / 1_000_000.0) * v_design
            health_source = "sysfs (charge_full × voltage_min_design)"

    health_pct = round(min(100.0, (energy_full_wh / energy_design_wh) * 100.0), 1) if energy_design_wh > 0 else 0.0
    wear_pct = round(max(0.0, 100.0 - health_pct), 1) if energy_design_wh > 0 else 0.0
    if energy_design_wh > 0:
        health_formula = f"{energy_full_wh:.2f} Wh ÷ {energy_design_wh:.2f} Wh × 100% = {health_pct:.1f}%"
    else:
        health_formula = "Data kapasitas desain tidak tersedia"

    if health_pct >= 80.0:
        health_status_word = "Baik"
    elif health_pct >= 50.0:
        health_status_word = "Menurun"
    else:
        health_status_word = "Perlu perhatian"

    eta_hours: float | None = None
    if not is_full:
        if status == "Discharging" and power_out_w > 0.2 and energy_now_wh > 0:
            eta_hours = energy_now_wh / power_out_w
        elif status == "Charging" and power_in_w > 0.2 and energy_full_wh > energy_now_wh:
            eta_hours = (energy_full_wh - energy_now_wh) / power_in_w

    mfg = bat_data.get("POWER_SUPPLY_MANUFACTURER", "").strip()
    mdl = bat_data.get("POWER_SUPPLY_MODEL_NAME", "").strip()
    model = f"{mfg} {mdl}".strip() or "Baterai Sistem"
    technology = bat_data.get("POWER_SUPPLY_TECHNOLOGY", "Li-ion").strip() or "Li-ion"
    serial = bat_data.get("POWER_SUPPLY_SERIAL_NUMBER", "—").strip() or "—"
    cycle_count = _read_int(bat_data, "POWER_SUPPLY_CYCLE_COUNT", 0)
    cycle_text = "Tidak tersedia" if cycle_count <= 0 else str(cycle_count)

    thr_start: int | None = None
    thr_stop: int | None = None
    if bat_dir is not None:
        thr_start = _read_sysfs_int(bat_dir / "charge_control_start_threshold")
        if thr_start is None:
            thr_start = _read_sysfs_int(bat_dir / "charge_start_threshold")
        thr_stop = _read_sysfs_int(bat_dir / "charge_control_end_threshold")
        if thr_stop is None:
            thr_stop = _read_sysfs_int(bat_dir / "charge_stop_threshold")
    charge_thresholds = {
        "supported": (thr_start is not None and thr_stop is not None),
        "start": thr_start if thr_start is not None else 0,
        "stop": thr_stop if thr_stop is not None else 100,
    }

    return {
        "on_ac": on_ac,
        "status": status,
        "is_full": is_full,
        "status_label": status_label,
        "capacity_pct": capacity_pct,
        "power_w": round(power_w, 2),
        "power_in_w": round(power_in_w, 2),
        "power_out_w": round(power_out_w, 2),
        "voltage_v": round(voltage_v, 2),
        "voltage_min_v": round(voltage_min_v, 2),
        "energy_now_wh": round(energy_now_wh, 2),
        "energy_full_wh": round(energy_full_wh, 2),
        "energy_design_wh": round(energy_design_wh, 2),
        "health_pct": health_pct,
        "wear_pct": wear_pct,
        "health_status_word": health_status_word,
        "health_source": health_source,
        "health_formula": health_formula,
        "cycle_count": cycle_count,
        "cycle_text": cycle_text,
        "technology": technology,
        "serial": serial,
        "eta_hours": round(eta_hours, 2) if eta_hours is not None else None,
        "model": model,
        "has_battery": bool(bat_data),
        "charge_thresholds": charge_thresholds,
    }


def format_eta_text(
    eta_hours: float | None,
    status: str,
    on_ac: bool = False,
    capacity_pct: int = 0,
) -> tuple[str, str]:
    """Return (display_text, explanation_tooltip) for capacity/ETA tile."""
    is_full = on_ac and (status in ("Full", "Not charging") or capacity_pct >= 99)
    if is_full:
        return "Penuh", "Baterai penuh dan tersambung ke catu daya AC."
    if eta_hours is not None and eta_hours > 0:
        total_mins = int(round(eta_hours * 60))
        hrs, mins = divmod(total_mins, 60)
        hm = f"{hrs} j {mins:02d} mnt" if hrs else f"{mins} mnt"
        if on_ac and status == "Charging":
            return f"{hm} hingga penuh", "Perkiraan waktu pengisian sampai kapasitas penuh saat ini."
        if not on_ac:
            return f"sisa {hm}", "Perkiraan sisa waktu pakai baterai berdasarkan daya keluar saat ini."
    if on_ac and status == "Charging":
        return "—", "Estimasi waktu penuh belum terhitung (arus pengisian terlalu kecil/mendekati penuh)."
    return "—", "Estimasi belum terhitung karena laju pengeluaran daya masih terlalu kecil atau baru berubah."


def read_actual_system_power_config(
    tlp_files: list[pathlib.Path] | None = None,
    lyrics_cfg_path: pathlib.Path = LYRICS_CONFIG,
) -> dict[str, Any]:
    """Read actual TLP, FlowMint Eco, Lyrics, and Visualizer status from local configs."""
    if tlp_files is None:
        tlp_files = [pathlib.Path("/etc/tlp.conf")]
        tlp_d = pathlib.Path("/etc/tlp.d")
        if tlp_d.is_dir():
            tlp_files.extend(sorted(tlp_d.glob("*.conf")))

    tlp_vals: dict[str, str] = {}
    for fp in tlp_files:
        if not fp.is_file():
            continue
        try:
            for ln in fp.read_text(encoding="utf-8", errors="ignore").splitlines():
                ln = ln.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                k, v = ln.split("=", 1)
                tlp_vals[k.strip()] = v.strip().strip('"').strip("'")
        except OSError:
            continue

    lyrics_enabled = False
    try:
        if lyrics_cfg_path.is_file():
            lyrics_enabled = bool(json.loads(lyrics_cfg_path.read_text(encoding="utf-8")).get("enabled"))
    except (OSError, json.JSONDecodeError):
        pass

    eco_gpu_exts = ["BlurCinnamon@klangman", "flowmint-corners@flowmint"]
    return {
        "tlp_installed": bool(shutil.which("tlp")),
        "gov_ac": tlp_vals.get("CPU_SCALING_GOVERNOR_ON_AC", "bawaan TLP"),
        "gov_bat": tlp_vals.get("CPU_SCALING_GOVERNOR_ON_BAT", "bawaan TLP"),
        "boost_ac": tlp_vals.get("CPU_BOOST_ON_AC", "bawaan"),
        "boost_bat": tlp_vals.get("CPU_BOOST_ON_BAT", "bawaan"),
        "max_perf_ac": tlp_vals.get("CPU_MAX_PERF_ON_AC", "100"),
        "max_perf_bat": tlp_vals.get("CPU_MAX_PERF_ON_BAT", "—"),
        "lyrics_enabled": lyrics_enabled,
        "viz_installed": VIZ_BIN.is_file(),
        "eco_disabled_components": [*eco_gpu_exts, "desktop-effects", "Widget Conky (flowmint-desktop)"],
    }


def describe_profile_effects(profile: str, on_ac: bool, sys_cfg: dict[str, Any] | None = None) -> str:
    """Return actual bullet list describing everything changed in a given power profile."""
    cfg = sys_cfg if sys_cfg is not None else read_actual_system_power_config()
    lir_txt = "Tetap hidup (bila diaktifkan pengguna)" if cfg["lyrics_enabled"] else "Dipertahankan tetap siaga (mengikuti setelan Lirik)"
    viz_txt = "Tetap hidup (6 batang Visualizer)" if cfg["viz_installed"] else "Tidak terpasang"

    if profile == "full":
        return (
            f"• Profil TLP: tlp ac (governor AC={cfg['gov_ac']}, CPU boost={cfg['boost_ac']}, maks perf={cfg['max_perf_ac']}%)\n"
            f"• BlurCinnamon, FlowMint Corners, & desktop-effects: Aktif penuh\n"
            f"• Widget Conky Desktop: Aktif\n"
            f"• Lirik di Dock: {lir_txt}\n"
            f"• Visualizer Audio: {viz_txt}"
        )
    if profile == "balance":
        target_tlp = "tlp ac" if on_ac else "tlp bat"
        gov = cfg["gov_ac"] if on_ac else cfg["gov_bat"]
        perf = cfg["max_perf_ac"] if on_ac else cfg["max_perf_bat"]
        return (
            f"• Profil TLP: {target_tlp} (governor={gov}, maks perf={perf}%)\n"
            f"• BlurCinnamon, FlowMint Corners, & desktop-effects: Mengikuti mode biasa (aktif)\n"
            f"• Widget Conky Desktop: Aktif\n"
            f"• Lirik di Dock: {lir_txt}\n"
            f"• Visualizer Audio: {viz_txt}"
        )
    return (
        f"• Profil TLP: tlp bat (governor BAT={cfg['gov_bat']}, CPU boost={cfg['boost_bat']}, maks perf={cfg['max_perf_bat']}%)\n"
        f"• Dimatikan FlowMint Eco: BlurCinnamon@klangman, flowmint-corners@flowmint, desktop-effects, & Conky\n"
        f"• Lirik di Dock: {lir_txt} (tidak dimatikan)\n"
        f"• Visualizer Audio: {viz_txt} (tidak dimatikan)"
    )


def build_power_profile_commands(profile: str, on_ac: bool) -> dict[str, Any]:
    """Return TLP & FlowMint Eco commands for a power profile."""
    if profile not in PROFILES:
        raise ValueError(f"Profil daya tidak dikenal: {profile}")
    if profile not in allowed_profiles_for_power_source(on_ac):
        raise ValueError(f"Profil '{profile}' tidak tersedia saat sumber daya baterai.")

    if profile == "full":
        return {
            "profile": profile,
            "tlp_cmd": ["pkexec", "tlp", "ac"],
            "eco_cmd": ["flowmint-eco", "off"],
            "summary": "Performa: TLP AC aktif + efek visual desktop penuh.",
        }
    if profile == "balance":
        return {
            "profile": profile,
            "tlp_cmd": ["pkexec", "tlp", "ac" if on_ac else "bat"],
            "eco_cmd": ["flowmint-eco", "off"],
            "summary": "Seimbang: Mode daya & visual standar.",
        }
    return {
        "profile": "super_eco",
        "tlp_cmd": ["pkexec", "tlp", "bat"],
        "eco_cmd": ["flowmint-eco", "on"],
        "summary": "Super Hemat: TLP baterai + efek berat mati (Lirik & Visualizer tetap hidup).",
    }


def apply_power_profile(profile: str, on_ac: bool, manual: bool = False) -> dict[str, Any]:
    """Execute FlowMint Eco and TLP commands for the selected profile cleanly without blocking."""
    planned = build_power_profile_commands(profile, on_ac)
    eco_arg = planned["eco_cmd"][1]
    tlp_arg = planned["tlp_cmd"][-1]
    eco_state = CONFIG_FILE.parent / "eco-state.json"

    def worker() -> None:
        if ECO_BIN.is_file():
            try:
                if eco_arg == "on":
                    subprocess.run([str(ECO_BIN), "on"], capture_output=True, check=False)
                elif eco_state.is_file():
                    subprocess.run([str(ECO_BIN), "off"], capture_output=True, check=False)
            except OSError:
                pass
        if shutil.which("tlp"):
            res = subprocess.run(["sudo", "-n", "tlp", tlp_arg], capture_output=True, check=False)
            if res.returncode != 0 and manual and shutil.which("pkexec"):
                subprocess.run(["pkexec", "tlp", tlp_arg], capture_output=True, check=False)

    threading.Thread(target=worker, daemon=True).start()
    return {**planned, "executed": True}


def apply_charge_thresholds(start: int, stop: int, on_done: Any = None) -> None:
    """Apply battery charge thresholds (start/stop %) via polkit + TLP."""
    if not (0 <= start < stop <= 100):
        raise ValueError("Ambang harus memenuhi 0 <= Mulai < Berhenti <= 100.")

    def worker() -> None:
        ok = False
        if shutil.which("tlp"):
            res = subprocess.run(["sudo", "-n", "tlp", "setcharge", str(start), str(stop), "BAT0"], capture_output=True, check=False)
            if res.returncode != 0 and shutil.which("pkexec"):
                res = subprocess.run(["pkexec", "tlp", "setcharge", str(start), str(stop), "BAT0"], capture_output=True, check=False)
            ok = res.returncode == 0
        if on_done is not None:
            on_done(ok)

    threading.Thread(target=worker, daemon=True).start()


def load_power_config(path: pathlib.Path = CONFIG_FILE) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "auto_switch": True,
        "ac_profile": "full",
        "bat_profile": "super_eco",
        "apply_enabled": True,
    }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            defaults.update(data)
    except (OSError, json.JSONDecodeError):
        pass
    if defaults.get("ac_profile") not in allowed_profiles_for_power_source(True):
        defaults["ac_profile"] = "full"
    if defaults.get("bat_profile") not in allowed_profiles_for_power_source(False):
        defaults["bat_profile"] = "super_eco"
    return defaults


def save_power_config(cfg: dict[str, Any], path: pathlib.Path = CONFIG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(path)


def normalize_app_name(comm: str) -> str:
    """Group helper/worker binary names into human-readable application names."""
    clean = comm.strip()
    low = clean.lower()
    if low in _APP_NAME_MAP:
        return _APP_NAME_MAP[low]
    if low.startswith("brave"):
        return "Brave"
    if low.startswith("chrome") or low == "chromium":
        return "Google Chrome"
    if low.startswith("antigravity"):
        return "Antigravity"
    if low.startswith("firefox"):
        return "Mozilla Firefox"
    if low.startswith("python"):
        return "Python"
    if low.startswith("kworker"):
        return "Kernel Worker"
    return clean.replace("-", " ").replace("_", " ").title() if clean.islower() else clean


_POWER_CLK_TCK = os.sysconf("SC_CLK_TCK") or 100
_POWER_PAGE_MIB = (os.sysconf("SC_PAGE_SIZE") or 4096) / 1048576.0
_POWER_MAX_CPU = 100.0 * (os.cpu_count() or 1)
_POWER_PROC_PREV: dict[int, tuple[int, int]] = {}
_POWER_PROC_TIME: float = 0.0


def _read_proc_power_rows() -> list[tuple[int, str, float, float]]:
    """Read (pid, comm, cpu_pct, rss_mib) directly from /proc with delta CPU%."""
    global _POWER_PROC_TIME
    now = time.monotonic()
    dt = now - _POWER_PROC_TIME if _POWER_PROC_TIME > 0 else 0.0
    _POWER_PROC_TIME = now

    rows: list[tuple[int, str, float, float]] = []
    new_samples: dict[int, tuple[int, int]] = {}
    try:
        entries = list(os.scandir("/proc"))
    except OSError:
        return rows

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as fh:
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
            utime = int(rest[11])
            stime = int(rest[12])
            starttime = int(rest[19])
            rss_pages = int(rest[21])
        except (ValueError, IndexError):
            continue

        total_ticks = utime + stime
        new_samples[pid] = (starttime, total_ticks)
        prev = _POWER_PROC_PREV.get(pid)
        if prev is not None and prev[0] == starttime and dt > 0.05:
            delta_ticks = max(0, total_ticks - prev[1])
            cpu = min(_POWER_MAX_CPU, (delta_ticks / _POWER_CLK_TCK) / dt * 100.0)
        else:
            cpu = 0.0
        rows.append((pid, comm, cpu, rss_pages * _POWER_PAGE_MIB))

    _POWER_PROC_PREV.clear()
    _POWER_PROC_PREV.update(new_samples)
    return rows


def aggregate_power_processes(
    total_power_w: float,
    raw_rows: list[tuple[int, str, float, float]] | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Aggregate running processes by application and compute CPU%-proportional Watt estimate."""
    if raw_rows is None:
        raw_rows = _read_proc_power_rows()

    grouped: dict[str, dict[str, Any]] = {}
    total_cpu = 0.0
    for _pid, comm, cpu, rss in raw_rows:
        cpu_v = max(0.0, cpu)
        total_cpu += cpu_v
        app = normalize_app_name(comm)
        rec = grouped.get(app)
        if rec is None:
            grouped[app] = {"app": app, "count": 1, "cpu": cpu_v, "rss": rss}
        else:
            rec["count"] += 1
            rec["cpu"] += cpu_v
            rec["rss"] += rss

    items = sorted(grouped.values(), key=lambda x: (x["cpu"], x["rss"]), reverse=True)[:limit]
    out: list[dict[str, Any]] = []
    for rec in items:
        share_pct = (rec["cpu"] / total_cpu * 100.0) if total_cpu > 0.1 else 0.0
        est_w = (total_power_w * share_pct / 100.0) if total_power_w > 0 else 0.0
        label = f"{rec['app']} ({rec['count']})" if rec["count"] > 1 else rec["app"]
        out.append({
            "app": rec["app"],
            "label": label,
            "count": rec["count"],
            "cpu": round(rec["cpu"], 1),
            "rss": round(rec["rss"], 1),
            "share_pct": round(share_pct, 1),
            "est_w": round(est_w, 2),
        })
    return out


def run_gui() -> int:
    import cairo
    import math
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    CSS = b"""
    window.pm-win {
        background-color: #08080B;
        color: #F2F2F5;
    }
    window.pm-win *, window.pm-win *:focus {
        outline-style: none;
        outline-width: 0;
        outline-color: transparent;
    }
    headerbar.pm-header {
        background-color: #0D0D12;
        background-image: none;
        border-bottom: 1px solid rgba(255, 255, 255, 0.07);
        padding: 4px 12px;
    }
    .pm-num {
        font-family: "JetBrains Mono", monospace;
    }
    .pm-nav {
        background-color: #0B0B10;
        padding: 12px 8px;
        border-right: 1px solid rgba(255, 255, 255, 0.07);
    }
    .pm-nav-btn {
        border-radius: 8px;
        padding: 10px 12px;
        border: 1px solid transparent;
        background-image: none;
        background-color: transparent;
        color: #E5E7EB;
        box-shadow: none;
    }
    .pm-nav-btn image, .pm-nav-btn label {
        color: #E5E7EB;
    }
    .pm-nav-btn:hover {
        background-color: rgba(255, 255, 255, 0.06);
        color: #FFFFFF;
    }
    .pm-nav-btn:focus {
        border: 1px solid rgba(226, 35, 26, 0.50);
    }
    .pm-nav-active {
        background-color: #161618;
        border: 1px solid #E2231A;
        color: #FFFFFF;
        font-weight: 600;
    }
    .pm-nav-active image, .pm-nav-active label {
        color: #FFFFFF;
    }
    .pm-badge-neutral {
        border-radius: 999px;
        padding: 4px 12px;
        background-color: #161618;
        border: 1px solid rgba(255, 255, 255, 0.14);
        color: #F2F2F5;
        font-weight: 600;
    }
    .pm-badge-alert {
        border-radius: 999px;
        padding: 4px 12px;
        background-color: rgba(226, 35, 26, 0.16);
        border: 1px solid rgba(226, 35, 26, 0.55);
        color: #FECACA;
        font-weight: 600;
    }
    .pm-pill-btn {
        border-radius: 999px;
        padding: 5px 14px;
        border: 1px solid rgba(255, 255, 255, 0.14);
        background-color: #161618;
        background-image: none;
        color: #F2F2F5;
        box-shadow: none;
    }
    .pm-pill-btn:hover {
        background-color: #202024;
        border-color: rgba(226, 35, 26, 0.65);
    }
    .pm-profile-card {
        border-radius: 10px;
        padding: 10px 14px;
        background-color: #121216;
        background-image: none;
        border: 1px solid rgba(255, 255, 255, 0.08);
        box-shadow: none;
    }
    .pm-profile-card:hover {
        background-color: #18181D;
    }
    .pm-profile-active {
        background-color: #161618;
        border: 1px solid #E2231A;
    }
    .pm-help-btn {
        border-radius: 999px;
        min-width: 22px;
        min-height: 22px;
        padding: 0;
        background-color: #1F1F24;
        background-image: none;
        border: 1px solid rgba(255, 255, 255, 0.18);
        color: #E5E7EB;
        font-weight: bold;
        font-size: 11px;
        box-shadow: none;
    }
    .pm-help-btn:hover {
        background-color: #E2231A;
        border-color: #E2231A;
        color: #FFFFFF;
    }
    .pm-kpi-card {
        border-radius: 10px;
        padding: 10px 14px;
        background-color: #111115;
        border: 1px solid rgba(255, 255, 255, 0.07);
    }
    .pm-cmd-bar {
        border-radius: 8px;
        padding: 8px 12px;
        background-color: #111115;
        border: 1px solid rgba(255, 255, 255, 0.07);
        color: #D1D5DB;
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
    treeview.view progressbar trough {
        background-color: #1A1A20;
        border-radius: 4px;
        min-height: 8px;
    }
    treeview.view progressbar progress {
        background-color: #E2231A;
        border-radius: 4px;
    }
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    class HealthGaugeBar(Gtk.DrawingArea):
        """Custom Cairo battery health gauge with explicit label and single red/neutral palette."""

        def __init__(self) -> None:
            super().__init__()
            self._pct = 0.0
            self._label = "Kesehatan 0,0%"
            self.set_size_request(-1, 32)
            self.connect("draw", self._on_draw)

        def set_health(self, pct: float, status_word: str) -> None:
            self._pct = max(0.0, min(100.0, pct))
            self._label = f"Kesehatan {self._pct:.1f}% · {status_word}".replace(".", ",")
            self.queue_draw()

        def _on_draw(self, _w, cr) -> None:
            alloc = self.get_allocation()
            w, h = float(alloc.width), float(alloc.height)
            if w <= 4 or h <= 4:
                return
            rad = 8.0

            def round_rect(rw: float) -> None:
                cr.new_sub_path()
                cr.arc(max(rad, rw - rad), rad, rad, -math.pi / 2, 0)
                cr.arc(max(rad, rw - rad), h - rad, rad, 0, math.pi / 2)
                cr.arc(rad, h - rad, rad, math.pi / 2, math.pi)
                cr.arc(rad, rad, rad, math.pi, 3 * math.pi / 2)
                cr.close_path()

            cr.save()
            round_rect(w)
            cr.clip()

            cr.set_source_rgba(0.09, 0.09, 0.11, 1.0)
            cr.rectangle(0, 0, w, h)
            cr.fill()

            fill_w = w * (self._pct / 100.0)
            if fill_w > 2:
                cr.set_source_rgba(0.89, 0.14, 0.10, 0.85 if self._pct < 50 else 0.65)
                cr.rectangle(0, 0, fill_w, h)
                cr.fill()

            cr.select_font_face("JetBrains Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(12.5)
            ext = cr.text_extents(self._label)
            cr.set_source_rgba(0.96, 0.96, 0.98, 1.0)
            cr.move_to((w - ext.width) / 2.0, (h + ext.height) / 2.0 - 1.0)
            cr.show_text(self._label)
            cr.restore()

            cr.set_source_rgba(1.0, 1.0, 1.0, 0.12)
            cr.set_line_width(1.0)
            round_rect(w)
            cr.stroke()

    class PowerAreaGraph(Gtk.DrawingArea):
        """Modern Cairo area graph with unit gridlines, time axis, in-canvas hover tooltip & empty state."""

        def __init__(self, history: deque, color: tuple[float, float, float], title: str, *, sparkline: bool = False, height: int = 205):
            super().__init__()
            self._history = history
            self._color = color
            self._title = title
            self._sparkline = sparkline
            self._spike_notes: deque | None = None
            self._empty_msg: str | None = None
            self._hover_x: float | None = None
            self.set_size_request(240, 68 if sparkline else height)
            self.connect("draw", self._on_draw)
            if not sparkline:
                self.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
                self.connect("motion-notify-event", self._on_motion)
                self.connect("leave-notify-event", self._on_leave)

        def set_spike_notes(self, notes: deque) -> None:
            self._spike_notes = notes

        def set_empty_message(self, msg: str | None) -> None:
            if self._empty_msg != msg:
                self._empty_msg = msg
                self.queue_draw()

        def _on_motion(self, _w, event) -> bool:
            self._hover_x = float(event.x)
            self.queue_draw()
            return False

        def _on_leave(self, _w, _event) -> bool:
            self._hover_x = None
            self.queue_draw()
            return False

        def _on_draw(self, _widget, cr) -> None:
            alloc = self.get_allocation()
            w, h = float(alloc.width), float(alloc.height)
            if w <= 10 or h <= 10:
                return
            r, g, b = self._color
            rad = 8.0 if self._sparkline else 12.0

            ml = 6.0 if self._sparkline else 46.0
            mr = 6.0 if self._sparkline else 12.0
            mt = 6.0 if self._sparkline else 24.0
            mb = 6.0 if self._sparkline else 24.0
            pw = max(10.0, w - ml - mr)
            ph = max(10.0, h - mt - mb)

            def round_card() -> None:
                cr.new_sub_path()
                cr.arc(w - rad, rad, rad, -math.pi / 2, 0)
                cr.arc(w - rad, h - rad, rad, 0, math.pi / 2)
                cr.arc(rad, h - rad, rad, math.pi / 2, math.pi)
                cr.arc(rad, rad, rad, math.pi, 3 * math.pi / 2)
                cr.close_path()

            cr.save()
            round_card()
            cr.clip()

            cr.set_source_rgba(0.055, 0.055, 0.075, 0.95)
            cr.rectangle(0, 0, w, h)
            cr.fill()

            pts = list(self._history)
            peak = max(10.0, (max(pts) * 1.2) if pts else 10.0)
            vmin = min(pts) if pts else 0.0
            vmax = max(pts) if pts else 0.0

            # Gridlines & unit/time axes for full graph
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.07)
            cr.set_line_width(1.0)
            cr.set_dash([3.0, 4.0])
            if not self._sparkline:
                for step in (0.0, 0.5, 1.0):
                    gy = mt + ph * (1.0 - step)
                    cr.move_to(ml, gy)
                    cr.line_to(ml + pw, gy)
                for tx in (0.25, 0.5, 0.75):
                    gx = ml + pw * tx
                    cr.move_to(gx, mt)
                    cr.line_to(gx, mt + ph)
            else:
                gy = mt + ph * 0.5
                cr.move_to(ml, gy)
                cr.line_to(ml + pw, gy)
            cr.stroke()
            cr.set_dash([])

            if not self._sparkline:
                cr.select_font_face("JetBrains Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
                cr.set_font_size(10.0)
                cr.set_source_rgba(0.62, 0.64, 0.69, 0.90)
                for step, lbl_val in ((1.0, peak), (0.5, peak * 0.5), (0.0, 0.0)):
                    gy = mt + ph * (1.0 - step)
                    cr.move_to(6.0, gy + 3.5)
                    cr.show_text(f"{lbl_val:.0f}W")
                for frac, tlbl in ((0.0, "-5m"), (0.4, "-3m"), (0.8, "-1m"), (1.0, "Kini")):
                    gx = ml + pw * frac
                    tx = gx if frac == 0.0 else (gx - 22.0 if frac == 1.0 else gx - 10.0)
                    cr.move_to(tx, h - 7.0)
                    cr.show_text(tlbl)
                mm_txt = f"Maks {vmax:.2f}W · Min {vmin:.2f}W"
                mm_ext = cr.text_extents(mm_txt)
                cr.move_to(w - mr - mm_ext.width, 15.0)
                cr.show_text(mm_txt)

            if self._empty_msg and vmax <= 0.05:
                cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
                cr.set_font_size(12.0 if not self._sparkline else 10.5)
                ext = cr.text_extents(self._empty_msg)
                cr.set_source_rgba(0.68, 0.70, 0.75, 0.85)
                cr.move_to(ml + max(4.0, (pw - ext.width) / 2.0), mt + (ph + ext.height) / 2.0)
                cr.show_text(self._empty_msg)
            elif len(pts) >= 2:
                n = len(pts)
                grad = cairo.LinearGradient(0, mt, 0, mt + ph)
                grad.add_color_stop_rgba(0.0, r, g, b, 0.32)
                grad.add_color_stop_rgba(1.0, r, g, b, 0.02)
                cr.move_to(ml, mt + ph)
                last_x, last_y = ml, mt + ph
                for idx, val in enumerate(pts):
                    x = ml + pw * idx / (n - 1)
                    y = mt + ph - (min(val, peak) / peak) * (ph - 4.0) - 2.0
                    cr.line_to(x, y)
                    last_x, last_y = x, y
                cr.line_to(ml + pw, mt + ph)
                cr.close_path()
                cr.set_source(grad)
                cr.fill()

                cr.set_source_rgba(r, g, b, 0.95)
                cr.set_line_width(1.6 if self._sparkline else 2.2)
                for idx, val in enumerate(pts):
                    x = ml + pw * idx / (n - 1)
                    y = mt + ph - (min(val, peak) / peak) * (ph - 4.0) - 2.0
                    if idx == 0:
                        cr.move_to(x, y)
                    else:
                        cr.line_to(x, y)
                cr.stroke()

                if not self._sparkline:
                    cr.set_source_rgba(r, g, b, 0.28)
                    cr.arc(last_x, last_y, 6.0, 0, 2 * math.pi)
                    cr.fill()
                    cr.set_source_rgba(0.98, 0.98, 0.99, 1.0)
                    cr.arc(last_x, last_y, 2.8, 0, 2 * math.pi)
                    cr.fill()

                # In-canvas clamped hover tooltip (never leaves graph or sticks over sidebar)
                if not self._sparkline and self._hover_x is not None and ml <= self._hover_x <= ml + pw:
                    idx = max(0, min(n - 1, int(round(((self._hover_x - ml) / pw) * (n - 1)))))
                    hx = ml + pw * idx / (n - 1)
                    hy = mt + ph - (min(pts[idx], peak) / peak) * (ph - 4.0) - 2.0
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.25)
                    cr.set_line_width(1.0)
                    cr.move_to(hx, mt)
                    cr.line_to(hx, mt + ph)
                    cr.stroke()

                    note = ""
                    if self._spike_notes is not None:
                        notes = list(self._spike_notes)
                        if idx < len(notes) and notes[idx]:
                            note = f" • {notes[idx]}"
                    tip_txt = f"{self._title}: {pts[idx]:.2f} W{note}"
                    cr.select_font_face("JetBrains Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
                    cr.set_font_size(10.5)
                    ext = cr.text_extents(tip_txt)
                    bx_w = ext.width + 16.0
                    bx_h = 24.0
                    bx_x = max(ml + 4.0, min(w - mr - bx_w, hx - bx_w / 2.0))
                    bx_y = max(mt + 4.0, hy - bx_h - 10.0)
                    if bx_y < mt + 4.0:
                        bx_y = min(mt + ph - bx_h - 4.0, hy + 10.0)
                    cr.set_source_rgba(0.09, 0.09, 0.11, 0.94)
                    cr.rectangle(bx_x, bx_y, bx_w, bx_h)
                    cr.fill()
                    cr.set_source_rgba(r, g, b, 0.75)
                    cr.set_line_width(1.0)
                    cr.rectangle(bx_x, bx_y, bx_w, bx_h)
                    cr.stroke()
                    cr.set_source_rgba(0.96, 0.96, 0.98, 1.0)
                    cr.move_to(bx_x + 8.0, bx_y + 16.0)
                    cr.show_text(tip_txt)

            cr.restore()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.08)
            cr.set_line_width(1.0)
            round_card()
            cr.stroke()

    class PowerWindow(Gtk.Window):
        def __init__(self) -> None:
            super().__init__(title="ThinkFlow Power Management")
            self.get_style_context().add_class("pm-win")
            self.set_default_size(1060, 680)
            self.set_position(Gtk.WindowPosition.CENTER)
            if ICON_PATH.is_file():
                try:
                    self.set_icon_from_file(str(ICON_PATH))
                except GLib.Error:
                    self.set_icon_name("flowmint-power")
            else:
                self.set_icon_name("flowmint-power")

            self._cfg = load_power_config()
            tel = read_power_telemetry()
            self._last_tel = tel
            self._last_on_ac: bool | None = None
            self._active_profile = auto_profile_for_power_source(tel["on_ac"]) if self._cfg["auto_switch"] else (
                self._cfg["ac_profile"] if tel["on_ac"] else self._cfg["bat_profile"]
            )
            self._hist_in = deque([0.0] * 150, maxlen=150)
            self._hist_out = deque([0.0] * 150, maxlen=150)
            self._hist_top_proc = deque([""] * 150, maxlen=150)
            self._proc_hovered = False
            self._timer_id: int = 0
            self._paused = False

            hb = Gtk.HeaderBar()
            hb.get_style_context().add_class("pm-header")
            hb.set_show_close_button(True)
            hb.set_title("ThinkFlow Power Management")
            hb.set_subtitle("Pengaturan TLP &amp; Analisis Daya Real-Time")

            self._ac_badge = Gtk.Label()
            self._ac_badge.set_can_focus(False)
            hb.pack_start(self._ac_badge)

            self._mode_badge = Gtk.Label()
            self._mode_badge.set_can_focus(False)
            self._mode_badge.get_style_context().add_class("pm-badge-alert")
            hb.pack_end(self._mode_badge)
            self.set_titlebar(hb)

            body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            self.add(body)

            self._stack = Gtk.Stack()
            self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self._stack.set_transition_duration(100)

            nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            nav.get_style_context().add_class("pm-nav")
            nav.set_size_request(196, -1)
            self._nav_buttons: dict[str, Gtk.Button] = {}
            for pid, icon_name, label in [
                ("mode", "battery-good-symbolic", "Pengaturan Daya"),
                ("monitor", "utilities-system-monitor-symbolic", "Monitor & Grafik"),
                ("health", "battery-full-charged-symbolic", "Kesehatan Baterai"),
                ("processes", "view-list-symbolic", "Pemakan Daya"),
            ]:
                btn = Gtk.Button()
                btn.get_style_context().add_class("pm-nav-btn")
                row = Gtk.Box(spacing=10)
                ico = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
                ico.set_pixel_size(18)
                row.pack_start(ico, False, False, 0)
                row.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
                btn.add(row)
                btn.connect("clicked", lambda _w, p=pid: self._switch_page(p))
                nav.pack_start(btn, False, False, 0)
                self._nav_buttons[pid] = btn

            body.pack_start(nav, False, False, 0)
            body.pack_start(self._stack, True, True, 0)

            self._stack.add_named(self._build_mode_page(), "mode")
            self._stack.add_named(self._build_monitor_page(), "monitor")
            self._stack.add_named(self._build_health_page(), "health")
            self._stack.add_named(self._build_processes_page(), "processes")

            self.connect("window-state-event", self._on_window_state)
            self.connect("map-event", lambda *_: self._set_polling(True))
            self.connect("unmap-event", lambda *_: self._set_polling(False))

            self._switch_page("mode")
            self._tick()
            self._set_polling(True)

        def _set_polling(self, active: bool) -> None:
            if active and not self._timer_id:
                self._paused = False
                self._timer_id = GLib.timeout_add(2000, self._tick)
            elif not active and self._timer_id:
                self._paused = True
                GLib.source_remove(self._timer_id)
                self._timer_id = 0

        def _on_window_state(self, _w, event) -> bool:
            hidden = bool(event.new_window_state & (Gdk.WindowState.ICONIFIED | Gdk.WindowState.WITHDRAWN))
            if hidden:
                self._set_polling(False)
            elif not self._timer_id:
                self._tick()
                self._set_polling(True)
            return False

        def _switch_page(self, page_id: str) -> None:
            self._stack.set_visible_child_name(page_id)
            for pid, btn in self._nav_buttons.items():
                ctx = btn.get_style_context()
                if pid == page_id:
                    ctx.add_class("pm-nav-active")
                else:
                    ctx.remove_class("pm-nav-active")
            if page_id == "health":
                self._refresh_health(manual=False)

        def _kpi_card(self, parent_box: Gtk.Box, title: str) -> Gtk.Label:
            box_k = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            box_k.get_style_context().add_class("pm-kpi-card")
            tl = Gtk.Label(xalign=0)
            tl.set_markup(f"<span size='small' alpha='65%'>{GLib.markup_escape_text(title)}</span>")
            vl = Gtk.Label(xalign=0)
            vl.get_style_context().add_class("pm-num")
            box_k.pack_start(tl, False, False, 0)
            box_k.pack_start(vl, False, False, 0)
            parent_box.pack_start(box_k, True, True, 0)
            return vl

        def _show_popover_text(self, anchor: Gtk.Widget, title: str, body_text: str) -> None:
            pop = Gtk.Popover.new(anchor)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.set_border_width(12)
            box.set_size_request(320, -1)
            tl = Gtk.Label(xalign=0)
            tl.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
            dl = Gtk.Label(label=body_text, xalign=0, wrap=True)
            dl.set_max_width_chars(44)
            box.pack_start(tl, False, False, 0)
            box.pack_start(dl, False, False, 0)
            pop.add(box)
            box.show_all()
            pop.popup()

        def _build_mode_page(self) -> Gtk.Box:
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            page.set_border_width(18)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            t = Gtk.Label(xalign=0)
            t.set_markup("<span size='large' weight='bold'>Mode Penggunaan Daya (TLP)</span>")
            hdr.pack_start(t, True, True, 0)

            self._auto_chk = Gtk.CheckButton(label="Otomatis: Performa saat tersambung AC, Super Hemat saat memakai baterai")
            self._auto_chk.set_active(bool(self._cfg.get("auto_switch", True)))
            self._auto_chk.connect("toggled", self._on_auto_toggled)
            hdr.pack_end(self._auto_chk, False, False, 0)
            page.pack_start(hdr, False, False, 0)

            cards_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
            self._profile_btns: dict[str, Gtk.Button] = {}
            self._profile_status_lbls: dict[str, Gtk.Label] = {}
            for key in PROFILES:
                meta = PROFILE_META[key]
                overlay = Gtk.Overlay()

                btn = Gtk.Button()
                btn.get_style_context().add_class("pm-profile-card")
                col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                tl = Gtk.Label(xalign=0)
                tl.set_markup(f"<b>{GLib.markup_escape_text(meta['title'])}</b>")
                sl = Gtk.Label(label=meta["short"], xalign=0)
                sl.set_opacity(0.75)
                st_lbl = Gtk.Label(xalign=0)
                st_lbl.set_opacity(0.9)
                col.pack_start(tl, False, False, 0)
                col.pack_start(sl, False, False, 0)
                col.pack_start(st_lbl, False, False, 0)
                btn.add(col)
                btn.connect("clicked", lambda _w, k=key: self._on_select_profile(k))
                overlay.add(btn)

                help_btn = Gtk.Button(label="?")
                help_btn.get_style_context().add_class("pm-help-btn")
                help_btn.set_halign(Gtk.Align.END)
                help_btn.set_valign(Gtk.Align.START)
                help_btn.set_margin_top(6)
                help_btn.set_margin_end(8)
                help_btn.set_tooltip_text("Lihat konfigurasi aktual yang diterapkan mode ini")
                help_btn.connect(
                    "clicked",
                    lambda w, k=key, m=meta: self._show_popover_text(
                        w,
                        f"Detail Mode {m['title']}",
                        describe_profile_effects(k, read_power_telemetry()["on_ac"]),
                    ),
                )
                overlay.add_overlay(help_btn)

                cards_row.pack_start(overlay, True, True, 0)
                self._profile_btns[key] = btn
                self._profile_status_lbls[key] = st_lbl
            page.pack_start(cards_row, False, False, 0)

            self._cmd_status_lbl = Gtk.Label(xalign=0, wrap=True)
            self._cmd_status_lbl.get_style_context().add_class("pm-cmd-bar")
            page.pack_start(self._cmd_status_lbl, False, False, 0)

            # Standardized KPI Row (exact same labels & format as Monitor page)
            kpi_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
            self._m_kpi_in = self._kpi_card(kpi_row, "DAYA MASUK (AC)")
            self._m_kpi_out = self._kpi_card(kpi_row, "PENGELUARAN DAYA")
            self._m_kpi_cap = self._kpi_card(kpi_row, "KAPASITAS &amp; ESTIMASI")
            self._m_kpi_health = self._kpi_card(kpi_row, "KESEHATAN BATERAI")
            page.pack_start(kpi_row, False, False, 0)

            # Compact Sparklines (full graphs only on Monitor & Grafik page)
            sp_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
            sp_in_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self._lbl_sp_in = Gtk.Label(xalign=0)
            self._mini_in_graph = PowerAreaGraph(self._hist_in, (0.86, 0.88, 0.91), "Daya Masuk", sparkline=True)
            sp_in_box.pack_start(self._lbl_sp_in, False, False, 0)
            sp_in_box.pack_start(self._mini_in_graph, False, False, 0)

            sp_out_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self._lbl_sp_out = Gtk.Label(xalign=0)
            self._mini_out_graph = PowerAreaGraph(self._hist_out, (0.89, 0.14, 0.10), "Pengeluaran Daya", sparkline=True)
            sp_out_box.pack_start(self._lbl_sp_out, False, False, 0)
            sp_out_box.pack_start(self._mini_out_graph, False, False, 0)

            sp_row.pack_start(sp_in_box, True, True, 0)
            sp_row.pack_start(sp_out_box, True, True, 0)
            page.pack_start(sp_row, False, False, 0)
            return page

        def _build_monitor_page(self) -> Gtk.Box:
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            page.set_border_width(18)

            kpi_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
            self._kpi_in = self._kpi_card(kpi_row, "DAYA MASUK (AC)")
            self._kpi_out = self._kpi_card(kpi_row, "PENGELUARAN DAYA")
            self._kpi_cap = self._kpi_card(kpi_row, "KAPASITAS &amp; ESTIMASI")
            self._kpi_health = self._kpi_card(kpi_row, "KESEHATAN BATERAI")
            page.pack_start(kpi_row, False, False, 0)

            g_in_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self._lbl_graph_in = Gtk.Label(xalign=0)
            self._graph_in = PowerAreaGraph(self._hist_in, (0.86, 0.88, 0.91), "Daya Masuk", sparkline=False, height=200)
            g_in_box.pack_start(self._lbl_graph_in, False, False, 0)
            g_in_box.pack_start(self._graph_in, True, True, 0)

            g_out_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self._lbl_graph_out = Gtk.Label(xalign=0)
            self._graph_out = PowerAreaGraph(self._hist_out, (0.89, 0.14, 0.10), "Pengeluaran Daya", sparkline=False, height=200)
            self._graph_out.set_spike_notes(self._hist_top_proc)
            g_out_box.pack_start(self._lbl_graph_out, False, False, 0)
            g_out_box.pack_start(self._graph_out, True, True, 0)

            page.pack_start(g_in_box, True, True, 0)
            page.pack_start(g_out_box, True, True, 0)
            return page

        def _build_health_page(self) -> Gtk.Box:
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            page.set_border_width(18)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            tl = Gtk.Label(xalign=0)
            tl.set_markup("<span size='large' weight='bold'>Analisis &amp; Info Kesehatan Baterai</span>")
            top.pack_start(tl, True, True, 0)

            self._health_time_lbl = Gtk.Label(xalign=1)
            self._health_time_lbl.set_opacity(0.75)

            health_help_btn = Gtk.Button(label="?")
            health_help_btn.get_style_context().add_class("pm-help-btn")
            health_help_btn.set_tooltip_text("Lihat sumber data & rumus kesehatan baterai")
            health_help_btn.connect(
                "clicked",
                lambda w: self._show_popover_text(
                    w,
                    "Sumber Data & Rumus Kesehatan Baterai",
                    (
                        f"Sumber: {self._last_tel.get('health_source', 'sysfs BAT0')}\n"
                        f"Rumus: {self._last_tel.get('health_formula', '—')}\n"
                        f"Catatan: bila hanya charge_* tersedia, dikalikan voltage_min_design (bukan voltage_now)."
                    ),
                ),
            )

            btn_upd = Gtk.Button(label="Perbarui")
            btn_upd.get_style_context().add_class("pm-pill-btn")
            btn_upd.connect("clicked", lambda *_: self._refresh_health(manual=True))

            top.pack_end(health_help_btn, False, False, 0)
            top.pack_end(btn_upd, False, False, 0)
            top.pack_end(self._health_time_lbl, False, False, 4)
            page.pack_start(top, False, False, 0)

            self._health_gauge = HealthGaugeBar()
            page.pack_start(self._health_gauge, False, False, 0)

            row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
            row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
            row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
            self._h_pct = self._kpi_card(row1, "KESEHATAN BATERAI")
            self._h_wear = self._kpi_card(row1, "TINGKAT AUS (WEAR)")
            self._h_full = self._kpi_card(row1, "KAPASITAS PENUH SAAT INI")
            self._h_design = self._kpi_card(row2, "KAPASITAS DESAIN PABRIK")
            self._h_now = self._kpi_card(row2, "ENERGI TERSISA")
            self._h_volt = self._kpi_card(row2, "TEGANGAN (SAAT INI / DESAIN)")
            self._h_model = self._kpi_card(row3, "MODEL &amp; PABRIKAN")
            self._h_tech = self._kpi_card(row3, "TEKNOLOGI &amp; SERI")
            self._h_cycles = self._kpi_card(row3, "SIKLUS PENGISIAN")

            for r in (row1, row2, row3):
                page.pack_start(r, False, False, 0)

            # "Arti angka ini" card
            meaning_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            meaning_card.get_style_context().add_class("pm-kpi-card")
            m_hdr = Gtk.Label(xalign=0)
            m_hdr.set_markup("<b>Arti angka ini</b>")
            self._h_meaning_lbl = Gtk.Label(xalign=0, wrap=True)
            self._h_meaning_lbl.set_opacity(0.85)
            meaning_card.pack_start(m_hdr, False, False, 0)
            meaning_card.pack_start(self._h_meaning_lbl, False, False, 0)
            page.pack_start(meaning_card, False, False, 0)

            # "Batas pengisian" card (shown only when supported by ThinkPad EC/TLP)
            self._thr_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            self._thr_card.get_style_context().add_class("pm-kpi-card")
            self._thr_card.set_no_show_all(True)
            t_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            th = Gtk.Label(xalign=0)
            th.set_markup("<b>Batas pengisian baterai (TLP / EC)</b>")
            ts = Gtk.Label(label="Mengurangi keausan baterai saat terus tersambung AC (mis. mulai 40%, berhenti 80%).", xalign=0, wrap=True)
            ts.set_opacity(0.75)
            t_col.pack_start(th, False, False, 0)
            t_col.pack_start(ts, False, False, 0)

            self._sp_start = Gtk.SpinButton.new_with_range(0, 95, 5)
            self._sp_stop = Gtk.SpinButton.new_with_range(10, 100, 5)
            btn_thr = Gtk.Button(label="Terapkan")
            btn_thr.get_style_context().add_class("pm-pill-btn")
            btn_thr.connect("clicked", self._on_apply_thresholds)

            self._thr_card.pack_start(t_col, True, True, 0)
            self._thr_card.pack_end(btn_thr, False, False, 0)
            self._thr_card.pack_end(self._sp_stop, False, False, 0)
            self._thr_card.pack_end(Gtk.Label(label="Berhenti (%):"), False, False, 0)
            self._thr_card.pack_end(self._sp_start, False, False, 0)
            self._thr_card.pack_end(Gtk.Label(label="Mulai (%):"), False, False, 0)
            page.pack_start(self._thr_card, False, False, 0)

            scroll.add(page)
            return scroll  # type: ignore[return-value]

        def _build_processes_page(self) -> Gtk.Box:
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            page.set_border_width(16)

            hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            hdr = Gtk.Label(xalign=0)
            hdr.set_markup("<span size='large' weight='bold'>Pemakai Daya Teratas (Per Aplikasi)</span>")
            self._proc_pause_lbl = Gtk.Label(label="", xalign=1)
            self._proc_pause_lbl.set_opacity(0.70)
            hdr_row.pack_start(hdr, True, True, 0)
            hdr_row.pack_end(self._proc_pause_lbl, False, False, 0)
            page.pack_start(hdr_row, False, False, 0)

            # Model: label, count, cpu_float, cpu_str, rss_float, rss_str, share_pct, est_w_float, est_w_str
            self._proc_store = Gtk.ListStore(str, int, float, str, float, str, float, float, str)
            self._proc_sort = Gtk.TreeModelSort(model=self._proc_store)
            self._proc_sort.set_sort_column_id(2, Gtk.SortType.DESCENDING)

            self._proc_view = Gtk.TreeView(model=self._proc_sort)
            self._proc_view.set_has_tooltip(True)
            self._proc_view.connect("enter-notify-event", lambda *_: self._set_proc_hover(True))
            self._proc_view.connect("leave-notify-event", lambda *_: self._set_proc_hover(False))

            col_app = Gtk.TreeViewColumn("Aplikasi", Gtk.CellRendererText(ypad=6, xpad=10), text=0)
            col_app.set_sort_column_id(0)
            col_app.set_expand(True)
            col_app.set_min_width(220)
            self._proc_view.append_column(col_app)

            r_cpu = Gtk.CellRendererText(ypad=6, xpad=10)
            r_cpu.set_property("family", "JetBrains Mono")
            col_cpu = Gtk.TreeViewColumn("CPU%", r_cpu, text=3)
            col_cpu.set_sort_column_id(2)
            col_cpu.set_min_width(95)
            self._proc_view.append_column(col_cpu)

            r_mem = Gtk.CellRendererText(ypad=6, xpad=10)
            r_mem.set_property("family", "JetBrains Mono")
            col_mem = Gtk.TreeViewColumn("Memori", r_mem, text=5)
            col_mem.set_sort_column_id(4)
            col_mem.set_min_width(115)
            self._proc_view.append_column(col_mem)

            col_est = Gtk.TreeViewColumn("Perkiraan (dari CPU%)")
            r_bar = Gtk.CellRendererProgress()
            r_watt = Gtk.CellRendererText(ypad=6, xpad=10)
            r_watt.set_property("family", "JetBrains Mono")
            col_est.pack_start(r_bar, True)
            col_est.pack_start(r_watt, False)
            col_est.add_attribute(r_bar, "value", 6)
            col_est.add_attribute(r_watt, "text", 8)
            col_est.set_sort_column_id(7)
            col_est.set_expand(True)
            col_est.set_min_width(250)
            col_est_btn = col_est.get_button()
            if col_est_btn is not None:
                col_est_btn.set_tooltip_text(
                    "Metode hitung: porsi CPU% tiap aplikasi dibanding total CPU% seluruh proses dikalikan daya sistem (Watt). Hanya perkiraan proporsional."
                )
            self._proc_view.set_tooltip_text(
                "Estimasi daya dihitung secara proporsional: (CPU% aplikasi ÷ total CPU%) × daya sistem (Watt)."
            )
            self._proc_view.append_column(col_est)

            sw = Gtk.ScrolledWindow()
            sw.add(self._proc_view)
            page.pack_start(sw, True, True, 0)
            return page

        def _set_proc_hover(self, hovering: bool) -> None:
            self._proc_hovered = hovering
            self._proc_pause_lbl.set_text("Pembaruan tabel dijeda saat kursor di atas baris" if hovering else "")

        def _on_apply_thresholds(self, _btn) -> None:
            start = int(self._sp_start.get_value())
            stop = int(self._sp_stop.get_value())
            if start >= stop:
                self._cmd_status_lbl.set_text("Gagal: ambang Mulai harus lebih kecil dari Berhenti.")
                return

            def done_cb(ok: bool) -> None:
                GLib.idle_add(lambda: self._refresh_health(manual=True) or False)
                msg = f"Batas pengisian {start}%–{stop}% diterapkan." if ok else "Penerapan batas pengisian dibatalkan atau gagal."
                GLib.idle_add(lambda: self._cmd_status_lbl.set_text(msg) or False)

            apply_charge_thresholds(start, stop, on_done=done_cb)

        def _refresh_health(self, manual: bool = False) -> None:
            tel = read_power_telemetry()
            self._last_tel = tel
            now_s = datetime.datetime.now().strftime("%H:%M:%S")
            self._health_time_lbl.set_text(f"Diperbarui: {now_s}")
            self._health_gauge.set_health(tel["health_pct"], tel["health_status_word"])

            self._h_pct.set_markup(f"<span size='large' weight='bold'>{tel['health_pct']:.1f}%</span> <span alpha='75%'>({tel['health_status_word']})</span>")
            self._h_wear.set_markup(f"<span size='large' weight='bold'>{tel['wear_pct']:.1f}%</span>")
            self._h_full.set_markup(f"<span size='large' weight='bold'>{tel['energy_full_wh']:.2f} Wh</span>")
            self._h_design.set_markup(f"<span size='large' weight='bold'>{tel['energy_design_wh']:.2f} Wh</span>")
            self._h_now.set_markup(f"<span size='large' weight='bold'>{tel['energy_now_wh']:.2f} Wh</span> <span alpha='75%'>({tel['capacity_pct']}%)</span>")
            self._h_volt.set_markup(f"<span size='large' weight='bold'>{tel['voltage_v']:.2f} V</span> <span alpha='75%'>/ {tel['voltage_min_v']:.2f} V</span>")
            self._h_model.set_markup(f"<b>{GLib.markup_escape_text(tel['model'])}</b>")
            self._h_tech.set_markup(f"<b>{GLib.markup_escape_text(tel['technology'])}</b> • SN {GLib.markup_escape_text(tel['serial'])}")
            self._h_cycles.set_markup(f"<b>{GLib.markup_escape_text(tel['cycle_text'])}</b>")

            if tel["health_pct"] >= 80.0:
                meaning = "Kapasitas penuh baterai masih di atas 80% kapasitas desain pabrik dan berada dalam kondisi normal untuk pemakaian harian."
            elif tel["health_pct"] >= 50.0:
                meaning = f"Kapasitas penuh baterai menyusut menjadi {tel['energy_full_wh']:.2f} Wh dari {tel['energy_design_wh']:.2f} Wh. Durasi pemakaian tanpa charger lebih singkat daripada baterai baru."
            else:
                meaning = (
                    f"Kapasitas penuh baterai kini tersisa {tel['energy_full_wh']:.2f} Wh ({tel['health_pct']:.1f}%) dari desain {tel['energy_design_wh']:.2f} Wh. "
                    "Baterai sudah jauh menurun dan rentan turun mendadak saat beban tinggi tanpa AC."
                )
            self._h_meaning_lbl.set_text(meaning)

            thr = tel["charge_thresholds"]
            if thr["supported"]:
                self._sp_start.set_value(thr["start"])
                self._sp_stop.set_value(thr["stop"])
                self._thr_card.show_all()
            else:
                self._thr_card.hide()

            if manual:
                self._cmd_status_lbl.set_text(f"Info kesehatan baterai diperbarui pada {now_s} ({tel['health_pct']:.1f}%).")

        def _on_auto_toggled(self, chk: Gtk.CheckButton) -> None:
            self._cfg["auto_switch"] = chk.get_active()
            save_power_config(self._cfg)
            self._last_on_ac = None
            self._tick()

        def _on_select_profile(self, key: str) -> None:
            tel = read_power_telemetry()
            if key not in allowed_profiles_for_power_source(tel["on_ac"]):
                return
            self._active_profile = key
            if tel["on_ac"]:
                self._cfg["ac_profile"] = key
            else:
                self._cfg["bat_profile"] = key
            save_power_config(self._cfg)
            res = apply_power_profile(key, tel["on_ac"], manual=True)
            self._cmd_status_lbl.set_markup(f"<b>Diterapkan:</b> {GLib.markup_escape_text(res['summary'])}")
            self._sync_profile_ui(tel["on_ac"])

        def _sync_profile_ui(self, on_ac: bool) -> None:
            allowed = allowed_profiles_for_power_source(on_ac)
            if self._active_profile not in allowed:
                self._active_profile = auto_profile_for_power_source(on_ac)

            for key, btn in self._profile_btns.items():
                is_ok = key in allowed
                btn.set_sensitive(is_ok)
                ctx = btn.get_style_context()
                if key == self._active_profile:
                    ctx.add_class("pm-profile-active")
                    self._profile_status_lbls[key].set_markup("<span foreground='#FECACA'>● Aktif</span>")
                elif not is_ok:
                    ctx.remove_class("pm-profile-active")
                    self._profile_status_lbls[key].set_text("Terkunci (butuh AC)")
                else:
                    ctx.remove_class("pm-profile-active")
                    self._profile_status_lbls[key].set_text("Klik untuk aktifkan")

            self._mode_badge.set_text(f"Mode: {PROFILE_META[self._active_profile]['title']}")

        def _tick(self) -> bool:
            if self._paused:
                return False
            tel = read_power_telemetry()
            self._last_tel = tel
            on_ac = tel["on_ac"]

            ac_ctx = self._ac_badge.get_style_context()
            if on_ac:
                ac_ctx.remove_class("pm-badge-alert")
                ac_ctx.add_class("pm-badge-neutral")
            else:
                ac_ctx.remove_class("pm-badge-neutral")
                ac_ctx.add_class("pm-badge-alert")
            self._ac_badge.set_text(tel["status_label"])

            if self._last_on_ac != on_ac:
                self._last_on_ac = on_ac
                if self._cfg.get("auto_switch", True):
                    self._active_profile = auto_profile_for_power_source(on_ac)
                    res = apply_power_profile(self._active_profile, on_ac, manual=False)
                    self._cmd_status_lbl.set_markup(
                        f"<b>Otomatis aktif:</b> {GLib.markup_escape_text(res['summary'])}"
                    )
            self._sync_profile_ui(on_ac)

            self._hist_in.append(tel["power_in_w"])
            self._hist_out.append(tel["power_out_w"])

            active_w = tel["power_out_w"] if tel["power_out_w"] > 0 else tel["power_w"]
            procs = aggregate_power_processes(active_w, limit=25)
            self._hist_top_proc.append(f"{procs[0]['app']} ({procs[0]['cpu']:.1f}%)" if procs else "")

            eta_str, eta_tip = format_eta_text(tel["eta_hours"], tel["status"], on_ac=on_ac, capacity_pct=tel["capacity_pct"])
            in_mk = f"<span size='large' weight='bold' foreground='#E5E7EB'>{tel['power_in_w']:.2f} W</span>"
            out_mk = f"<span size='large' weight='bold' foreground='#F87171'>{tel['power_out_w']:.2f} W</span>"
            cap_mk = f"<span size='large' weight='bold'>{tel['capacity_pct']}%</span> <span alpha='75%'>• {GLib.markup_escape_text(eta_str)}</span>"
            hlt_mk = f"<span size='large' weight='bold'>{tel['health_pct']:.1f}%</span> <span alpha='75%'>• {GLib.markup_escape_text(tel['health_status_word'])}</span>"

            for lbl, mk in (
                (self._m_kpi_in, in_mk), (self._m_kpi_out, out_mk),
                (self._m_kpi_cap, cap_mk), (self._m_kpi_health, hlt_mk),
                (self._kpi_in, in_mk), (self._kpi_out, out_mk),
                (self._kpi_cap, cap_mk), (self._kpi_health, hlt_mk),
            ):
                lbl.set_markup(mk)
            self._m_kpi_cap.set_tooltip_text(eta_tip)
            self._kpi_cap.set_tooltip_text(eta_tip)

            self._lbl_sp_in.set_markup(f"<b>Daya Masuk</b>  <span font_family='JetBrains Mono' foreground='#E5E7EB'>{tel['power_in_w']:.2f} W</span>")
            self._lbl_sp_out.set_markup(f"<b>Pengeluaran</b>  <span font_family='JetBrains Mono' foreground='#F87171'>{tel['power_out_w']:.2f} W</span>")
            self._lbl_graph_in.set_markup(f"<b>Grafik Daya Masuk (AC)</b>  <span font_family='JetBrains Mono' foreground='#E5E7EB'>{tel['power_in_w']:.2f} W</span>")
            self._lbl_graph_out.set_markup(f"<b>Grafik Pengeluaran Daya (Baterai)</b>  <span font_family='JetBrains Mono' foreground='#F87171'>{tel['power_out_w']:.2f} W</span>")

            empty_out = "Tidak ada pemakaian baterai (sedang tersambung AC)" if on_ac else None
            empty_in = "Tidak ada daya masuk (sedang memakai baterai)" if not on_ac else None
            self._graph_out.set_empty_message(empty_out)
            self._mini_out_graph.set_empty_message(empty_out)
            self._graph_in.set_empty_message(empty_in)
            self._mini_in_graph.set_empty_message(empty_in)

            for gr in (self._mini_in_graph, self._mini_out_graph, self._graph_in, self._graph_out):
                gr.queue_draw()

            if not self._proc_hovered:
                self._proc_store.clear()
                for row in procs:
                    self._proc_store.append([
                        row["label"],
                        row["count"],
                        row["cpu"],
                        f"{row['cpu']:.1f}%",
                        row["rss"],
                        f"{row['rss']:.1f} MiB",
                        int(round(min(100.0, row["share_pct"]))),
                        row["est_w"],
                        f"~{row['est_w']:.2f} W",
                    ])
            return True

    win = PowerWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui())
