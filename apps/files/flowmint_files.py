#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F8 Files — Windows 11 File Explorer with full Nemo daily parity in pure GTK3 + Gio."""

import datetime
import hashlib
import html
import json
import math
import mimetypes
import os
import pathlib
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import threading
import urllib.parse
import wave
import xml.etree.ElementTree as ET
import zipfile


def _as_gio_file(location):
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio

    if isinstance(location, pathlib.Path):
        return Gio.File.new_for_path(str(location))
    if isinstance(location, str):
        return Gio.File.new_for_uri(location) if "://" in location else Gio.File.new_for_path(location)
    return location


def _location_from_input(location):
    if isinstance(location, pathlib.Path):
        return location.expanduser()
    if isinstance(location, str):
        if "://" not in location:
            return pathlib.Path(location).expanduser()
        location = _as_gio_file(location)
    if hasattr(location, "get_uri") and hasattr(location, "query_info"):
        local_path = location.get_path()
        return pathlib.Path(local_path) if local_path else location
    raise TypeError(f"Lokasi tidak didukung: {location!r}")


def _location_uri(location) -> str:
    if isinstance(location, pathlib.Path):
        return location.resolve().as_uri()
    return location.get_uri()


def _location_display(location) -> str:
    if isinstance(location, pathlib.Path):
        return str(location)
    return location.get_uri()


def _location_name(location) -> str:
    if isinstance(location, pathlib.Path):
        return location.name
    return location.get_basename() or location.get_parse_name()


def _location_parent(location):
    if isinstance(location, pathlib.Path):
        return location.parent
    return location.get_parent() or location


def _location_is_dir(location) -> bool:
    if isinstance(location, pathlib.Path):
        return location.is_dir()
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio

    return location.query_file_type(Gio.FileQueryInfoFlags.NONE, None) == Gio.FileType.DIRECTORY


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".webm", ".mov", ".m4v", ".wmv"}
AUDIO_EXTS = {".mp3", ".flac", ".ogg", ".m4a", ".wav", ".opus"}
DOC_TEXT_EXTS = {".txt", ".md", ".py", ".js", ".ts", ".sh", ".json", ".css", ".html", ".xml", ".csv", ".ini", ".cfg", ".log", ".yaml", ".yml", ".sql"}
ARCHIVE_EXTS = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz"}

FOLDER_PALETTES = {
    "Emas Windows 11": ("#F5B731", "#D99416"),
    "Merah FlowMint": ("#E2231A", "#A81610"),
    "Biru": ("#38BDF8", "#0284C7"),
    "Hijau": ("#34D399", "#059669"),
    "Ungu": ("#A78BFA", "#7C3AED"),
}

SIDEBAR_COLORS = {
    "Home": "#4CC2FF",
    "Desktop": "#60CDFF",
    "Downloads": "#34D399",
    "Documents": "#F5B731",
    "Pictures": "#C084FC",
    "Music": "#F472B6",
    "Videos": "#FB7185",
    "Trash": "#94A3B8",
    "Drive": "#38BDF8",
    "Bookmark": "#FBBF24",
}

VIEW_PRESETS = {
    1: ("grid", 96, "Ikon Ekstra Besar"),
    2: ("grid", 64, "Ikon Besar"),
    3: ("grid", 48, "Ikon Sedang"),
    4: ("grid", 32, "Ikon Kecil"),
    5: ("details", 20, "Daftar Detail"),
    6: ("details", 20, "Daftar Detail"),
}

DEFAULT_CONFIG = {
    "show_thumbnails": True,
    "show_hidden": False,
    "confirm_trash": True,
    "folder_color": "Emas Windows 11",
    "view_preset": 2,
    "show_details_pane": True,
    "pinned_folders": None,
}


def default_pinned_paths(home: pathlib.Path | None = None) -> list[str]:
    base = home or pathlib.Path.home()
    return [str(base / name) for name in ("Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")]


def get_pinned_folders(cfg: dict[str, object], home: pathlib.Path | None = None) -> list[tuple[str, str, pathlib.Path]]:
    raw = cfg.get("pinned_folders")
    paths_str = list(raw) if isinstance(raw, list) else default_pinned_paths(home)
    kind_map = {
        "Desktop": "Desktop",
        "Downloads": "Downloads",
        "Documents": "Documents",
        "Pictures": "Pictures",
        "Music": "Music",
        "Videos": "Videos",
    }
    out: list[tuple[str, str, pathlib.Path]] = []
    seen: set[str] = set()
    for s in paths_str:
        p = pathlib.Path(s).expanduser()
        key = str(p)
        if key in seen or not p.is_dir():
            continue
        seen.add(key)
        kind = kind_map.get(p.name, "Documents")
        out.append((p.name or "/", kind, p))
    return out


def get_drive_usage(path: pathlib.Path) -> tuple[int, int, int, float]:
    """Return (total_bytes, used_bytes, free_bytes, used_fraction) for a mounted path."""
    try:
        u = shutil.disk_usage(path)
        frac = (u.used / u.total) if u.total > 0 else 0.0
        return u.total, u.used, u.free, max(0.0, min(1.0, frac))
    except OSError:
        return 0, 0, 0, 0.0


TAG_COLORS = {
    "Penting": ("#E2231A", "🔴"),
    "Kerja": ("#F5B731", "🟡"),
    "Desain": ("#38BDF8", "🔵"),
    "Selesai": ("#34D399", "🟢"),
}


def tags_file(path: pathlib.Path | None = None) -> pathlib.Path:
    return path or (pathlib.Path.home() / ".config/flowmint/file-tags.json")


def load_file_tags(path: pathlib.Path | None = None) -> dict[str, str]:
    p = tags_file(path)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def save_file_tags(tags: dict[str, str], path: pathlib.Path | None = None) -> pathlib.Path:
    p = tags_file(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(tags, indent=2) + "\n", encoding="utf-8")
    return p


def set_file_tag(target: pathlib.Path, tag_name: str | None, path: pathlib.Path | None = None) -> dict[str, str]:
    tags = load_file_tags(path)
    key = str(target.resolve())
    if tag_name:
        tags[key] = tag_name
    else:
        tags.pop(key, None)
    save_file_tags(tags, path)
    return tags


def config_path() -> pathlib.Path:
    return pathlib.Path.home() / ".config/flowmint/files.json"


def thumb_cache_dir() -> pathlib.Path:
    d = pathlib.Path.home() / ".cache/flowmint/thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_config(path: pathlib.Path | None = None) -> dict[str, object]:
    cfg = dict(DEFAULT_CONFIG)
    p = path or config_path()
    if p.is_file():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def save_config(cfg: dict[str, object], path: pathlib.Path | None = None) -> pathlib.Path:
    p = path or config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return p


def ensure_modal_sound_wav(cache_dir: pathlib.Path | None = None) -> pathlib.Path:
    base = cache_dir or (pathlib.Path.home() / ".cache/flowmint")
    base.mkdir(parents=True, exist_ok=True)
    wav_path = base / "flowmint-modal-ding.wav"
    if wav_path.is_file():
        return wav_path

    sr = 22050
    dur = 0.16
    n_samples = int(sr * dur)
    frames = bytearray()
    for i in range(n_samples):
        t = i / sr
        env = math.exp(-t * 24.0)
        sample = env * (0.45 * math.sin(2.0 * math.pi * 523.25 * t) + 0.30 * math.sin(2.0 * math.pi * 659.25 * t))
        frames.extend(struct.pack("<h", max(-32767, min(32767, int(sample * 14000)))))

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return wav_path


def play_flowmint_modal_sound() -> None:
    try:
        wav = ensure_modal_sound_wav()
        if shutil.which("paplay"):
            subprocess.Popen(["paplay", str(wav)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    except Exception:
        pass
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk

        Gdk.beep()
    except Exception:
        pass


def parse_uri_list(text: str) -> list[pathlib.Path]:
    """Parse text/uri-list or x-special/gnome-copied-files URIs into local Paths."""
    paths: list[pathlib.Path] = []
    for line in text.splitlines():
        ln = line.strip()
        if not ln or ln.startswith("#") or ln in ("copy", "cut"):
            continue
        if ln.startswith("file://"):
            parsed = urllib.parse.urlparse(ln)
            paths.append(pathlib.Path(urllib.parse.unquote(parsed.path)))
    return paths


def encode_gnome_clipboard(mode: str, paths: list[pathlib.Path]) -> str:
    uris = [p.resolve().as_uri() for p in paths]
    return "\n".join([mode, *uris])


def calculate_tree_stats(target: pathlib.Path) -> tuple[int, int, int]:
    """Return (total_bytes, file_count, dir_count) recursively."""
    if target.is_file() or target.is_symlink():
        try:
            return target.stat().st_size, 1, 0
        except OSError:
            return 0, 1, 0
    total_bytes, files, dirs = 0, 0, 0
    for root, dnames, fnames in os.walk(target):
        dirs += len(dnames)
        for fn in fnames:
            files += 1
            try:
                total_bytes += (pathlib.Path(root) / fn).stat().st_size
            except OSError:
                continue
    return total_bytes, files, dirs


def restore_from_trash(trash_file: pathlib.Path, trash_root: pathlib.Path | None = None) -> pathlib.Path:
    """Restore a file from Trash/files back to its original path using Trash/info/<name>.trashinfo."""
    base = trash_root or (pathlib.Path.home() / ".local/share/Trash")
    info_file = base / "info" / f"{trash_file.name}.trashinfo"
    orig_path = pathlib.Path.home() / trash_file.name
    if info_file.is_file():
        for line in info_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("Path="):
                raw = urllib.parse.unquote(line.split("=", 1)[1].strip())
                orig_path = pathlib.Path(raw) if raw.startswith("/") else (pathlib.Path.home() / raw)
                break
    orig_path.parent.mkdir(parents=True, exist_ok=True)
    dst = unique_target(orig_path.parent, orig_path.name)
    shutil.move(str(trash_file), str(dst))
    if info_file.exists():
        info_file.unlink(missing_ok=True)
    return dst


def empty_trash(trash_root: pathlib.Path | None = None) -> int:
    base = trash_root or (pathlib.Path.home() / ".local/share/Trash")
    removed = 0
    for sub in ("files", "info"):
        d = base / sub
        if not d.is_dir():
            continue
        for child in list(d.iterdir()):
            try:
                shutil.rmtree(child) if (child.is_dir() and not child.is_symlink()) else child.unlink()
                if sub == "files":
                    removed += 1
            except OSError:
                continue
    return removed


def read_document_preview(path: pathlib.Path, max_chars: int = 1200) -> str:
    ext = path.suffix.lower()
    if ext == ".docx":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paragraphs = []
            for p in root.iter():
                if p.tag.endswith("}p"):
                    texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                    if texts:
                        paragraphs.append("".join(texts))
                    if sum(len(x) for x in paragraphs) >= max_chars:
                        break
            return "\n".join(paragraphs)[:max_chars]
        except Exception:
            return ""
    if ext in DOC_TEXT_EXTS:
        try:
            raw = path.read_bytes()[: max_chars * 2]
            if b"\x00" in raw:
                return ""
            return raw.decode("utf-8", errors="replace")[:max_chars]
        except OSError:
            return ""
    return ""


def extract_mp3_cover_bytes(path: pathlib.Path) -> bytes | None:
    if path.suffix.lower() != ".mp3":
        return None
    try:
        data = path.read_bytes()[:512 * 1024]
    except OSError:
        return None
    if not data.startswith(b"ID3"):
        return None
    idx = data.find(b"APIC")
    if idx == -1:
        return None
    chunk = data[idx:]
    for sig, end_sig in ((b"\xff\xd8\xff", b"\xff\xd9"), (b"\x89PNG\r\n\x1a\n", b"IEND\xaeB`\x82")):
        start = chunk.find(sig)
        if start != -1:
            end = chunk.find(end_sig, start)
            if end != -1:
                return chunk[start : end + len(end_sig)]
            return chunk[start:]
    return None


def generate_media_thumbnail_file(path: pathlib.Path) -> pathlib.Path | None:
    try:
        st = path.stat()
    except OSError:
        return None
    key = hashlib.md5(f"{path}:{st.st_mtime_ns}:{st.st_size}".encode("utf-8")).hexdigest()
    ext = path.suffix.lower()
    cache_png = thumb_cache_dir() / f"{key}.png"
    if cache_png.is_file():
        return cache_png

    if ext in VIDEO_EXTS and shutil.which("ffmpegthumbnailer"):
        res = subprocess.run(
            ["ffmpegthumbnailer", "-i", str(path), "-o", str(cache_png), "-s", "192", "-q", "7"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=8,
        )
        if res.returncode == 0 and cache_png.is_file():
            return cache_png

    if ext == ".pdf" and shutil.which("pdftoppm"):
        prefix = thumb_cache_dir() / key
        res = subprocess.run(
            ["pdftoppm", "-png", "-singlefile", "-f", "1", "-l", "1", "-scale-to", "192", str(path), str(prefix)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=8,
        )
        if res.returncode == 0 and cache_png.is_file():
            return cache_png

    if ext == ".mp3":
        cover = extract_mp3_cover_bytes(path)
        if cover:
            cache_png.write_bytes(cover)
            return cache_png

    return None


def render_document_thumb_svg(path: pathlib.Path, preview_text: str) -> bytes:
    ext_badge = (path.suffix.lstrip(".") or "TXT").upper()[:5]
    lines = [ln.strip()[:20] for ln in preview_text.splitlines() if ln.strip()][:5]
    text_svg = ""
    for i, ln in enumerate(lines):
        y = 34 + i * 10
        text_svg += f'<text x="20" y="{y}" font-family="monospace" font-size="7" fill="#2d3139">{html.escape(ln)}</text>'
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">'
        '<path d="M18 8h42l18 18v62a4 4 0 0 1-4 4H18a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4z" fill="#f3f4f6" stroke="#d1d5db" stroke-width="2"/>'
        '<path d="M60 8v14a4 4 0 0 0 4 4h14z" fill="#d1d5db"/>'
        f'{text_svg}'
        '<rect x="14" y="72" width="64" height="16" rx="3" fill="#E2231A"/>'
        f'<text x="46" y="83" text-anchor="middle" font-family="sans-serif" font-weight="bold" font-size="9" fill="#ffffff">{html.escape(ext_badge)}</text>'
        '</svg>'
    )
    return svg.encode("utf-8")


def render_folder_svg(primary: str, shadow: str, glyph: str = "") -> bytes:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">'
        f'<path d="M10 22c0-4.4 3.6-8 8-8h22l8 8h30c4.4 0 8 3.6 8 8v44c0 4.4-3.6 8-8 8H18c-4.4 0-8-3.6-8-8V22z" fill="{shadow}"/>'
        f'<rect x="10" y="30" width="76" height="52" rx="8" fill="{primary}"/>'
        f'<rect x="10" y="30" width="76" height="6" rx="3" fill="#ffffff" fill-opacity="0.22"/>'
        f'{glyph}'
        f'</svg>'
    )
    return svg.encode("utf-8")


def render_sidebar_icon_svg(kind: str, color: str) -> bytes:
    glyphs = {
        "Home": f'<path d="M12 46L48 16l36 30v34a6 6 0 0 1-6 6H58V60H38v26H18a6 6 0 0 1-6-6V46z" fill="{color}"/>',
        "Desktop": f'<rect x="10" y="18" width="76" height="50" rx="7" fill="{color}"/><rect x="16" y="24" width="64" height="38" rx="3" fill="#18181f" fill-opacity="0.35"/><rect x="34" y="72" width="28" height="6" rx="3" fill="{color}"/>',
        "Downloads": f'<rect x="14" y="68" width="68" height="12" rx="5" fill="{color}"/><path d="M48 16v40m0 0l-16-16m16 16l16-16" fill="none" stroke="{color}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>',
        "Documents": f'<path d="M22 12h34l18 18v54a6 6 0 0 1-6 6H22a6 6 0 0 1-6-6V18a6 6 0 0 1 6-6z" fill="{color}"/><path d="M28 44h40M28 58h40M28 72h26" stroke="#18181f" stroke-opacity="0.45" stroke-width="6" stroke-linecap="round"/>',
        "Pictures": f'<rect x="10" y="18" width="76" height="60" rx="9" fill="{color}"/><circle cx="32" cy="38" r="7" fill="#ffffff" fill-opacity="0.85"/><path d="M18 70l20-22 16 16 12-12 14 18H18z" fill="#18181f" fill-opacity="0.35"/>',
        "Music": f'<path d="M36 66V24l42-8v42" fill="none" stroke="{color}" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/><circle cx="28" cy="68" r="11" fill="{color}"/><circle cx="70" cy="60" r="11" fill="{color}"/>',
        "Videos": f'<rect x="10" y="20" width="76" height="56" rx="10" fill="{color}"/><polygon points="40,34 66,48 40,62" fill="#18181f" fill-opacity="0.45"/>',
        "Trash": f'<path d="M20 26h56l-5 56a6 6 0 0 1-6 6H31a6 6 0 0 1-6-6l-5-56z" fill="{color}"/><rect x="14" y="16" width="68" height="8" rx="4" fill="{color}"/><rect x="36" y="8" width="24" height="6" rx="3" fill="{color}"/>',
        "Drive": f'<rect x="10" y="28" width="76" height="40" rx="8" fill="{color}"/><rect x="18" y="48" width="42" height="8" rx="4" fill="#18181f" fill-opacity="0.35"/><circle cx="72" cy="52" r="5" fill="#ffffff"/>',
        "Bookmark": f'<path d="M48 12l11.2 22.7L84 38.3 66 55.8l4.3 24.8L48 68.8 25.7 80.6 30 55.8 12 38.3l24.8-3.6L48 12z" fill="{color}"/>',
    }
    body = glyphs.get(kind, glyphs["Drive"])
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">{body}</svg>'.encode("utf-8")


def bookmarks_file(path: pathlib.Path | None = None) -> pathlib.Path:
    return path or (pathlib.Path.home() / ".config/gtk-3.0/bookmarks")


def load_bookmarks(path: pathlib.Path | None = None) -> list[tuple[str, pathlib.Path]]:
    bm_path = bookmarks_file(path)
    if not bm_path.is_file():
        return []
    result: list[tuple[str, pathlib.Path]] = []
    seen: set[str] = set()
    for line in bm_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = line.strip()
        if not ln or not ln.startswith("file://"):
            continue
        parts = ln.split(" ", 1)
        uri = parts[0]
        local = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
        key = str(local)
        if key in seen or not local.is_dir():
            continue
        seen.add(key)
        label = parts[1].strip() if len(parts) > 1 and parts[1].strip() else (local.name or "/")
        result.append((label, local))
    return result


def add_bookmark(target: pathlib.Path, label: str | None = None, path: pathlib.Path | None = None) -> bool:
    resolved = target.resolve()
    if not resolved.is_dir():
        return False
    bm_path = bookmarks_file(path)
    bm_path.parent.mkdir(parents=True, exist_ok=True)
    existing = bm_path.read_text(encoding="utf-8", errors="ignore").splitlines() if bm_path.is_file() else []
    uri = resolved.as_uri()
    if any(ln.strip().split(" ", 1)[0] == uri for ln in existing):
        return False
    entry = f"{uri} {label.strip()}" if label and label.strip() else uri
    existing.append(entry)
    bm_path.write_text("\n".join(existing) + "\n", encoding="utf-8")
    return True


def remove_bookmark(target: pathlib.Path, path: pathlib.Path | None = None) -> bool:
    bm_path = bookmarks_file(path)
    if not bm_path.is_file():
        return False
    uri = target.resolve().as_uri()
    lines = bm_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    kept = [ln for ln in lines if ln.strip().split(" ", 1)[0] != uri]
    if len(kept) == len(lines):
        return False
    bm_path.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
    return True


def build_open_as_root_cmd(target: pathlib.Path, exe_path: pathlib.Path | None = None) -> list[str]:
    display = os.environ.get("DISPLAY", ":0")
    xauth = os.environ.get("XAUTHORITY", str(pathlib.Path.home() / ".Xauthority"))
    installed = exe_path or (pathlib.Path.home() / ".local/bin/flowmint-files")
    if installed.is_file():
        runner = [str(installed)]
    else:
        runner = [sys.executable, str(pathlib.Path(__file__).resolve())]
    return ["pkexec", "env", f"DISPLAY={display}", f"XAUTHORITY={xauth}", *runner, str(target.resolve())]


def search_recursive(
    root_dir: pathlib.Path,
    query: str,
    show_hidden: bool = False,
    max_results: int = 300,
    cancel_event: threading.Event | None = None,
) -> list[dict[str, object]]:
    q = query.strip().lower()
    if not q or not root_dir.is_dir():
        return []
    base = root_dir.resolve()
    found: list[dict[str, object]] = []
    for cur, dnames, fnames in os.walk(base):
        if cancel_event and cancel_event.is_set():
            break
        if not show_hidden:
            dnames[:] = [d for d in dnames if not d.startswith(".")]
            fnames = [f for f in fnames if not f.startswith(".")]
        cur_p = pathlib.Path(cur)
        for name, is_dir in [(d, True) for d in dnames] + [(f, False) for f in fnames]:
            if cancel_event and cancel_event.is_set():
                return found
            if q not in name.lower():
                continue
            full = cur_p / name
            try:
                st = full.stat()
                size_bytes = 0 if is_dir else st.st_size
                mtime_ts = st.st_mtime
                mtime_str = datetime.datetime.fromtimestamp(mtime_ts).strftime("%d/%m/%Y %H:%M")
            except OSError:
                size_bytes, mtime_ts, mtime_str = 0, 0.0, "-"
            icon, ftype = guess_icon_and_type(full, is_dir)
            try:
                rel = str(full.relative_to(base))
            except ValueError:
                rel = name
            found.append({
                "name": rel,
                "path": str(full),
                "is_dir": is_dir,
                "size_bytes": size_bytes,
                "size": "" if is_dir else format_size(size_bytes),
                "mtime_ts": mtime_ts,
                "mtime": mtime_str,
                "icon": icon,
                "type": ftype,
            })
            if len(found) >= max_results:
                return found
    return found


def get_shortcuts(home: pathlib.Path | None = None) -> list[tuple[str, str, pathlib.Path]]:
    base = home or pathlib.Path.home()
    return [
        ("Home", "Home", base),
        ("Desktop", "Desktop", base / "Desktop"),
        ("Downloads", "Downloads", base / "Downloads"),
        ("Documents", "Documents", base / "Documents"),
        ("Pictures", "Pictures", base / "Pictures"),
        ("Music", "Music", base / "Music"),
        ("Videos", "Videos", base / "Videos"),
    ]


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def guess_icon_and_type(path: pathlib.Path, is_dir: bool) -> tuple[str, str]:
    if is_dir:
        return "folder", "Folder"
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image-x-generic", f"Gambar ({ext.lstrip('.').upper()})"
    if ext in VIDEO_EXTS:
        return "video-x-generic", "Video"
    if ext in AUDIO_EXTS:
        return "audio-x-generic", "Musik / Audio"
    if ext == ".pdf":
        return "application-pdf", "Dokumen PDF"
    if ext == ".docx":
        return "x-office-document", "Dokumen Word"
    if ext in ARCHIVE_EXTS:
        return "package-x-generic", "Arsip"
    if ext in {".exe", ".msi"}:
        return "application-x-ms-dos-executable", "Aplikasi Windows"
    if ext == ".apk":
        return "application-vnd.android.package-archive", "Paket Android"
    if ext == ".deb":
        return "application-x-deb", "Paket Debian"
    if ext in DOC_TEXT_EXTS:
        return "text-x-script", f"Dokumen ({ext.lstrip('.').upper()})"
    mime, _ = mimetypes.guess_type(str(path))
    if mime and mime.startswith("text/"):
        return "text-x-generic", "Dokumen Teks"
    return "text-x-generic", f"File {ext.lstrip('.').upper()}" if ext else "File"


def list_directory(
    path,
    show_hidden: bool = False,
    sort_by: str = "name",
    descending: bool = False,
) -> list[dict[str, object]]:
    if not isinstance(path, pathlib.Path):
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        attributes = "standard::name,standard::type,standard::size,standard::content-type,time::modified"
        enumerator = path.enumerate_children(attributes, Gio.FileQueryInfoFlags.NONE, None)
        items = []
        try:
            while info := enumerator.next_file(None):
                name = info.get_name()
                if not show_hidden and name.startswith("."):
                    continue
                is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
                size_bytes = 0 if is_dir else info.get_size()
                mtime_ts = info.get_attribute_uint64("time::modified")
                mtime = datetime.datetime.fromtimestamp(mtime_ts).strftime("%d/%m/%Y %H:%M") if mtime_ts else "-"
                icon, ftype = guess_icon_and_type(pathlib.Path(name), is_dir)
                child = path.get_child(name)
                items.append({
                    "name": name,
                    "path": child.get_uri(),
                    "is_dir": is_dir,
                    "icon": icon,
                    "type": ftype,
                    "size_bytes": size_bytes,
                    "size": "" if is_dir else format_size(size_bytes),
                    "mtime_ts": mtime_ts,
                    "mtime": mtime,
                })
        finally:
            enumerator.close(None)

        if sort_by == "mtime":
            key_fn = lambda x: (not bool(x["is_dir"]), float(x["mtime_ts"]))
        elif sort_by == "size":
            key_fn = lambda x: (not bool(x["is_dir"]), int(x["size_bytes"]), str(x["name"]).lower())
        elif sort_by == "type":
            key_fn = lambda x: (not bool(x["is_dir"]), str(x["type"]).lower(), str(x["name"]).lower())
        else:
            key_fn = lambda x: (not bool(x["is_dir"]), str(x["name"]).lower())
        items.sort(key=key_fn, reverse=descending)
        if descending:
            items = [x for x in items if x["is_dir"]] + [x for x in items if not x["is_dir"]]
        return items

    items: list[dict[str, object]] = []
    if not path.is_dir():
        return items
    try:
        entries = list(path.iterdir())
    except PermissionError:
        return items

    for entry in entries:
        if not show_hidden and entry.name.startswith("."):
            continue
        try:
            st = entry.stat()
            is_dir = entry.is_dir()
            mtime_ts = st.st_mtime
            mtime = datetime.datetime.fromtimestamp(mtime_ts).strftime("%d/%m/%Y %H:%M")
            size_bytes = 0 if is_dir else st.st_size
            size_str = "" if is_dir else format_size(size_bytes)
        except OSError:
            is_dir = False
            mtime_ts = 0.0
            mtime = "-"
            size_bytes = 0
            size_str = "-"
        icon, ftype = guess_icon_and_type(entry, is_dir)
        items.append({
            "name": entry.name,
            "path": str(entry),
            "is_dir": is_dir,
            "icon": icon,
            "type": ftype,
            "size_bytes": size_bytes,
            "size": size_str,
            "mtime_ts": mtime_ts,
            "mtime": mtime,
        })

    if sort_by == "mtime":
        key_fn = lambda x: (not bool(x["is_dir"]), float(x["mtime_ts"]))
    elif sort_by == "size":
        key_fn = lambda x: (not bool(x["is_dir"]), int(x["size_bytes"]), str(x["name"]).lower())
    elif sort_by == "type":
        key_fn = lambda x: (not bool(x["is_dir"]), str(x["type"]).lower(), str(x["name"]).lower())
    else:
        key_fn = lambda x: (not bool(x["is_dir"]), str(x["name"]).lower())

    items.sort(key=key_fn, reverse=descending)
    if descending:
        items = [x for x in items if x["is_dir"]] + [x for x in items if not x["is_dir"]]
    return items


def unique_target(dst_dir: pathlib.Path, name: str) -> pathlib.Path:
    cand = dst_dir / name
    if not cand.exists():
        return cand
    stem, suffix = cand.stem, cand.suffix
    idx = 1
    while True:
        alt = dst_dir / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def create_folder(parent: pathlib.Path, name: str) -> pathlib.Path:
    target = unique_target(parent, name.strip() or "Folder Baru")
    target.mkdir(parents=False, exist_ok=False)
    return target


def create_text_file(parent: pathlib.Path, name: str) -> pathlib.Path:
    target = unique_target(parent, name.strip() or "Dokumen Baru.txt")
    target.write_text("", encoding="utf-8")
    return target


def rename_item(src: pathlib.Path, new_name: str) -> pathlib.Path:
    clean = new_name.strip()
    if not clean or "/" in clean:
        raise ValueError("Nama tidak valid")
    dst = src.parent / clean
    if dst.exists() and dst != src:
        raise FileExistsError(f"'{clean}' sudah ada")
    src.rename(dst)
    return dst


def copy_items(sources: list[pathlib.Path], dst_dir: pathlib.Path) -> list[pathlib.Path]:
    created: list[pathlib.Path] = []
    for src in sources:
        if not src.exists():
            continue
        dst = unique_target(dst_dir, src.name)
        shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)
        created.append(dst)
    return created


def move_items(sources: list[pathlib.Path], dst_dir: pathlib.Path) -> list[pathlib.Path]:
    moved: list[pathlib.Path] = []
    for src in sources:
        if not src.exists() or src.parent.resolve() == dst_dir.resolve():
            continue
        dst = unique_target(dst_dir, src.name)
        shutil.move(str(src), str(dst))
        moved.append(dst)
    return moved


def trash_item(target: pathlib.Path) -> bool:
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        return bool(Gio.File.new_for_path(str(target)).trash(None))
    except Exception:
        return False


def move_to_trash(targets: list[pathlib.Path]) -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    moved: list[pathlib.Path] = []
    failed: list[pathlib.Path] = []
    for target in targets:
        if trash_item(target):
            moved.append(target)
        else:
            failed.append(target)
    return moved, failed


def compress_to_zip(sources: list[pathlib.Path], dst_dir: pathlib.Path, archive_name: str = "arsip.zip") -> pathlib.Path:
    if not archive_name.endswith(".zip"):
        archive_name += ".zip"
    out = unique_target(dst_dir, archive_name)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for src in sources:
            if src.is_dir():
                for p in src.rglob("*"):
                    if p.is_file():
                        zf.write(p, arcname=p.relative_to(src.parent))
            elif src.is_file():
                zf.write(src, arcname=src.name)
    return out


def extract_archive(archive: pathlib.Path, dst_dir: pathlib.Path) -> pathlib.Path:
    out_dir = unique_target(dst_dir, archive.stem)
    out_dir.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(out_dir)
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive, "r:*") as tf:
            tf.extractall(out_dir, filter="data")
    else:
        raise ValueError("Format arsip tidak didukung")
    return out_dir


def compress_archive(sources: list[pathlib.Path], dst_dir: pathlib.Path, archive_name: str = "arsip.zip") -> pathlib.Path:
    """Create .zip (default) or .tar / .tar.gz / .tgz / .tar.bz2 / .tar.xz depending on the file name."""
    low = archive_name.lower()
    modes = {".tar.gz": "w:gz", ".tgz": "w:gz", ".tar.bz2": "w:bz2", ".tar.xz": "w:xz", ".tar": "w"}
    for ext, mode in modes.items():
        if low.endswith(ext):
            out = unique_target(dst_dir, archive_name)
            with tarfile.open(out, mode) as tf:
                for src in sources:
                    tf.add(src, arcname=src.name)
            return out
    return compress_to_zip(sources, dst_dir, archive_name)


def duplicate_item(src: pathlib.Path) -> pathlib.Path:
    """Copy next to the original as 'name (salinan).ext' (numbered if taken)."""
    base = f"{src.stem} (salinan){src.suffix}" if not src.is_dir() else f"{src.name} (salinan)"
    dst = unique_target(src.parent, base)
    shutil.copytree(src, dst, symlinks=True) if src.is_dir() else shutil.copy2(src, dst)
    return dst


def make_symlink(src: pathlib.Path, dst_dir: pathlib.Path) -> pathlib.Path:
    link = unique_target(dst_dir, f"Tautan ke {src.name}")
    link.symlink_to(src.resolve())
    return link


def select_by_pattern(names: list[str], pattern: str) -> list[int]:
    """Indexes of names matching a glob pattern (case-insensitive); a bare word means '*word*'."""
    import fnmatch

    pat = pattern.strip().lower()
    if not pat:
        return []
    if not any(c in pat for c in "*?["):
        pat = f"*{pat}*"
    return [i for i, n in enumerate(names) if fnmatch.fnmatch(n.lower(), pat)]


def batch_rename_plan(names: list[str], mode: str, a: str = "", b: str = "", start: int = 1) -> list[str]:
    """New names for a batch. mode: replace (a→b) | prefix (a) | suffix (a, before extension) | number (a='Foto {n}' template)."""
    out: list[str] = []
    for i, name in enumerate(names):
        p = pathlib.PurePath(name)
        stem, ext = p.stem, p.suffix
        if mode == "replace":
            new = name.replace(a, b) if a else name
        elif mode == "prefix":
            new = f"{a}{name}"
        elif mode == "suffix":
            new = f"{stem}{a}{ext}"
        elif mode == "number":
            tpl = a or "{n}"
            try:
                new = tpl.format(n=start + i) + ext
            except (KeyError, IndexError, ValueError):
                new = f"{tpl}{start + i}{ext}"
        else:
            raise ValueError(f"Mode tidak dikenal: {mode}")
        out.append(new)
    return out


def apply_batch_rename(paths: list[pathlib.Path], new_names: list[str]) -> list[tuple[pathlib.Path, pathlib.Path]]:
    """Rename all or none: validates names/collisions first, uses temp names so swaps work. Returns (old, new) pairs."""
    if len(paths) != len(new_names):
        raise ValueError("Jumlah nama tidak cocok")
    if len(set(new_names)) != len(new_names):
        raise ValueError("Ada nama hasil yang kembar")
    olds = {p.name for p in paths}
    for p, n in zip(paths, new_names):
        if not n.strip() or "/" in n:
            raise ValueError(f"Nama tidak valid: '{n}'")
        if (p.parent / n).exists() and n not in olds:
            raise FileExistsError(f"'{n}' sudah ada")
    pairs = [(p, p.parent / n) for p, n in zip(paths, new_names) if p.name != n]
    temps = []
    for i, (old, _new) in enumerate(pairs):
        tmp = old.parent / f".fm-rename-{os.getpid()}-{i}"
        old.rename(tmp)
        temps.append(tmp)
    for tmp, (_old, new) in zip(temps, pairs):
        tmp.rename(new)
    return pairs


def find_trash_entry(original: pathlib.Path, trash_root: pathlib.Path | None = None) -> pathlib.Path | None:
    """Locate the Trash/files entry whose .trashinfo Path= equals the original path (newest first)."""
    base = trash_root or (pathlib.Path.home() / ".local/share/Trash")
    info_dir = base / "info"
    if not info_dir.is_dir():
        return None
    target = str(original.absolute())
    infos = sorted(info_dir.glob("*.trashinfo"), key=lambda f: f.stat().st_mtime, reverse=True)
    for info in infos:
        for line in info.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("Path=") and urllib.parse.unquote(line.split("=", 1)[1].strip()) == target:
                entry = base / "files" / info.name[: -len(".trashinfo")]
                if entry.exists() or entry.is_symlink():
                    return entry
    return None


def list_templates(tpl_dir: pathlib.Path | None = None) -> list[pathlib.Path]:
    d = tpl_dir or pathlib.Path(os.environ.get("XDG_TEMPLATES_DIR") or (pathlib.Path.home() / "Templates"))
    if not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if p.is_file() and not p.name.startswith(".")), key=lambda p: p.name.lower())


def create_from_template(template: pathlib.Path, dst_dir: pathlib.Path) -> pathlib.Path:
    dst = unique_target(dst_dir, template.name)
    shutil.copy2(template, dst)
    return dst


class UndoStack:
    """Simple undo/redo of file operations. Each entry: (label, undo_fn, redo_fn|None)."""

    def __init__(self, limit: int = 50):
        self.limit = limit
        self._undo: list[tuple[str, object, object]] = []
        self._redo: list[tuple[str, object, object]] = []

    def push(self, label: str, undo_fn, redo_fn=None) -> None:
        self._undo.append((label, undo_fn, redo_fn))
        del self._undo[: -self.limit]
        self._redo.clear()

    def undo(self) -> str | None:
        if not self._undo:
            return None
        entry = self._undo[-1]
        entry[1]()
        self._undo.pop()
        if entry[2]:
            self._redo.append(entry)
        return entry[0]

    def redo(self) -> str | None:
        if not self._redo:
            return None
        entry = self._redo[-1]
        entry[2]()
        self._redo.pop()
        self._undo.append(entry)
        return entry[0]


def run_gui(start_dir: str | None = None) -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

    URI_TARGET = Gtk.TargetEntry.new("text/uri-list", 0, 0)
    GNOME_COPIED_ATOM = Gdk.Atom.intern("x-special/gnome-copied-files", False)
    URI_LIST_ATOM = Gdk.Atom.intern("text/uri-list", False)

    CSS = b"""
    .w11-cmdbar {
        padding: 2px 8px;
        background-color: rgba(255, 255, 255, 0.04);
    }
    .w11-cmdbar button {
        min-height: 22px;
        min-width: 24px;
        padding: 2px 5px;
        border-radius: 5px;
    }
    .w11-navbar {
        padding: 4px 10px;
        background-color: rgba(255, 255, 255, 0.02);
    }
    .w11-sidebar {
        padding: 8px 6px;
        background-color: rgba(255, 255, 255, 0.03);
    }
    .w11-side-btn {
        border-radius: 6px;
        padding: 4px 8px;
        border: none;
        background-image: none;
        background-color: transparent;
        box-shadow: none;
    }
    .w11-side-btn:hover {
        background-color: rgba(255, 255, 255, 0.10);
    }
    .w11-crumb-box {
        border-radius: 6px;
        border: 1px solid rgba(255, 255, 255, 0.15);
        background-color: rgba(255, 255, 255, 0.05);
        padding: 1px 6px;
    }
    .w11-details-pane {
        padding: 12px 10px;
        background-color: rgba(255, 255, 255, 0.03);
    }
    .w11-doc-preview {
        font-family: monospace;
        font-size: 8.5pt;
        background-color: rgba(0, 0, 0, 0.22);
        border-radius: 6px;
        padding: 6px;
    }
    .w11-statusbar {
        padding: 1px 10px;
        font-size: 8.4pt;
        background-color: rgba(255, 255, 255, 0.025);
    }
    .w11-statusbar button {
        min-height: 18px;
        min-width: 22px;
        padding: 1px 4px;
    }
    .fm-modal-pulse {
        border: 2px solid #E2231A;
        box-shadow: 0 0 14px rgba(226, 35, 26, 0.65);
    }
    .w11-pane-active {
        border-top: 2px solid #E2231A;
    }
    .w11-pane-inactive {
        border-top: 2px solid transparent;
    }
    .w11-pane2-hdr {
        padding: 3px 8px;
        background-color: rgba(255, 255, 255, 0.04);
    }
    .w11-top-tabbar {
        padding: 3px 8px 0px 8px;
        background-color: rgba(0, 0, 0, 0.20);
    }
    .w11-top-tabbar button {
        min-height: 20px;
        min-width: 18px;
        padding: 1px 4px;
        font-size: 8.8pt;
    }
    .w11-tab-pill {
        padding: 1px 6px;
        border-radius: 7px 7px 0px 0px;
        background-color: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.07);
        border-bottom: none;
    }
    .w11-tab-pill-active {
        padding: 1px 6px;
        border-radius: 7px 7px 0px 0px;
        background-color: rgba(255, 255, 255, 0.13);
        border: 1px solid rgba(255, 255, 255, 0.18);
        border-top: 2px solid #E2231A;
        border-bottom: none;
    }
    .w11-home-hub {
        padding: 14px 18px;
    }
    .w11-section-btn {
        border: none;
        background-color: transparent;
        background-image: none;
        box-shadow: none;
        padding: 3px 6px;
        border-radius: 5px;
    }
    .w11-section-btn:hover {
        background-color: rgba(255, 255, 255, 0.08);
    }
    .w11-pin-btn {
        min-width: 22px;
        min-height: 22px;
        padding: 2px;
        border-radius: 5px;
        opacity: 0.55;
    }
    .w11-pin-btn:hover {
        opacity: 1.0;
        background-color: rgba(226, 35, 26, 0.25);
    }
    .w11-drive-bar trough {
        min-height: 8px;
        border-radius: 4px;
        background-color: rgba(255, 255, 255, 0.14);
    }
    .w11-drive-bar progress {
        min-height: 8px;
        border-radius: 4px;
        background-color: #26A0DA;
    }
    .w11-drive-bar-warn progress {
        background-color: #E2231A;
    }
    .lun-header {
        padding: 6px 12px;
        min-height: 44px;
        border: none;
        box-shadow: none;
    }
    .lun-pill {
        border-radius: 999px;
        padding: 2px 5px;
        background-color: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.12);
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
    }
    .lun-pill button {
        border: none;
        background-image: none;
        background-color: transparent;
        box-shadow: none;
        border-radius: 999px;
        min-width: 28px;
        min-height: 26px;
        padding: 2px 6px;
    }
    .lun-pill button:hover {
        background-color: rgba(255, 255, 255, 0.14);
    }
    .lun-win-close:hover {
        background-color: #E2231A;
        color: #FFFFFF;
    }
    .lun-title-btn {
        border: none;
        background-image: none;
        background-color: transparent;
        box-shadow: none;
        font-size: 10.5pt;
        font-weight: bold;
        padding: 3px 12px;
        border-radius: 999px;
    }
    .lun-title-btn:hover {
        background-color: rgba(255, 255, 255, 0.09);
    }
    .lun-search-revealer {
        padding: 4px 12px 6px 12px;
    }
    .w11-qa-card {
        border-radius: 8px;
        padding: 10px 14px;
        background-color: rgba(255, 255, 255, 0.05);
        border: 1px solid rgba(255, 255, 255, 0.08);
    }
    .w11-qa-card:hover {
        background-color: rgba(255, 255, 255, 0.11);
        border-color: rgba(226, 35, 26, 0.45);
    }
    .w11-recent-row {
        border-radius: 6px;
        padding: 5px 10px;
    }
    .w11-recent-row:hover {
        background-color: rgba(255, 255, 255, 0.08);
    }
    .w11-ctx-box {
        padding: 6px;
    }
    .w11-ctx-strip {
        padding: 2px 4px 6px 4px;
    }
    .w11-ctx-strip button {
        min-width: 34px;
        min-height: 30px;
        border-radius: 6px;
    }
    .w11-ctx-strip button:hover {
        background-color: rgba(255, 255, 255, 0.12);
    }
    .w11-ctx-item {
        border-radius: 6px;
        padding: 6px 10px;
        border: none;
        background-color: transparent;
    }
    .w11-ctx-item:hover {
        background-color: rgba(255, 255, 255, 0.11);
    }
    .w11-ctx-shortcut {
        opacity: 0.60;
        font-size: 8.5pt;
    }
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    def svg_to_pixbuf(svg_bytes: bytes, size: int) -> GdkPixbuf.Pixbuf:
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.set_size(size, size)
        loader.write(svg_bytes)
        loader.close()
        return loader.get_pixbuf()

    def run_flowmint_modal(dialog: Gtk.Dialog) -> int:
        dialog.set_modal(True)
        shaking = {"active": False}

        def trigger_feedback():
            if shaking["active"]:
                return
            shaking["active"] = True
            play_flowmint_modal_sound()
            ctx = dialog.get_style_context()
            ctx.add_class("fm-modal-pulse")
            base_x, base_y = dialog.get_position()
            offsets = [-6, 6, -4, 4, 0]
            step = {"i": 0}

            def tick():
                i = step["i"]
                if i < len(offsets) and dialog.get_visible():
                    dialog.move(base_x + offsets[i], base_y)
                    step["i"] += 1
                    return True
                ctx.remove_class("fm-modal-pulse")
                shaking["active"] = False
                return False

            GLib.timeout_add(34, tick)

        def on_focus_out(_dlg, _ev):
            if dialog.get_visible() and dialog.get_modal():
                GLib.idle_add(lambda: (dialog.present(), trigger_feedback(), False)[2])
            return False

        dialog.connect("focus-out-event", on_focus_out)
        return dialog.run()

    class ExplorerTab:
        def __init__(self, win: "Win11Explorer", initial):
            self.win = win
            initial = _location_from_input(initial)
            self.current = initial if _location_is_dir(initial) else pathlib.Path.home()
            self.back_stack = []
            self.forward_stack = []
            self.filter_text = ""
            self._load_gen = 0
            self._monitor = None
            self._debounce_id = 0
            self._search_cancel: threading.Event | None = None
            self.in_recursive_search = False
            self.special_view: str | None = None  # None | "home" | "this_pc"
            self._section_states = {"qa": True, "fav": True, "rec": True, "pc_drives": True, "pc_folders": True}

            self.store = Gtk.ListStore(
                GdkPixbuf.Pixbuf, str, str, str, str, str, bool, int, GdkPixbuf.Pixbuf
            )
            self.filter_model = self.store.filter_new()
            self.filter_model.set_visible_func(self._filter_row)
            self.stack = Gtk.Stack()

            # Details View + Drag & Drop
            self.tree = Gtk.TreeView(model=self.filter_model)
            self.tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
            self.tree.connect("row-activated", self._on_tree_activated)
            self.tree.get_selection().connect("changed", lambda _s: self.win._on_selection_changed())
            self.tree.connect("button-press-event", self._on_context_click)
            self.tree.connect("focus-in-event", lambda _w, _e: self.win._set_focused_pane(self) or False)
            self._wire_dnd(self.tree)

            col_name = Gtk.TreeViewColumn("Nama")
            ir = Gtk.CellRendererPixbuf()
            tr = Gtk.CellRendererText()
            col_name.pack_start(ir, False)
            col_name.add_attribute(ir, "pixbuf", 0)
            col_name.pack_start(tr, True)
            col_name.add_attribute(tr, "text", 1)
            col_name.set_expand(True)
            col_name.set_resizable(True)
            self.tree.append_column(col_name)

            for title, idx, w in [("Tanggal Diubah", 2, 135), ("Tipe", 3, 135), ("Ukuran", 4, 90)]:
                col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
                col.set_min_width(w)
                col.set_resizable(True)
                self.tree.append_column(col)

            sc_tree = Gtk.ScrolledWindow()
            sc_tree.add(self.tree)
            self.stack.add_named(sc_tree, "details")

            # Grid View + Drag & Drop
            self.icon_view = Gtk.IconView(model=self.filter_model)
            self.icon_view.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
            self.icon_view.set_pixbuf_column(8)
            self.icon_view.set_text_column(1)
            self.icon_view.connect("item-activated", self._on_icon_activated)
            self.icon_view.connect("selection-changed", lambda _v: self.win._on_selection_changed())
            self.icon_view.connect("button-press-event", self._on_context_click)
            self.icon_view.connect("focus-in-event", lambda _w, _e: self.win._set_focused_pane(self) or False)
            self._wire_dnd(self.icon_view)

            sc_grid = Gtk.ScrolledWindow()
            sc_grid.add(self.icon_view)
            self.stack.add_named(sc_grid, "grid")

            # Windows 11 Home Hub View (Quick Access + Favorites + Recent)
            self.home_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            self.home_box.get_style_context().add_class("w11-home-hub")
            sc_home = Gtk.ScrolledWindow()
            sc_home.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            sc_home.add(self.home_box)
            self.stack.add_named(sc_home, "home")

            # Windows 11 This PC View (Drives with Capacity Bars + Folders)
            self.this_pc_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            self.this_pc_box.get_style_context().add_class("w11-home-hub")
            sc_pc = Gtk.ScrolledWindow()
            sc_pc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            sc_pc.add(self.this_pc_box)
            self.stack.add_named(sc_pc, "this_pc")

            self.widget = self.stack
            self.tab_label = Gtk.Label(label=_location_name(self.current) or "/")

        @property
        def is_home_hub(self) -> bool:
            return self.special_view == "home"

        @property
        def is_this_pc(self) -> bool:
            return self.special_view == "this_pc"

        def _wire_dnd(self, widget):
            actions = Gdk.DragAction.COPY | Gdk.DragAction.MOVE
            widget.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, [URI_TARGET], actions)
            widget.connect("drag-data-get", self._on_drag_data_get)
            widget.drag_dest_set(Gtk.DestDefaults.ALL, [URI_TARGET], actions)
            widget.connect("drag-data-received", self._on_drag_data_received)
            widget.add_events(Gdk.EventMask.SCROLL_MASK)
            widget.connect("scroll-event", self._on_scroll_zoom)

        def _on_scroll_zoom(self, _w, event):
            if not event.state & Gdk.ModifierType.CONTROL_MASK:
                return False
            ok, _dx, dy = event.get_scroll_deltas()
            direction = dy if ok else (1 if event.direction == Gdk.ScrollDirection.DOWN else -1 if event.direction == Gdk.ScrollDirection.UP else 0)
            if direction:
                self.win._zoom(+1 if direction > 0 else -1)
            return True

        def _on_drag_data_get(self, _w, _ctx, selection, _info, _time):
            sel = self.selected_paths()
            if sel:
                selection.set_uris([_location_uri(p) for p in sel])

        def _on_drag_data_received(self, _w, ctx, x, y, selection, _info, _time):
            uris = selection.get_uris()
            sources = [_location_from_input(u) for u in uris]
            if not sources:
                return
            dst = self.current
            # Drop onto a specific subfolder if hovered
            if self.win.view_mode == "grid":
                tp = self.icon_view.get_path_at_pos(x, y)
                if tp is not None and self.filter_model[tp][6]:
                    dst = _location_from_input(self.filter_model[tp][5])
            else:
                info = self.tree.get_path_at_pos(x, y)
                if info is not None and self.filter_model[info[0]][6]:
                    dst = _location_from_input(self.filter_model[info[0]][5])
            if not isinstance(dst, pathlib.Path) or any(not isinstance(p, pathlib.Path) for p in sources):
                self.win._set_status("Transfer ke atau dari akun jaringan belum tersedia.")
                return
            mode = "copy" if (ctx.get_selected_action() == Gdk.DragAction.COPY) else "cut"
            self.win._transfer_async(mode, sources, dst)

        def _start_monitor(self):
            self.stop_monitor()
            try:
                gfile = _as_gio_file(self.current)
                self._monitor = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
                self._monitor.connect("changed", self._on_dir_changed)
            except Exception:
                self._monitor = None

        def stop_monitor(self):
            if self._debounce_id:
                GLib.source_remove(self._debounce_id)
                self._debounce_id = 0
            if self._monitor is not None:
                try:
                    self._monitor.cancel()
                except Exception:
                    pass
                self._monitor = None

        def _on_dir_changed(self, *_args):
            if self.in_recursive_search:
                return
            if self._debounce_id:
                GLib.source_remove(self._debounce_id)
            self._debounce_id = GLib.timeout_add(260, self._debounced_reload)

        def _debounced_reload(self):
            self._debounce_id = 0
            if not self.in_recursive_search:
                self.reload()
            return False

        def _filter_row(self, model, tree_iter, _data):
            if self.in_recursive_search or not self.filter_text:
                return True
            return self.filter_text in str(model[tree_iter][1]).lower()

        def cancel_search(self):
            if self._search_cancel is not None:
                self._search_cancel.set()
                self._search_cancel = None
            self.in_recursive_search = False

        def _make_collapsible_section(self, key: str, title: str, content: Gtk.Widget) -> Gtk.Box:
            wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            is_open = self._section_states.get(key, True)
            rev = Gtk.Revealer()
            rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            rev.set_transition_duration(130)
            rev.set_reveal_child(is_open)
            rev.add(content)

            hdr_btn = Gtk.Button()
            hdr_btn.set_relief(Gtk.ReliefStyle.NONE)
            hdr_btn.get_style_context().add_class("w11-section-btn")
            hdr_row = Gtk.Box(spacing=6)
            arrow_lbl = Gtk.Label(label="▾" if is_open else "▸")
            title_lbl = Gtk.Label(xalign=0)
            title_lbl.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
            hdr_row.pack_start(arrow_lbl, False, False, 0)
            hdr_row.pack_start(title_lbl, False, False, 0)
            hdr_row.pack_start(Gtk.Separator(), True, True, 8)
            hdr_btn.add(hdr_row)

            def on_toggle(_w):
                nxt = not rev.get_reveal_child()
                self._section_states[key] = nxt
                rev.set_reveal_child(nxt)
                arrow_lbl.set_text("▾" if nxt else "▸")

            hdr_btn.connect("clicked", on_toggle)
            wrap.pack_start(hdr_btn, False, False, 0)
            wrap.pack_start(rev, False, False, 0)
            return wrap

        def navigate_home_hub(self, push_history: bool = True):
            self.cancel_search()
            self.stop_monitor()
            if push_history and self.special_view != "home":
                self.back_stack.append(self.current)
                self.forward_stack.clear()
            self.special_view = "home"
            self.tab_label.set_text("Home")
            self._populate_home_hub()
            self.stack.set_visible_child_name("home")
            if self.win._active_tab() is self:
                self.win._sync_chrome_to_tab(self)
                self.win._rebuild_top_tabbar()

        def navigate_this_pc(self, push_history: bool = True):
            self.cancel_search()
            self.stop_monitor()
            if push_history and self.special_view != "this_pc":
                self.back_stack.append(self.current)
                self.forward_stack.clear()
            self.special_view = "this_pc"
            self.tab_label.set_text("PC Ini")
            self._populate_this_pc()
            self.stack.set_visible_child_name("this_pc")
            if self.win._active_tab() is self:
                self.win._sync_chrome_to_tab(self)
                self.win._rebuild_top_tabbar()

        def _populate_this_pc(self):
            for ch in self.this_pc_box.get_children():
                self.this_pc_box.remove(ch)

            # Collect mounted & unmounted drives
            drive_entries = []
            root_path = pathlib.Path("/")
            drive_entries.append(("Sistem (/)", root_path, None, None, True))
            seen_uris = {root_path.as_uri()}

            for vol in self.win._vol_monitor.get_volumes():
                mount = vol.get_mount()
                name = vol.get_name()
                if mount:
                    rf = mount.get_root()
                    if rf:
                        loc = _location_from_input(rf)
                        uri = _location_uri(loc)
                        if uri not in seen_uris:
                            seen_uris.add(uri)
                            drive_entries.append((name, loc, mount, vol, True))
                else:
                    drive_entries.append((name, None, None, vol, False))

            for mount in self.win._vol_monitor.get_mounts():
                rf = mount.get_root()
                if not rf:
                    continue
                loc = _location_from_input(rf)
                uri = _location_uri(loc)
                if uri not in seen_uris:
                    seen_uris.add(uri)
                    drive_entries.append((mount.get_name(), loc, mount, None, True))

            # 1. Collapsible "Perangkat dan Drive" (Windows 11 capacity cards)
            d_grid = Gtk.Grid(column_spacing=12, row_spacing=10, column_homogeneous=True)
            drive_pb = svg_to_pixbuf(render_sidebar_icon_svg("Drive", SIDEBAR_COLORS["Drive"]), 38)
            for idx, (name, loc, mount, vol, is_mounted) in enumerate(drive_entries):
                card = Gtk.Button()
                card.get_style_context().add_class("w11-qa-card")
                row = Gtk.Box(spacing=12)
                img = Gtk.Image.new_from_pixbuf(drive_pb)
                if not is_mounted:
                    img.set_opacity(0.45)
                row.pack_start(img, False, False, 0)

                col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                t_lbl = Gtk.Label(xalign=0)
                t_lbl.set_markup(f"<b>{GLib.markup_escape_text(name)}</b>")
                t_lbl.set_ellipsize(3)
                col.pack_start(t_lbl, False, False, 0)

                if is_mounted and isinstance(loc, pathlib.Path):
                    total_b, _used_b, free_b, frac = get_drive_usage(loc)
                    pbar = Gtk.ProgressBar()
                    pbar.set_fraction(frac)
                    pbar.get_style_context().add_class("w11-drive-bar")
                    if frac >= 0.88:
                        pbar.get_style_context().add_class("w11-drive-bar-warn")
                    col.pack_start(pbar, False, False, 0)
                    cap_lbl = Gtk.Label(label=f"{format_size(free_b)} bebas dari {format_size(total_b)}", xalign=0)
                    cap_lbl.set_opacity(0.72)
                    col.pack_start(cap_lbl, False, False, 0)
                elif is_mounted:
                    cap_lbl = Gtk.Label(label="Lokasi jaringan terpasang", xalign=0)
                    cap_lbl.set_opacity(0.68)
                    col.pack_start(cap_lbl, False, False, 0)
                else:
                    cap_lbl = Gtk.Label(label="Belum dipasang — klik untuk memasang", xalign=0)
                    cap_lbl.set_opacity(0.60)
                    col.pack_start(cap_lbl, False, False, 0)

                row.pack_start(col, True, True, 0)
                card.add(row)

                if is_mounted and loc is not None:
                    card.connect("clicked", lambda _w, p=loc: self.navigate(p))
                    def on_drv_rclick(w, ev, nm=name, p=loc, m=mount):
                        if ev.button != 3:
                            return False
                        acts = [
                            ("document-open-symbolic", "Buka", "Enter", True, lambda: self.navigate(p)),
                            ("tab-new-symbolic", "Buka di Tab Baru", "", True, lambda: self.win.add_tab(p)),
                            ("window-new-symbolic", "Buka di Jendela Baru", "", True, lambda: self.win._action_new_window(p)),
                        ]
                        if m is not None and (m.can_eject() or m.can_unmount()):
                            acts.append(("media-eject-symbolic", f"Copot {nm}", "", True, lambda: self.win._unmount_drive(m, nm)))
                        if isinstance(p, pathlib.Path):
                            acts.append(("document-properties-symbolic", "Properti", "Alt+Enter", True, lambda: self.win._open_properties_dialog(p)))
                        self.win._popup_item_popover(w, ev, acts)
                        return True
                    card.connect("button-press-event", on_drv_rclick)
                elif vol is not None:
                    card.connect("clicked", lambda _w, v=vol, nm=name: self.win._mount_volume(v, nm))
                    def on_unm_rclick(w, ev, v=vol, nm=name):
                        if ev.button != 3:
                            return False
                        self.win._popup_item_popover(w, ev, [
                            ("drive-harddisk-symbolic", f"Pasang {nm}", "", True, lambda: self.win._mount_volume(v, nm)),
                        ])
                        return True
                    card.connect("button-press-event", on_unm_rclick)

                d_grid.attach(card, idx % 3, idx // 3, 1, 1)

            self.this_pc_box.pack_start(
                self._make_collapsible_section("pc_drives", f"Perangkat dan Drive ({len(drive_entries)})", d_grid),
                False, False, 0,
            )

            # 2. Collapsible "Folder" section inside This PC
            f_grid = Gtk.Grid(column_spacing=12, row_spacing=10, column_homogeneous=True)
            base_home = pathlib.Path.home()
            std_folders = [
                ("Desktop", "Desktop", base_home / "Desktop"),
                ("Documents", "Documents", base_home / "Documents"),
                ("Downloads", "Downloads", base_home / "Downloads"),
                ("Pictures", "Pictures", base_home / "Pictures"),
                ("Music", "Music", base_home / "Music"),
                ("Videos", "Videos", base_home / "Videos"),
            ]
            for idx, (lbl, kind, target) in enumerate(std_folders):
                fc = Gtk.Button()
                fc.get_style_context().add_class("w11-qa-card")
                r = Gtk.Box(spacing=10)
                pb = svg_to_pixbuf(render_sidebar_icon_svg(kind, SIDEBAR_COLORS.get(kind, "#4CC2FF")), 30)
                r.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
                tl = Gtk.Label(xalign=0)
                tl.set_markup(f"<b>{GLib.markup_escape_text(lbl)}</b>")
                r.pack_start(tl, True, True, 0)
                fc.add(r)
                fc.connect("clicked", lambda _w, p=target: self.navigate(p))
                fc.connect("button-press-event", lambda w, ev, p=target: self.win._on_folder_card_rclick(w, ev, p, pinned=self.win._is_pinned(p)))
                f_grid.attach(fc, idx % 3, idx // 3, 1, 1)

            self.this_pc_box.pack_start(
                self._make_collapsible_section("pc_folders", "Folder (6)", f_grid),
                False, False, 0,
            )
            self.this_pc_box.show_all()

        def _populate_home_hub(self):
            for ch in self.home_box.get_children():
                self.home_box.remove(ch)

            # 1. Collapsible Quick Access (real pinned folders + real clickable pin button + right-click)
            qa_grid = Gtk.Grid(column_spacing=12, row_spacing=10, column_homogeneous=True)
            qa_items = get_pinned_folders(self.win.cfg)
            for idx, (label, kind, target) in enumerate(qa_items):
                card_box = Gtk.Box(spacing=0)
                card_box.get_style_context().add_class("w11-qa-card")

                open_btn = Gtk.Button()
                open_btn.set_relief(Gtk.ReliefStyle.NONE)
                row = Gtk.Box(spacing=12)
                color = SIDEBAR_COLORS.get(kind, "#4CC2FF")
                pb = svg_to_pixbuf(render_sidebar_icon_svg(kind, color), 36)
                row.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
                col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                t_lbl = Gtk.Label(xalign=0)
                t_lbl.set_markup(f"<b>{GLib.markup_escape_text(label)}</b>")
                t_lbl.set_ellipsize(3)
                s_lbl = Gtk.Label(label="Tersimpan lokal", xalign=0)
                s_lbl.set_opacity(0.62)
                col.pack_start(t_lbl, False, False, 0)
                col.pack_start(s_lbl, False, False, 0)
                row.pack_start(col, True, True, 0)
                open_btn.add(row)
                open_btn.connect("clicked", lambda _w, p=target: self.navigate(p))
                open_btn.connect("button-press-event", lambda w, ev, p=target: self.win._on_folder_card_rclick(w, ev, p, pinned=True))
                card_box.pack_start(open_btn, True, True, 0)

                pin_btn = Gtk.Button.new_from_icon_name("view-pin-symbolic", Gtk.IconSize.MENU)
                pin_btn.set_relief(Gtk.ReliefStyle.NONE)
                pin_btn.set_valign(Gtk.Align.START)
                pin_btn.get_style_context().add_class("w11-pin-btn")
                pin_btn.set_tooltip_text(f"Lepas sematan '{label}' dari Akses Cepat")
                pin_btn.connect("clicked", lambda _w, p=target: self.win._toggle_pin_folder(p))
                card_box.pack_end(pin_btn, False, False, 0)

                qa_grid.attach(card_box, idx % 3, idx // 3, 1, 1)

            qa_content: Gtk.Widget = qa_grid
            if not qa_items:
                qa_content = Gtk.Label(label="Belum ada folder disematkan. Klik kanan folder lalu pilih 'Sematkan ke Akses Cepat'.", xalign=0)
                qa_content.set_opacity(0.62)
            self.home_box.pack_start(
                self._make_collapsible_section("qa", f"Akses Cepat ({len(qa_items)})", qa_content),
                False, False, 0,
            )

            # 2. Collapsible Favorites (Bookmarks) with right-click support
            bms = load_bookmarks()
            if not bms:
                fav_widget: Gtk.Widget = Gtk.Label(label="Setelah kamu menandai folder favorit (Ctrl+D), daftarnya akan tampil di sini.", xalign=0)
                fav_widget.set_opacity(0.60)
            else:
                bm_grid = Gtk.Grid(column_spacing=10, row_spacing=8, column_homogeneous=True)
                for idx, (lbl, bpath) in enumerate(bms):
                    bcard = Gtk.Button()
                    bcard.get_style_context().add_class("w11-qa-card")
                    r = Gtk.Box(spacing=10)
                    r.pack_start(Gtk.Image.new_from_pixbuf(self.win._get_folder_pixbuf(26)), False, False, 0)
                    c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                    nl = Gtk.Label(xalign=0)
                    nl.set_markup(f"<b>{GLib.markup_escape_text(lbl)}</b>")
                    nl.set_ellipsize(3)
                    pl = Gtk.Label(label=str(bpath), xalign=0)
                    pl.set_ellipsize(3)
                    pl.set_opacity(0.60)
                    c.pack_start(nl, False, False, 0)
                    c.pack_start(pl, False, False, 0)
                    r.pack_start(c, True, True, 0)
                    bcard.add(r)
                    bcard.connect("clicked", lambda _w, p=bpath: self.navigate(p))
                    bcard.connect("button-press-event", lambda w, ev, p=bpath: self.win._on_folder_card_rclick(w, ev, p, pinned=self.win._is_pinned(p), is_bookmark=True))
                    bm_grid.attach(bcard, idx % 3, idx // 3, 1, 1)
                fav_widget = bm_grid
            self.home_box.pack_start(
                self._make_collapsible_section("fav", f"Favorit ({len(bms)})", fav_widget),
                False, False, 0,
            )

            # 3. Collapsible Recent Files with right-click support
            recent_items = []
            try:
                mgr = Gtk.RecentManager.get_default()
                for it in mgr.get_items():
                    uri = it.get_uri()
                    if uri and uri.startswith("file://"):
                        lp = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
                        if lp.is_file():
                            recent_items.append((it.get_modified(), lp))
                recent_items.sort(key=lambda x: x[0], reverse=True)
            except Exception:
                pass

            if not recent_items:
                rec_widget: Gtk.Widget = Gtk.Label(label="Setelah kamu membuka beberapa file, file terbaru akan ditampilkan di sini.", xalign=0)
                rec_widget.set_opacity(0.60)
            else:
                theme = Gtk.IconTheme.get_default()
                rc_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                for mtime_ts, fpath in recent_items[:12]:
                    rbtn = Gtk.Button()
                    rbtn.set_relief(Gtk.ReliefStyle.NONE)
                    rbtn.get_style_context().add_class("w11-recent-row")
                    row = Gtk.Box(spacing=10)
                    icon_name, _ft = guess_icon_and_type(fpath, False)
                    row.pack_start(Gtk.Image.new_from_pixbuf(self.win._load_theme_icon(theme, icon_name, 20)), False, False, 0)
                    nl = Gtk.Label(label=fpath.name, xalign=0)
                    nl.set_ellipsize(3)
                    nl.set_size_request(240, -1)
                    dt_str = datetime.datetime.fromtimestamp(mtime_ts).strftime("%d/%m/%Y %H:%M")
                    dl = Gtk.Label(label=dt_str, xalign=0)
                    dl.set_opacity(0.65)
                    dl.set_size_request(130, -1)
                    pl = Gtk.Label(label=str(fpath.parent), xalign=0)
                    pl.set_ellipsize(3)
                    pl.set_opacity(0.60)
                    row.pack_start(nl, False, False, 0)
                    row.pack_start(dl, False, False, 0)
                    row.pack_start(pl, True, True, 0)
                    rbtn.add(row)
                    rbtn.connect("clicked", lambda _w, p=fpath: subprocess.Popen(["xdg-open", str(p)]))

                    def on_rc_rclick(w, ev, p=fpath):
                        if ev.button != 3:
                            return False
                        self.win._popup_item_popover(w, ev, [
                            ("document-open-symbolic", "Buka", "Enter", True, lambda: subprocess.Popen(["xdg-open", str(p)])),
                            ("applications-other-symbolic", "Buka dengan…", "›", True, lambda: self.win._open_with_dialog(p)),
                            ("folder-open-symbolic", "Buka Lokasi File", "", True, lambda: self.navigate(p.parent)),
                            ("insert-link-symbolic", "Salin sebagai path", "", True, lambda: (Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(str(p), -1), self.win._set_status("Lokasi disalin."))),
                            ("document-properties-symbolic", "Properti", "Alt+Enter", True, lambda: self.win._open_properties_dialog(p)),
                        ])
                        return True

                    rbtn.connect("button-press-event", on_rc_rclick)
                    rc_box.pack_start(rbtn, False, False, 0)
                rec_widget = rc_box

            self.home_box.pack_start(
                self._make_collapsible_section("rec", f"Terbaru ({min(12, len(recent_items))})", rec_widget),
                False, False, 0,
            )
            self.home_box.show_all()

        def navigate(self, target, push_history: bool = True):
            target = _location_from_input(target)
            try:
                is_dir = _location_is_dir(target)
            except GLib.Error as exc:
                self.win._set_status(f"Tidak dapat membuka lokasi: {exc.message}")
                return
            if not is_dir:
                self.win._set_status(f"Folder tidak ditemukan: {_location_display(target)}")
                return
            self.cancel_search()
            resolved = target.resolve() if isinstance(target, pathlib.Path) else target
            if push_history and (self.special_view is not None or _location_uri(resolved) != _location_uri(self.current)):
                self.back_stack.append(self.current)
                self.forward_stack.clear()
            self.special_view = None
            self.current = resolved
            self.tab_label.set_text(_location_name(self.current) or "/")
            self.stack.set_visible_child_name(self.win.view_mode)
            self._start_monitor()
            self.reload()
            if self.win._active_tab() is self:
                self.win._sync_chrome_to_tab(self)
                self.win._rebuild_top_tabbar()

        def go_back(self):
            if self.back_stack:
                self.forward_stack.append(self.current)
                self.navigate(self.back_stack.pop(), push_history=False)

        def go_forward(self):
            if self.forward_stack:
                self.back_stack.append(self.current)
                self.navigate(self.forward_stack.pop(), push_history=False)

        def reload(self):
            self.cancel_search()
            try:
                items = list_directory(
                    self.current,
                    show_hidden=self.win.show_hidden,
                    sort_by=self.win.sort_by,
                    descending=self.win.sort_desc,
                )
            except GLib.Error as exc:
                self.win._set_status(f"Gagal membaca folder: {exc.message}")
                items = []
            self._populate_items(items)

        def start_recursive_search(self, query: str):
            self.cancel_search()
            q = query.strip()
            if not q:
                self.reload()
                return
            if not isinstance(self.current, pathlib.Path):
                self.win._set_status("Pencarian rekursif akun jaringan belum tersedia; gunakan pencarian folder ini.")
                self.filter_model.refilter()
                return
            self.in_recursive_search = True
            cancel_ev = threading.Event()
            self._search_cancel = cancel_ev
            base = self.current
            show_h = self.win.show_hidden
            self.win._set_status(f"Mencari '{q}' di dalam subfolder {base.name or '/'}...")

            def worker():
                results = search_recursive(base, q, show_hidden=show_h, max_results=300, cancel_event=cancel_ev)
                if not cancel_ev.is_set():
                    GLib.idle_add(self._finish_recursive_search, cancel_ev, q, results)

            threading.Thread(target=worker, daemon=True).start()

        def _finish_recursive_search(self, cancel_ev: threading.Event, query: str, results: list[dict[str, object]]):
            if cancel_ev.is_set() or self._search_cancel is not cancel_ev:
                return False
            self._populate_items(results)
            self.win._set_status(f"Ditemukan {len(results)} hasil untuk '{query}' (termasuk subfolder)")
            return False

        def _populate_items(self, items: list[dict[str, object]]):
            self._load_gen += 1
            gen = self._load_gen
            self.store.clear()
            theme = Gtk.IconTheme.get_default()
            grid_px = self.win.icon_size
            self.icon_view.set_item_width(max(86, grid_px + 34))

            folder_small = self.win._get_folder_pixbuf(20)
            folder_grid = self.win._get_folder_pixbuf(grid_px)

            async_jobs: list[tuple[int, pathlib.Path]] = []

            for row_idx, it in enumerate(items):
                full_path = _location_from_input(str(it["path"]))
                is_dir = bool(it["is_dir"])
                icon_name = str(it["icon"])
                ext = pathlib.Path(_location_name(full_path)).suffix.lower()

                if is_dir:
                    small_pb = folder_small
                    grid_pb = folder_grid
                else:
                    small_pb = self.win._load_theme_icon(theme, icon_name, 20)
                    grid_pb = None
                    if self.win.show_thumbnails and isinstance(full_path, pathlib.Path):
                        if ext in IMAGE_EXTS:
                            try:
                                grid_pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(full_path), grid_px, grid_px, True)
                            except Exception:
                                grid_pb = None
                        elif ext in DOC_TEXT_EXTS or ext == ".docx":
                            preview = read_document_preview(full_path, max_chars=200)
                            if preview:
                                try:
                                    grid_pb = svg_to_pixbuf(render_document_thumb_svg(full_path, preview), grid_px)
                                except Exception:
                                    grid_pb = None
                        elif ext in VIDEO_EXTS or ext == ".pdf" or ext == ".mp3":
                            async_jobs.append((row_idx, full_path))
                    if grid_pb is None:
                        grid_pb = self.win._load_theme_icon(theme, icon_name, grid_px)

                disp_name = str(it["name"])
                if isinstance(full_path, pathlib.Path):
                    t_name = self.win.file_tags.get(str(full_path.resolve()))
                    if t_name and t_name in TAG_COLORS:
                        disp_name = f"{TAG_COLORS[t_name][1]} {disp_name}"

                self.store.append([
                    small_pb, disp_name, str(it["mtime"]), str(it["type"]),
                    str(it["size"]), str(it["path"]), is_dir, int(it["size_bytes"]), grid_pb,
                ])

            if async_jobs and self.win.show_thumbnails:
                threading.Thread(
                    target=self._thumb_worker, args=(gen, grid_px, async_jobs), daemon=True
                ).start()

            if self.win._active_tab() is self and not self.in_recursive_search:
                self.win._on_selection_changed()

        def _thumb_worker(self, gen: int, grid_px: int, jobs: list[tuple[int, pathlib.Path]]):
            for row_idx, fpath in jobs:
                if gen != self._load_gen:
                    return
                thumb = generate_media_thumbnail_file(fpath)
                if thumb and gen == self._load_gen:
                    GLib.idle_add(self._apply_async_thumb, gen, row_idx, str(thumb), grid_px)

        def _apply_async_thumb(self, gen: int, row_idx: int, thumb_path: str, grid_px: int):
            if gen != self._load_gen or row_idx >= len(self.store):
                return False
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(thumb_path, grid_px, grid_px, True)
                self.store[row_idx][8] = pb
            except Exception:
                pass
            return False

        def selected_paths(self):
            paths = []
            if self.win.view_mode == "grid":
                for tp in self.icon_view.get_selected_items():
                    paths.append(_location_from_input(self.filter_model[tp][5]))
            else:
                model, rows = self.tree.get_selection().get_selected_rows()
                for tp in rows:
                    paths.append(_location_from_input(model[tp][5]))
            return paths

        def _open_row(self, row):
            self.win._open_location(_location_from_input(row[5]))

        def _on_tree_activated(self, _view, path, _col):
            self._open_row(self.filter_model[path])

        def _on_icon_activated(self, _view, path):
            self._open_row(self.filter_model[path])

        def _on_context_click(self, _widget, event):
            self.win._set_focused_pane(self)
            if event.button == 3:
                self.win._popup_context_menu(event)
                return False
            return False

    class Win11Explorer(Gtk.Window):
        def __init__(self, initial):
            self._is_root = os.geteuid() == 0
            super().__init__(title="FlowMint Files [ROOT]" if self._is_root else "FlowMint Files")
            self.set_default_size(1080, 620)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("system-file-manager")

            self.cfg = load_config()
            self.show_hidden = bool(self.cfg["show_hidden"])
            self.show_thumbnails = bool(self.cfg["show_thumbnails"])
            self.confirm_trash = bool(self.cfg["confirm_trash"])
            self.folder_color = str(self.cfg["folder_color"])
            self.show_details_pane = bool(self.cfg["show_details_pane"])
            preset = int(self.cfg.get("view_preset", 2))
            self.view_mode, self.icon_size, _ = VIEW_PRESETS.get(preset, VIEW_PRESETS[2])

            self.sort_by = "name"
            self.sort_desc = False
            self.clipboard_mode: str | None = None
            self.clipboard_paths: list[pathlib.Path] = []
            self.tabs: list[ExplorerTab] = []
            self._pane2: ExplorerTab | None = None
            self._pane2_box: Gtk.Box | None = None
            self._focused_pane = 1
            self._search_debounce_id = 0
            self._pc_expanded = True
            self._undo = UndoStack()
            self.file_tags = load_file_tags()
            self._folder_pb_cache: dict[tuple[str, int], GdkPixbuf.Pixbuf] = {}
            self._trash_files_dir = (pathlib.Path.home() / ".local/share/Trash/files").resolve()

            self.connect("key-press-event", self._on_key_press)
            self.connect("destroy", self._on_window_destroy)

            self._vol_monitor = Gio.VolumeMonitor.get()
            for sig in ("mount-added", "mount-removed", "volume-added", "volume-removed"):
                self._vol_monitor.connect(sig, lambda *_a: self._populate_sidebar())

            # LunariaOS-style Unified Single CSD HeaderBar with Floating Pill Controls
            header = Gtk.HeaderBar()
            header.set_show_close_button(False)
            header.get_style_context().add_class("lun-header")
            self.set_titlebar(header)

            # Left Floating Pill: [ ◀  ▶  ↑ ]
            nav_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            nav_pill.get_style_context().add_class("lun-pill")
            self._back_btn = self._icon_btn("go-previous-symbolic", "Kembali (Alt+Left)", lambda _w: self._active_tab().go_back())
            self._fwd_btn = self._icon_btn("go-next-symbolic", "Maju (Alt+Right)", lambda _w: self._active_tab().go_forward())
            self._up_btn = self._icon_btn("go-up-symbolic", "Naik satu folder", lambda _w: self._active_tab().navigate(_location_parent(self._active_tab().current)))
            for b in (self._back_btn, self._fwd_btn, self._up_btn):
                nav_pill.pack_start(b, False, False, 0)
            header.pack_start(nav_pill)

            # Center Title / Path Entry Stack
            self._addr_stack = Gtk.Stack()
            self._crumb_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            self._title_btn = Gtk.Button(label="Home")
            self._title_btn.set_relief(Gtk.ReliefStyle.NONE)
            self._title_btn.get_style_context().add_class("lun-title-btn")
            self._title_btn.set_tooltip_text("Klik untuk ketik lokasi (Ctrl+L)")
            self._title_btn.connect("clicked", lambda _w: self._focus_path_entry())
            self._crumb_box.pack_start(self._title_btn, False, False, 0)
            self._addr_stack.add_named(self._crumb_box, "crumbs")

            self._path_entry = Gtk.Entry()
            self._path_entry.set_size_request(340, -1)
            self._path_entry.connect("activate", self._on_path_entered)
            self._path_entry.connect("focus-out-event", lambda _w, _e: self._addr_stack.set_visible_child_name("crumbs"))
            self._addr_stack.add_named(self._path_entry, "entry")
            header.set_custom_title(self._addr_stack)

            # Right Floating Pill 2: Window Controls [ −  ❐  × ]
            win_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            win_pill.get_style_context().add_class("lun-pill")
            min_b = self._icon_btn("window-minimize-symbolic", "Perkecil", lambda _w: self.iconify())
            max_b = self._icon_btn("window-maximize-symbolic", "Maksimalkan / Pulihkan", lambda _w: self.unmaximize() if self.is_maximized() else self.maximize())
            cls_b = self._icon_btn("window-close-symbolic", "Tutup", lambda _w: self.close())
            cls_b.get_style_context().add_class("lun-win-close")
            for b in (min_b, max_b, cls_b):
                win_pill.pack_start(b, False, False, 0)
            header.pack_end(win_pill)

            # Right Floating Pill 1: Actions [ 🔍  ⊞  🏷  ⋯ ]
            act_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            act_pill.get_style_context().add_class("lun-pill")

            self._search_toggle = Gtk.ToggleButton()
            self._search_toggle.set_relief(Gtk.ReliefStyle.NONE)
            self._search_toggle.set_image(Gtk.Image.new_from_icon_name("system-search-symbolic", Gtk.IconSize.MENU))
            self._search_toggle.set_tooltip_text("Cari (Ctrl+F)")
            self._search_toggle.connect("toggled", self._on_toggle_search_bar)
            act_pill.pack_start(self._search_toggle, False, False, 0)

            view_btn = Gtk.MenuButton()
            view_btn.set_relief(Gtk.ReliefStyle.NONE)
            view_btn.set_image(Gtk.Image.new_from_icon_name("view-grid-symbolic", Gtk.IconSize.MENU))
            view_btn.set_tooltip_text("Tampilan & Sortir (Ctrl+Shift+1..5)")
            view_menu = Gtk.Menu()
            for num, (_, _, lbl) in [(1, VIEW_PRESETS[1]), (2, VIEW_PRESETS[2]), (3, VIEW_PRESETS[3]), (4, VIEW_PRESETS[4]), (5, VIEW_PRESETS[5])]:
                mi = Gtk.MenuItem(label=f"{lbl}  (Ctrl+Shift+{num})")
                mi.connect("activate", lambda _w, n=num: self._apply_view_preset(n))
                view_menu.append(mi)
            view_menu.append(Gtk.SeparatorMenuItem())
            for lbl, key in [("Sortir: Nama", "name"), ("Sortir: Tanggal Diubah", "mtime"), ("Sortir: Tipe", "type"), ("Sortir: Ukuran", "size")]:
                mi = Gtk.MenuItem(label=lbl)
                mi.connect("activate", lambda _w, k=key: self._set_sort(k))
                view_menu.append(mi)
            mi_order = Gtk.MenuItem(label="Balik Urutan (Naik / Turun)")
            mi_order.connect("activate", lambda _w: self._toggle_sort_dir())
            view_menu.append(mi_order)
            view_menu.append(Gtk.SeparatorMenuItem())
            self._mi_hidden = Gtk.CheckMenuItem(label="File Tersembunyi  (Ctrl+H)")
            self._mi_hidden.set_active(self.show_hidden)
            self._mi_hidden.connect("toggled", self._on_hidden_menu_toggled)
            view_menu.append(self._mi_hidden)
            view_menu.show_all()
            view_btn.set_popup(view_menu)
            act_pill.pack_start(view_btn, False, False, 0)

            tag_btn = Gtk.MenuButton()
            tag_btn.set_relief(Gtk.ReliefStyle.NONE)
            tag_btn.set_image(Gtk.Image.new_from_icon_name("tag-symbolic", Gtk.IconSize.MENU))
            tag_btn.set_tooltip_text("Beri Tag Warna pada file terpilih")
            tag_menu = Gtk.Menu()
            for tname, (_hex, dot) in TAG_COLORS.items():
                mi_tag = Gtk.MenuItem(label=f"{dot}  {tname}")
                mi_tag.connect("activate", lambda _w, tn=tname: self._action_tag_selected(tn))
                tag_menu.append(mi_tag)
            tag_menu.append(Gtk.SeparatorMenuItem())
            mi_clear_tag = Gtk.MenuItem(label="Hapus Tag")
            mi_clear_tag.connect("activate", lambda _w: self._action_tag_selected(None))
            tag_menu.append(mi_clear_tag)
            tag_menu.show_all()
            tag_btn.set_popup(tag_menu)
            act_pill.pack_start(tag_btn, False, False, 0)

            self._dual_toggle = Gtk.ToggleButton()
            self._dual_toggle.set_active(False)
            self._dual_toggle.connect("toggled", lambda b: self._set_dual_pane(b.get_active()))

            more_btn = Gtk.MenuButton()
            more_btn.set_relief(Gtk.ReliefStyle.NONE)
            more_btn.set_image(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.MENU))
            more_btn.set_tooltip_text("Menu & Aksi Lainnya")
            more_menu = Gtk.Menu()
            for lbl, cb in [
                ("Folder Baru  (Ctrl+Shift+N)", lambda _w: self._action_new_folder()),
                ("Dokumen Teks Baru", lambda _w: self._action_new_file()),
                ("Tab Baru  (Ctrl+T)", lambda _w: self.add_tab(self._active_tab().current, start_in_hub=self._active_tab().is_home_hub)),
                ("Jendela Baru  (Ctrl+N)", lambda _w: self._action_new_window()),
                ("-", None),
                ("Panel Ganda / Dual-Pane  (F3)", lambda _w: self._dual_toggle.set_active(not self._dual_toggle.get_active())),
                ("Panel Detail Kanan", lambda _w: self._toggle_details_pane_menu()),
                ("-", None),
                ("Urungkan  (Ctrl+Z)", lambda _w: self._action_undo()),
                ("Ulangi  (Ctrl+Y)", lambda _w: self._action_redo()),
                ("Pilih Semua  (Ctrl+A)", lambda _w: self._action_select_all()),
                ("Pilih Berdasarkan Pola…  (Ctrl+S)", lambda _w: self._action_select_pattern()),
                ("Ubah Nama Massal…  (Ctrl+F2)", lambda _w: self._action_batch_rename()),
                ("Hubungkan ke Server…  (Ctrl+K)", lambda _w: self._action_connect_server()),
                ("-", None),
                ("Pengaturan FlowMint Files…", lambda _w: self._open_options_dialog()),
            ]:
                if lbl == "-":
                    more_menu.append(Gtk.SeparatorMenuItem())
                else:
                    mi_m = Gtk.MenuItem(label=lbl)
                    mi_m.connect("activate", cb)
                    more_menu.append(mi_m)
            more_menu.show_all()
            more_btn.set_popup(more_menu)
            act_pill.pack_start(more_btn, False, False, 0)
            header.pack_end(act_pill)

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self.add(root)

            # Auto-hiding Slim Tab Bar (hidden when only 1 tab so UI stays 100% ultra-clean like LunariaOS)
            self._top_tabbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            self._top_tabbar.get_style_context().add_class("w11-top-tabbar")
            self._tab_pills_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            self._top_tabbar.pack_start(self._tab_pills_box, False, False, 0)
            add_tab_btn = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
            add_tab_btn.set_relief(Gtk.ReliefStyle.NONE)
            add_tab_btn.set_tooltip_text("Tab Baru (Ctrl+T)")
            add_tab_btn.connect("clicked", lambda _w: self.add_tab(self._active_tab().current, start_in_hub=self._active_tab().is_home_hub))
            self._top_tabbar.pack_start(add_tab_btn, False, False, 2)
            self._top_tabbar.set_no_show_all(True)
            root.pack_start(self._top_tabbar, False, False, 0)

            # Slide-down Search Bar (only revealed when 🔍 or Ctrl+F is pressed)
            self._search_rev = Gtk.Revealer()
            self._search_rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            self._search_rev.set_transition_duration(120)
            sbar_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            sbar_row.get_style_context().add_class("lun-search-revealer")
            self._search = Gtk.SearchEntry()
            self._search.set_placeholder_text("Cari file atau folder...")
            self._search.connect("search-changed", self._on_search_changed)
            sbar_row.pack_start(self._search, True, True, 0)
            self._search_rec_btn = Gtk.ToggleButton(label="Subfolder")
            self._search_rec_btn.set_tooltip_text("Cari juga di dalam subfolder (Rekursif)")
            self._search_rec_btn.connect("toggled", lambda _w: self._on_search_changed(self._search))
            sbar_row.pack_end(self._search_rec_btn, False, False, 0)
            self._search_rev.add(sbar_row)
            root.pack_start(self._search_rev, False, False, 0)

            self._notebook = Gtk.Notebook()
            self._notebook.set_show_tabs(False)
            self._notebook.set_show_border(False)
            self._notebook.connect("switch-page", self._on_tab_switched)

            if self._is_root:
                root_bar = Gtk.InfoBar()
                root_bar.set_message_type(Gtk.MessageType.WARNING)
                root_bar.get_content_area().add(
                    Gtk.Label(label="Mode Administrator (Root) — Hati-hati saat mengubah atau menghapus file sistem.")
                )
                root.pack_start(root_bar, False, False, 0)

            # Trash Action Banner (only shown inside Trash/files)
            self._trash_bar = Gtk.InfoBar()
            self._trash_bar.set_message_type(Gtk.MessageType.INFO)
            self._trash_bar.get_content_area().add(Gtk.Label(label="Folder Sampah (Trash)"))
            self._trash_bar.add_button("Pulihkan Terpilih", 1)
            self._trash_bar.add_button("Kosongkan Sampah", 2)
            self._trash_bar.connect("response", self._on_trash_bar_response)
            self._trash_bar.set_no_show_all(True)
            root.pack_start(self._trash_bar, False, False, 0)

            # Resizable 3-Pane Body via nested Gtk.Paned
            self._outer_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            self._outer_paned.set_position(205)

            sidebar_scroll = Gtk.ScrolledWindow()
            sidebar_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            sidebar_scroll.set_size_request(150, -1)
            self._sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            self._sidebar_box.get_style_context().add_class("w11-sidebar")
            sidebar_scroll.add(self._sidebar_box)
            self._populate_sidebar()

            self._split_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            self._split_paned.pack1(self._notebook, resize=True, shrink=False)

            self._inner_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            self._inner_paned.set_position(610)
            self._inner_paned.pack1(self._split_paned, resize=True, shrink=False)

            self._details_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self._details_pane.get_style_context().add_class("w11-details-pane")
            self._details_pane.set_size_request(180, -1)
            self._det_image = Gtk.Image()
            self._det_title = Gtk.Label(xalign=0.5)
            self._det_title.set_line_wrap(True)
            self._det_meta = Gtk.Label(xalign=0)
            self._det_meta.set_line_wrap(True)
            self._det_meta.set_selectable(True)

            self._doc_preview_buf = Gtk.TextBuffer()
            self._doc_preview_view = Gtk.TextView(buffer=self._doc_preview_buf)
            self._doc_preview_view.set_editable(False)
            self._doc_preview_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self._doc_preview_view.get_style_context().add_class("w11-doc-preview")
            self._doc_preview_scroll = Gtk.ScrolledWindow()
            self._doc_preview_scroll.set_min_content_height(150)
            self._doc_preview_scroll.add(self._doc_preview_view)
            self._doc_preview_scroll.set_no_show_all(True)

            self._details_pane.pack_start(self._det_image, False, False, 4)
            self._details_pane.pack_start(self._det_title, False, False, 0)
            self._details_pane.pack_start(Gtk.Separator(), False, False, 2)
            self._details_pane.pack_start(self._det_meta, False, False, 0)
            self._details_pane.pack_start(self._doc_preview_scroll, True, True, 4)

            self._inner_paned.pack2(self._details_pane, resize=False, shrink=False)
            self._outer_paned.pack1(sidebar_scroll, resize=False, shrink=False)
            self._outer_paned.pack2(self._inner_paned, resize=True, shrink=False)
            root.pack_start(self._outer_paned, True, True, 0)

            # Slim Status Bar
            root.pack_start(Gtk.Separator(), False, False, 0)
            sbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            sbar.get_style_context().add_class("w11-statusbar")
            self._status_lbl = Gtk.Label(label="", xalign=0)
            sbar.pack_start(self._status_lbl, True, True, 0)
            sbar.pack_end(self._icon_btn("view-grid-symbolic", "Ikon Besar (Ctrl+Shift+2)", lambda _w: self._apply_view_preset(2)), False, False, 0)
            sbar.pack_end(self._icon_btn("view-list-symbolic", "Daftar Detail (Ctrl+Shift+5)", lambda _w: self._apply_view_preset(5)), False, False, 0)
            root.pack_start(sbar, False, False, 0)

            self.add_tab(initial, start_in_hub=(initial == pathlib.Path.home()))

        def _get_folder_pixbuf(self, size: int) -> GdkPixbuf.Pixbuf:
            key = (self.folder_color, size)
            if key not in self._folder_pb_cache:
                primary, shadow = FOLDER_PALETTES.get(self.folder_color, FOLDER_PALETTES["Emas Windows 11"])
                self._folder_pb_cache[key] = svg_to_pixbuf(render_folder_svg(primary, shadow), size)
            return self._folder_pb_cache[key]

        def _load_theme_icon(self, theme: Gtk.IconTheme, name: str, size: int) -> GdkPixbuf.Pixbuf:
            try:
                return theme.load_icon(name, size, Gtk.IconLookupFlags.FORCE_SIZE)
            except Exception:
                return theme.load_icon("text-x-generic", size, Gtk.IconLookupFlags.FORCE_SIZE)

        def _icon_btn(self, icon_name: str, tooltip: str, cb) -> Gtk.Button:
            btn = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_tooltip_text(tooltip)
            btn.connect("clicked", cb)
            return btn

        def _on_toggle_search_bar(self, btn):
            active = btn.get_active()
            self._search_rev.set_reveal_child(active)
            if active:
                self._search.grab_focus()
            else:
                self._search.set_text("")

        def _toggle_details_pane_menu(self):
            self.show_details_pane = not self.show_details_pane
            self._details_pane.set_visible(self.show_details_pane)
            self._persist_config()

        def _action_tag_selected(self, tag_name: str | None):
            sel = self._active_tab().selected_paths()
            if not sel:
                self._set_status("Pilih file atau folder dulu untuk memberi Tag warna.")
                return
            for p in sel:
                if isinstance(p, pathlib.Path):
                    self.file_tags = set_file_tag(p, tag_name)
            self._reload_all_tabs()
            self._set_status(f"Tag '{tag_name}' dipasang pada {len(sel)} item." if tag_name else f"Tag dihapus dari {len(sel)} item.")

        def _open_tag_filter(self, tag_name: str):
            tab = self._active_tab()
            tab.special_view = None
            tab.stack.set_visible_child_name(self.view_mode)
            items = []
            for pstr, t in self.file_tags.items():
                if t != tag_name:
                    continue
                p = pathlib.Path(pstr)
                if not p.exists():
                    continue
                is_dir = p.is_dir()
                try:
                    st = p.stat()
                    sz_b = 0 if is_dir else st.st_size
                    mt = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M")
                except OSError:
                    sz_b, mt = 0, "-"
                ic, ft = guess_icon_and_type(p, is_dir)
                items.append({
                    "name": p.name, "path": str(p), "is_dir": is_dir,
                    "size_bytes": sz_b, "size": "" if is_dir else format_size(sz_b),
                    "mtime": mt, "icon": ic, "type": ft,
                })
            tab._populate_items(items)
            self._title_btn.set_label(f"{TAG_COLORS[tag_name][1]}  Tag: {tag_name}")
            self._set_status(f"{len(items)} item dengan Tag '{tag_name}'")

        def _is_pinned(self, target: pathlib.Path) -> bool:
            resolved = str(target.resolve())
            return any(str(p.resolve()) == resolved for _l, _k, p in get_pinned_folders(self.cfg))

        def _toggle_pin_folder(self, target: pathlib.Path):
            resolved = str(target.resolve())
            cur = [str(p.resolve()) for _l, _k, p in get_pinned_folders(self.cfg)]
            if resolved in cur:
                cur = [x for x in cur if x != resolved]
                msg = f"Sematan dilepas: {target.name or '/'}"
            else:
                cur.append(resolved)
                msg = f"Disematkan ke Akses Cepat: {target.name or '/'}"
            self.cfg["pinned_folders"] = cur
            save_config(self.cfg)
            self._populate_sidebar()
            for t in self.tabs:
                if t.is_home_hub:
                    t._populate_home_hub()
            self._set_status(msg)

        def _popup_item_popover(self, anchor: Gtk.Widget, event, actions: list[tuple[str, str, str, bool, object]]):
            pop = Gtk.Popover.new(anchor)
            pop.set_position(Gtk.PositionType.BOTTOM)
            rect = Gdk.Rectangle()
            rect.x = max(1, int(getattr(event, "x", 16)))
            rect.y = max(1, int(getattr(event, "y", 12)))
            rect.width = 1
            rect.height = 1
            pop.set_pointing_to(rect)

            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            vbox.get_style_context().add_class("w11-ctx-box")
            vbox.set_size_request(230, -1)
            for icon_name, label, shortcut, enabled, cb in actions:
                if label == "-":
                    vbox.pack_start(Gtk.Separator(), False, False, 2)
                    continue
                if not enabled:
                    continue
                btn = Gtk.Button()
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.get_style_context().add_class("w11-ctx-item")
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
                row.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
                if shortcut:
                    sc = Gtk.Label(label=shortcut, xalign=1)
                    sc.get_style_context().add_class("w11-ctx-shortcut")
                    row.pack_end(sc, False, False, 0)
                btn.add(row)
                btn.connect("clicked", lambda _w, fn=cb: (pop.popdown(), fn()))
                vbox.pack_start(btn, False, False, 0)
            pop.add(vbox)
            vbox.show_all()
            pop.popup()

        def _on_folder_card_rclick(self, anchor: Gtk.Widget, event, target: pathlib.Path, pinned: bool = False, is_bookmark: bool = False) -> bool:
            if event.button != 3:
                return False
            acts = [
                ("document-open-symbolic", "Buka", "Enter", True, lambda: self._active_tab().navigate(target)),
                ("tab-new-symbolic", "Buka di Tab Baru", "", True, lambda: self.add_tab(target)),
                ("window-new-symbolic", "Buka di Jendela Baru", "", True, lambda: self._action_new_window(target)),
                ("utilities-terminal-symbolic", "Buka di Terminal", "", True, lambda: subprocess.Popen(["x-terminal-emulator"], cwd=str(target))),
                ("-", "-", "", True, None),
                ("view-pin-symbolic", "Lepas dari Akses Cepat" if pinned else "Sematkan ke Akses Cepat", "", True, lambda: self._toggle_pin_folder(target)),
            ]
            if is_bookmark:
                acts.append(("user-trash-symbolic", "Hapus dari Favorit", "", True, lambda: self._action_remove_bookmark(target)))
            else:
                acts.append(("starred-symbolic", "Tambah ke Favorit", "Ctrl+D", True, lambda: self._action_add_bookmark(target)))
            acts.extend([
                ("insert-link-symbolic", "Salin sebagai path", "", True, lambda: (Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(str(target), -1), self._set_status("Lokasi disalin."))),
                ("document-properties-symbolic", "Properti", "Alt+Enter", True, lambda: self._open_properties_dialog(target)),
            ])
            self._popup_item_popover(anchor, event, acts)
            return True

        def _make_colored_side_btn(self, label: str, kind: str, cb, drop_target: pathlib.Path | None = None) -> Gtk.Button:
            btn = Gtk.Button()
            btn.get_style_context().add_class("w11-side-btn")
            row = Gtk.Box(spacing=9)
            color = SIDEBAR_COLORS.get(kind, "#38BDF8")
            pb = svg_to_pixbuf(render_sidebar_icon_svg(kind, color), 18)
            row.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
            lbl = Gtk.Label(label=label, xalign=0)
            lbl.set_ellipsize(3)
            row.pack_start(lbl, True, True, 0)
            btn.add(row)
            btn.connect("clicked", cb)

            if drop_target is not None:
                btn.drag_dest_set(Gtk.DestDefaults.ALL, [URI_TARGET], Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
                btn.connect("drag-data-received", lambda _w, ctx, _x, _y, sel, _i, _t, d=drop_target: self._on_sidebar_drop(ctx, sel, d))
            return btn

        def _on_sidebar_drop(self, ctx, selection, dst_dir: pathlib.Path):
            uris = selection.get_uris()
            sources = [_location_from_input(u) for u in uris]
            if not sources:
                return
            if not isinstance(dst_dir, pathlib.Path) or any(not isinstance(p, pathlib.Path) for p in sources):
                self._set_status("Transfer ke atau dari akun jaringan belum tersedia.")
                return
            if dst_dir.resolve() == self._trash_files_dir:
                _moved, failed = move_to_trash(sources)
                self._active_tab().reload()
                if failed:
                    names = ", ".join(p.name for p in failed)
                    self._set_status(f"Gagal memindahkan ke Sampah: {names}. File tidak dihapus permanen.")
                return
            mode = "copy" if (ctx.get_selected_action() == Gdk.DragAction.COPY) else "cut"
            self._transfer_async(mode, sources, dst_dir)

        def _populate_sidebar(self):
            for ch in self._sidebar_box.get_children():
                self._sidebar_box.remove(ch)

            # Top Hub item: Home (Windows 11 Quick Access / Favorites / Recent dashboard)
            self._sidebar_box.pack_start(
                self._make_colored_side_btn("Home", "Home", lambda _w: self._active_tab().navigate_home_hub()),
                False, False, 0,
            )
            home_dir = pathlib.Path.home()
            home_btn = self._make_colored_side_btn(f"Folder ({home_dir.name})", "Documents", lambda _w: self._active_tab().navigate(home_dir), drop_target=home_dir)
            home_btn.connect("button-press-event", lambda w, ev, p=home_dir: self._on_folder_card_rclick(w, ev, p, pinned=self._is_pinned(p)))
            self._sidebar_box.pack_start(home_btn, False, False, 0)
            self._sidebar_box.pack_start(Gtk.Separator(), False, False, 5)

            # Real pinned Quick Access folders with clickable unpin button + right-click menu
            pinned_items = get_pinned_folders(self.cfg)
            pinned_keys = {str(p.resolve()) for _l, _k, p in pinned_items}
            for label, kind, target in pinned_items:
                prow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
                btn = self._make_colored_side_btn(label, kind, lambda _w, t=target: self._active_tab().navigate(t), drop_target=target)
                btn.connect("button-press-event", lambda w, ev, p=target: self._on_folder_card_rclick(w, ev, p, pinned=True))
                prow.pack_start(btn, True, True, 0)

                unpin = Gtk.Button.new_from_icon_name("view-pin-symbolic", Gtk.IconSize.MENU)
                unpin.set_relief(Gtk.ReliefStyle.NONE)
                unpin.get_style_context().add_class("w11-pin-btn")
                unpin.set_tooltip_text(f"Lepas pin '{label}'")
                unpin.connect("clicked", lambda _w, p=target: self._toggle_pin_folder(p))
                prow.pack_end(unpin, False, False, 0)
                self._sidebar_box.pack_start(prow, False, False, 0)

            # Deduplicated extra bookmarks (skip ones already shown in pinned Quick Access)
            extra_bms = [(lbl, bp) for lbl, bp in load_bookmarks() if str(bp.resolve()) not in pinned_keys]
            if extra_bms:
                for lbl, bpath in extra_bms:
                    btn = self._make_colored_side_btn(lbl, "Bookmark", lambda _w, p=bpath: self._active_tab().navigate(p), drop_target=bpath)
                    btn.connect("button-press-event", lambda w, ev, p=bpath: self._on_folder_card_rclick(w, ev, p, pinned=False, is_bookmark=True))
                    self._sidebar_box.pack_start(btn, False, False, 0)

            self._sidebar_box.pack_start(Gtk.Separator(), False, False, 5)

            # Real Collapsible "PC Ini & Drive": left arrow expands/collapses, clicking label opens This PC drives view
            pc_hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            pc_rev = Gtk.Revealer()
            pc_rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            pc_rev.set_transition_duration(120)
            pc_rev.set_reveal_child(self._pc_expanded)

            pc_arrow = Gtk.Button(label="▾" if self._pc_expanded else "▸")
            pc_arrow.set_relief(Gtk.ReliefStyle.NONE)
            pc_arrow.get_style_context().add_class("w11-section-btn")
            pc_arrow.set_tooltip_text("Susutkan / sebarkan daftar Drive")

            def toggle_pc(_w):
                self._pc_expanded = not pc_rev.get_reveal_child()
                pc_rev.set_reveal_child(self._pc_expanded)
                pc_arrow.set_label("▾" if self._pc_expanded else "▸")

            pc_arrow.connect("clicked", toggle_pc)
            pc_hdr_row.pack_start(pc_arrow, False, False, 0)

            pc_btn = self._make_colored_side_btn("PC Ini & Drive", "Drive", lambda _w: self._active_tab().navigate_this_pc())
            pc_hdr_row.pack_start(pc_btn, True, True, 0)
            self._sidebar_box.pack_start(pc_hdr_row, False, False, 0)

            pc_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            pc_box.set_margin_start(14)

            pc_box.pack_start(
                self._make_colored_side_btn("Sistem (/)", "Drive", lambda _w: self._active_tab().navigate(pathlib.Path("/"))),
                False, False, 0,
            )

            seen_mounts = set()
            for vol in self._vol_monitor.get_volumes():
                mount = vol.get_mount()
                name = vol.get_name()
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
                if mount:
                    root_f = mount.get_root()
                    if root_f:
                        location = _location_from_input(root_f)
                        seen_mounts.add(_location_uri(location))
                        btn = self._make_colored_side_btn(name, "Drive", lambda _w, p=location: self._active_tab().navigate(p), drop_target=location)
                        row.pack_start(btn, True, True, 0)
                        if mount.can_eject() or mount.can_unmount():
                            ej = self._icon_btn("media-eject-symbolic", f"Copot {name}", lambda _w, m=mount, n=name: self._unmount_drive(m, n))
                            row.pack_end(ej, False, False, 0)
                        pc_box.pack_start(row, False, False, 0)
                else:
                    btn = self._make_colored_side_btn(f"{name} (Pasang)", "Drive", lambda _w, v=vol, n=name: self._mount_volume(v, n))
                    row.pack_start(btn, True, True, 0)
                    pc_box.pack_start(row, False, False, 0)

            for mount in self._vol_monitor.get_mounts():
                root_f = mount.get_root()
                if not root_f:
                    continue
                location = _location_from_input(root_f)
                key = _location_uri(location)
                if key == pathlib.Path("/").as_uri() or key in seen_mounts:
                    continue
                name = mount.get_name()
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
                btn = self._make_colored_side_btn(name, "Drive", lambda _w, loc=location: self._active_tab().navigate(loc), drop_target=location)
                row.pack_start(btn, True, True, 0)
                if mount.can_eject() or mount.can_unmount():
                    ej = self._icon_btn("media-eject-symbolic", f"Copot {name}", lambda _w, m=mount, n=name: self._unmount_drive(m, n))
                    row.pack_end(ej, False, False, 0)
                pc_box.pack_start(row, False, False, 0)

            pc_box.pack_start(
                self._make_colored_side_btn("Kelola akun cloud", "Bookmark", lambda _w: self._manage_online_accounts()),
                False, False, 0,
            )
            pc_rev.add(pc_box)
            self._sidebar_box.pack_start(pc_rev, False, False, 0)

            self._sidebar_box.pack_start(Gtk.Separator(), False, False, 5)
            hdr_tag = Gtk.Label(xalign=0)
            hdr_tag.set_markup("<small><b>Tags</b></small>")
            hdr_tag.set_margin_start(6)
            self._sidebar_box.pack_start(hdr_tag, False, False, 2)
            for tname, (_hex, dot) in TAG_COLORS.items():
                tb = Gtk.Button()
                tb.get_style_context().add_class("w11-side-btn")
                tr = Gtk.Box(spacing=8)
                tr.pack_start(Gtk.Label(label=dot), False, False, 0)
                tr.pack_start(Gtk.Label(label=tname, xalign=0), True, True, 0)
                tb.add(tr)
                tb.connect("clicked", lambda _w, tn=tname: self._open_tag_filter(tn))
                self._sidebar_box.pack_start(tb, False, False, 0)

            self._sidebar_box.pack_start(Gtk.Separator(), False, False, 5)
            trash_path = self._trash_files_dir
            self._sidebar_box.pack_start(
                self._make_colored_side_btn("Sampah (Trash)", "Trash", lambda _w: self._open_trash(trash_path), drop_target=trash_path),
                False, False, 0,
            )
            self._sidebar_box.show_all()

        def _manage_online_accounts(self):
            control_center = shutil.which("gnome-control-center")
            if not control_center:
                self._set_status("Pengelola akun GNOME tidak tersedia; akun cloud yang sudah terpasang akan muncul di sini.")
                return
            try:
                subprocess.Popen([control_center, "online-accounts"])
            except OSError as exc:
                self._set_status(f"Gagal membuka pengelola akun online: {exc}")

        def _mount_volume(self, volume, name: str):
            self._set_status(f"Memasang drive {name}...")
            op = Gtk.MountOperation.new(self)

            def on_done(vol, res):
                try:
                    vol.mount_finish(res)
                    m = vol.get_mount()
                    if m and m.get_root():
                        self._active_tab().navigate(_location_from_input(m.get_root()))
                    self._populate_sidebar()
                    self._set_status(f"Drive {name} berhasil dipasang.")
                except Exception as exc:
                    self._set_status(f"Gagal memasang {name}: {exc}")

            volume.mount(Gio.MountMountFlags.NONE, op, None, on_done)

        def _unmount_drive(self, mount, name: str):
            self._set_status(f"Mencopot drive {name}...")
            op = Gtk.MountOperation.new(self)

            def on_done(m, res):
                try:
                    if m.can_eject():
                        m.eject_with_operation_finish(res)
                    else:
                        m.unmount_with_operation_finish(res)
                    self._populate_sidebar()
                    try:
                        current_is_dir = _location_is_dir(self._active_tab().current)
                    except GLib.Error:
                        current_is_dir = False
                    if not current_is_dir:
                        self._active_tab().navigate(pathlib.Path.home())
                    self._set_status(f"Drive {name} aman dicopot.")
                except Exception as exc:
                    self._set_status(f"Gagal mencopot {name}: {exc}")

            if mount.can_eject():
                mount.eject_with_operation(Gio.MountUnmountFlags.NONE, op, None, on_done)
            else:
                mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, op, None, on_done)

        def _open_trash(self, trash_path: pathlib.Path):
            trash_path.mkdir(parents=True, exist_ok=True)
            self._active_tab().navigate(trash_path)

        def _on_trash_bar_response(self, _bar, resp_id: int):
            if resp_id == 1:
                self._action_restore_trash()
            elif resp_id == 2:
                self._action_empty_trash()

        def _action_restore_trash(self):
            sel = self._active_tab().selected_paths()
            if not sel:
                self._set_status("Pilih file di Sampah untuk dipulihkan.")
                return
            if not self._require_local("Pemulihan dari Sampah", sel):
                return
            restored = 0
            for p in sel:
                try:
                    restore_from_trash(p)
                    restored += 1
                except Exception:
                    continue
            self._active_tab().reload()
            self._set_status(f"{restored} item dipulihkan ke lokasi asal.")

        def _action_empty_trash(self):
            if not self._require_local("Pengosongan Sampah"):
                return
            dlg = Gtk.MessageDialog(
                transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.YES_NO, text="Kosongkan semua isi Sampah secara permanen?",
            )
            resp = run_flowmint_modal(dlg)
            dlg.destroy()
            if resp == Gtk.ResponseType.YES:
                cnt = empty_trash()
                self._active_tab().reload()
                self._set_status(f"Sampah dikosongkan ({cnt} item dihapus permanen).")

        def _open_options_dialog(self):
            dlg = Gtk.Dialog(title="Pengaturan FlowMint Files", transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Simpan", Gtk.ResponseType.OK)
            dlg.set_default_size(430, 300)
            area = dlg.get_content_area()
            area.set_border_width(14)
            area.set_spacing(10)

            cb_thumb = Gtk.CheckButton(label="Tampilkan thumbnail (Foto, Video, Musik, PDF, Dokumen)")
            cb_thumb.set_active(self.show_thumbnails)
            cb_hid = Gtk.CheckButton(label="Tampilkan file & folder tersembunyi (Ctrl+H)")
            cb_hid.set_active(self.show_hidden)
            cb_conf = Gtk.CheckButton(label="Konfirmasi sebelum memindahkan file ke Sampah")
            cb_conf.set_active(self.confirm_trash)

            color_row = Gtk.Box(spacing=10)
            color_row.pack_start(Gtk.Label(label="Warna Folder:", xalign=0), False, False, 0)
            color_combo = Gtk.ComboBoxText()
            for cname in FOLDER_PALETTES:
                color_combo.append(cname, cname)
            color_combo.set_active_id(self.folder_color if self.folder_color in FOLDER_PALETTES else "Emas Windows 11")
            color_row.pack_end(color_combo, True, True, 0)

            size_row = Gtk.Box(spacing=10)
            size_row.pack_start(Gtk.Label(label="Tampilan Bawaan:", xalign=0), False, False, 0)
            size_combo = Gtk.ComboBoxText()
            for num in (1, 2, 3, 4, 5):
                size_combo.append(str(num), f"{VIEW_PRESETS[num][2]} (Ctrl+Shift+{num})")
            size_combo.set_active_id(str(self.cfg.get("view_preset", 2)))
            size_row.pack_end(size_combo, True, True, 0)

            for w in (cb_thumb, cb_hid, cb_conf, Gtk.Separator(), color_row, size_row):
                area.pack_start(w, False, False, 0)
            area.show_all()

            if run_flowmint_modal(dlg) == Gtk.ResponseType.OK:
                self.show_thumbnails = cb_thumb.get_active()
                self.show_hidden = cb_hid.get_active()
                self._mi_hidden.set_active(self.show_hidden)
                self.confirm_trash = cb_conf.get_active()
                self.folder_color = color_combo.get_active_id() or "Emas Windows 11"
                new_preset = int(size_combo.get_active_id() or "2")
                self._apply_view_preset(new_preset, save=False)
                self._persist_config(new_preset)
                self._reload_all_tabs()
            dlg.destroy()

        def _open_properties_dialog(self, target: pathlib.Path):
            if not self._require_local("Properti", [target]):
                return
            dlg = Gtk.Dialog(title=f"Properti — {target.name}", transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE, "Simpan Izin", Gtk.ResponseType.APPLY)
            dlg.set_default_size(430, 340)
            area = dlg.get_content_area()
            area.set_border_width(14)
            area.set_spacing(8)

            is_dir = target.is_dir()
            _, ftype = guess_icon_and_type(target, is_dir)
            st = target.stat()
            mtime = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M:%S")
            du = shutil.disk_usage(target if is_dir else target.parent)

            size_lbl = Gtk.Label(label="Menghitung..." if is_dir else format_size(st.st_size), xalign=0)
            info_rows = [
                ("Nama:", target.name),
                ("Tipe:", ftype),
                ("Lokasi:", str(target.parent)),
                ("Diubah:", mtime),
                ("Ruang Disk Bebas:", f"{format_size(du.free)} / {format_size(du.total)}"),
            ]
            for k, v in info_rows:
                row = Gtk.Box(spacing=10)
                kl = Gtk.Label(xalign=0); kl.set_markup(f"<b>{k}</b>"); kl.set_size_request(130, -1)
                vl = Gtk.Label(label=v, xalign=0); vl.set_line_wrap(True); vl.set_selectable(True)
                row.pack_start(kl, False, False, 0); row.pack_start(vl, True, True, 0)
                area.pack_start(row, False, False, 0)

            srow = Gtk.Box(spacing=10)
            sk = Gtk.Label(xalign=0); sk.set_markup("<b>Ukuran Total:</b>"); sk.set_size_request(130, -1)
            srow.pack_start(sk, False, False, 0); srow.pack_start(size_lbl, True, True, 0)
            area.pack_start(srow, False, False, 0)

            area.pack_start(Gtk.Separator(), False, False, 4)
            ph = Gtk.Label(xalign=0); ph.set_markup(f"<b>Izin Akses ({stat.filemode(st.st_mode)})</b>")
            area.pack_start(ph, False, False, 0)

            mode = st.st_mode
            cb_r = Gtk.CheckButton(label="Pemilik boleh Membaca (Read)"); cb_r.set_active(bool(mode & stat.S_IRUSR))
            cb_w = Gtk.CheckButton(label="Pemilik boleh Menulis (Write)"); cb_w.set_active(bool(mode & stat.S_IWUSR))
            cb_x = Gtk.CheckButton(label="Izinkan file dijalankan sebagai program (Execute)"); cb_x.set_active(bool(mode & stat.S_IXUSR))
            for cb in (cb_r, cb_w, cb_x):
                area.pack_start(cb, False, False, 0)

            if is_dir:
                def calc():
                    tb, fc, dc = calculate_tree_stats(target)
                    GLib.idle_add(size_lbl.set_text, f"{format_size(tb)} ({fc} file, {dc} folder)")

                threading.Thread(target=calc, daemon=True).start()

            area.show_all()
            if run_flowmint_modal(dlg) == Gtk.ResponseType.APPLY:
                new_mode = mode & ~(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
                if cb_r.get_active(): new_mode |= stat.S_IRUSR
                if cb_w.get_active(): new_mode |= stat.S_IWUSR
                if cb_x.get_active(): new_mode |= stat.S_IXUSR
                try:
                    os.chmod(target, new_mode)
                    self._set_status(f"Izin akses diperbarui: {stat.filemode(new_mode)}")
                except OSError as exc:
                    self._set_status(f"Gagal mengubah izin: {exc}")
            dlg.destroy()

        def _open_with_dialog(self, target: pathlib.Path):
            gfile = _as_gio_file(target)
            try:
                info = gfile.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
                ctype = info.get_content_type() or "application/octet-stream"
            except Exception:
                ctype = "application/octet-stream"

            apps = Gio.AppInfo.get_all_for_type(ctype)
            dlg = Gtk.Dialog(title=f"Buka Dengan — {_location_name(target)}", transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Jadikan Default", 2, "Buka", Gtk.ResponseType.OK)
            dlg.set_default_size(400, 340)
            area = dlg.get_content_area()
            area.set_border_width(12)
            area.set_spacing(8)
            area.pack_start(Gtk.Label(label=f"Tipe MIME: {ctype}", xalign=0), False, False, 0)

            store = Gtk.ListStore(str, object)
            for app in apps:
                store.append([app.get_display_name(), app])
            tv = Gtk.TreeView(model=store)
            tv.append_column(Gtk.TreeViewColumn("Aplikasi", Gtk.CellRendererText(), text=0))
            sc = Gtk.ScrolledWindow(); sc.add(tv)
            area.pack_start(sc, True, True, 0)
            area.show_all()

            resp = run_flowmint_modal(dlg)
            model, it = tv.get_selection().get_selected()
            if it is not None and resp in (Gtk.ResponseType.OK, 2):
                app = model[it][1]
                if resp == 2:
                    app.set_as_default_for_type(ctype)
                    self._set_status(f"{app.get_display_name()} dijadikan aplikasi default untuk {ctype}.")
                app.launch([gfile], None)
            dlg.destroy()

        def _transfer_async(self, mode: str, sources: list[pathlib.Path], dst_dir: pathlib.Path):
            """Copy or move files in background thread with live FlowMint progress dialog & cancel button."""
            valid = [s for s in sources if s.exists() and (mode == "copy" or s.parent.resolve() != dst_dir.resolve())]
            if not valid:
                return

            dlg = Gtk.Dialog(
                title="Menyalin File..." if mode == "copy" else "Memindahkan File...",
                transient_for=self, flags=0,
            )
            dlg.add_button("Batal", Gtk.ResponseType.CANCEL)
            dlg.set_default_size(420, 140)
            area = dlg.get_content_area()
            area.set_border_width(14)
            area.set_spacing(8)
            lbl = Gtk.Label(label="Menyiapkan transfer...", xalign=0)
            bar = Gtk.ProgressBar()
            bar.set_show_text(True)
            area.pack_start(lbl, False, False, 0)
            area.pack_start(bar, False, False, 0)
            cancel_ev = threading.Event()
            dlg.connect("response", lambda _d, _r: cancel_ev.set())
            dlg.show_all()

            def copy_file_chunked(src_f: pathlib.Path, dst_f: pathlib.Path, state: dict):
                buf_sz = 1024 * 1024
                with open(src_f, "rb") as rf, open(dst_f, "wb") as wf:
                    while not cancel_ev.is_set():
                        chunk = rf.read(buf_sz)
                        if not chunk:
                            break
                        wf.write(chunk)
                        state["done"] += len(chunk)
                        frac = min(1.0, state["done"] / max(1, state["total"]))
                        GLib.idle_add(
                            lambda f=frac, d=state["done"], t=state["total"], n=src_f.name: (
                                lbl.set_text(f"{n}  ({format_size(d)} / {format_size(t)})"),
                                bar.set_fraction(f),
                                bar.set_text(f"{f * 100:.0f}%"),
                                False,
                            )[3]
                        )
                if cancel_ev.is_set():
                    dst_f.unlink(missing_ok=True)
                else:
                    try:
                        shutil.copystat(src_f, dst_f)
                    except OSError:
                        pass

            def worker():
                total_bytes = sum(calculate_tree_stats(s)[0] for s in valid)
                state = {"done": 0, "total": max(1, total_bytes)}
                done_pairs: list[tuple[pathlib.Path, pathlib.Path]] = []
                for src in valid:
                    if cancel_ev.is_set():
                        break
                    dst = unique_target(dst_dir, src.name)
                    if mode == "cut":
                        try:
                            os.rename(src, dst)
                            state["done"] += calculate_tree_stats(dst)[0]
                            done_pairs.append((src, dst))
                            continue
                        except OSError:
                            pass
                    if src.is_dir():
                        dst.mkdir(parents=True, exist_ok=True)
                        for r, dnames, fnames in os.walk(src):
                            if cancel_ev.is_set():
                                break
                            rel = pathlib.Path(r).relative_to(src)
                            (dst / rel).mkdir(parents=True, exist_ok=True)
                            for fn in fnames:
                                if cancel_ev.is_set():
                                    break
                                copy_file_chunked(pathlib.Path(r) / fn, dst / rel / fn, state)
                        if mode == "cut" and not cancel_ev.is_set():
                            shutil.rmtree(src, ignore_errors=True)
                    else:
                        copy_file_chunked(src, dst, state)
                        if mode == "cut" and not cancel_ev.is_set():
                            src.unlink(missing_ok=True)
                    if not cancel_ev.is_set():
                        done_pairs.append((src, dst))

                def finish():
                    dlg.destroy()
                    if done_pairs:
                        pairs = list(done_pairs)
                        if mode == "cut":
                            self._undo.push(
                                f"Pindahkan {len(pairs)} item",
                                lambda: [shutil.move(str(d), str(s)) for s, d in pairs],
                                lambda: [shutil.move(str(s), str(d)) for s, d in pairs],
                            )
                        else:
                            self._record_created(f"Salin {len(pairs)} item", [d for _s, d in pairs])
                    self._reload_all_tabs()
                    self._set_status("Transfer dibatalkan." if cancel_ev.is_set() else "Transfer file selesai.")
                    return False

                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()

        def _persist_config(self, preset: int | None = None):
            self.cfg.update({
                "show_thumbnails": self.show_thumbnails,
                "show_hidden": self.show_hidden,
                "confirm_trash": self.confirm_trash,
                "folder_color": self.folder_color,
                "show_details_pane": self.show_details_pane,
            })
            if preset is not None:
                self.cfg["view_preset"] = preset
            save_config(self.cfg)

        def _on_window_destroy(self, _w):
            for t in self.tabs:
                t.cancel_search()
                t.stop_monitor()
            if self._pane2 is not None:
                self._pane2.cancel_search()
                self._pane2.stop_monitor()

        def _on_bookmark_click(self, event, target: pathlib.Path) -> bool:
            if event.button == 3:
                menu = Gtk.Menu()
                mi = Gtk.MenuItem(label="Hapus Bookmark")
                mi.connect("activate", lambda _w: self._action_remove_bookmark(target))
                menu.append(mi)
                menu.show_all()
                menu.popup_at_pointer(event)
                return True
            return False

        def _action_add_bookmark(self, target: pathlib.Path | None = None):
            target = target if target is not None else self._active_tab().current
            if not self._require_local("Bookmark", [target]):
                return
            folder = target if target.is_dir() else self._active_tab().current
            if add_bookmark(folder):
                self._populate_sidebar()
                self._set_status(f"Ditambahkan ke Bookmark: {_location_name(folder) or '/'}")
            else:
                self._set_status(f"Sudah ada di Bookmark: {folder.name or '/'}")

        def _action_remove_bookmark(self, target: pathlib.Path):
            if remove_bookmark(target):
                self._populate_sidebar()
                self._set_status(f"Bookmark dihapus: {target.name or '/'}")

        def _action_open_as_root(self, target: pathlib.Path | None = None):
            target = target if target is not None else self._active_tab().current
            if not self._require_local("Buka sebagai Root", [target]):
                return
            folder = target if target.is_dir() else self._active_tab().current
            try:
                subprocess.Popen(build_open_as_root_cmd(folder))
                self._set_status(f"Membuka {folder} sebagai Root...")
            except Exception as exc:
                self._set_status(f"Gagal membuka sebagai Root: {exc}")

        def _set_dual_pane(self, enabled: bool):
            if enabled and self._pane2 is None:
                pane2 = ExplorerTab(self, self._active_tab().current)
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                hdr.get_style_context().add_class("w11-pane2-hdr")
                hdr.pack_start(Gtk.Image.new_from_pixbuf(self._get_folder_pixbuf(16)), False, False, 0)
                hdr.pack_start(pane2.tab_label, True, True, 0)
                close_b = self._icon_btn("window-close-symbolic", "Tutup Panel Kedua (F3)", lambda _w: self._dual_toggle.set_active(False))
                hdr.pack_end(close_b, False, False, 0)
                box.pack_start(hdr, False, False, 0)
                box.pack_start(pane2.widget, True, True, 0)
                box.show_all()
                pane2.stack.set_visible_child_name(self.view_mode)
                pane2._start_monitor()
                pane2.reload()

                self._pane2 = pane2
                self._pane2_box = box
                self._split_paned.pack2(box, resize=True, shrink=False)
                alloc = self._split_paned.get_allocated_width()
                if alloc > 200:
                    self._split_paned.set_position(alloc // 2)
                self._set_focused_pane(pane2)
            elif not enabled and self._pane2 is not None:
                self._pane2.cancel_search()
                self._pane2.stop_monitor()
                if self._pane2_box is not None:
                    self._split_paned.remove(self._pane2_box)
                self._pane2 = None
                self._pane2_box = None
                self._focused_pane = 1
                self._update_pane_borders()
                self._sync_chrome_to_tab(self._active_tab())

        def _set_focused_pane(self, tab: ExplorerTab):
            new_pane = 2 if (self._pane2 is not None and tab is self._pane2) else 1
            if new_pane != self._focused_pane:
                self._focused_pane = new_pane
                self._update_pane_borders()
                self._sync_chrome_to_tab(tab)
            elif self._pane2 is not None:
                self._update_pane_borders()

        def _update_pane_borders(self):
            nb_ctx = self._notebook.get_style_context()
            nb_ctx.remove_class("w11-pane-active")
            nb_ctx.remove_class("w11-pane-inactive")
            if self._pane2_box is not None:
                p2_ctx = self._pane2_box.get_style_context()
                p2_ctx.remove_class("w11-pane-active")
                p2_ctx.remove_class("w11-pane-inactive")
                if self._focused_pane == 2:
                    nb_ctx.add_class("w11-pane-inactive")
                    p2_ctx.add_class("w11-pane-active")
                else:
                    nb_ctx.add_class("w11-pane-active")
                    p2_ctx.add_class("w11-pane-inactive")

        def _apply_view_preset(self, num: int, save: bool = True):
            mode, px, label = VIEW_PRESETS.get(num, VIEW_PRESETS[2])
            self.view_mode = mode
            self.icon_size = px
            for t in self.tabs:
                if t.special_view is None:
                    t.stack.set_visible_child_name(mode)
                    t.reload()
            if self._pane2 is not None and self._pane2.special_view is None:
                self._pane2.stack.set_visible_child_name(mode)
                self._pane2.reload()
            if save:
                self._persist_config(num)
            self._set_status(f"Tampilan: {label}")

        def _zoom(self, delta: int):
            cur = int(self.cfg.get("view_preset", 2))
            nxt = max(1, min(4, min(cur, 4) + delta))
            if nxt != cur:
                self._apply_view_preset(nxt)

        def _reload_all_tabs(self):
            for t in self.tabs:
                if t.is_home_hub:
                    t._populate_home_hub()
                elif t.is_this_pc:
                    t._populate_this_pc()
                else:
                    t.reload()
            if self._pane2 is not None:
                if self._pane2.is_home_hub:
                    self._pane2._populate_home_hub()
                elif self._pane2.is_this_pc:
                    self._pane2._populate_this_pc()
                else:
                    self._pane2.reload()

        def _rebuild_top_tabbar(self):
            for ch in self._tab_pills_box.get_children():
                self._tab_pills_box.remove(ch)
            if len(self.tabs) <= 1:
                self._top_tabbar.hide()
                return
            self._top_tabbar.show()
            cur_idx = self._notebook.get_current_page()
            home_pb = svg_to_pixbuf(render_sidebar_icon_svg("Home", SIDEBAR_COLORS["Home"]), 14)
            pc_pb = svg_to_pixbuf(render_sidebar_icon_svg("Drive", SIDEBAR_COLORS["Drive"]), 14)
            folder_pb = self._get_folder_pixbuf(14)
            for i, tab in enumerate(self.tabs):
                pill = Gtk.Box(spacing=4)
                pill.get_style_context().add_class("w11-tab-pill-active" if i == cur_idx else "w11-tab-pill")
                switch_btn = Gtk.Button()
                switch_btn.set_relief(Gtk.ReliefStyle.NONE)
                inner = Gtk.Box(spacing=5)
                pb = home_pb if tab.is_home_hub else (pc_pb if tab.is_this_pc else folder_pb)
                inner.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
                t_text = "Home" if tab.is_home_hub else ("PC Ini" if tab.is_this_pc else (_location_name(tab.current) or "/"))
                lbl = Gtk.Label(label=t_text, xalign=0)
                lbl.set_max_width_chars(18)
                lbl.set_ellipsize(3)
                inner.pack_start(lbl, False, False, 0)
                switch_btn.add(inner)
                switch_btn.connect("clicked", lambda _w, idx=i: self._notebook.set_current_page(idx))
                pill.pack_start(switch_btn, False, False, 0)

                close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
                close_btn.set_relief(Gtk.ReliefStyle.NONE)
                close_btn.connect("clicked", lambda _w, t=tab: self.close_tab(t))
                pill.pack_start(close_btn, False, False, 0)
                self._tab_pills_box.pack_start(pill, False, False, 0)
            self._tab_pills_box.show_all()

        def add_tab(self, target: pathlib.Path, start_in_hub: bool = False):
            tab = ExplorerTab(self, target)
            self.tabs.append(tab)

            tab.widget.show_all()
            idx = self._notebook.append_page(tab.widget, Gtk.Label(label=""))
            self._notebook.set_current_page(idx)
            if start_in_hub:
                tab.navigate_home_hub(push_history=False)
            else:
                tab.stack.set_visible_child_name(self.view_mode)
                tab._start_monitor()
                tab.reload()
                self._sync_chrome_to_tab(tab)
            self._rebuild_top_tabbar()

        def close_tab(self, tab: ExplorerTab):
            if tab is self._pane2:
                self._dual_toggle.set_active(False)
                return
            tab.cancel_search()
            tab.stop_monitor()
            if len(self.tabs) <= 1:
                self.close()
                return
            idx = self.tabs.index(tab)
            self.tabs.pop(idx)
            self._notebook.remove_page(idx)
            self._rebuild_top_tabbar()

        def _active_tab(self) -> ExplorerTab:
            if self._focused_pane == 2 and self._pane2 is not None:
                return self._pane2
            idx = self._notebook.get_current_page()
            return self.tabs[idx] if 0 <= idx < len(self.tabs) else self.tabs[0]

        def _require_local(self, operation: str, locations=None) -> bool:
            targets = locations if locations is not None else [self._active_tab().current]
            if any(not isinstance(target, pathlib.Path) for target in targets):
                self._set_status(f"{operation} untuk Akun Jaringan belum tersedia.")
                return False
            return True

        def _open_location(self, target):
            target = _location_from_input(target)
            try:
                if _location_is_dir(target):
                    self._active_tab().navigate(target)
                elif isinstance(target, pathlib.Path):
                    subprocess.Popen(["xdg-open", str(target)])
                else:
                    Gio.AppInfo.launch_default_for_uri(target.get_uri(), None)
            except (OSError, GLib.Error) as exc:
                self._set_status(f"Gagal membuka {_location_name(target)}: {exc}")

        def _on_tab_switched(self, _nb, _page, page_num: int):
            self._focused_pane = 1
            self._update_pane_borders()
            if 0 <= page_num < len(self.tabs):
                self._sync_chrome_to_tab(self.tabs[page_num])
            self._rebuild_top_tabbar()

        def _sync_chrome_to_tab(self, tab: ExplorerTab):
            self._back_btn.set_sensitive(bool(tab.back_stack))
            self._fwd_btn.set_sensitive(bool(tab.forward_stack))
            title_txt = "Home" if tab.is_home_hub else ("PC Ini" if tab.is_this_pc else _location_display(tab.current))
            self._path_entry.set_text(title_txt)
            ph = "Cari di Home..." if tab.is_home_hub else ("Cari di PC Ini..." if tab.is_this_pc else f"Cari di {_location_name(tab.current) or 'folder ini'}...")
            self._search.set_placeholder_text(ph)
            self._search.set_text(tab.filter_text)
            self._rebuild_breadcrumbs(tab)
            if tab.special_view is None and isinstance(tab.current, pathlib.Path) and tab.current.resolve() == self._trash_files_dir:
                self._trash_bar.show()
            else:
                self._trash_bar.hide()
            self._on_selection_changed()

        def _rebuild_breadcrumbs(self, tab: ExplorerTab):
            if tab.is_home_hub:
                self._title_btn.set_label("Home")
            elif tab.is_this_pc:
                self._title_btn.set_label("PC Ini")
            else:
                self._title_btn.set_label(_location_name(tab.current) or "Sistem")

        def _focus_path_entry(self):
            self._path_entry.set_text(_location_display(self._active_tab().current))
            self._addr_stack.set_visible_child_name("entry")
            self._path_entry.grab_focus()
            self._path_entry.select_region(0, -1)

        def _on_path_entered(self, entry):
            target = _location_from_input(entry.get_text().strip())
            self._addr_stack.set_visible_child_name("crumbs")
            self._active_tab().navigate(target)

        def _on_search_changed(self, entry):
            tab = self._active_tab()
            query = entry.get_text().strip()
            tab.filter_text = query.lower()
            if self._search_debounce_id:
                GLib.source_remove(self._search_debounce_id)
                self._search_debounce_id = 0

            if self._search_rec_btn.get_active() and query and isinstance(tab.current, pathlib.Path):
                self._search_debounce_id = GLib.timeout_add(260, self._run_debounced_search, tab, query)
            else:
                if self._search_rec_btn.get_active() and query and not isinstance(tab.current, pathlib.Path):
                    self._set_status("Pencarian akun jaringan dibatasi ke folder yang sedang dibuka.")
                if tab.in_recursive_search:
                    tab.reload()
                tab.filter_model.refilter()

        def _run_debounced_search(self, tab: ExplorerTab, query: str):
            self._search_debounce_id = 0
            tab.start_recursive_search(query)
            return False

        def _set_sort(self, key: str):
            self.sort_by = key
            self._active_tab().reload()

        def _toggle_sort_dir(self):
            self.sort_desc = not self.sort_desc
            self._active_tab().reload()

        def _on_hidden_menu_toggled(self, item):
            self.show_hidden = item.get_active()
            self._persist_config()
            self._reload_all_tabs()

        def _toggle_hidden_shortcut(self):
            self.show_hidden = not self.show_hidden
            self._mi_hidden.set_active(self.show_hidden)
            self._set_status("File tersembunyi: Tampil" if self.show_hidden else "File tersembunyi: Disembunyikan")

        def _on_toggle_details_pane(self, btn):
            self.show_details_pane = btn.get_active()
            self._details_pane.set_visible(self.show_details_pane)
            self._persist_config()

        def _set_status(self, text: str):
            self._status_lbl.set_text(text)

        def _on_selection_changed(self):
            tab = self._active_tab()
            total = len(tab.store)
            sel = tab.selected_paths()
            if not sel:
                self._set_status(f"{total} item  •  {_location_display(tab.current)}")
                self._update_details_pane(tab.current, is_folder_summary=True, count=total)
            else:
                sel_bytes = 0
                for location in sel:
                    try:
                        if isinstance(location, pathlib.Path):
                            if location.is_file():
                                sel_bytes += location.stat().st_size
                        else:
                            info = location.query_info("standard::type,standard::size", Gio.FileQueryInfoFlags.NONE, None)
                            if info.get_file_type() != Gio.FileType.DIRECTORY:
                                sel_bytes += info.get_size()
                    except (OSError, GLib.Error):
                        continue
                extra = f" ({format_size(sel_bytes)})" if sel_bytes else ""
                self._set_status(f"{total} item  |  {len(sel)} dipilih{extra}")
                self._update_details_pane(sel[0], is_folder_summary=False, count=len(sel))

        def _update_details_pane(self, target, is_folder_summary: bool, count: int):
            target = _location_from_input(target)
            if not self.show_details_pane:
                return
            local = isinstance(target, pathlib.Path)
            try:
                is_dir = target.is_dir() if local else _location_is_dir(target)
                info = None if local else target.query_info(
                    "standard::size,time::modified", Gio.FileQueryInfoFlags.NONE, None
                )
                if local and not target.exists():
                    return
            except (OSError, GLib.Error):
                return
            name = _location_name(target)
            icon, ftype = guess_icon_and_type(pathlib.Path(name), is_dir)
            ext = pathlib.Path(name).suffix.lower()
            self._doc_preview_scroll.hide()

            if is_dir:
                self._det_image.set_from_pixbuf(self._get_folder_pixbuf(72))
            elif local and self.show_thumbnails and ext in IMAGE_EXTS:
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(target), 190, 155, True)
                    self._det_image.set_from_pixbuf(pb)
                except Exception:
                    self._det_image.set_from_icon_name(icon, Gtk.IconSize.DIALOG)
            elif local and self.show_thumbnails and (ext in VIDEO_EXTS or ext == ".pdf" or ext == ".mp3"):
                self._det_image.set_from_icon_name(icon, Gtk.IconSize.DIALOG)

                def load_det_thumb(p=target):
                    tp = generate_media_thumbnail_file(p)
                    if tp:
                        GLib.idle_add(self._set_det_thumb_img, str(tp))

                threading.Thread(target=load_det_thumb, daemon=True).start()
            else:
                self._det_image.set_from_icon_name(icon, Gtk.IconSize.DIALOG)

            if local and not is_dir and count == 1 and (ext in DOC_TEXT_EXTS or ext == ".docx"):
                preview = read_document_preview(target, max_chars=1200)
                if preview:
                    self._doc_preview_buf.set_text(preview)
                    self._doc_preview_scroll.show_all()

            self._det_title.set_markup(f"<b>{GLib.markup_escape_text(name or '/')}</b>")
            if is_folder_summary:
                self._det_meta.set_text(f"Folder aktif\nItem: {count}\nLokasi:\n{_location_display(target)}")
            elif count > 1:
                self._det_meta.set_text(f"{count} item dipilih\nLokasi:\n{_location_display(_location_parent(target))}")
            else:
                try:
                    if local:
                        st = target.stat()
                        mtime_ts, permissions, size_bytes = st.st_mtime, stat.filemode(st.st_mode), st.st_size
                    else:
                        mtime_ts = info.get_attribute_uint64("time::modified")
                        permissions, size_bytes = "-", info.get_size()
                    mtime = datetime.datetime.fromtimestamp(mtime_ts).strftime("%d/%m/%Y %H:%M") if mtime_ts else "-"
                    sz = "Folder" if is_dir else format_size(size_bytes)
                except (OSError, GLib.Error):
                    mtime, permissions, sz = "-", "-", "-"
                self._det_meta.set_text(
                    f"Tipe: {ftype}\nUkuran: {sz}\nDiubah: {mtime}\nIzin: {permissions}\nLokasi:\n{_location_display(_location_parent(target))}"
                )

        def _set_det_thumb_img(self, thumb_path: str):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(thumb_path, 190, 155, True)
                self._det_image.set_from_pixbuf(pb)
            except Exception:
                pass
            return False

        def _prompt_text(self, title: str, label: str, initial: str = "") -> str | None:
            dlg = Gtk.Dialog(title=title, transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
            area = dlg.get_content_area()
            area.set_border_width(12)
            area.set_spacing(8)
            area.add(Gtk.Label(label=label, xalign=0))
            entry = Gtk.Entry()
            entry.set_text(initial)
            entry.set_activates_default(True)
            dlg.set_default_response(Gtk.ResponseType.OK)
            area.add(entry)
            dlg.show_all()
            val = entry.get_text().strip() if run_flowmint_modal(dlg) == Gtk.ResponseType.OK else None
            dlg.destroy()
            return val

        def _record_created(self, label: str, paths: list[pathlib.Path]):
            """Undo of a creation sends the new items to Trash."""
            def undo():
                existing = [p for p in paths if p.exists() or p.is_symlink()]
                _moved, failed = move_to_trash(existing)
                if failed:
                    names = ", ".join(p.name for p in failed)
                    self._reload_all_tabs()
                    raise OSError(f"Gagal memindahkan ke Sampah: {names}. File tidak dihapus permanen.")
                self._reload_all_tabs()

            self._undo.push(label, undo)

        def _action_new_folder(self):
            if not self._require_local("Membuat folder"):
                return
            name = self._prompt_text("Folder Baru", "Nama folder:", "Folder Baru")
            if name:
                self._record_created(f"Folder Baru '{name}'", [create_folder(self._active_tab().current, name)])
                self._active_tab().reload()

        def _action_new_file(self):
            if not self._require_local("Membuat file"):
                return
            name = self._prompt_text("Dokumen Teks Baru", "Nama file:", "Dokumen Baru.txt")
            if name:
                self._record_created(f"Dokumen Baru '{name}'", [create_text_file(self._active_tab().current, name)])
                self._active_tab().reload()

        def _action_from_template(self, template: pathlib.Path):
            if not self._require_local("Membuat file dari templat"):
                return
            try:
                self._record_created(f"Dari Templat '{template.name}'", [create_from_template(template, self._active_tab().current)])
                self._active_tab().reload()
            except OSError as exc:
                self._set_status(f"Gagal membuat dari templat: {exc}")

        def _action_duplicate(self):
            sel = self._active_tab().selected_paths()
            if not self._require_local("Menggandakan file", sel):
                return
            made = []
            for p in sel:
                try:
                    made.append(duplicate_item(p))
                except OSError as exc:
                    self._set_status(f"Gagal menggandakan {p.name}: {exc}")
            if made:
                self._record_created(f"Gandakan {len(made)} item", made)
                self._active_tab().reload()

        def _action_symlink(self):
            sel = self._active_tab().selected_paths()
            if not self._require_local("Membuat tautan", sel):
                return
            made = []
            for p in sel:
                try:
                    made.append(make_symlink(p, self._active_tab().current))
                except OSError as exc:
                    self._set_status(f"Gagal membuat tautan {p.name}: {exc}")
            if made:
                self._record_created(f"Buat {len(made)} tautan", made)
                self._active_tab().reload()

        def _action_copy_path(self):
            sel = self._active_tab().selected_paths() or [self._active_tab().current]
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text("\n".join(_location_display(p) for p in sel), -1)
            self._set_status(f"Lokasi {len(sel)} item disalin ke clipboard (sebagai teks).")

        def _action_set_wallpaper(self):
            sel = self._active_tab().selected_paths()
            if not self._require_local("Mengatur wallpaper", sel):
                return
            if len(sel) == 1 and sel[0].suffix.lower() in IMAGE_EXTS:
                src = Gio.SettingsSchemaSource.get_default().lookup("org.cinnamon.desktop.background", True)
                if src:
                    Gio.Settings.new("org.cinnamon.desktop.background").set_string("picture-uri", sel[0].resolve().as_uri())
                    self._set_status(f"Latar desktop: {sel[0].name}")

        def _action_open_in_tab(self, target: pathlib.Path):
            try:
                if _location_is_dir(target):
                    self.add_tab(target)
            except GLib.Error as exc:
                self._set_status(f"Gagal membuka tab: {exc.message}")

        def _action_new_window(self, target: pathlib.Path | None = None):
            target = target if target is not None else self._active_tab().current
            try:
                folder = target if _location_is_dir(target) else self._active_tab().current
            except GLib.Error:
                folder = self._active_tab().current
            exe = pathlib.Path.home() / ".local/bin/flowmint-files"
            cmd = [str(exe)] if exe.is_file() else [sys.executable, str(pathlib.Path(__file__).resolve())]
            subprocess.Popen([*cmd, _location_display(folder)])

        # ----- selection helpers -----
        def _tab_view_select(self, indexes: list[int]):
            tab = self._active_tab()
            if self.view_mode == "grid":
                tab.icon_view.unselect_all()
                for i in indexes:
                    tab.icon_view.select_path(Gtk.TreePath.new_from_indices([i]))
            else:
                sel = tab.tree.get_selection()
                sel.unselect_all()
                for i in indexes:
                    sel.select_path(Gtk.TreePath.new_from_indices([i]))

        def _visible_names(self) -> list[str]:
            return [str(r[1]) for r in self._active_tab().filter_model]

        def _action_select_all(self):
            self._tab_view_select(list(range(len(self._active_tab().filter_model))))

        def _action_invert_selection(self):
            tab = self._active_tab()
            chosen = {str(p) for p in tab.selected_paths()}
            self._tab_view_select([i for i, r in enumerate(tab.filter_model) if str(r[5]) not in chosen])

        def _action_select_pattern(self):
            pat = self._prompt_text("Pilih Berdasarkan Pola", "Pola (contoh: *.jpg atau kata kunci):", "*.")
            if pat:
                idx = select_by_pattern(self._visible_names(), pat)
                self._tab_view_select(idx)
                self._set_status(f"{len(idx)} item cocok dengan '{pat}'")

        # ----- batch rename -----
        def _action_batch_rename(self):
            sel = self._active_tab().selected_paths()
            if not self._require_local("Ubah nama massal", sel):
                return
            if len(sel) < 2:
                self._set_status("Pilih minimal 2 item untuk Ubah Nama Massal.")
                return
            dlg = Gtk.Dialog(title=f"Ubah Nama Massal ({len(sel)} item)", transient_for=self, flags=0)
            dlg.add_buttons("Batal", Gtk.ResponseType.CANCEL, "Terapkan", Gtk.ResponseType.OK)
            dlg.set_default_size(520, 420)
            area = dlg.get_content_area()
            area.set_border_width(12)
            area.set_spacing(8)
            mode_cb = Gtk.ComboBoxText()
            for mid, lbl in [("replace", "Ganti teks"), ("number", "Penomoran"), ("prefix", "Tambah awalan"), ("suffix", "Tambah akhiran")]:
                mode_cb.append(mid, lbl)
            mode_cb.set_active_id("replace")
            e_a, e_b = Gtk.Entry(), Gtk.Entry()
            hint = Gtk.Label(xalign=0)
            hints = {
                "replace": ("Cari teks", "Ganti dengan", "Ganti bagian nama file."),
                "number": ("Templat, mis. Foto {n:03d}", "Mulai dari", "{n} = nomor urut; ekstensi dipertahankan."),
                "prefix": ("Awalan", "", "Ditambahkan di depan nama."),
                "suffix": ("Akhiran", "", "Ditambahkan sebelum ekstensi."),
            }
            for w in (mode_cb, e_a, e_b, hint):
                area.pack_start(w, False, False, 0)
            store = Gtk.ListStore(str, str)
            view = Gtk.TreeView(model=store)
            for i, t in enumerate(("Nama lama", "Nama baru")):
                view.append_column(Gtk.TreeViewColumn(t, Gtk.CellRendererText(), text=i))
            sc = Gtk.ScrolledWindow()
            sc.add(view)
            area.pack_start(sc, True, True, 0)
            status = Gtk.Label(xalign=0)
            area.pack_start(status, False, False, 0)
            names = [p.name for p in sel]

            def refresh(*_a):
                mid = mode_cb.get_active_id()
                ph_a, ph_b, desc = hints[mid]
                e_a.set_placeholder_text(ph_a)
                e_b.set_placeholder_text(ph_b)
                e_b.set_sensitive(bool(ph_b))
                hint.set_text(desc)
                try:
                    start = int(e_b.get_text() or 1) if mid == "number" else 1
                    new = batch_rename_plan(names, mid, e_a.get_text(), e_b.get_text() if mid == "replace" else "", start)
                    status.set_text("")
                except ValueError:
                    new = names
                    status.set_text("Nomor awal harus angka.")
                store.clear()
                for o, n in zip(names, new):
                    store.append([o, n])
                dlg.new_names = new

            for w in (mode_cb,):
                w.connect("changed", refresh)
            for w in (e_a, e_b):
                w.connect("changed", refresh)
            dlg.new_names = names
            dlg.show_all()
            refresh()
            ok = run_flowmint_modal(dlg) == Gtk.ResponseType.OK
            new_names = list(dlg.new_names)
            dlg.destroy()
            if not ok:
                return
            try:
                pairs = apply_batch_rename(sel, new_names)
            except (ValueError, OSError) as exc:
                self._set_status(f"Gagal ubah nama massal: {exc}")
                return

            def undo(pr=pairs):
                apply_batch_rename([n for _o, n in pr], [o.name for o, _n in pr])
                self._reload_all_tabs()

            def redo(pr=pairs):
                apply_batch_rename([o for o, _n in pr], [n.name for _o, n in pr])
                self._reload_all_tabs()

            self._undo.push(f"Ubah nama {len(pairs)} item", undo, redo)
            self._active_tab().reload()
            self._set_status(f"{len(pairs)} item diubah namanya.")

        # ----- undo / redo -----
        def _action_undo(self):
            try:
                label = self._undo.undo()
            except Exception as exc:
                self._set_status(f"Gagal mengurungkan: {exc}")
                return
            self._reload_all_tabs()
            self._set_status(f"Diurungkan: {label}" if label else "Tidak ada yang bisa diurungkan.")

        def _action_redo(self):
            try:
                label = self._undo.redo()
            except Exception as exc:
                self._set_status(f"Gagal mengulang: {exc}")
                return
            self._reload_all_tabs()
            self._set_status(f"Diulang: {label}" if label else "Tidak ada yang bisa diulang.")

        # ----- connect to server -----
        def _action_connect_server(self):
            uri = self._prompt_text("Hubungkan ke Server", "Alamat (smb://host/share, sftp://user@host, ftp://host, davs://…):", "smb://")
            if not uri or "://" not in uri:
                return
            self._set_status(f"Menghubungkan ke {uri}…")
            gfile = Gio.File.new_for_uri(uri)

            def on_done(f, res):
                try:
                    f.mount_enclosing_volume_finish(res)
                except GLib.Error as exc:
                    if exc.code != Gio.IOErrorEnum.ALREADY_MOUNTED:
                        self._set_status(f"Gagal terhubung: {exc.message}")
                        return
                self._active_tab().navigate(f)
                self._populate_sidebar()

            gfile.mount_enclosing_volume(Gio.MountMountFlags.NONE, Gtk.MountOperation(parent=self), None, on_done)

        def _action_clipboard(self, mode: str):
            sel = self._active_tab().selected_paths()
            if not sel:
                return
            if not self._require_local("Clipboard file", [*sel, self._active_tab().current]):
                return
            self.clipboard_mode = mode
            self.clipboard_paths = sel

            # Cross-window & cross-app clipboard (GTK3 PyGObject has no set_with_data)
            payload_txt = encode_gnome_clipboard(mode, sel)
            clip_cache = pathlib.Path.home() / ".cache/flowmint/clipboard.txt"
            try:
                clip_cache.parent.mkdir(parents=True, exist_ok=True)
                clip_cache.write_text(payload_txt + "\n", encoding="utf-8")
            except OSError:
                pass
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            cb.set_text("\n".join(p.resolve().as_uri() for p in sel), -1)
            verb = "disalin" if mode == "copy" else "dipotong"
            self._set_status(f"{len(sel)} item {verb} (lintas jendela). Tekan Ctrl+V untuk menempel.")

        def _action_paste(self):
            if not self._require_local("Menempel file"):
                return
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            mode = self.clipboard_mode or "copy"
            sources = list(self.clipboard_paths)

            sel_data = cb.wait_for_contents(GNOME_COPIED_ATOM)
            if sel_data and sel_data.get_data():
                text = sel_data.get_data().decode("utf-8", errors="ignore")
                first = text.splitlines()[0].strip() if text.splitlines() else "copy"
                mode = "cut" if first == "cut" else "copy"
                sources = parse_uri_list(text)
            else:
                uri_data = cb.wait_for_contents(URI_LIST_ATOM)
                if uri_data and uri_data.get_data():
                    sources = parse_uri_list(uri_data.get_data().decode("utf-8", errors="ignore"))
                    mode = "copy"
                elif not sources:
                    clip_cache = pathlib.Path.home() / ".cache/flowmint/clipboard.txt"
                    if clip_cache.is_file():
                        text = clip_cache.read_text(encoding="utf-8", errors="ignore")
                        first = text.splitlines()[0].strip() if text.splitlines() else "copy"
                        mode = "cut" if first == "cut" else "copy"
                        sources = parse_uri_list(text)

            if not sources:
                return
            if not self._require_local("Menempel file", sources):
                return
            self._transfer_async(mode, sources, self._active_tab().current)
            if mode == "cut":
                self.clipboard_paths = []
                self.clipboard_mode = None

        def _action_rename(self):
            sel = self._active_tab().selected_paths()
            if not self._require_local("Mengubah nama", sel):
                return
            if len(sel) != 1:
                return
            src = sel[0]
            new_name = self._prompt_text("Ubah Nama", "Nama baru:", src.name)
            if new_name and new_name != src.name:
                try:
                    dst = rename_item(src, new_name)

                    def undo(a=src, b=dst):
                        b.rename(a)

                    def redo(a=src, b=dst):
                        a.rename(b)

                    self._undo.push(f"Ubah nama '{src.name}'", undo, redo)
                    self._active_tab().reload()
                except Exception as exc:
                    self._set_status(f"Gagal mengubah nama: {exc}")

        def _action_delete(self, permanent: bool = False):
            sel = self._active_tab().selected_paths()
            if not sel:
                return
            if not self._require_local("Menghapus file", [*sel, self._active_tab().current]):
                return
            if permanent or self.confirm_trash:
                msg = f"Hapus permanen {len(sel)} item?" if permanent else f"Pindahkan {len(sel)} item ke Sampah?"
                dlg = Gtk.MessageDialog(
                    transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
                    buttons=Gtk.ButtonsType.YES_NO, text=msg,
                )
                resp = run_flowmint_modal(dlg)
                dlg.destroy()
                if resp != Gtk.ResponseType.YES:
                    return
            trashed: list[tuple[pathlib.Path, pathlib.Path]] = []
            failed: list[pathlib.Path] = []
            if permanent:
                for p in sel:
                    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)
            else:
                moved, failed = move_to_trash(sel)
                for p in moved:
                    entry = find_trash_entry(p)
                    if entry:
                        trashed.append((p, entry))
            if trashed:
                def undo(items=trashed):
                    for _orig, entry in items:
                        if entry.exists() or entry.is_symlink():
                            restore_from_trash(entry)

                def redo(items=trashed):
                    for orig, _entry in items:
                        if (orig.exists() or orig.is_symlink()) and not trash_item(orig):
                            self._reload_all_tabs()
                            raise OSError(f"Gagal memindahkan {orig.name} ke Sampah.")

                self._undo.push(f"Pindah {len(trashed)} item ke Sampah", undo, redo)
            self._active_tab().reload()
            if failed:
                names = ", ".join(p.name for p in failed)
                self._set_status(f"Gagal memindahkan ke Sampah: {names}. File tidak dihapus permanen.")

        def _action_compress(self):
            sel = self._active_tab().selected_paths()
            if not sel:
                return
            if not self._require_local("Mengompres file", [*sel, self._active_tab().current]):
                return
            default_name = f"{sel[0].stem}.zip" if len(sel) == 1 else "arsip.zip"
            name = self._prompt_text("Kompres", "Nama arsip (.zip, .tar.gz, .tar.xz, .tar.bz2, .tar):", default_name)
            if name:
                try:
                    out = compress_archive(sel, self._active_tab().current, name)
                    self._record_created(f"Kompres '{out.name}'", [out])
                except Exception as exc:
                    self._set_status(f"Gagal mengompres: {exc}")
                self._active_tab().reload()

        def _action_extract(self, choose_dest: bool = False):
            sel = self._active_tab().selected_paths()
            if not self._require_local("Mengekstrak arsip", [*sel, self._active_tab().current]):
                return
            if len(sel) != 1:
                return
            dest = self._active_tab().current
            if choose_dest:
                dlg = Gtk.FileChooserDialog(title="Ekstrak ke…", transient_for=self, action=Gtk.FileChooserAction.SELECT_FOLDER)
                dlg.add_buttons("Batal", Gtk.ResponseType.CANCEL, "Ekstrak", Gtk.ResponseType.OK)
                dlg.set_current_folder(str(dest))
                chosen = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
                dlg.destroy()
                if not chosen:
                    return
                dest = pathlib.Path(chosen)
            try:
                out = extract_archive(sel[0], dest)
                self._record_created(f"Ekstrak '{sel[0].name}'", [out])
                self._reload_all_tabs()
            except Exception as exc:
                self._set_status(f"Gagal mengekstrak: {exc}")

        def _popup_context_menu(self, event):
            tab = self._active_tab()
            sel = tab.selected_paths()
            is_local = isinstance(tab.current, pathlib.Path) and all(isinstance(p, pathlib.Path) for p in sel)
            in_trash = is_local and tab.current.resolve() == self._trash_files_dir
            folder_target = sel[0] if (len(sel) == 1 and is_local and sel[0].is_dir()) else tab.current

            anchor = tab.icon_view if self.view_mode == "grid" else tab.tree
            pop = Gtk.Popover.new(anchor)
            pop.set_position(Gtk.PositionType.BOTTOM)
            rect = Gdk.Rectangle()
            rect.x = max(1, int(getattr(event, "x", 20)))
            rect.y = max(1, int(getattr(event, "y", 20)))
            rect.width = 1
            rect.height = 1
            pop.set_pointing_to(rect)

            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            vbox.get_style_context().add_class("w11-ctx-box")
            vbox.set_size_request(255, -1)

            def run_and_close(cb):
                pop.popdown()
                cb()

            # 1. Windows 11 Top Quick Action Icon Strip (Cut, Copy, Paste, Rename, Copy Path, Trash)
            strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            strip.get_style_context().add_class("w11-ctx-strip")
            for ic_name, tip, enabled, cb in [
                ("edit-cut-symbolic", "Potong (Ctrl+X)", bool(sel) and is_local, lambda: self._action_clipboard("cut")),
                ("edit-copy-symbolic", "Salin (Ctrl+C)", bool(sel) and is_local, lambda: self._action_clipboard("copy")),
                ("edit-paste-symbolic", "Tempel (Ctrl+V)", is_local, lambda: self._action_paste()),
                ("document-edit-symbolic", "Ubah Nama (F2)", len(sel) == 1 and is_local, lambda: self._action_rename()),
                ("insert-link-symbolic", "Salin sebagai path", True, lambda: self._action_copy_path()),
                ("user-trash-symbolic", "Pindah ke Sampah (Del)", bool(sel) and is_local and not in_trash, lambda: self._action_delete(False)),
            ]:
                ib = Gtk.Button.new_from_icon_name(ic_name, Gtk.IconSize.MENU)
                ib.set_relief(Gtk.ReliefStyle.NONE)
                ib.set_tooltip_text(tip)
                ib.set_sensitive(enabled)
                ib.connect("clicked", lambda _w, fn=cb: run_and_close(fn))
                strip.pack_start(ib, True, True, 0)
            vbox.pack_start(strip, False, False, 0)
            vbox.pack_start(Gtk.Separator(), False, False, 2)

            def add_ctx_row(container: Gtk.Box, icon_name: str, label: str, shortcut: str, enabled: bool, cb):
                if not enabled:
                    return
                btn = Gtk.Button()
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.get_style_context().add_class("w11-ctx-item")
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                ic = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
                row.pack_start(ic, False, False, 0)
                lbl = Gtk.Label(label=label, xalign=0)
                row.pack_start(lbl, True, True, 0)
                if shortcut:
                    sc = Gtk.Label(label=shortcut, xalign=1)
                    sc.get_style_context().add_class("w11-ctx-shortcut")
                    row.pack_end(sc, False, False, 0)
                btn.add(row)
                btn.connect("clicked", lambda _w, fn=cb: run_and_close(fn))
                container.pack_start(btn, False, False, 0)

            # 2. Primary Windows 11 Menu Items
            add_ctx_row(vbox, "document-open-symbolic", "Buka", "Enter", bool(sel), lambda: [self._open_location(p) for p in sel])
            add_ctx_row(vbox, "applications-other-symbolic", "Buka dengan…", "›", len(sel) == 1 and (not is_local or not sel[0].is_dir()), lambda: self._open_with_dialog(sel[0]))
            add_ctx_row(vbox, "tab-new-symbolic", "Buka di Tab Baru", "", len(sel) == 1 and is_local and sel[0].is_dir(), lambda: self._action_open_in_tab(sel[0]))
            add_ctx_row(vbox, "utilities-terminal-symbolic", "Buka di Terminal", "", is_local, lambda: subprocess.Popen(["x-terminal-emulator"], cwd=str(folder_target)))
            add_ctx_row(vbox, "view-pin-symbolic", "Lepas dari Akses Cepat" if (is_local and self._is_pinned(folder_target)) else "Sematkan ke Akses Cepat", "", is_local and not in_trash, lambda: self._toggle_pin_folder(folder_target))
            add_ctx_row(vbox, "starred-symbolic", "Tambah ke Favorit", "Ctrl+D", is_local and not in_trash, lambda: self._action_add_bookmark(folder_target))
            add_ctx_row(vbox, "insert-link-symbolic", "Salin sebagai path", "", True, lambda: self._action_copy_path())
            add_ctx_row(vbox, "document-properties-symbolic", "Properti", "Alt+Enter", is_local, lambda: self._open_properties_dialog(sel[0] if sel else tab.current))

            if in_trash:
                vbox.pack_start(Gtk.Separator(), False, False, 2)
                add_ctx_row(vbox, "edit-undo-symbolic", "Pulihkan ke Lokasi Asal", "", bool(sel), lambda: self._action_restore_trash())
                add_ctx_row(vbox, "user-trash-symbolic", "Kosongkan Sampah", "", True, lambda: self._action_empty_trash())

            if is_local and sel:
                vbox.pack_start(Gtk.Separator(), False, False, 2)
                add_ctx_row(vbox, "package-x-generic-symbolic", "Kompres…", "", True, lambda: self._action_compress())
                add_ctx_row(vbox, "package-x-generic-symbolic", "Ekstrak di Sini", "", len(sel) == 1 and sel[0].suffix.lower() in ARCHIVE_EXTS, lambda: self._action_extract(False))
                add_ctx_row(vbox, "folder-open-symbolic", "Ekstrak ke…", "›", len(sel) == 1 and sel[0].suffix.lower() in ARCHIVE_EXTS, lambda: self._action_extract(True))
                add_ctx_row(vbox, "preferences-desktop-wallpaper-symbolic", "Jadikan Latar Desktop", "", len(sel) == 1 and sel[0].suffix.lower() in IMAGE_EXTS, lambda: self._action_set_wallpaper())

            # 3. Expandable "Tampilkan opsi lainnya (Shift+F10)" section
            vbox.pack_start(Gtk.Separator(), False, False, 2)
            rev = Gtk.Revealer()
            rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            more_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            add_ctx_row(more_box, "folder-new-symbolic", "Folder Baru", "Ctrl+Shift+N", is_local and not in_trash, lambda: self._action_new_folder())
            add_ctx_row(more_box, "document-new-symbolic", "Dokumen Teks Baru", "", is_local and not in_trash, lambda: self._action_new_file())
            add_ctx_row(more_box, "edit-copy-symbolic", "Gandakan", "", bool(sel) and is_local and not in_trash, lambda: self._action_duplicate())
            add_ctx_row(more_box, "emblem-symbolic-link", "Buat Tautan (Symlink)", "", bool(sel) and is_local and not in_trash, lambda: self._action_symlink())
            add_ctx_row(more_box, "document-edit-symbolic", "Ubah Nama Massal…", "Ctrl+F2", len(sel) > 1 and is_local, lambda: self._action_batch_rename())
            add_ctx_row(more_box, "edit-select-all-symbolic", "Pilih Semua", "Ctrl+A", True, lambda: self._action_select_all())
            add_ctx_row(more_box, "window-new-symbolic", "Buka di Jendela Baru", "Ctrl+N", True, lambda: self._action_new_window(folder_target))
            add_ctx_row(more_box, "dialog-password-symbolic", "Buka sebagai Root…", "", is_local and not self._is_root, lambda: self._action_open_as_root(folder_target))
            add_ctx_row(more_box, "edit-delete-symbolic", "Hapus Permanen", "Shift+Del", bool(sel) and is_local, lambda: self._action_delete(True))
            rev.add(more_box)

            more_toggle = Gtk.Button()
            more_toggle.set_relief(Gtk.ReliefStyle.NONE)
            more_toggle.get_style_context().add_class("w11-ctx-item")
            mrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            mrow.pack_start(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.MENU), False, False, 0)
            mrow.pack_start(Gtk.Label(label="Tampilkan opsi lainnya", xalign=0), True, True, 0)
            msc = Gtk.Label(label="Shift+F10", xalign=1)
            msc.get_style_context().add_class("w11-ctx-shortcut")
            mrow.pack_end(msc, False, False, 0)
            more_toggle.add(mrow)
            more_toggle.connect("clicked", lambda _w: rev.set_reveal_child(not rev.get_reveal_child()))
            vbox.pack_start(more_toggle, False, False, 0)
            vbox.pack_start(rev, False, False, 0)

            pop.add(vbox)
            vbox.show_all()
            pop.popup()

        def _on_key_press(self, _win, event):
            ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
            shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
            alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
            kv = event.keyval

            # Let text fields (search / path / dialogs) keep their own editing shortcuts
            focus = self.get_focus()
            if isinstance(focus, (Gtk.Entry, Gtk.TextView)) and (kv == Gdk.KEY_BackSpace or (ctrl and kv in (
                Gdk.KEY_a, Gdk.KEY_A, Gdk.KEY_c, Gdk.KEY_C, Gdk.KEY_x, Gdk.KEY_X, Gdk.KEY_v, Gdk.KEY_V,
                Gdk.KEY_z, Gdk.KEY_Z, Gdk.KEY_y, Gdk.KEY_Y, Gdk.KEY_s, Gdk.KEY_S, Gdk.KEY_k, Gdk.KEY_K,
            ))):
                return False

            if ctrl and shift:
                preset_map = {
                    Gdk.KEY_1: 1, Gdk.KEY_exclam: 1,
                    Gdk.KEY_2: 2, Gdk.KEY_at: 2,
                    Gdk.KEY_3: 3, Gdk.KEY_numbersign: 3,
                    Gdk.KEY_4: 4, Gdk.KEY_dollar: 4,
                    Gdk.KEY_5: 5, Gdk.KEY_percent: 5,
                    Gdk.KEY_6: 6, Gdk.KEY_asciicircum: 6,
                }
                if kv in preset_map:
                    self._apply_view_preset(preset_map[kv])
                    return True

            if alt and kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                sel = self._active_tab().selected_paths()
                self._open_properties_dialog(sel[0] if sel else self._active_tab().current)
                return True
            if ctrl and kv in (Gdk.KEY_h, Gdk.KEY_H):
                self._toggle_hidden_shortcut(); return True
            if ctrl and kv in (Gdk.KEY_d, Gdk.KEY_D):
                self._action_add_bookmark(); return True
            if ctrl and kv in (Gdk.KEY_t, Gdk.KEY_T):
                self.add_tab(self._active_tab().current); return True
            if ctrl and kv in (Gdk.KEY_w, Gdk.KEY_W):
                self.close_tab(self._active_tab()); return True
            if ctrl and kv in (Gdk.KEY_l, Gdk.KEY_L):
                self._focus_path_entry(); return True
            if ctrl and kv in (Gdk.KEY_f, Gdk.KEY_F):
                self._search_toggle.set_active(True)
                self._search.grab_focus(); return True
            if ctrl and kv in (Gdk.KEY_c, Gdk.KEY_C):
                self._action_clipboard("copy"); return True
            if ctrl and kv in (Gdk.KEY_x, Gdk.KEY_X):
                self._action_clipboard("cut"); return True
            if ctrl and kv in (Gdk.KEY_v, Gdk.KEY_V):
                self._action_paste(); return True
            if ctrl and shift and kv in (Gdk.KEY_n, Gdk.KEY_N):
                self._action_new_folder(); return True
            if ctrl and shift and kv in (Gdk.KEY_i, Gdk.KEY_I):
                self._action_invert_selection(); return True
            if ctrl and shift and kv in (Gdk.KEY_z, Gdk.KEY_Z):
                self._action_redo(); return True
            if ctrl and kv in (Gdk.KEY_n, Gdk.KEY_N):
                self._action_new_window(); return True
            if ctrl and kv in (Gdk.KEY_z, Gdk.KEY_Z):
                self._action_undo(); return True
            if ctrl and kv in (Gdk.KEY_y, Gdk.KEY_Y):
                self._action_redo(); return True
            if ctrl and kv in (Gdk.KEY_a, Gdk.KEY_A):
                self._action_select_all(); return True
            if ctrl and kv in (Gdk.KEY_s, Gdk.KEY_S):
                self._action_select_pattern(); return True
            if ctrl and kv in (Gdk.KEY_k, Gdk.KEY_K):
                self._action_connect_server(); return True
            if ctrl and kv in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self._zoom(-1); return True
            if ctrl and kv in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self._zoom(+1); return True
            if ctrl and kv == Gdk.KEY_F2:
                self._action_batch_rename(); return True
            if kv == Gdk.KEY_BackSpace or (alt and kv == Gdk.KEY_Up):
                tab = self._active_tab()
                tab.navigate(_location_parent(tab.current)); return True
            if alt and kv == Gdk.KEY_Home:
                self._active_tab().navigate(pathlib.Path.home()); return True
            if kv == Gdk.KEY_F2:
                self._action_rename(); return True
            if kv == Gdk.KEY_F3:
                self._dual_toggle.set_active(not self._dual_toggle.get_active()); return True
            if kv == Gdk.KEY_F5:
                self._active_tab().reload(); return True
            if kv == Gdk.KEY_Delete:
                self._action_delete(permanent=shift); return True
            if alt and kv == Gdk.KEY_Left:
                self._active_tab().go_back(); return True
            if alt and kv == Gdk.KEY_Right:
                self._active_tab().go_forward(); return True
            return False

    initial = _location_from_input(start_dir) if start_dir else pathlib.Path.home()
    win = Win11Explorer(initial)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(run_gui(arg))
