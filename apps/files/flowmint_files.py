#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint Files — Modern GTK3 File Manager combining files-community/Files UX with full Nemo GIO/GVfs power."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import zipfile
from typing import Any, Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

APP_TITLE = "ThinkFlow Files"
HOME_URI = "__flowmint_home__"
TAG_PREFIX = "__flowmint_tag__:"
BOOKMARKS_FILE = pathlib.Path.home() / ".config/gtk-3.0/bookmarks"
TAGS_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/files-tags.json"
PREFS_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/files-prefs.json"
THUMB_DIRS = (
    pathlib.Path.home() / ".cache/thumbnails/large",
    pathlib.Path.home() / ".cache/thumbnails/normal",
)

TAG_COLORS: dict[str, tuple[str, str]] = {
    "Penting": ("#E2231A", "Penting"),
    "Kerja": ("#3B82F6", "Kerja"),
    "Pribadi": ("#10B981", "Pribadi"),
    "Arsip": ("#F59E0B", "Arsip"),
    "Proyek": ("#A855F7", "Proyek"),
}

ZOOM_LEVELS_GRID = (24, 32, 48, 64, 96, 128, 192, 256)
ZOOM_LEVELS_LIST = (16, 20, 24, 28, 36, 48, 64, 96)
DEFAULT_ZOOM_IDX = 2
ARCHIVE_EXTS = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")

CSS = b"""
window.fm-files-win {
    background-color: #111114;
    color: #F2F2F5;
}
menubar.fm-menubar {
    background-color: #09090B;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    padding: 0 4px;
    min-height: 22px;
    font-size: 11.5px;
}
menubar.fm-menubar > menuitem {
    padding: 2px 8px;
}
.fm-tabbar {
    background-color: #0B0B0D;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    padding: 2px 6px 0 6px;
    min-height: 24px;
}
.fm-tab {
    background-color: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom: none;
    border-radius: 6px 6px 0 0;
    padding: 0 4px;
    min-height: 22px;
    color: #A0A0AA;
}
.fm-tab button {
    min-height: 0;
    min-width: 0;
    padding: 1px 5px;
    font-size: 11px;
    border: none;
    background: transparent;
}
.fm-tab-active {
    background-color: #18181C;
    border-color: rgba(255, 255, 255, 0.14);
    border-top: 2px solid #E2231A;
    color: #FFFFFF;
    font-weight: bold;
}
.fm-tabbar button, .fm-tabbar togglebutton {
    min-height: 0;
    padding: 1px 8px;
    font-size: 11px;
    margin-bottom: 2px;
}
.fm-toolbar {
    background-color: #18181C;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    padding: 4px 8px;
}
.fm-toolbar button {
    min-height: 0;
    padding: 3px 6px;
}
.fm-crumb-box {
    background-color: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 7px;
    padding: 1px 4px;
}
.fm-crumb-btn {
    background: transparent;
    border: none;
    min-height: 0;
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 12px;
    color: #E4E4EA;
}
.fm-crumb-btn:hover {
    background-color: rgba(226, 35, 26, 0.22);
    color: #FFFFFF;
}
.fm-sidebar {
    background-color: #141417;
    border-right: 1px solid rgba(255, 255, 255, 0.08);
    padding: 6px 5px;
}
.fm-side-heading {
    color: #8A8A94;
    font-size: 10px;
    font-weight: bold;
    padding: 8px 8px 3px 8px;
}
.fm-side-row {
    border-radius: 6px;
}
.fm-side-row:hover {
    background-color: rgba(255, 255, 255, 0.07);
}
.fm-side-row-active {
    background-color: rgba(226, 35, 26, 0.22);
    border-left: 3px solid #E2231A;
}
.fm-side-btn {
    background: transparent;
    border: none;
    min-height: 0;
    padding: 4px 6px;
    color: #E4E4EA;
}
.fm-side-icon-btn {
    background: transparent;
    border: none;
    min-height: 0;
    min-width: 0;
    padding: 3px 5px;
    color: #A0A0AA;
}
.fm-side-icon-btn:hover {
    color: #E2231A;
}
.fm-card {
    background-color: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 10px;
    padding: 10px 12px;
}
.fm-card:hover {
    background-color: rgba(226, 35, 26, 0.14);
    border-color: rgba(226, 35, 26, 0.55);
}
.fm-gitbar {
    background-color: rgba(226, 35, 26, 0.10);
    border-bottom: 1px solid rgba(226, 35, 26, 0.28);
    padding: 3px 10px;
    font-size: 11px;
    color: #F4F4F7;
}
.fm-preview-pane {
    background-color: #141418;
    border-left: 1px solid rgba(255, 255, 255, 0.08);
    padding: 12px;
}
.fm-statusbar {
    background-color: #0E0E11;
    border-top: 1px solid rgba(255, 255, 255, 0.08);
    padding: 2px 10px;
    font-size: 11px;
    color: #A0A0AA;
}
.fm-statusbar button {
    min-height: 0;
    min-width: 0;
    padding: 1px 5px;
}
.fm-miller-col {
    border-right: 1px solid rgba(255, 255, 255, 0.08);
}
progressbar.fm-drive-bar trough {
    min-height: 5px;
    border-radius: 3px;
    background-color: rgba(255, 255, 255, 0.12);
}
progressbar.fm-drive-bar progress {
    min-height: 5px;
    border-radius: 3px;
    background-color: #E2231A;
}
iconview, iconview.view, treeview, treeview.view, listbox, listbox row {
    outline: none;
    outline-width: 0;
    outline-style: none;
    outline-color: transparent;
}
iconview:focus, iconview.view:focus,
treeview:focus, treeview.view:focus,
listbox:focus, listbox row:focus,
iconview:selected, iconview:selected:focus,
iconview.view:selected, iconview.view:selected:focus,
treeview:selected, treeview:selected:focus,
treeview.view:selected, treeview.view:selected:focus,
listbox row:selected, listbox row:selected:focus {
    outline: none;
    outline-width: 0;
    outline-style: none;
    outline-color: transparent;
}
iconview:selected, iconview:selected:focus,
iconview.view:selected, iconview.view:selected:focus {
    border-radius: 8px;
    background-color: rgba(226, 35, 26, 0.86);
    color: #FFFFFF;
}
"""


def human_size(num: int) -> str:
    if num < 0:
        return "—"
    value = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{num} B"


def load_bookmarks() -> list[tuple[str, str]]:
    """Read GTK3 bookmarks (~/.config/gtk-3.0/bookmarks) synced with Nemo."""
    items: list[tuple[str, str]] = []
    if not BOOKMARKS_FILE.is_file():
        return items
    for raw in BOOKMARKS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(" ", 1)
        uri = parts[0]
        gfile = Gio.File.new_for_uri(uri)
        path = gfile.get_path()
        if path and not os.path.exists(path):
            continue
        label = parts[1].strip() if len(parts) > 1 else (pathlib.Path(path).name if path else uri)
        items.append((uri, label))
    return items


def toggle_bookmark(uri: str, label: str | None = None) -> bool:
    """Add or remove a URI in GTK3 bookmarks; returns True if now pinned."""
    BOOKMARKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines = BOOKMARKS_FILE.read_text(encoding="utf-8", errors="replace").splitlines() if BOOKMARKS_FILE.is_file() else []
    kept = [ln for ln in lines if ln.split(" ", 1)[0] != uri]
    if len(kept) < len(lines):
        BOOKMARKS_FILE.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        return False
    name = label or pathlib.Path(Gio.File.new_for_uri(uri).get_path() or uri).name or uri
    kept.append(f"{uri} {name}")
    BOOKMARKS_FILE.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return True


def compute_folder_stats(path: str, cancel_flag: threading.Event | None = None) -> tuple[int, int]:
    """Return (total_bytes, item_count) for a directory without following symlinks."""
    total_bytes = 0
    count = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        if cancel_flag and cancel_flag.is_set():
            break
        count += len(dirs) + len(files)
        for fn in files:
            try:
                total_bytes += os.lstat(os.path.join(root, fn)).st_size
            except OSError:
                pass
    return total_bytes, count


def load_tags() -> dict[str, str]:
    try:
        data = json.loads(TAGS_FILE.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_tags(tags: dict[str, str]) -> None:
    TAGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TAGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(tags, indent=2), encoding="utf-8")
    tmp.replace(TAGS_FILE)


def load_prefs(prefs_file: pathlib.Path = PREFS_FILE) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "zoom_idx": DEFAULT_ZOOM_IDX,
        "view_mode": "grid",
        "show_hidden": False,
        "sort_by": "name",
        "sort_asc": True,
        "width": 1060,
        "height": 660,
    }
    try:
        data = json.loads(prefs_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            defaults.update(data)
    except (OSError, json.JSONDecodeError):
        pass
    defaults["zoom_idx"] = max(0, min(len(ZOOM_LEVELS_GRID) - 1, int(defaults.get("zoom_idx", DEFAULT_ZOOM_IDX))))
    if defaults.get("view_mode") not in ("grid", "details", "columns"):
        defaults["view_mode"] = "grid"
    if defaults.get("sort_by") not in ("name", "size", "mime", "mtime"):
        defaults["sort_by"] = "name"
    return defaults


def save_prefs(prefs: dict[str, Any], prefs_file: pathlib.Path = PREFS_FILE) -> None:
    prefs_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = prefs_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    tmp.replace(prefs_file)


def get_git_summary(path_str: str | None) -> str | None:
    if not path_str or not os.path.isdir(path_str):
        return None
    try:
        top = subprocess.run(
            ["git", "-C", path_str, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=0.6, check=False,
        )
        if top.returncode != 0:
            return None
        branch = top.stdout.strip()
        st = subprocess.run(
            ["git", "-C", path_str, "status", "--porcelain"],
            capture_output=True, text=True, timeout=0.6, check=False,
        )
        dirty = len([ln for ln in st.stdout.splitlines() if ln.strip()])
        return f"Git: {branch}  •  {dirty} perubahan" if dirty else f"Git: {branch}  •  bersih"
    except Exception:
        return None


def list_drives() -> list[dict[str, Any]]:
    """Collect root filesystem, mounted GVfs volumes, and unmounted local volumes."""
    drives: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    seen_uris: set[str] = set()

    def add_entry(
        name: str, path: str | None, uri: str, icon_name: str,
        mounted: bool, can_unmount: bool, mount_obj: Any = None, volume_obj: Any = None,
    ) -> None:
        if path and path in seen_paths:
            return
        if uri and uri in seen_uris:
            return
        if path:
            seen_paths.add(path)
        if uri:
            seen_uris.add(uri)
        total, used, free = 0, 0, 0
        if mounted and path and os.path.exists(path):
            try:
                usage = shutil.disk_usage(path)
                total, used, free = usage.total, usage.used, usage.free
            except OSError:
                pass
        drives.append({
            "name": name,
            "path": path,
            "uri": uri,
            "icon": icon_name,
            "total": total,
            "used": used,
            "free": free,
            "mounted": mounted,
            "can_unmount": can_unmount,
            "mount": mount_obj,
            "volume": volume_obj,
        })

    add_entry("Sistem (/)", "/", "file:///", "drive-harddisk", True, False)
    mon = Gio.VolumeMonitor.get()
    for m in mon.get_mounts():
        root = m.get_root()
        uri = root.get_uri()
        is_net = not uri.startswith("file://")
        add_entry(
            m.get_name(),
            root.get_path(),
            uri,
            "folder-remote" if is_net else ("drive-removable-media" if m.can_unmount() else "drive-harddisk"),
            True,
            m.can_unmount() or m.can_eject(),
            mount_obj=m,
        )
    for v in mon.get_volumes():
        if v.get_mount() is not None:
            continue
        ident = v.get_identifier("unix-device") or v.get_name()
        add_entry(
            v.get_name(),
            None,
            f"__unmounted__:{ident}",
            "drive-removable-media",
            False,
            False,
            volume_obj=v,
        )
    return drives


def sort_entries(entries: list[dict[str, Any]], sort_by: str = "name", sort_asc: bool = True) -> list[dict[str, Any]]:
    key_fns: dict[str, Callable[[dict[str, Any]], Any]] = {
        "name": lambda e: e["name"].lower(),
        "mtime": lambda e: e.get("mtime", 0),
        "mime": lambda e: (e.get("mime", "").lower(), e["name"].lower()),
        "size": lambda e: (e.get("size", 0), e["name"].lower()),
    }
    key_fn = key_fns.get(sort_by, key_fns["name"])
    dirs = sorted((e for e in entries if e["is_dir"]), key=key_fn, reverse=not sort_asc)
    files = sorted((e for e in entries if not e["is_dir"]), key=key_fn, reverse=not sort_asc)
    return dirs + files


def list_directory_entries(
    location: str,
    *,
    show_hidden: bool = False,
    query: str = "",
    sort_by: str = "name",
    sort_asc: bool = True,
    recursive: bool = False,
    max_results: int = 400,
    tags_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    tags = tags_map if tags_map is not None else load_tags()
    entries: list[dict[str, Any]] = []
    q = query.strip().lower()

    if location.startswith(TAG_PREFIX):
        wanted_tag = location.removeprefix(TAG_PREFIX)
        for uri, tag_name in tags.items():
            if tag_name != wanted_tag:
                continue
            gf = Gio.File.new_for_uri(uri)
            try:
                info = gf.query_info(
                    "standard::name,standard::display-name,standard::type,standard::size,standard::icon,standard::content-type,time::modified",
                    Gio.FileQueryInfoFlags.NONE,
                    None,
                )
            except GLib.Error:
                continue
            name = info.get_display_name() or info.get_name()
            if q and q not in name.lower():
                continue
            entries.append(_info_to_entry(gf, info, tags))
        return sort_entries(entries, sort_by, sort_asc)

    gf = Gio.File.new_for_uri(location) if "://" in location else Gio.File.new_for_path(location)
    attrs = (
        "standard::name,standard::display-name,standard::type,standard::size,"
        "standard::icon,standard::content-type,standard::is-hidden,time::modified,"
        "access::can-read,access::can-write"
    )
    local_root = gf.get_path() if location.startswith("file://") else None
    if q and recursive and local_root and os.path.isdir(local_root):
        base_depth = local_root.rstrip(os.sep).count(os.sep)
        for cur_root, dirs, files in os.walk(local_root):
            if not show_hidden:
                dirs[:] = [d for d in dirs if not d.startswith(".")]
            if cur_root.rstrip(os.sep).count(os.sep) - base_depth >= 6:
                dirs[:] = []
            for item_name in dirs + files:
                if not show_hidden and item_name.startswith("."):
                    continue
                if q not in item_name.lower():
                    continue
                child = Gio.File.new_for_path(os.path.join(cur_root, item_name))
                try:
                    info = child.query_info(attrs, Gio.FileQueryInfoFlags.NONE, None)
                except GLib.Error:
                    continue
                entries.append(_info_to_entry(child, info, tags))
                if len(entries) >= max_results:
                    break
            if len(entries) >= max_results:
                break
        return sort_entries(entries, sort_by, sort_asc)

    enum = gf.enumerate_children(attrs, Gio.FileQueryInfoFlags.NONE, None)
    while True:
        info = enum.next_file(None)
        if info is None:
            break
        if not show_hidden and info.get_is_hidden():
            continue
        name = info.get_display_name() or info.get_name()
        if q and q not in name.lower():
            continue
        child = gf.get_child(info.get_name())
        entries.append(_info_to_entry(child, info, tags))
    enum.close(None)
    return sort_entries(entries, sort_by, sort_asc)


def _info_to_entry(gfile: Gio.File, info: Gio.FileInfo, tags: dict[str, str]) -> dict[str, Any]:
    uri = gfile.get_uri()
    is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
    mtime = info.get_attribute_uint64("time::modified")
    mod_str = datetime.datetime.fromtimestamp(mtime).strftime("%d/%m/%Y %H:%M") if mtime else "—"
    return {
        "name": info.get_display_name() or info.get_name(),
        "raw_name": info.get_name(),
        "uri": uri,
        "path": gfile.get_path(),
        "is_dir": is_dir,
        "size": -1 if is_dir else info.get_size(),
        "size_str": "Folder" if is_dir else human_size(info.get_size()),
        "mime": info.get_content_type() or ("inode/directory" if is_dir else "application/octet-stream"),
        "gicon": info.get_icon(),
        "mtime": mtime,
        "mod_str": mod_str,
        "tag": tags.get(uri, ""),
        "can_read": info.get_attribute_boolean("access::can-read") if info.has_attribute("access::can-read") else True,
        "can_write": info.get_attribute_boolean("access::can-write") if info.has_attribute("access::can-write") else True,
    }


def compute_bulk_rename_names(
    names: list[str],
    *,
    find_txt: str = "",
    replace_txt: str = "",
    prefix: str = "",
    suffix: str = "",
    numbering: bool = False,
    start_num: int = 1,
) -> list[str]:
    """Compute renamed filenames preserving extensions when adding suffix or numbering."""
    out: list[str] = []
    for idx, orig in enumerate(names, start=start_num):
        updated = orig.replace(find_txt, replace_txt) if find_txt else orig
        p = pathlib.Path(updated)
        stem, ext = (p.stem, p.suffix) if p.suffix else (updated, "")
        num_part = f"_{idx:02d}" if numbering else ""
        out.append(f"{prefix}{stem}{suffix}{num_part}{ext}")
    return out


def _xdg_thumbnail_path(uri: str) -> pathlib.Path | None:
    digest = hashlib.md5(uri.encode("utf-8")).hexdigest() + ".png"
    for d in THUMB_DIRS:
        p = d / digest
        if p.is_file():
            return p
    return None


def generate_xdg_thumbnail(entry: dict[str, Any]) -> pathlib.Path | None:
    """Generate a standard XDG thumbnail in ~/.cache/thumbnails/normal for video/PDF if missing."""
    uri = entry.get("uri", "")
    path = entry.get("path")
    mime = entry.get("mime", "")
    if not uri or not path or entry.get("is_dir") or not os.path.isfile(path):
        return None
    existing = _xdg_thumbnail_path(uri)
    if existing:
        return existing

    norm_dir = THUMB_DIRS[1]
    norm_dir.mkdir(parents=True, exist_ok=True)
    out = norm_dir / (hashlib.md5(uri.encode("utf-8")).hexdigest() + ".png")

    if mime.startswith("image/") and mime != "image/svg+xml":
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 256, 256, True)
            pb.savev(str(out), "png", [], [])
            return out if out.is_file() else None
        except GLib.Error:
            return None
    if mime.startswith("video/") and shutil.which("ffmpegthumbnailer"):
        res = subprocess.run(
            ["ffmpegthumbnailer", "-i", path, "-o", str(out), "-s", "128", "-q", "8"],
            capture_output=True, check=False, timeout=8,
        )
        return out if res.returncode == 0 and out.is_file() else None
    if mime == "application/pdf" and shutil.which("pdftoppm"):
        stem = str(out.with_suffix(""))
        res = subprocess.run(
            ["pdftoppm", "-png", "-f", "1", "-singlefile", "-scale-to", "128", path, stem],
            capture_output=True, check=False, timeout=8,
        )
        return out if res.returncode == 0 and out.is_file() else None
    return None


def unique_dest_file(dst: Gio.File) -> Gio.File:
    """Return a non-colliding sibling Gio.File (e.g. 'file (salinan).txt')."""
    if not dst.query_exists(None):
        return dst
    parent = dst.get_parent()
    name = dst.get_basename() or "item"
    p = pathlib.Path(name)
    stem, suffix = (p.stem, p.suffix) if p.suffix else (name, "")
    idx = 1
    while True:
        tag = "salinan" if idx == 1 else f"salinan {idx}"
        cand = parent.get_child(f"{stem} ({tag}){suffix}")
        if not cand.query_exists(None):
            return cand
        idx += 1


def delete_recursive(gfile: Gio.File) -> None:
    """Permanently delete a file or directory tree via GIO."""
    info = gfile.query_info("standard::type", Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
    if info.get_file_type() == Gio.FileType.DIRECTORY:
        enum = gfile.enumerate_children("standard::name", Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
        while True:
            ch = enum.next_file(None)
            if ch is None:
                break
            delete_recursive(gfile.get_child(ch.get_name()))
        enum.close(None)
    gfile.delete(None)


def copy_or_move_recursive(
    src: Gio.File,
    dst: Gio.File,
    *,
    move: bool = False,
    conflict_resolver: Callable[[Gio.File, Gio.File], str] | None = None,
    on_progress: Callable[[str], None] | None = None,
    cancel_flag: threading.Event | None = None,
) -> None:
    """Recursively copy or move files & folders with conflict policy ('overwrite'|'skip'|'rename'|'cancel')."""
    if cancel_flag and cancel_flag.is_set():
        return
    if dst.query_exists(None):
        action = conflict_resolver(src, dst) if conflict_resolver else "rename"
        if action == "cancel":
            if cancel_flag:
                cancel_flag.set()
            return
        if action == "skip":
            return
        if action == "rename":
            dst = unique_dest_file(dst)
        elif action == "overwrite":
            delete_recursive(dst)

    info = src.query_info("standard::type,standard::display-name", Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
    if on_progress:
        on_progress(info.get_display_name() or src.get_basename() or "")

    if move:
        try:
            src.move(dst, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, None, None, None)
            return
        except GLib.Error:
            pass  # Cross-device move falls back to recursive copy + delete

    if info.get_file_type() == Gio.FileType.DIRECTORY:
        dst.make_directory_with_parents(None)
        enum = src.enumerate_children("standard::name", Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
        while True:
            if cancel_flag and cancel_flag.is_set():
                break
            ch = enum.next_file(None)
            if ch is None:
                break
            name = ch.get_name()
            copy_or_move_recursive(
                src.get_child(name),
                dst.get_child(name),
                move=move,
                conflict_resolver=conflict_resolver,
                on_progress=on_progress,
                cancel_flag=cancel_flag,
            )
        enum.close(None)
        if move and not (cancel_flag and cancel_flag.is_set()):
            src.delete(None)
    else:
        src.copy(dst, Gio.FileCopyFlags.OVERWRITE | Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, None, None, None)
        if move:
            src.delete(None)


def restore_from_trash(uri: str) -> bool:
    """Restore an item from trash:/// to its original trash::orig-path."""
    gf = Gio.File.new_for_uri(uri)
    info = gf.query_info("trash::orig-path", Gio.FileQueryInfoFlags.NONE, None)
    orig = info.get_attribute_byte_string("trash::orig-path")
    if not orig:
        return False
    dst = unique_dest_file(Gio.File.new_for_path(orig))
    parent = dst.get_parent()
    if parent and not parent.query_exists(None):
        parent.make_directory_with_parents(None)
    gf.move(dst, Gio.FileCopyFlags.NONE, None, None, None)
    return True


def empty_trash() -> int:
    """Permanently delete all items in trash:/// and return count removed."""
    trash = Gio.File.new_for_uri("trash:///")
    enum = trash.enumerate_children("standard::name", Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
    removed = 0
    while True:
        ch = enum.next_file(None)
        if ch is None:
            break
        delete_recursive(trash.get_child(ch.get_name()))
        removed += 1
    enum.close(None)
    return removed


def compress_to_zip(paths: list[str], out_zip: str) -> pathlib.Path:
    """Create a zip archive from local files and folders using stdlib zipfile."""
    out = pathlib.Path(out_zip)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for raw in paths:
            p = pathlib.Path(raw)
            if p.is_file():
                zf.write(p, arcname=p.name)
            elif p.is_dir():
                base = p.parent
                for sub in p.rglob("*"):
                    if sub.is_file():
                        zf.write(sub, arcname=str(sub.relative_to(base)))
    return out


def extract_archive(archive_path: str, dest_dir: str) -> pathlib.Path:
    """Safely extract .zip or .tar* archives into dest_dir with path-traversal protection."""
    src = pathlib.Path(archive_path)
    dest = pathlib.Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    low = src.name.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(src, "r") as zf:
            for member in zf.namelist():
                target = (dest / member).resolve()
                if not target.is_relative_to(dest):
                    raise ValueError(f"Path traversal diblokir: {member}")
            zf.extractall(dest)
    elif any(low.endswith(ext) for ext in (".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
        with tarfile.open(src, "r:*") as tf:
            for member in tf.getmembers():
                target = (dest / member.name).resolve()
                if not target.is_relative_to(dest):
                    raise ValueError(f"Path traversal diblokir: {member.name}")
            tf.extractall(dest)
    else:
        raise ValueError(f"Format arsip tidak didukung: {src.name}")
    return dest


def _pixbuf_for_entry(entry: dict[str, Any], size: int) -> GdkPixbuf.Pixbuf | None:
    uri = entry.get("uri", "")
    path = entry.get("path")
    mime = entry.get("mime", "")

    if size >= 24 and not entry.get("is_dir"):
        thumb = _xdg_thumbnail_path(uri)
        if thumb:
            try:
                return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(thumb), size, size, True)
            except GLib.Error:
                pass

    theme = Gtk.IconTheme.get_default()
    gicon = entry.get("gicon")
    if gicon:
        icon_info = theme.lookup_by_gicon(gicon, size, Gtk.IconLookupFlags.FORCE_SIZE)
        if icon_info:
            try:
                return icon_info.load_icon()
            except GLib.Error:
                pass
    fallback = "folder" if entry.get("is_dir") else "text-x-generic"
    try:
        return theme.load_icon(fallback, size, Gtk.IconLookupFlags.FORCE_SIZE)
    except GLib.Error:
        return None


def brighten_pixbuf(pb: GdkPixbuf.Pixbuf | None, delta: int = 34) -> GdkPixbuf.Pixbuf | None:
    """Return a slightly brighter copy of pixbuf (preserving alpha) for hover prelight."""
    if pb is None or pb.get_bits_per_sample() != 8:
        return pb
    n_ch = pb.get_n_channels()
    if n_ch < 3:
        return pb
    w = pb.get_width()
    h = pb.get_height()
    stride = pb.get_rowstride()
    has_alpha = pb.get_has_alpha()
    rgb_ch = 3 if has_alpha else n_ch
    buf = bytearray(pb.get_pixels())
    for y in range(h):
        row_off = y * stride
        for x in range(w):
            px_off = row_off + x * n_ch
            for c in range(rgb_ch):
                val = buf[px_off + c] + delta
                buf[px_off + c] = 255 if val > 255 else val
    return GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(bytes(buf)),
        pb.get_colorspace(),
        has_alpha,
        8,
        w,
        h,
        stride,
    )


def compute_grid_target_index(
    cur_idx: int,
    total: int,
    cols: int,
    key_name: str,
    page_rows: int = 4,
) -> int | None:
    """Compute next 1D linear index in a grid for arrow/Home/End/Page keys."""
    if total <= 0:
        return None
    cur = max(0, min(cur_idx, total - 1))
    cols = max(1, cols)
    if key_name == "Left":
        return max(0, cur - 1)
    if key_name == "Right":
        return min(total - 1, cur + 1)
    if key_name == "Up":
        return cur - cols if cur >= cols else cur
    if key_name == "Down":
        if cur + cols < total:
            return cur + cols
        last_row = (total - 1) // cols
        return total - 1 if (cur // cols) < last_row else cur
    if key_name == "Home":
        return 0
    if key_name == "End":
        return total - 1
    if key_name == "Page_Up":
        return max(0, cur - cols * max(1, page_rows))
    if key_name == "Page_Down":
        return min(total - 1, cur + cols * max(1, page_rows))
    return None


def compute_linear_range(anchor: int, target: int, total: int) -> tuple[int, int]:
    """Return inclusive [lo, hi] index range clamped to [0, total - 1]."""
    if total <= 0:
        return (0, -1)
    a = max(0, min(anchor, total - 1))
    t = max(0, min(target, total - 1))
    return (min(a, t), max(a, t))


class FilePane(Gtk.Box):
    """Single independent navigation pane (Home, Grid, Details/List, or Miller Columns)."""

    def __init__(self, app: "FlowMintFilesWindow", initial_uri: str = HOME_URI) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app = app
        self.location = initial_uri
        self.history: list[str] = [initial_uri]
        self.hist_idx = 0
        self.view_mode = getattr(app, "prefs", {}).get("view_mode", "grid")
        self.show_hidden = bool(getattr(app, "prefs", {}).get("show_hidden", False))
        self.sort_by = getattr(app, "prefs", {}).get("sort_by", "name")
        self.sort_asc = bool(getattr(app, "prefs", {}).get("sort_asc", True))
        self.search_query = ""
        self.entries: list[dict[str, Any]] = []
        self.path_edit_mode = False
        self._dir_monitor: Gio.FileMonitor | None = None
        self._monitor_debounce_id: int = 0
        self._thumb_gen: int = 0
        self._load_gen: int = 0
        self._pending_select_uri: str | None = None
        self._last_opened_in: dict[str, str] = {}
        self._selection_anchor_idx: int | None = None
        self._normal_pixbufs: list[GdkPixbuf.Pixbuf | None] = []
        self._hover_pixbufs: list[GdkPixbuf.Pixbuf | None] = []
        self._hovered_idx: int = -1
        self._loading_timer_id: int = 0
        self.connect("destroy", self._on_destroy)

        tb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        tb.get_style_context().add_class("fm-toolbar")
        self.pack_start(tb, False, False, 0)

        self.btn_back = self._icon_btn("go-previous-symbolic", "Kembali (Alt+Left / Backspace)", lambda *_: self.go_back())
        self.btn_fwd = self._icon_btn("go-next-symbolic", "Maju (Alt+Right)", lambda *_: self.go_forward())
        self.btn_up = self._icon_btn("go-up-symbolic", "Naik satu tingkat (Alt+Up)", lambda *_: self.go_up())
        self.btn_ref = self._icon_btn("view-refresh-symbolic", "Segarkan (F5)", lambda *_: self.refresh())
        for b in (self.btn_back, self.btn_fwd, self.btn_up, self.btn_ref):
            tb.pack_start(b, False, False, 0)

        self.addr_stack = Gtk.Stack()
        self.addr_stack.set_hexpand(True)
        self.crumb_scroll = Gtk.ScrolledWindow()
        self.crumb_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.crumb_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.crumb_box.get_style_context().add_class("fm-crumb-box")
        self.crumb_scroll.add(self.crumb_box)
        self.addr_stack.add_named(self.crumb_scroll, "crumbs")

        self.addr_entry = Gtk.Entry()
        self.addr_entry.connect("activate", self._on_addr_activate)
        self.addr_entry.connect("focus-out-event", lambda *_: self.set_path_edit_mode(False))
        self.addr_entry.connect("key-press-event", self._on_entry_escape)
        self.addr_stack.add_named(self.addr_entry, "entry")
        tb.pack_start(self.addr_stack, True, True, 0)

        tb.pack_start(self._icon_btn("document-edit-symbolic", "Ketik alamat path (Ctrl+L)", lambda *_: self.set_path_edit_mode(True)), False, False, 0)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Cari (+subfolder)...")
        self.search_entry.set_width_chars(15)
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.search_entry.connect("key-press-event", self._on_entry_escape)
        tb.pack_start(self.search_entry, False, False, 0)

        self.btn_sub_search = Gtk.ToggleButton(label="Sub")
        self.btn_sub_search.set_active(True)
        self.btn_sub_search.set_relief(Gtk.ReliefStyle.NONE)
        self.btn_sub_search.set_can_focus(False)
        self.btn_sub_search.set_tooltip_text("Sertakan subfolder saat mencari")
        self.btn_sub_search.connect("toggled", lambda *_: self.search_query and self.refresh())
        tb.pack_start(self.btn_sub_search, False, False, 0)

        for mode, icon, tip in (
            ("grid", "view-grid-symbolic", "Tampilan Kisi (Grid)"),
            ("details", "view-list-symbolic", "Tampilan Detail (List)"),
            ("columns", "view-column-symbolic", "Tampilan Kolom (Miller Columns)"),
        ):
            tb.pack_start(self._icon_btn(icon, tip, lambda _w, m=mode: self.set_view_mode(m)), False, False, 0)

        self.git_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.git_bar.get_style_context().add_class("fm-gitbar")
        self.git_lbl = Gtk.Label(xalign=0)
        self.git_bar.pack_start(self.git_lbl, True, True, 0)
        self.pack_start(self.git_bar, False, False, 0)

        self.content_stack = Gtk.Stack()
        self.content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.content_stack.set_transition_duration(110)
        self.pack_start(self.content_stack, True, True, 0)

        self.home_scroll = Gtk.ScrolledWindow()
        self.home_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.home_box.set_border_width(14)
        self.home_scroll.add(self.home_box)
        self.content_stack.add_named(self.home_scroll, "home")

        self.grid_store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, object)
        self.grid_view = Gtk.IconView(model=self.grid_store)
        self.grid_view.set_pixbuf_column(0)
        self.grid_view.set_text_column(1)
        self.grid_view.set_item_width(104)
        self.grid_view.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self.grid_view.connect("item-activated", self._on_grid_activated)
        self.grid_view.connect("selection-changed", self._on_selection_changed)
        self.grid_view.connect("button-press-event", self._on_view_button_press)
        self.grid_view.connect("key-press-event", self._on_grid_key_press)
        self.grid_view.add_events(
            Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK | Gdk.EventMask.SCROLL_MASK
        )
        self.grid_view.connect("motion-notify-event", self._on_grid_motion)
        self.grid_view.connect("leave-notify-event", self._on_grid_leave)
        self.grid_view.connect("scroll-event", self._on_view_scroll)
        grid_scroll = Gtk.ScrolledWindow()
        grid_scroll.add(self.grid_view)
        self.content_stack.add_named(grid_scroll, "grid")

        self.list_store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, str, str, str, object)
        self.list_view = Gtk.TreeView(model=self.list_store)
        self.list_view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.list_view.connect("row-activated", self._on_list_activated)
        self.list_view.get_selection().connect("changed", self._on_selection_changed)
        self.list_view.connect("button-press-event", self._on_view_button_press)
        self.list_view.add_events(
            Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK | Gdk.EventMask.SCROLL_MASK
        )
        self.list_view.connect("motion-notify-event", self._on_list_motion)
        self.list_view.connect("leave-notify-event", self._on_list_leave)
        self.list_view.connect("scroll-event", self._on_view_scroll)

        dnd_targets = [Gtk.TargetEntry.new("text/uri-list", 0, 0)]
        for vw in (self.grid_view, self.list_view):
            vw.enable_model_drag_source(
                Gdk.ModifierType.BUTTON1_MASK, dnd_targets, Gdk.DragAction.COPY | Gdk.DragAction.MOVE
            )
            vw.enable_model_drag_dest(dnd_targets, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
            vw.connect("drag-data-get", self._on_drag_data_get)
            vw.connect("drag-data-received", self._on_drag_data_received)

        col_name = Gtk.TreeViewColumn("Nama")
        r_pix = Gtk.CellRendererPixbuf()
        r_txt = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        col_name.pack_start(r_pix, False)
        col_name.pack_start(r_txt, True)
        col_name.add_attribute(r_pix, "pixbuf", 0)
        col_name.add_attribute(r_txt, "text", 1)
        col_name.set_expand(True)
        col_name.set_resizable(True)
        col_name.set_clickable(True)
        col_name.connect("clicked", lambda *_: self.set_sort("name"))
        self.list_view.append_column(col_name)
        self._sort_cols: dict[str, Gtk.TreeViewColumn] = {"name": col_name}

        for idx, title, w, skey in ((2, "Diubah", 130, "mtime"), (3, "Tipe", 150, "mime"), (4, "Ukuran", 90, "size")):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
            col.set_min_width(w)
            col.set_resizable(True)
            col.set_clickable(True)
            col.connect("clicked", lambda _c, k=skey: self.set_sort(k))
            self.list_view.append_column(col)
            self._sort_cols[skey] = col
        self._sync_sort_indicators()

        list_scroll = Gtk.ScrolledWindow()
        list_scroll.add(self.list_view)
        self.content_stack.add_named(list_scroll, "details")

        self.columns_scroll = Gtk.ScrolledWindow()
        self.columns_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.columns_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.columns_scroll.add(self.columns_box)
        self.content_stack.add_named(self.columns_scroll, "columns")

        loading_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        loading_box.set_valign(Gtk.Align.CENTER)
        loading_box.set_halign(Gtk.Align.CENTER)
        self.loading_spinner = Gtk.Spinner()
        self.loading_spinner.set_size_request(36, 36)
        self.loading_lbl = Gtk.Label(label="Memuat isi folder...")
        loading_box.pack_start(self.loading_spinner, False, False, 0)
        loading_box.pack_start(self.loading_lbl, False, False, 0)
        self.content_stack.add_named(loading_box, "loading")
        self.content_stack.show_all()

        self.navigate(initial_uri, record=False)

    def _icon_btn(self, icon_name: str, tip: str, cb: Any) -> Gtk.Button:
        b = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
        b.set_tooltip_text(tip)
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_can_focus(False)
        b.connect("clicked", cb)
        return b

    def focus_active_view(self) -> None:
        if self.location == HOME_URI:
            return
        if self.view_mode == "grid":
            self.grid_view.grab_focus()
        elif self.view_mode == "details":
            self.list_view.grab_focus()
        elif getattr(self, "_active_miller_lb", None) is not None:
            self._active_miller_lb.grab_focus()

    def _on_entry_escape(self, _w: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            if self.path_edit_mode:
                self.set_path_edit_mode(False)
            self.focus_active_view()
            return True
        return False

    def title_label(self) -> str:
        if self.location == HOME_URI:
            return "Beranda"
        if self.location == "trash:///":
            return "Sampah"
        if self.location == "network:///":
            return "Jaringan"
        if self.location.startswith(TAG_PREFIX):
            return f"Tag: {self.location.removeprefix(TAG_PREFIX)}"
        path = Gio.File.new_for_uri(self.location).get_path()
        if path == "/":
            return "Sistem (/)"
        return pathlib.Path(path).name if path else self.location

    def set_path_edit_mode(self, editing: bool) -> None:
        self.path_edit_mode = editing
        if editing:
            path = Gio.File.new_for_uri(self.location).get_path() if "://" in self.location else self.location
            self.addr_entry.set_text(path or self.location)
            self.addr_stack.set_visible_child_name("entry")
            self.addr_entry.grab_focus()
        else:
            self.addr_stack.set_visible_child_name("crumbs")

    def _on_addr_activate(self, entry: Gtk.Entry) -> None:
        raw = entry.get_text().strip()
        self.set_path_edit_mode(False)
        if not raw:
            return
        if raw.startswith(("file://", "trash://", "network://", "smb://", "sftp://", "ftp://", "dav://", "admin://", TAG_PREFIX)) or raw == HOME_URI:
            self.navigate(raw)
            return
        p = os.path.expanduser(raw)
        if os.path.isdir(p):
            self.navigate(Gio.File.new_for_path(p).get_uri())
        elif os.path.isfile(p):
            self.app.open_uri(Gio.File.new_for_path(p).get_uri())

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self.search_query = entry.get_text()
        self.refresh()

    def set_view_mode(self, mode: str) -> None:
        self.view_mode = mode
        if hasattr(self.app, "prefs"):
            self.app.prefs["view_mode"] = mode
            save_prefs(self.app.prefs)
        self.refresh()

    def set_sort(self, sort_by: str, sort_asc: bool | None = None) -> None:
        if sort_asc is not None:
            self.sort_by = sort_by
            self.sort_asc = sort_asc
        elif self.sort_by == sort_by:
            self.sort_asc = not self.sort_asc
        else:
            self.sort_by = sort_by
            self.sort_asc = True
        if hasattr(self.app, "prefs"):
            self.app.prefs["sort_by"] = self.sort_by
            self.app.prefs["sort_asc"] = self.sort_asc
            save_prefs(self.app.prefs)
        self._sync_sort_indicators()
        if self.entries:
            self.entries = sort_entries(self.entries, self.sort_by, self.sort_asc)
            self.repopulate_view()

    def _sync_sort_indicators(self) -> None:
        order = Gtk.SortType.ASCENDING if self.sort_asc else Gtk.SortType.DESCENDING
        for k, col in self._sort_cols.items():
            active = k == self.sort_by
            col.set_sort_indicator(active)
            if active:
                col.set_sort_order(order)

    def navigate(self, uri: str, record: bool = True) -> None:
        self.app.active_pane = self
        if uri != HOME_URI and "://" not in uri and not uri.startswith(TAG_PREFIX):
            uri = Gio.File.new_for_path(uri).get_uri()
        self.location = uri
        if record:
            self.history = self.history[: self.hist_idx + 1]
            if not self.history or self.history[-1] != uri:
                self.history.append(uri)
                self.hist_idx = len(self.history) - 1
        self.search_query = ""
        if self.search_entry.get_text():
            self.search_entry.set_text("")
        self.refresh()
        self.app.sync_tab_titles()
        self.app.sync_sidebar_selection(uri)

    def go_back(self) -> None:
        if self.hist_idx > 0:
            prev_uri = self.location
            self.hist_idx -= 1
            target = self.history[self.hist_idx]
            self._pending_select_uri = prev_uri if prev_uri != target else self._last_opened_in.get(target)
            self.navigate(target, record=False)
            if self._pending_select_uri is None and target in self._last_opened_in:
                self._pending_select_uri = self._last_opened_in[target]
        elif self.location != HOME_URI:
            self.go_up()

    def go_forward(self) -> None:
        if self.hist_idx + 1 < len(self.history):
            self.hist_idx += 1
            self.navigate(self.history[self.hist_idx], record=False)

    def go_up(self) -> None:
        if self.location in (HOME_URI, "trash:///", "network:///") or self.location.startswith(TAG_PREFIX):
            self.navigate(HOME_URI)
            return
        self._pending_select_uri = self.location
        gf = Gio.File.new_for_uri(self.location)
        parent = gf.get_parent()
        self.navigate(parent.get_uri() if parent else HOME_URI)

    def refresh(self, async_load: bool = True) -> None:
        self.btn_back.set_sensitive(self.hist_idx > 0 or self.location != HOME_URI)
        self.btn_fwd.set_sensitive(self.hist_idx + 1 < len(self.history))
        self.btn_up.set_sensitive(self.location != HOME_URI)
        self._rebuild_breadcrumbs()

        local_path = Gio.File.new_for_uri(self.location).get_path() if self.location.startswith("file://") else None
        git_txt = get_git_summary(local_path)
        if git_txt:
            self.git_lbl.set_text(git_txt)
            self.git_bar.show_all()
        else:
            self.git_bar.hide()

        if self.location == HOME_URI:
            self._load_gen += 1
            self._stop_monitor()
            self.loading_spinner.stop()
            self.entries = []
            self._build_home()
            self.content_stack.set_visible_child_name("home")
            self.app.update_status(self, [])
            return

        self._setup_monitor()

        if not async_load:
            try:
                self.entries = list_directory_entries(
                    self.location,
                    show_hidden=self.show_hidden,
                    query=self.search_query,
                    sort_by=self.sort_by,
                    sort_asc=self.sort_asc,
                    recursive=self.btn_sub_search.get_active(),
                )
            except GLib.Error as err:
                self.entries = []
                self.app.show_error(f"Tidak dapat membuka lokasi: {err.message}")
            self._finish_load_entries()
            return

        self._load_gen += 1
        gen = self._load_gen
        loc = self.location
        show_hid = self.show_hidden
        query = self.search_query
        s_by = self.sort_by
        s_asc = self.sort_asc
        rec = self.btn_sub_search.get_active()

        if self._loading_timer_id:
            GLib.source_remove(self._loading_timer_id)
            self._loading_timer_id = 0

        def show_loading_ui() -> bool:
            self._loading_timer_id = 0
            if gen == self._load_gen:
                self.loading_lbl.set_text(f"Memuat {self.title_label()}...")
                self.loading_spinner.start()
                self.content_stack.set_visible_child_name("loading")
            return False

        self._loading_timer_id = GLib.timeout_add(120, show_loading_ui)

        def worker() -> None:
            err_msg = ""
            items: list[dict[str, Any]] = []
            try:
                items = list_directory_entries(
                    loc,
                    show_hidden=show_hid,
                    query=query,
                    sort_by=s_by,
                    sort_asc=s_asc,
                    recursive=rec,
                )
            except GLib.Error as err:
                err_msg = err.message

            def done_ui() -> bool:
                if gen != self._load_gen:
                    return False
                if self._loading_timer_id:
                    GLib.source_remove(self._loading_timer_id)
                    self._loading_timer_id = 0
                self.loading_spinner.stop()
                if err_msg:
                    self.entries = []
                    self.app.show_error(f"Tidak dapat membuka lokasi: {err_msg}")
                else:
                    self.entries = items
                self._finish_load_entries()
                return False

            GLib.idle_add(done_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_load_entries(self) -> None:
        if self.view_mode == "grid":
            self._populate_grid()
            self.content_stack.set_visible_child_name("grid")
        elif self.view_mode == "details":
            self._populate_details()
            self.content_stack.set_visible_child_name("details")
        else:
            self._populate_columns()
            self.content_stack.set_visible_child_name("columns")
        self.app.update_status(self, self.selected_entries())
        self.focus_active_view()

    def _rebuild_breadcrumbs(self) -> None:
        for child in self.crumb_box.get_children():
            self.crumb_box.remove(child)

        def add_crumb(label: str, target_uri: str) -> None:
            b = Gtk.Button(label=label)
            b.set_can_focus(False)
            b.get_style_context().add_class("fm-crumb-btn")
            b.connect("clicked", lambda *_: self.navigate(target_uri))
            self.crumb_box.pack_start(b, False, False, 0)

        add_crumb("Beranda", HOME_URI)
        if self.location == HOME_URI:
            self.crumb_box.show_all()
            return
        if self.location in ("trash:///", "network:///"):
            self.crumb_box.pack_start(Gtk.Label(label="›"), False, False, 0)
            add_crumb("Sampah" if self.location == "trash:///" else "Jaringan", self.location)
        elif self.location.startswith(TAG_PREFIX):
            self.crumb_box.pack_start(Gtk.Label(label="›"), False, False, 0)
            add_crumb(f"Tag: {self.location.removeprefix(TAG_PREFIX)}", self.location)
        else:
            path = Gio.File.new_for_uri(self.location).get_path()
            if path:
                parts = pathlib.Path(path).parts
                acc = ""
                for idx, part in enumerate(parts):
                    self.crumb_box.pack_start(Gtk.Label(label="›"), False, False, 0)
                    acc = "/" if idx == 0 and part == "/" else os.path.join(acc, part)
                    add_crumb("Sistem (/)" if part == "/" else part, Gio.File.new_for_path(acc).get_uri())
            else:
                self.crumb_box.pack_start(Gtk.Label(label="›"), False, False, 0)
                add_crumb(self.location, self.location)
        self.crumb_box.show_all()

    def _build_home(self) -> None:
        for c in self.home_box.get_children():
            self.home_box.remove(c)

        hdr1 = Gtk.Label(xalign=0)
        hdr1.set_markup("<b>Akses Cepat</b>")
        self.home_box.pack_start(hdr1, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(4)
        flow.set_column_spacing(10)
        flow.set_row_spacing(10)
        home = pathlib.Path.home()
        for label, p, icon_name in (
            ("Desktop", home / "Desktop", "user-desktop"),
            ("Documents", home / "Documents", "folder-documents"),
            ("Downloads", home / "Downloads", "folder-download"),
            ("Pictures", home / "Pictures", "folder-pictures"),
            ("Music", home / "Music", "folder-music"),
            ("Videos", home / "Videos", "folder-videos"),
        ):
            if not p.exists():
                continue
            card = Gtk.Button()
            card.get_style_context().add_class("fm-card")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.DND), False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t = Gtk.Label(xalign=0)
            t.set_markup(f"<b>{GLib.markup_escape_text(label)}</b>")
            sub = Gtk.Label(label=str(p), xalign=0)
            sub.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            sub.set_opacity(0.65)
            col.pack_start(t, False, False, 0)
            col.pack_start(sub, False, False, 0)
            row.pack_start(col, True, True, 0)
            card.add(row)
            uri = Gio.File.new_for_path(str(p)).get_uri()
            card.connect("clicked", lambda _w, u=uri: self.navigate(u))
            flow.add(card)
        self.home_box.pack_start(flow, False, False, 0)

        hdr2 = Gtk.Label(xalign=0)
        hdr2.set_markup("<b>Perangkat &amp; Penyimpanan</b>")
        self.home_box.pack_start(hdr2, False, False, 4)

        dflow = Gtk.FlowBox()
        dflow.set_selection_mode(Gtk.SelectionMode.NONE)
        dflow.set_max_children_per_line(3)
        dflow.set_column_spacing(10)
        dflow.set_row_spacing(10)
        for drv in list_drives():
            card = Gtk.Button()
            card.get_style_context().add_class("fm-card")
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.pack_start(Gtk.Image.new_from_icon_name(drv["icon"], Gtk.IconSize.DND), False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            col.set_size_request(190, -1)
            top_r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            lbl = Gtk.Label(xalign=0)
            lbl.set_markup(f"<b>{GLib.markup_escape_text(drv['name'])}</b>")
            top_r.pack_start(lbl, True, True, 0)
            ind_icon = "media-eject-symbolic" if (drv["mounted"] and drv["can_unmount"]) else ("emblem-default-symbolic" if drv["mounted"] else "media-playback-start-symbolic")
            top_r.pack_end(Gtk.Image.new_from_icon_name(ind_icon, Gtk.IconSize.MENU), False, False, 0)
            col.pack_start(top_r, False, False, 0)
            pbar = Gtk.ProgressBar()
            pbar.get_style_context().add_class("fm-drive-bar")
            pbar.set_fraction(max(0.0, min(1.0, (drv["used"] / drv["total"]) if drv["total"] > 0 else 0.0)))
            col.pack_start(pbar, False, False, 0)
            info_txt = f"{human_size(drv['free'])} bebas dari {human_size(drv['total'])}" if drv["total"] > 0 else ("Terpasang" if drv["mounted"] else "Belum terpasang")
            sub = Gtk.Label(label=info_txt, xalign=0)
            sub.set_opacity(0.75)
            col.pack_start(sub, False, False, 0)
            box.pack_start(col, True, True, 0)
            card.add(box)
            card.connect("clicked", lambda _w, d=drv: self.app.open_or_mount_drive(self, d))
            card.connect("button-press-event", lambda w, ev, d=drv: self.app.on_drive_button_press(self, d, ev))
            dflow.add(card)
        self.home_box.pack_start(dflow, False, False, 0)
        self.home_box.show_all()

    def repopulate_view(self) -> None:
        if self.location == HOME_URI:
            return
        if self.view_mode == "grid":
            self._populate_grid()
        elif self.view_mode == "details":
            self._populate_details()
        else:
            self._populate_columns()

    def _populate_grid(self) -> None:
        sz = ZOOM_LEVELS_GRID[self.app.zoom_idx]
        self.grid_view.set_item_width(max(80, sz + 52))
        self.grid_store.clear()
        self._normal_pixbufs = []
        self._hover_pixbufs = []
        self._hovered_idx = -1
        self._selection_anchor_idx = None
        for entry in self.entries:
            pix = _pixbuf_for_entry(entry, sz)
            self._normal_pixbufs.append(pix)
            self._hover_pixbufs.append(None)
            lock = "🔒 " if (not entry.get("can_read", True) or not entry.get("can_write", True)) else ""
            label = f"{lock}● {entry['name']}" if entry["tag"] else f"{lock}{entry['name']}"
            self.grid_store.append([pix, label, entry])
        self._apply_pending_selection()
        self._schedule_thumbnails()

    def _populate_details(self) -> None:
        sz = ZOOM_LEVELS_LIST[self.app.zoom_idx]
        self.list_store.clear()
        self._normal_pixbufs = []
        self._hover_pixbufs = []
        self._hovered_idx = -1
        self._selection_anchor_idx = None
        for entry in self.entries:
            pix = _pixbuf_for_entry(entry, sz)
            self._normal_pixbufs.append(pix)
            self._hover_pixbufs.append(None)
            lock = "🔒 " if (not entry.get("can_read", True) or not entry.get("can_write", True)) else ""
            label = f"{lock}[{entry['tag']}] {entry['name']}" if entry["tag"] else f"{lock}{entry['name']}"
            self.list_store.append([pix, label, entry["mod_str"], entry["mime"], entry["size_str"], entry])
        self._apply_pending_selection()
        self._schedule_thumbnails()

    def _apply_pending_selection(self) -> None:
        target = self._pending_select_uri or self._last_opened_in.get(self.location)
        self._pending_select_uri = None
        if not target:
            if self.entries:
                tp0 = Gtk.TreePath.new_from_indices([0])
                if self.view_mode == "grid":
                    self.grid_view.set_cursor(tp0, None, False)
                elif self.view_mode == "details":
                    self.list_view.set_cursor(tp0, None, False)
            return
        norm_target = target.rstrip("/")
        for idx, ent in enumerate(self.entries):
            if ent["uri"].rstrip("/") == norm_target:
                tp = Gtk.TreePath.new_from_indices([idx])
                self._selection_anchor_idx = idx
                if self.view_mode == "grid":
                    self.grid_view.unselect_all()
                    self.grid_view.set_cursor(tp, None, False)
                    self.grid_view.select_path(tp)
                    self.grid_view.scroll_to_path(tp, True, 0.5, 0.5)
                elif self.view_mode == "details":
                    sel = self.list_view.get_selection()
                    sel.unselect_all()
                    self.list_view.set_cursor(tp, None, False)
                    sel.select_path(tp)
                    self.list_view.scroll_to_path(tp, None, True, 0.5, 0.5)
                break

    def _grid_column_count(self, total: int) -> int:
        if total <= 1:
            return 1
        cols = 1
        while cols < total:
            tp = Gtk.TreePath.new_from_indices([cols])
            if self.grid_view.get_item_row(tp) > 0:
                break
            cols += 1
        return max(1, cols)

    def _on_grid_key_press(self, _w: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            return False
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        key_map = {
            Gdk.KEY_Left: "Left",
            Gdk.KEY_Right: "Right",
            Gdk.KEY_Up: "Up",
            Gdk.KEY_Down: "Down",
            Gdk.KEY_Home: "Home",
            Gdk.KEY_End: "End",
            Gdk.KEY_Page_Up: "Page_Up",
            Gdk.KEY_Page_Down: "Page_Down",
        }
        key_name = key_map.get(event.keyval)
        if not key_name:
            return False
        total = len(self.grid_store)
        if total == 0:
            return False
        ok, cur_path, _cell = self.grid_view.get_cursor()
        if not ok or cur_path is None:
            sel = self.grid_view.get_selected_items()
            cur_path = sel[0] if sel else None
        cur_idx = cur_path.get_indices()[0] if cur_path is not None else 0
        cols = self._grid_column_count(total)
        target_idx = compute_grid_target_index(cur_idx, total, cols, key_name)
        if target_idx is None:
            return False
        target_tp = Gtk.TreePath.new_from_indices([target_idx])
        if shift:
            if self._selection_anchor_idx is None:
                self._selection_anchor_idx = cur_idx
            lo, hi = compute_linear_range(self._selection_anchor_idx, target_idx, total)
            self.grid_view.unselect_all()
            self.grid_view.set_cursor(target_tp, None, False)
            for i in range(lo, hi + 1):
                self.grid_view.select_path(Gtk.TreePath.new_from_indices([i]))
        else:
            self._selection_anchor_idx = target_idx
            self.grid_view.unselect_all()
            self.grid_view.set_cursor(target_tp, None, False)
            self.grid_view.select_path(target_tp)
        self.grid_view.scroll_to_path(target_tp, False, 0.5, 0.5)
        return True

    def _set_hover_index(self, idx: int) -> None:
        if idx == self._hovered_idx:
            return
        store = self.grid_store if self.view_mode == "grid" else self.list_store
        total = len(store)
        if 0 <= self._hovered_idx < total and self._hovered_idx < len(self._normal_pixbufs):
            store[self._hovered_idx][0] = self._normal_pixbufs[self._hovered_idx]
        self._hovered_idx = idx
        if 0 <= idx < total and idx < len(self._normal_pixbufs):
            hov = self._hover_pixbufs[idx]
            if hov is None and self._normal_pixbufs[idx] is not None:
                hov = brighten_pixbuf(self._normal_pixbufs[idx])
                self._hover_pixbufs[idx] = hov
            if hov is not None:
                store[idx][0] = hov

    def _on_grid_motion(self, widget: Gtk.IconView, event: Gdk.EventMotion) -> bool:
        tp = widget.get_path_at_pos(int(event.x), int(event.y))
        self._set_hover_index(tp.get_indices()[0] if tp else -1)
        return False

    def _on_grid_leave(self, _widget: Gtk.IconView, _event: Gdk.EventCrossing) -> bool:
        self._set_hover_index(-1)
        return False

    def _on_list_motion(self, widget: Gtk.TreeView, event: Gdk.EventMotion) -> bool:
        hit = widget.get_path_at_pos(int(event.x), int(event.y))
        self._set_hover_index(hit[0].get_indices()[0] if hit else -1)
        return False

    def _on_list_leave(self, _widget: Gtk.TreeView, _event: Gdk.EventCrossing) -> bool:
        self._set_hover_index(-1)
        return False

    def _on_view_scroll(self, _widget: Gtk.Widget, event: Gdk.EventScroll) -> bool:
        if not (event.state & Gdk.ModifierType.CONTROL_MASK):
            return False
        if event.direction == Gdk.ScrollDirection.UP or (event.direction == Gdk.ScrollDirection.SMOOTH and event.delta_y < 0):
            self.app.adjust_zoom(+1)
            return True
        if event.direction == Gdk.ScrollDirection.DOWN or (event.direction == Gdk.ScrollDirection.SMOOTH and event.delta_y > 0):
            self.app.adjust_zoom(-1)
            return True
        return False

    def _on_destroy(self, *_args: Any) -> None:
        self._stop_monitor()
        self._thumb_gen += 1

    def _stop_monitor(self) -> None:
        if self._monitor_debounce_id:
            GLib.source_remove(self._monitor_debounce_id)
            self._monitor_debounce_id = 0
        if self._dir_monitor is not None:
            try:
                self._dir_monitor.cancel()
            except Exception:
                pass
            self._dir_monitor = None

    def _setup_monitor(self) -> None:
        self._stop_monitor()
        if not self.location.startswith("file://"):
            return
        try:
            gf = Gio.File.new_for_uri(self.location)
            self._dir_monitor = gf.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self._dir_monitor.connect("changed", self._on_dir_changed)
        except GLib.Error:
            self._dir_monitor = None

    def _on_dir_changed(self, _mon: Any, _f: Any, _other: Any, _evt: Any) -> None:
        if self._monitor_debounce_id:
            GLib.source_remove(self._monitor_debounce_id)
        self._monitor_debounce_id = GLib.timeout_add(180, self._debounced_refresh)

    def _debounced_refresh(self) -> bool:
        self._monitor_debounce_id = 0
        if self.get_mapped():
            self.refresh()
        return False

    def _on_drag_data_get(self, _widget: Gtk.Widget, _ctx: Any, selection_data: Gtk.SelectionData, _info: int, _time: int) -> None:
        uris = [e["uri"] for e in self.selected_entries() if e.get("uri")]
        if uris:
            selection_data.set_uris(uris)

    def _on_drag_data_received(
        self, widget: Gtk.Widget, context: Gdk.DragContext, x: int, y: int, selection_data: Gtk.SelectionData, _info: int, time: int
    ) -> None:
        uris = [u for u in (selection_data.get_uris() or []) if u]
        if not uris or not self.location.startswith(("file://", "sftp://", "smb://")):
            Gtk.drag_finish(context, False, False, time)
            return

        dest_uri = self.location
        if isinstance(widget, Gtk.IconView):
            path = widget.get_path_at_pos(x, y)
            if path is not None:
                ent = self.grid_store[path][2]
                if ent and ent.get("is_dir"):
                    dest_uri = ent["uri"]
        elif isinstance(widget, Gtk.TreeView):
            res = widget.get_dest_row_at_pos(x, y)
            if res is not None:
                path, pos = res
                if pos in (Gtk.TreeViewDropPosition.INTO_OR_BEFORE, Gtk.TreeViewDropPosition.INTO_OR_AFTER):
                    ent = self.list_store[path][5]
                    if ent and ent.get("is_dir"):
                        dest_uri = ent["uri"]

        valid_uris = [u for u in uris if u != dest_uri and not dest_uri.startswith(u.rstrip("/") + "/")]
        if not valid_uris:
            Gtk.drag_finish(context, False, False, time)
            return

        move = context.get_selected_action() == Gdk.DragAction.MOVE
        self.app.run_async_transfer(valid_uris, dest_uri, move=move)
        Gtk.drag_finish(context, True, move, time)

    def _schedule_thumbnails(self) -> None:
        self._thumb_gen += 1
        gen = self._thumb_gen
        targets = [
            e for e in self.entries
            if not e.get("is_dir")
            and e.get("path")
            and (e["mime"].startswith(("image/", "video/")) or e["mime"] == "application/pdf")
        ]
        if not targets:
            return

        def worker() -> None:
            for ent in targets:
                if gen != self._thumb_gen:
                    return
                thumb_p = generate_xdg_thumbnail(ent)
                if thumb_p and gen == self._thumb_gen:
                    GLib.idle_add(self._update_entry_thumbnail, gen, ent["uri"], str(thumb_p))

        threading.Thread(target=worker, daemon=True).start()

    def _update_entry_thumbnail(self, gen: int, uri: str, thumb_path: str) -> bool:
        if gen != self._thumb_gen:
            return False
        store = self.grid_store if self.view_mode == "grid" else (self.list_store if self.view_mode == "details" else None)
        if store is None:
            return False
        sz = ZOOM_LEVELS_GRID[self.app.zoom_idx] if self.view_mode == "grid" else ZOOM_LEVELS_LIST[self.app.zoom_idx]
        ent_col = 2 if self.view_mode == "grid" else 5
        for idx, row in enumerate(store):
            ent = row[ent_col]
            if ent and ent["uri"] == uri:
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(thumb_path, sz, sz, True)
                    if idx < len(self._normal_pixbufs):
                        self._normal_pixbufs[idx] = pb
                        self._hover_pixbufs[idx] = None
                    if idx == self._hovered_idx:
                        hov = brighten_pixbuf(pb)
                        if idx < len(self._hover_pixbufs):
                            self._hover_pixbufs[idx] = hov
                        row[0] = hov
                    else:
                        row[0] = pb
                except GLib.Error:
                    pass
                break
        return False

    def _populate_columns(self) -> None:
        for c in self.columns_box.get_children():
            self.columns_box.remove(c)

        path = Gio.File.new_for_uri(self.location).get_path()
        if not path:
            self._populate_details()
            self.content_stack.set_visible_child_name("details")
            return

        parts = pathlib.Path(path).parts
        chain: list[str] = []
        acc = ""
        for idx, part in enumerate(parts):
            acc = "/" if idx == 0 and part == "/" else os.path.join(acc, part)
            chain.append(acc)
        chain = chain[-4:]

        self._active_miller_lb: Gtk.ListBox | None = None
        for col_path in chain:
            col_uri = Gio.File.new_for_path(col_path).get_uri()
            try:
                col_entries = list_directory_entries(col_uri, show_hidden=self.show_hidden, query="", sort_by=self.sort_by, sort_asc=self.sort_asc)
            except GLib.Error:
                col_entries = []
            sw = Gtk.ScrolledWindow()
            sw.set_size_request(220, -1)
            sw.get_style_context().add_class("fm-miller-col")
            lb = Gtk.ListBox()
            lb.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
            self._active_miller_lb = lb
            for ent in col_entries:
                row = Gtk.ListBoxRow()
                row._entry = ent  # type: ignore[attr-defined]
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                box.set_border_width(4)
                pix = _pixbuf_for_entry(ent, 18)
                if pix:
                    box.pack_start(Gtk.Image.new_from_pixbuf(pix), False, False, 0)
                lock = "🔒 " if (not ent.get("can_read", True) or not ent.get("can_write", True)) else ""
                lbl = Gtk.Label(label=f"{lock}{ent['name']}", xalign=0)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                box.pack_start(lbl, True, True, 0)
                if ent["is_dir"]:
                    box.pack_end(Gtk.Label(label="›"), False, False, 0)
                row.add(box)
                lb.add(row)
            lb.connect("row-activated", self._on_miller_row_activated)
            lb.connect("selected-rows-changed", self._on_selection_changed)
            lb.connect("button-press-event", self._on_miller_button_press)
            sw.add(lb)
            self.columns_box.pack_start(sw, False, False, 0)
        self.columns_box.show_all()

    def _on_miller_row_activated(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        ent = getattr(row, "_entry", None)
        if not ent:
            return
        self.app.update_preview(ent)
        self._activate_entry(ent)

    def _on_miller_button_press(self, lb: Gtk.ListBox, event: Gdk.EventButton) -> bool:
        self.app.active_pane = self
        if event.button != 3:
            return False
        row = lb.get_row_at_y(int(event.y))
        if row:
            lb.select_row(row)
            ent = getattr(row, "_entry", None)
            self.app.show_context_menu(self, [ent] if ent else [], event)
        else:
            self.app.show_context_menu(self, [], event)
        return True

    def _on_grid_activated(self, _iv: Gtk.IconView, path: Gtk.TreePath) -> None:
        self._activate_entry(self.grid_store[self.grid_store.get_iter(path)][2])

    def _on_list_activated(self, _tv: Gtk.TreeView, path: Gtk.TreePath, _col: Gtk.TreeViewColumn) -> None:
        self._activate_entry(self.list_store[self.list_store.get_iter(path)][5])

    def _activate_entry(self, ent: dict[str, Any]) -> None:
        self._last_opened_in[self.location] = ent["uri"]
        if ent["is_dir"]:
            self.navigate(ent["uri"])
        else:
            self.app.open_uri(ent["uri"])

    def selected_entries(self) -> list[dict[str, Any]]:
        if self.view_mode == "grid":
            return [self.grid_store[self.grid_store.get_iter(p)][2] for p in self.grid_view.get_selected_items()]
        if self.view_mode == "details":
            model, paths = self.list_view.get_selection().get_selected_rows()
            return [model[model.get_iter(p)][5] for p in paths]
        if self.view_mode == "columns" and getattr(self, "_active_miller_lb", None) is not None:
            return [getattr(r, "_entry") for r in self._active_miller_lb.get_selected_rows() if hasattr(r, "_entry")]
        return []

    def select_all(self) -> None:
        if self.view_mode == "grid":
            self.grid_view.select_all()
        elif self.view_mode == "details":
            self.list_view.get_selection().select_all()

    def _on_selection_changed(self, *_args: Any) -> None:
        self.app.active_pane = self
        sel = self.selected_entries()
        self.app.update_status(self, sel)
        if len(sel) == 1:
            self.app.update_preview(sel[0])

    def _on_view_button_press(self, widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        self.app.active_pane = self
        if event.button == 1 and isinstance(widget, Gtk.IconView):
            tp = widget.get_path_at_pos(int(event.x), int(event.y))
            if (event.state & Gdk.ModifierType.SHIFT_MASK) and not (event.state & Gdk.ModifierType.CONTROL_MASK) and tp is not None:
                widget.grab_focus()
                total = len(self.grid_store)
                target_idx = tp.get_indices()[0]
                if self._selection_anchor_idx is None:
                    ok, cur_path, _cell = widget.get_cursor()
                    if ok and cur_path is not None:
                        self._selection_anchor_idx = cur_path.get_indices()[0]
                    else:
                        sel = widget.get_selected_items()
                        self._selection_anchor_idx = sel[0].get_indices()[0] if sel else target_idx
                lo, hi = compute_linear_range(self._selection_anchor_idx, target_idx, total)
                widget.unselect_all()
                widget.set_cursor(tp, None, False)
                for i in range(lo, hi + 1):
                    widget.select_path(Gtk.TreePath.new_from_indices([i]))
                return True
            if not (event.state & (Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK)):
                self._selection_anchor_idx = tp.get_indices()[0] if tp is not None else None
            return False
        if event.button != 3:
            return False
        if isinstance(widget, Gtk.IconView):
            tp = widget.get_path_at_pos(int(event.x), int(event.y))
            if tp:
                if not widget.path_is_selected(tp):
                    widget.unselect_all()
                    widget.select_path(tp)
            else:
                widget.unselect_all()
        elif isinstance(widget, Gtk.TreeView):
            hit = widget.get_path_at_pos(int(event.x), int(event.y))
            sel = widget.get_selection()
            if hit:
                tp = hit[0]
                if not sel.path_is_selected(tp):
                    sel.unselect_all()
                    sel.select_path(tp)
            else:
                sel.unselect_all()
        self.app.show_context_menu(self, self.selected_entries(), event)
        return True


class FlowMintFilesWindow(Gtk.Window):
    def __init__(self, initial_uri: str = HOME_URI) -> None:
        super().__init__(title=APP_TITLE)
        self.prefs = load_prefs()
        self.set_default_size(int(self.prefs["width"]), int(self.prefs["height"]))
        self.get_style_context().add_class("fm-files-win")
        self.set_icon_name("system-file-manager")

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.clipboard_uris: list[str] = []
        self.clipboard_cut = False
        self._clip_holder = Gtk.Invisible()
        self._clip_holder.realize()
        Gtk.selection_add_target(self._clip_holder, Gdk.SELECTION_CLIPBOARD, Gdk.Atom.intern("x-special/gnome-copied-files", False), 1)
        Gtk.selection_add_target(self._clip_holder, Gdk.SELECTION_CLIPBOARD, Gdk.Atom.intern("text/uri-list", False), 2)
        Gtk.selection_add_target(self._clip_holder, Gdk.SELECTION_CLIPBOARD, Gdk.Atom.intern("UTF8_STRING", False), 3)
        self._clip_holder.connect("selection-get", self._on_clip_selection_get)
        self._clip_holder.connect("selection-clear-event", self._on_clip_cleared)
        self.undo_stack: list[dict[str, Any]] = []
        self.tabs: list[dict[str, Any]] = []
        self.active_pane: FilePane | None = None
        self.sidebar_rows: dict[str, Gtk.Widget] = {}
        self.zoom_idx = int(self.prefs["zoom_idx"])
        self.connect("delete-event", self._on_delete_save_prefs)
        self.accel_group = Gtk.AccelGroup()
        self.add_accel_group(self.accel_group)
        for accel_str, cb in (
            ("<Control>plus", lambda *_: (self.adjust_zoom(+1), True)[1]),
            ("<Control>equal", lambda *_: (self.adjust_zoom(+1), True)[1]),
            ("<Control>KP_Add", lambda *_: (self.adjust_zoom(+1), True)[1]),
            ("<Control>minus", lambda *_: (self.adjust_zoom(-1), True)[1]),
            ("<Control>KP_Subtract", lambda *_: (self.adjust_zoom(-1), True)[1]),
            ("<Control>0", lambda *_: (self.set_zoom_idx(DEFAULT_ZOOM_IDX), True)[1]),
            ("<Control>KP_0", lambda *_: (self.set_zoom_idx(DEFAULT_ZOOM_IDX), True)[1]),
        ):
            key, mods = Gtk.accelerator_parse(accel_str)
            if key:
                self.accel_group.connect(key, mods, Gtk.AccelFlags.VISIBLE, cb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # 0. Compact Nemo-complete Menu Bar (Berkas, Sunting, Tampilan, Pergi, Bookmark, Bantuan)
        self.menubar = self._build_menubar()
        root.pack_start(self.menubar, False, False, 0)

        if os.geteuid() == 0:
            self.set_title(f"{APP_TITLE} (Administrator)")
            adm_bar = Gtk.InfoBar()
            adm_bar.set_message_type(Gtk.MessageType.ERROR)
            adm_bar.get_content_area().add(Gtk.Label(label="Mode Administrator (Root) — Berhati-hatilah saat mengubah berkas sistem."))
            root.pack_start(adm_bar, False, False, 0)

        # 1. Slim Top Tab Bar + Dual Pane & Preview Toggles
        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_bar.get_style_context().add_class("fm-tabbar")
        root.pack_start(top_bar, False, False, 0)

        self.tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_bar.pack_start(self.tabs_box, False, False, 0)

        btn_new_tab = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
        btn_new_tab.set_relief(Gtk.ReliefStyle.NONE)
        btn_new_tab.set_can_focus(False)
        btn_new_tab.set_tooltip_text("Tab Baru (Ctrl+T)")
        btn_new_tab.connect("clicked", lambda *_: self.add_tab(HOME_URI))
        top_bar.pack_start(btn_new_tab, False, False, 2)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        top_bar.pack_start(spacer, True, True, 0)

        self.btn_dual = Gtk.ToggleButton(label="Dual Pane")
        self.btn_dual.set_can_focus(False)
        self.btn_dual.set_tooltip_text("Panel Ganda (F3)")
        self.btn_dual.connect("toggled", lambda *_: self.toggle_dual_pane())
        top_bar.pack_end(self.btn_dual, False, False, 2)

        self.btn_preview = Gtk.ToggleButton(label="Pratinjau")
        self.btn_preview.set_can_focus(False)
        self.btn_preview.set_tooltip_text("Panel Pratinjau Cepat (Spasi)")
        self.btn_preview.connect("toggled", lambda *_: self.toggle_preview_pane())
        top_bar.pack_end(self.btn_preview, False, False, 2)

        # 2. Main Split: Sidebar | Tab Content | Quick Preview Pane
        body = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        root.pack_start(body, True, True, 0)

        side_scroll = Gtk.ScrolledWindow()
        side_scroll.set_size_request(205, -1)
        side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.sidebar_box.get_style_context().add_class("fm-sidebar")
        side_scroll.add(self.sidebar_box)
        body.pack1(side_scroll, False, False)

        right_split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        body.pack2(right_split, True, False)

        self.tab_stack = Gtk.Stack()
        self.tab_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.tab_stack.set_transition_duration(110)
        right_split.pack1(self.tab_stack, True, False)

        self.preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.preview_box.set_size_request(240, -1)
        self.preview_box.get_style_context().add_class("fm-preview-pane")
        self.preview_title = Gtk.Label(xalign=0, wrap=True)
        self.preview_title.set_markup("<b>Pratinjau</b>")
        self.preview_img = Gtk.Image()
        self.preview_text = Gtk.Label(xalign=0, yalign=0, wrap=True)
        self.preview_text.set_selectable(True)
        self.preview_meta = Gtk.Label(xalign=0, wrap=True)
        self.preview_meta.set_opacity(0.75)
        self.preview_box.pack_start(self.preview_title, False, False, 0)
        self.preview_box.pack_start(self.preview_img, False, False, 4)
        self.preview_box.pack_start(self.preview_text, True, True, 4)
        self.preview_box.pack_end(self.preview_meta, False, False, 0)
        right_split.pack2(self.preview_box, False, False)
        self.preview_box.hide()

        # 3. Progress Banner (hidden by default) + Bottom Status Bar + Zoom Controls
        self._op_cancel: threading.Event | None = None
        self.progress_bar_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.progress_bar_box.get_style_context().add_class("fm-statusbar")
        self.progress_bar_box.set_no_show_all(True)
        self.progress_lbl = Gtk.Label(label="Memproses...", xalign=0)
        self.progress_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_size_request(180, -1)
        btn_cancel_op = Gtk.Button(label="Batal")
        btn_cancel_op.connect("clicked", lambda *_: self._op_cancel and self._op_cancel.set())
        self.progress_bar_box.pack_start(self.progress_lbl, True, True, 0)
        self.progress_bar_box.pack_start(self.progress_bar, False, False, 0)
        self.progress_bar_box.pack_end(btn_cancel_op, False, False, 0)
        root.pack_end(self.progress_bar_box, False, False, 0)

        sb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sb.get_style_context().add_class("fm-statusbar")
        self.status_lbl = Gtk.Label(xalign=0)
        sb.pack_start(self.status_lbl, True, True, 0)

        self.btn_z_out = Gtk.Button.new_from_icon_name("zoom-out-symbolic", Gtk.IconSize.MENU)
        self.btn_z_out.set_relief(Gtk.ReliefStyle.NONE)
        self.btn_z_out.set_can_focus(False)
        self.btn_z_out.set_tooltip_text("Perkecil ukuran ikon (Ctrl+-)")
        self.btn_z_out.connect("clicked", lambda *_: self.adjust_zoom(-1))
        self.zoom_lbl = Gtk.Label(label=f"{ZOOM_LEVELS_GRID[self.zoom_idx]}px")
        self.btn_z_in = Gtk.Button.new_from_icon_name("zoom-in-symbolic", Gtk.IconSize.MENU)
        self.btn_z_in.set_relief(Gtk.ReliefStyle.NONE)
        self.btn_z_in.set_can_focus(False)
        self.btn_z_in.set_tooltip_text("Perbesar ukuran ikon (Ctrl++)")
        self.btn_z_in.connect("clicked", lambda *_: self.adjust_zoom(+1))
        sb.pack_end(self.btn_z_in, False, False, 0)
        sb.pack_end(self.zoom_lbl, False, False, 2)
        sb.pack_end(self.btn_z_out, False, False, 0)
        root.pack_end(sb, False, False, 0)

        self.vol_monitor = Gio.VolumeMonitor.get()
        for sig in ("mount-added", "mount-removed", "volume-added", "volume-removed"):
            self.vol_monitor.connect(sig, lambda *_: self.rebuild_sidebar())

        self.connect("key-press-event", self._on_key_press)
        self.rebuild_sidebar()
        self.add_tab(initial_uri)
        self.show_all()
        self.preview_box.hide()

    def _build_menubar(self) -> Gtk.MenuBar:
        mb = Gtk.MenuBar()
        mb.get_style_context().add_class("fm-menubar")

        def add_menu(title: str) -> Gtk.Menu:
            top = Gtk.MenuItem(label=title)
            sub = Gtk.Menu()
            top.set_submenu(sub)
            mb.append(top)
            return sub

        def item(menu: Gtk.Menu, label: str, cb: Any) -> Gtk.MenuItem:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)
            return mi

        m_file = add_menu("Berkas")
        item(m_file, "Tab Baru (Ctrl+T)", lambda: self.add_tab(self.active_pane.location if self.active_pane else HOME_URI))
        item(m_file, "Jendela Baru (Ctrl+N)", lambda: subprocess.Popen([sys.executable, __file__], start_new_session=True))
        m_file.append(Gtk.SeparatorMenuItem())
        item(m_file, "Folder Baru (Ctrl+Shift+N)", lambda: self.active_pane and self._create_folder(self.active_pane))
        item(m_file, "Berkas Kosong Baru", lambda: self.active_pane and self._create_empty_file(self.active_pane))
        item(m_file, "Buka di Terminal", lambda: self.active_pane and self._open_terminal(Gio.File.new_for_uri(self.active_pane.location).get_path()))
        item(m_file, "Buka sebagai Administrator", lambda: self.active_pane and self._open_as_admin(self.active_pane, Gio.File.new_for_uri(self.active_pane.location).get_path()))
        m_file.append(Gtk.SeparatorMenuItem())
        item(m_file, "Tutup Tab (Ctrl+W)", lambda: self.current_tab() and self.close_tab(self.current_tab()))  # type: ignore[arg-type]
        item(m_file, "Keluar (Ctrl+Q)", lambda: self.close())

        m_edit = add_menu("Sunting")
        item(m_edit, "Urungkan (Ctrl+Z)", lambda: self.undo_last())
        m_edit.append(Gtk.SeparatorMenuItem())
        item(m_edit, "Potong (Ctrl+X)", lambda: self.active_pane and self._copy_entries(self.active_pane.selected_entries(), cut=True))
        item(m_edit, "Salin (Ctrl+C)", lambda: self.active_pane and self._copy_entries(self.active_pane.selected_entries(), cut=False))
        item(m_edit, "Tempel (Ctrl+V)", lambda: self.active_pane and self._paste_into(self.active_pane))
        item(m_edit, "Pilih Semua (Ctrl+A)", lambda: self.active_pane and self.active_pane.select_all())
        m_edit.append(Gtk.SeparatorMenuItem())
        item(m_edit, "Ubah Nama (F2)", lambda: self.active_pane and (self._rename_entry(self.active_pane, self.active_pane.selected_entries()[0]) if len(self.active_pane.selected_entries()) == 1 else (self._bulk_rename_dialog(self.active_pane, self.active_pane.selected_entries()) if len(self.active_pane.selected_entries()) > 1 else None)))
        item(m_edit, "Buang ke Sampah (Del)", lambda: self.active_pane and self._trash_entries(self.active_pane, self.active_pane.selected_entries()))
        item(m_edit, "Hapus Permanen (Shift+Del)", lambda: self.active_pane and self._delete_permanently(self.active_pane, self.active_pane.selected_entries()))
        m_edit.append(Gtk.SeparatorMenuItem())
        item(m_edit, "Kosongkan Sampah", lambda: self._empty_trash())

        m_view = add_menu("Tampilan")
        item(m_view, "Kisi (Grid)", lambda: self.active_pane and self.active_pane.set_view_mode("grid"))
        item(m_view, "Detail (List)", lambda: self.active_pane and self.active_pane.set_view_mode("details"))
        item(m_view, "Kolom (Miller Columns)", lambda: self.active_pane and self.active_pane.set_view_mode("columns"))
        m_sort_mi = Gtk.MenuItem(label="Urutkan Berdasarkan")
        m_sort = Gtk.Menu()
        item(m_sort, "Nama", lambda: self.active_pane and self.active_pane.set_sort("name"))
        item(m_sort, "Ukuran", lambda: self.active_pane and self.active_pane.set_sort("size"))
        item(m_sort, "Tipe", lambda: self.active_pane and self.active_pane.set_sort("mime"))
        item(m_sort, "Tanggal Diubah", lambda: self.active_pane and self.active_pane.set_sort("mtime"))
        m_sort.append(Gtk.SeparatorMenuItem())
        item(m_sort, "Naik (A-Z / Kecil-Besar)", lambda: self.active_pane and self.active_pane.set_sort(self.active_pane.sort_by, True))
        item(m_sort, "Turun (Z-A / Besar-Kecil)", lambda: self.active_pane and self.active_pane.set_sort(self.active_pane.sort_by, False))
        m_sort_mi.set_submenu(m_sort)
        m_view.append(m_sort_mi)
        m_view.append(Gtk.SeparatorMenuItem())
        item(m_view, "Panel Ganda / Dual Pane (F3)", lambda: self.btn_dual.set_active(not self.btn_dual.get_active()))
        item(m_view, "Panel Pratinjau (Spasi)", lambda: self.btn_preview.set_active(not self.btn_preview.get_active()))
        m_view.append(Gtk.SeparatorMenuItem())
        item(m_view, "Perbesar Ikon (Ctrl++)", lambda: self.adjust_zoom(+1))
        item(m_view, "Perkecil Ikon (Ctrl+-)", lambda: self.adjust_zoom(-1))
        item(m_view, "Ukuran Normal (Ctrl+0)", lambda: self.set_zoom_idx(DEFAULT_ZOOM_IDX))
        m_view.append(Gtk.SeparatorMenuItem())
        item(m_view, "Tampilkan Berkas Tersembunyi (Ctrl+H)", lambda: self._toggle_hidden())
        item(m_view, "Segarkan (F5)", lambda: self.active_pane and self.active_pane.refresh())

        m_go = add_menu("Pergi")
        home_p = pathlib.Path.home()
        item(m_go, "Beranda", lambda: self.active_pane and self.active_pane.navigate(HOME_URI))
        item(m_go, "Folder Pribadi", lambda: self.active_pane and self.active_pane.navigate(str(home_p)))
        item(m_go, "Desktop", lambda: self.active_pane and self.active_pane.navigate(str(home_p / "Desktop")))
        item(m_go, "Documents", lambda: self.active_pane and self.active_pane.navigate(str(home_p / "Documents")))
        item(m_go, "Downloads", lambda: self.active_pane and self.active_pane.navigate(str(home_p / "Downloads")))
        item(m_go, "Sampah", lambda: self.active_pane and self.active_pane.navigate("trash:///"))
        item(m_go, "Jaringan", lambda: self.active_pane and self.active_pane.navigate("network:///"))
        m_go.append(Gtk.SeparatorMenuItem())
        item(m_go, "Hubungkan ke Server...", lambda: self._connect_server_dialog())
        item(m_go, "Masukkan Lokasi (Ctrl+L)", lambda: self.active_pane and self.active_pane.set_path_edit_mode(True))

        self.m_bookmark = add_menu("Bookmark")
        self._rebuild_bookmark_menu()

        m_help = add_menu("Bantuan")
        item(m_help, "Tentang ThinkFlow Files", lambda: self._show_about())
        return mb

    def _rebuild_bookmark_menu(self) -> None:
        for c in self.m_bookmark.get_children():
            self.m_bookmark.remove(c)
        add_mi = Gtk.MenuItem(label="Tambahkan Lokasi Ini ke Bookmark (Ctrl+D)")
        add_mi.connect("activate", lambda *_: self.active_pane and self.active_pane.location.startswith("file://") and (toggle_bookmark(self.active_pane.location), self.rebuild_sidebar()))
        self.m_bookmark.append(add_mi)
        self.m_bookmark.append(Gtk.SeparatorMenuItem())
        for uri, label in load_bookmarks():
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda _w, u=uri: self.active_pane and self.active_pane.navigate(u))
            self.m_bookmark.append(mi)
        self.m_bookmark.show_all()

    def _on_delete_save_prefs(self, *_args: Any) -> bool:
        w, h = self.get_size()
        self.prefs["width"] = w
        self.prefs["height"] = h
        save_prefs(self.prefs)
        return False

    def _toggle_hidden(self) -> None:
        if self.active_pane:
            self.active_pane.show_hidden = not self.active_pane.show_hidden
            self.prefs["show_hidden"] = self.active_pane.show_hidden
            save_prefs(self.prefs)
            self.active_pane.refresh()

    def adjust_zoom(self, delta: int) -> None:
        self.set_zoom_idx(max(0, min(len(ZOOM_LEVELS_GRID) - 1, self.zoom_idx + delta)))

    def set_zoom_idx(self, idx: int) -> None:
        idx = max(0, min(len(ZOOM_LEVELS_GRID) - 1, idx))
        self.zoom_idx = idx
        self.prefs["zoom_idx"] = idx
        save_prefs(self.prefs)
        self.zoom_lbl.set_text(f"{ZOOM_LEVELS_GRID[idx]}px")
        self.btn_z_out.set_sensitive(idx > 0)
        self.btn_z_in.set_sensitive(idx < len(ZOOM_LEVELS_GRID) - 1)
        for tab in self.tabs:
            tab["pane1"].repopulate_view()
            if tab.get("pane2"):
                tab["pane2"].repopulate_view()

    def _show_about(self) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK,
            text="ThinkFlow Files",
        )
        dlg.format_secondary_text(
            "Pengelola berkas mandiri untuk ThinkFlow (GTK3 + GIO/GVfs).\n"
            "Pintasan: Backspace (Kembali), F3 (Dual Pane), Spasi (Pratinjau), Ctrl+H (Hidden), Ctrl+L (Path)."
        )
        dlg.run()
        dlg.destroy()

    def rebuild_sidebar(self) -> None:
        for c in self.sidebar_box.get_children():
            self.sidebar_box.remove(c)
        self.sidebar_rows.clear()
        self._rebuild_bookmark_menu()

        def heading(txt: str) -> None:
            l = Gtk.Label(label=txt, xalign=0)
            l.get_style_context().add_class("fm-side-heading")
            self.sidebar_box.pack_start(l, False, False, 0)

        def side_btn(label: str, icon_name: str, uri: str, color_hex: str | None = None) -> None:
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            row_box.get_style_context().add_class("fm-side-row")
            b = Gtk.Button()
            b.set_can_focus(False)
            b.get_style_context().add_class("fm-side-btn")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            if color_hex:
                dot = Gtk.Label()
                dot.set_markup(f'<span foreground="{color_hex}">●</span>')
                inner.pack_start(dot, False, False, 0)
            else:
                inner.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
            lbl = Gtk.Label(label=label, xalign=0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            inner.pack_start(lbl, True, True, 0)
            b.add(inner)
            b.connect("clicked", lambda _w, u=uri: self.active_pane and self.active_pane.navigate(u))
            if uri == "trash:///" or uri.startswith(("file://", "sftp://", "smb://")):
                b.drag_dest_set(
                    Gtk.DestDefaults.ALL,
                    [Gtk.TargetEntry.new("text/uri-list", 0, 0)],
                    Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
                )
                b.connect(
                    "drag-data-received",
                    lambda _w, ctx, _x, _y, data, _info, tm, u=uri: self._on_sidebar_drop(ctx, data, tm, u),
                )
            row_box.pack_start(b, True, True, 0)
            self.sidebar_rows[uri] = row_box
            self.sidebar_box.pack_start(row_box, False, False, 0)

        home_uri = Gio.File.new_for_path(str(pathlib.Path.home())).get_uri()
        side_btn("Beranda", "user-home", HOME_URI)
        side_btn("Folder Pribadi", "folder-home", home_uri)
        side_btn("Sampah", "user-trash", "trash:///")

        heading("DISEMATKAN")
        for uri, label in load_bookmarks():
            side_btn(label, "folder", uri)

        heading("PERANGKAT & DRIVE")
        for drv in list_drives():
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            row_box.get_style_context().add_class("fm-side-row")
            b = Gtk.Button()
            b.set_can_focus(False)
            b.get_style_context().add_class("fm-side-btn")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            inner.pack_start(Gtk.Image.new_from_icon_name(drv["icon"], Gtk.IconSize.MENU), False, False, 0)
            free_txt = f" ({human_size(drv['free'])})" if drv["total"] > 0 else ""
            lbl = Gtk.Label(label=f"{drv['name']}{free_txt}", xalign=0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            inner.pack_start(lbl, True, True, 0)
            b.add(inner)
            b.connect("clicked", lambda _w, d=drv: self.active_pane and self.open_or_mount_drive(self.active_pane, d))
            b.connect("button-press-event", lambda _w, ev, d=drv: self.active_pane and self.on_drive_button_press(self.active_pane, d, ev))
            row_box.pack_start(b, True, True, 0)

            # Mount/Unmount indicator icon button only (no verbose text)
            if drv["mounted"] and drv["can_unmount"]:
                eb = Gtk.Button.new_from_icon_name("media-eject-symbolic", Gtk.IconSize.MENU)
                eb.set_can_focus(False)
                eb.get_style_context().add_class("fm-side-icon-btn")
                eb.set_tooltip_text("Lepas perangkat")
                eb.connect("clicked", lambda _w, d=drv: self._unmount_drive(d))
                row_box.pack_end(eb, False, False, 0)
            elif not drv["mounted"]:
                mb = Gtk.Button.new_from_icon_name("media-playback-start-symbolic", Gtk.IconSize.MENU)
                mb.set_can_focus(False)
                mb.get_style_context().add_class("fm-side-icon-btn")
                mb.set_tooltip_text("Pasang perangkat")
                mb.connect("clicked", lambda _w, d=drv: self.active_pane and self.open_or_mount_drive(self.active_pane, d))
                row_box.pack_end(mb, False, False, 0)

            self.sidebar_rows[drv["uri"]] = row_box
            self.sidebar_box.pack_start(row_box, False, False, 0)

        heading("JARINGAN")
        side_btn("Jelajahi Jaringan", "network-workgroup", "network:///")
        conn_btn = Gtk.Button()
        conn_btn.set_can_focus(False)
        conn_btn.get_style_context().add_class("fm-side-btn")
        cr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cr_box.pack_start(Gtk.Image.new_from_icon_name("network-server", Gtk.IconSize.MENU), False, False, 0)
        cr_box.pack_start(Gtk.Label(label="Hubungkan Server...", xalign=0), True, True, 0)
        conn_btn.add(cr_box)
        conn_btn.connect("clicked", lambda *_: self._connect_server_dialog())
        self.sidebar_box.pack_start(conn_btn, False, False, 0)

        heading("TAG WARNA")
        for tag_name, (hex_col, label) in TAG_COLORS.items():
            side_btn(label, "tag", f"{TAG_PREFIX}{tag_name}", color_hex=hex_col)

        self.sidebar_box.show_all()
        if self.active_pane:
            self.sync_sidebar_selection(self.active_pane.location)

    def sync_sidebar_selection(self, uri: str) -> None:
        for u, row in self.sidebar_rows.items():
            ctx = row.get_style_context()
            if u == uri:
                ctx.add_class("fm-side-row-active")
            else:
                ctx.remove_class("fm-side-row-active")

    def open_or_mount_drive(self, pane: FilePane, drv: dict[str, Any]) -> None:
        if drv["mounted"]:
            pane.navigate(drv["uri"])
            return
        vol = drv.get("volume")
        if not vol:
            return
        op = Gtk.MountOperation(parent=self)
        vol.mount(Gio.MountMountFlags.NONE, op, None, self._on_volume_mounted, (pane, vol))

    def _on_volume_mounted(self, vol: Gio.Volume, res: Gio.AsyncResult, user_data: tuple[FilePane, Gio.Volume]) -> None:
        pane, _v = user_data
        try:
            vol.mount_finish(res)
            self.rebuild_sidebar()
            mnt = vol.get_mount()
            if mnt:
                pane.navigate(mnt.get_root().get_uri())
        except GLib.Error as err:
            self.show_error(f"Gagal memasang perangkat: {err.message}")

    def _unmount_drive(self, drv: dict[str, Any]) -> None:
        mnt = drv.get("mount")
        if not mnt:
            return
        op = Gtk.MountOperation(parent=self)
        if mnt.can_eject():
            mnt.eject_with_operation(Gio.MountUnmountFlags.NONE, op, None, self._on_unmounted, drv)
        else:
            mnt.unmount_with_operation(Gio.MountUnmountFlags.NONE, op, None, self._on_unmounted, drv)

    def _on_unmounted(self, mnt: Gio.Mount, res: Gio.AsyncResult, drv: dict[str, Any]) -> None:
        try:
            if mnt.can_eject():
                mnt.eject_with_operation_finish(res)
            else:
                mnt.unmount_with_operation_finish(res)
            if self.active_pane and self.active_pane.location == drv["uri"]:
                self.active_pane.navigate(HOME_URI)
            self.rebuild_sidebar()
        except GLib.Error as err:
            self.show_error(f"Gagal melepas perangkat: {err.message}")

    def on_drive_button_press(self, pane: FilePane, drv: dict[str, Any], event: Gdk.EventButton) -> bool:
        if event.button != 3:
            return False
        menu = Gtk.Menu()
        if drv["mounted"]:
            m_open = Gtk.MenuItem(label="Buka")
            m_open.connect("activate", lambda *_: pane.navigate(drv["uri"]))
            menu.append(m_open)
            m_tab = Gtk.MenuItem(label="Buka di Tab Baru")
            m_tab.connect("activate", lambda *_: self.add_tab(drv["uri"]))
            menu.append(m_tab)
            if drv["can_unmount"]:
                m_ej = Gtk.MenuItem(label="Lepas Perangkat (Unmount)")
                m_ej.connect("activate", lambda *_: self._unmount_drive(drv))
                menu.append(m_ej)
        else:
            m_mnt = Gtk.MenuItem(label="Pasang Perangkat (Mount)")
            m_mnt.connect("activate", lambda *_: self.open_or_mount_drive(pane, drv))
            menu.append(m_mnt)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _connect_server_dialog(self) -> None:
        uri = self._prompt_text("Hubungkan ke Server (smb://, sftp://, ftp://, dav://)", "sftp://")
        if not uri:
            return
        gf = Gio.File.new_for_uri(uri)
        op = Gtk.MountOperation(parent=self)
        gf.mount_enclosing_volume(Gio.MountMountFlags.NONE, op, None, self._on_server_mounted, uri)

    def _on_server_mounted(self, gf: Gio.File, res: Gio.AsyncResult, uri: str) -> None:
        try:
            gf.mount_enclosing_volume_finish(res)
        except GLib.Error as err:
            if err.code != Gio.IOErrorEnum.ALREADY_MOUNTED:
                self.show_error(f"Gagal terhubung ke {uri}: {err.message}")
                return
        self.rebuild_sidebar()
        if self.active_pane:
            self.active_pane.navigate(uri)

    def add_tab(self, uri: str = HOME_URI) -> None:
        tab_id = f"tab_{len(self.tabs)}_{id(object())}"
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        pane1 = FilePane(self, uri)
        paned.pack1(pane1, True, True)
        self.tab_stack.add_named(paned, tab_id)

        tab_btn = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        tab_btn.get_style_context().add_class("fm-tab")
        sel_btn = Gtk.Button(label=pane1.title_label())
        sel_btn.set_relief(Gtk.ReliefStyle.NONE)
        sel_btn.set_can_focus(False)
        close_btn = Gtk.Button(label="×")
        close_btn.set_relief(Gtk.ReliefStyle.NONE)
        close_btn.set_can_focus(False)
        tab_btn.pack_start(sel_btn, False, False, 0)
        tab_btn.pack_start(close_btn, False, False, 0)
        self.tabs_box.pack_start(tab_btn, False, False, 0)

        rec = {"id": tab_id, "paned": paned, "pane1": pane1, "pane2": None, "tab_box": tab_btn, "title_btn": sel_btn}
        sel_btn.connect("clicked", lambda *_: self.switch_tab(rec))
        close_btn.connect("clicked", lambda *_: self.close_tab(rec))
        self.tabs.append(rec)
        paned.show_all()
        self.tabs_box.show_all()
        self.switch_tab(rec)

    def current_tab(self) -> dict[str, Any] | None:
        cur = self.tab_stack.get_visible_child_name()
        return next((t for t in self.tabs if t["id"] == cur), None)

    def switch_tab(self, rec: dict[str, Any]) -> None:
        self.tab_stack.set_visible_child_name(rec["id"])
        self.active_pane = rec["pane1"]
        for t in self.tabs:
            ctx = t["tab_box"].get_style_context()
            if t is rec:
                ctx.add_class("fm-tab-active")
            else:
                ctx.remove_class("fm-tab-active")
        self.btn_dual.set_active(rec["pane2"] is not None)
        self.sync_sidebar_selection(self.active_pane.location)
        self.update_status(self.active_pane, self.active_pane.selected_entries())
        self.active_pane.focus_active_view()

    def close_tab(self, rec: dict[str, Any]) -> None:
        if len(self.tabs) <= 1:
            self.close()
            return
        idx = self.tabs.index(rec)
        self.tabs.remove(rec)
        self.tabs_box.remove(rec["tab_box"])
        self.tab_stack.remove(rec["paned"])
        self.switch_tab(self.tabs[max(0, idx - 1)])

    def sync_tab_titles(self) -> None:
        for t in self.tabs:
            t["title_btn"].set_label(t["pane1"].title_label())

    def toggle_dual_pane(self) -> None:
        rec = self.current_tab()
        if not rec:
            return
        want = self.btn_dual.get_active()
        if want and rec["pane2"] is None:
            p2 = FilePane(self, rec["pane1"].location)
            rec["paned"].pack2(p2, True, True)
            p2.show_all()
            rec["pane2"] = p2
        elif not want and rec["pane2"] is not None:
            rec["paned"].remove(rec["pane2"])
            rec["pane2"].destroy()
            rec["pane2"] = None
            self.active_pane = rec["pane1"]

    def toggle_preview_pane(self) -> None:
        if self.btn_preview.get_active():
            self.preview_box.show_all()
            if self.active_pane:
                sel = self.active_pane.selected_entries()
                if sel:
                    self.update_preview(sel[0])
        else:
            self.preview_box.hide()

    def update_preview(self, entry: dict[str, Any]) -> None:
        if not self.btn_preview.get_active():
            return
        self.preview_title.set_markup(f"<b>{GLib.markup_escape_text(entry['name'])}</b>")
        self.preview_meta.set_text(f"Tipe: {entry['mime']}\nUkuran: {entry['size_str']}\nDiubah: {entry['mod_str']}")
        path = entry.get("path")
        self.preview_img.clear()
        self.preview_text.set_text("")
        if path and entry["mime"].startswith("image/"):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 210, 210, True)
                self.preview_img.set_from_pixbuf(pb)
                return
            except GLib.Error:
                pass
        if path and (entry["mime"].startswith("video/") or entry["mime"] == "application/pdf"):
            thumb = _xdg_thumbnail_path(entry["uri"]) or generate_xdg_thumbnail(entry)
            if thumb and thumb.is_file():
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(thumb), 210, 210, True)
                    self.preview_img.set_from_pixbuf(pb)
                    return
                except GLib.Error:
                    pass
        if path and not entry["is_dir"] and (entry["mime"].startswith("text/") or entry["mime"] in ("application/json", "application/x-shellscript")):
            try:
                self.preview_text.set_text(pathlib.Path(path).read_text(encoding="utf-8", errors="replace")[:700])
                return
            except OSError:
                pass
        pix = _pixbuf_for_entry(entry, 64)
        if pix:
            self.preview_img.set_from_pixbuf(pix)

    def update_status(self, pane: FilePane, selected: list[dict[str, Any]]) -> None:
        total = len(pane.entries)
        if selected:
            sel_bytes = sum(e["size"] for e in selected if e["size"] >= 0)
            self.status_lbl.set_text(f"{total} item  •  {len(selected)} dipilih ({human_size(sel_bytes)})")
        else:
            self.status_lbl.set_text(f"{total} item  •  {pane.location}")

    def open_uri(self, uri: str) -> None:
        if uri.startswith("file://"):
            path = Gio.File.new_for_uri(uri).get_path()
            if path and os.path.isfile(path):
                if path.lower().endswith(".desktop"):
                    try:
                        dapp = Gio.DesktopAppInfo.new_from_filename(path)
                        if dapp:
                            dapp.launch([], None)
                            return
                    except Exception:
                        pass
                if os.access(path, os.X_OK):
                    try:
                        info = Gio.File.new_for_path(path).query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
                        mime = info.get_content_type() or ""
                    except GLib.Error:
                        mime = ""
                    is_script = Gio.content_type_is_a(mime, "application/x-shellscript") or path.lower().endswith((".sh", ".appimage", ".run"))
                    is_bin = Gio.content_type_is_a(mime, "application/x-executable")
                    if is_script or is_bin:
                        dlg = Gtk.Dialog(title="Berkas yang Dapat Dieksekusi", transient_for=self, flags=0)
                        dlg.add_button("Jalankan", 1)
                        dlg.add_button("Jalankan di Terminal", 2)
                        if is_script:
                            dlg.add_button("Buka sebagai Teks", 3)
                        dlg.add_button("Batal", Gtk.ResponseType.CANCEL)
                        box = dlg.get_content_area()
                        box.set_border_width(12)
                        box.pack_start(Gtk.Label(label=f"Jalankan '{pathlib.Path(path).name}'?", xalign=0), False, False, 0)
                        dlg.show_all()
                        resp = dlg.run()
                        dlg.destroy()
                        if resp == 1:
                            subprocess.Popen([path], cwd=str(pathlib.Path(path).parent), start_new_session=True)
                            return
                        if resp == 2:
                            for term in ("gnome-terminal", "x-terminal-emulator", "xterm"):
                                if shutil.which(term):
                                    flag = "--" if term == "gnome-terminal" else "-e"
                                    subprocess.Popen([term, flag, path], cwd=str(pathlib.Path(path).parent), start_new_session=True)
                                    return
                            return
                        if resp != 3:
                            return
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as err:
            self.show_error(f"Gagal membuka file: {err.message}")

    def _open_with_dialog(self, entry: dict[str, Any]) -> None:
        dlg = Gtk.AppChooserDialog(parent=self, flags=0, file=Gio.File.new_for_uri(entry["uri"]))
        widget = dlg.get_widget()
        if hasattr(widget, "set_show_all"):
            widget.set_show_all(True)
        chk_default = Gtk.CheckButton(label="Jadikan aplikasi bawaan untuk tipe berkas ini")
        dlg.get_content_area().pack_start(chk_default, False, False, 4)
        chk_default.show()
        if dlg.run() == Gtk.ResponseType.OK:
            app_info = dlg.get_app_info()
            if app_info:
                if chk_default.get_active() and entry.get("mime"):
                    try:
                        app_info.set_as_default_for_type(entry["mime"])
                    except GLib.Error as err:
                        self.show_error(f"Gagal menyetel aplikasi bawaan: {err.message}")
                try:
                    gf = Gio.File.new_for_uri(entry["uri"])
                    if app_info.supports_files():
                        app_info.launch([gf], None)
                    else:
                        app_info.launch_uris([entry["uri"]], None)
                except GLib.Error as err:
                    self.show_error(f"Gagal membuka dengan {app_info.get_display_name()}: {err.message}")
        dlg.destroy()

    def _show_properties(self, entry: dict[str, Any]) -> None:
        dlg = Gtk.Dialog(title=f"Properti — {entry['name']}", transient_for=self, flags=0)
        dlg.add_button("Tutup", Gtk.ResponseType.CLOSE)
        dlg.set_default_size(400, 320)

        nb = Gtk.Notebook()
        nb.set_border_width(8)
        dlg.get_content_area().pack_start(nb, True, True, 0)

        # Tab 1: Umum
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        grid.set_border_width(12)
        size_val_lbl = Gtk.Label(
            label="Menghitung..." if entry["is_dir"] and entry.get("path") else entry["size_str"],
            xalign=0,
            selectable=True,
        )
        rows_info: list[tuple[str, str | Gtk.Widget]] = [
            ("Nama:", entry["name"]),
            ("Tipe:", entry["mime"]),
            ("Ukuran:", size_val_lbl),
            ("Lokasi:", entry["path"] or entry["uri"]),
            ("Diubah:", entry["mod_str"]),
        ]
        for r_idx, (k_txt, v_obj) in enumerate(rows_info):
            kl = Gtk.Label(xalign=0)
            kl.set_markup(f"<b>{GLib.markup_escape_text(k_txt)}</b>")
            grid.attach(kl, 0, r_idx, 1, 1)
            if isinstance(v_obj, Gtk.Widget):
                grid.attach(v_obj, 1, r_idx, 1, 1)
            else:
                vl = Gtk.Label(label=v_obj, xalign=0, wrap=True, selectable=True)
                vl.set_max_width_chars(38)
                grid.attach(vl, 1, r_idx, 1, 1)
        nb.append_page(grid, Gtk.Label(label="Umum"))

        cancel_stats = threading.Event()
        if entry["is_dir"] and entry.get("path") and os.path.isdir(entry["path"]):
            dir_path = entry["path"]

            def calc_worker() -> None:
                total_b, cnt = compute_folder_stats(dir_path, cancel_stats)
                if not cancel_stats.is_set():
                    GLib.idle_add(
                        lambda: size_val_lbl.set_text(f"{human_size(total_b)} ({cnt} item)") and False
                    )

            threading.Thread(target=calc_worker, daemon=True).start()

        # Tab 2: Izin (Permissions)
        if entry.get("path") and os.path.exists(entry["path"]):
            p_str = entry["path"]
            perm_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            perm_box.set_border_width(12)
            st_res = os.stat(p_str)
            st_mode = st_res.st_mode & 0o777
            fs_type = ""
            try:
                fs_info = Gio.File.new_for_path(p_str).query_filesystem_info("filesystem::type", None)
                fs_type = (fs_info.get_attribute_string("filesystem::type") or "").lower()
            except GLib.Error:
                pass
            is_non_unix = fs_type in ("ntfs", "fuseblk", "vfat", "exfat", "msdos")
            is_owner = (st_res.st_uid == os.geteuid()) or (os.geteuid() == 0)
            can_edit_perm = is_owner and not is_non_unix

            octal_lbl = Gtk.Label(label=f"Mode oktal: {oct(st_mode)}" + (f" ({fs_type})" if fs_type else ""), xalign=0)
            perm_box.pack_start(octal_lbl, False, False, 0)
            if is_non_unix:
                note_lbl = Gtk.Label(label="Partisi Windows (NTFS/FAT): izin Unix tidak dapat diubah di sini.", xalign=0, wrap=True)
                perm_box.pack_start(note_lbl, False, False, 0)
            elif not is_owner:
                note_lbl = Gtk.Label(label="🔒 Anda bukan pemilik berkas ini. Gunakan Administrator untuk mengubah izin.", xalign=0, wrap=True)
                perm_box.pack_start(note_lbl, False, False, 0)

            perm_grid = Gtk.Grid(column_spacing=12, row_spacing=6)
            for c_idx, hdr in enumerate(("Kelompok", "Baca (R)", "Tulis (W)", "Eksekusi (X)")):
                hl = Gtk.Label(xalign=0)
                hl.set_markup(f"<b>{hdr}</b>")
                perm_grid.attach(hl, c_idx, 0, 1, 1)

            bit_map = [
                ("Pemilik", 0o400, 0o200, 0o100),
                ("Grup", 0o040, 0o020, 0o010),
                ("Lainnya", 0o004, 0o002, 0o001),
            ]
            chk_exec_owner: Gtk.CheckButton | None = None
            chk_exec_quick: Gtk.CheckButton | None = None
            updating_perm = False

            def apply_bit(bit: int, active: bool) -> None:
                nonlocal updating_perm
                if updating_perm or not can_edit_perm:
                    return
                try:
                    cur = os.stat(p_str).st_mode & 0o777
                    nxt = (cur | bit) if active else (cur & ~bit)
                    os.chmod(p_str, nxt)
                    actual = os.stat(p_str).st_mode & 0o777
                    octal_lbl.set_text(f"Mode oktal: {oct(actual)}" + (f" ({fs_type})" if fs_type else ""))
                    updating_perm = True
                    if bit == 0o100 and chk_exec_quick is not None:
                        chk_exec_quick.set_active(bool(actual & 0o100))
                    if chk_exec_owner is not None:
                        chk_exec_owner.set_active(bool(actual & 0o100))
                    updating_perm = False
                except OSError as err:
                    self.show_error(f"Gagal mengubah izin: {err}")

            for r_idx, (grp_lbl, br, bw, bx) in enumerate(bit_map, start=1):
                perm_grid.attach(Gtk.Label(label=grp_lbl, xalign=0), 0, r_idx, 1, 1)
                for c_idx, bit in enumerate((br, bw, bx), start=1):
                    chk = Gtk.CheckButton()
                    chk.set_active(bool(st_mode & bit))
                    chk.set_sensitive(can_edit_perm)
                    chk.connect("toggled", lambda w, b=bit: apply_bit(b, w.get_active()))
                    perm_grid.attach(chk, c_idx, r_idx, 1, 1)
                    if grp_lbl == "Pemilik" and bit == 0o100:
                        chk_exec_owner = chk

            perm_box.pack_start(perm_grid, False, False, 4)
            if not entry["is_dir"]:
                chk_exec_quick = Gtk.CheckButton(label="Izinkan mengeksekusi berkas sebagai program")
                chk_exec_quick.set_active(bool(st_mode & 0o100))
                chk_exec_quick.set_sensitive(can_edit_perm)
                chk_exec_quick.connect("toggled", lambda w: apply_bit(0o100, w.get_active()))
                perm_box.pack_start(chk_exec_quick, False, False, 4)
            nb.append_page(perm_box, Gtk.Label(label="Izin"))

        dlg.show_all()
        dlg.run()
        cancel_stats.set()
        dlg.destroy()

    def show_error(self, msg: str) -> None:
        dlg = Gtk.MessageDialog(transient_for=self, flags=0, message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.OK, text=msg)
        dlg.run()
        dlg.destroy()

    def _prompt_text(self, title: str, initial: str = "") -> str | None:
        dlg = Gtk.Dialog(title=title, transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        entry = Gtk.Entry(text=initial)
        entry.set_activates_default(True)
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.get_content_area().pack_start(entry, False, False, 8)
        dlg.show_all()
        resp = dlg.run()
        val = entry.get_text().strip() if resp == Gtk.ResponseType.OK else None
        dlg.destroy()
        return val or None

    def _on_key_press(self, _w: Gtk.Widget, event: Gdk.EventKey) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        kv = Gdk.keyval_to_lower(event.keyval)
        pane = self.active_pane
        typing = bool(pane and (pane.path_edit_mode or pane.search_entry.has_focus()))

        if ctrl and kv in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Page_Down, Gdk.KEY_Page_Up):
            if len(self.tabs) > 1:
                cur = self.current_tab()
                idx = self.tabs.index(cur) if cur in self.tabs else 0
                step = -1 if (shift or kv in (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Page_Up)) else 1
                self.switch_tab(self.tabs[(idx + step) % len(self.tabs)])
            return True
        if alt and not ctrl and Gdk.KEY_1 <= kv <= Gdk.KEY_9:
            t_idx = kv - Gdk.KEY_1
            if t_idx < len(self.tabs):
                self.switch_tab(self.tabs[t_idx])
            return True
        if ctrl and kv == Gdk.KEY_t:
            self.add_tab(pane.location if pane else HOME_URI)
            return True
        if ctrl and shift and kv == Gdk.KEY_n and pane:
            self._create_folder(pane)
            return True
        if ctrl and kv == Gdk.KEY_n:
            subprocess.Popen([sys.executable, __file__], start_new_session=True)
            return True
        if ctrl and kv == Gdk.KEY_w:
            cur = self.current_tab()
            if cur:
                self.close_tab(cur)
            return True
        if ctrl and kv == Gdk.KEY_q:
            self.close()
            return True
        if ((ctrl and kv == Gdk.KEY_l) or (alt and kv == Gdk.KEY_d)) and pane:
            pane.set_path_edit_mode(True)
            return True
        if ctrl and kv == Gdk.KEY_f and pane:
            pane.search_entry.grab_focus()
            return True
        if ctrl and kv == Gdk.KEY_h and pane:
            self._toggle_hidden()
            return True
        if ctrl and kv == Gdk.KEY_d and pane and pane.location.startswith("file://"):
            toggle_bookmark(pane.location)
            self.rebuild_sidebar()
            return True
        if ctrl and kv == Gdk.KEY_r and pane:
            pane.refresh()
            return True
        if ctrl and not shift and not alt and kv in (Gdk.KEY_1, Gdk.KEY_2, Gdk.KEY_3) and pane:
            modes = {Gdk.KEY_1: "grid", Gdk.KEY_2: "details", Gdk.KEY_3: "columns"}
            pane.set_view_mode(modes[kv])
            return True
        if ctrl and kv == Gdk.KEY_a and pane and not typing:
            pane.select_all()
            return True
        if ctrl and kv in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.adjust_zoom(+1)
            return True
        if ctrl and kv in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.adjust_zoom(-1)
            return True
        if ctrl and kv in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.set_zoom_idx(DEFAULT_ZOOM_IDX)
            return True
        if kv == Gdk.KEY_BackSpace and pane and not typing:
            pane.go_back()
            return True
        if alt and kv == Gdk.KEY_Left and pane:
            pane.go_back()
            return True
        if alt and kv == Gdk.KEY_Right and pane:
            pane.go_forward()
            return True
        if alt and kv == Gdk.KEY_Up and pane:
            pane.go_up()
            return True
        if alt and kv == Gdk.KEY_Home and pane:
            pane.navigate(HOME_URI)
            return True
        if ((alt and kv == Gdk.KEY_Return) or (ctrl and kv == Gdk.KEY_i)) and pane and not typing:
            sel = pane.selected_entries()
            if len(sel) == 1:
                self._show_properties(sel[0])
            return True
        if (ctrl or shift) and kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and pane and not typing:
            sel = pane.selected_entries()
            if len(sel) == 1 and sel[0].get("is_dir"):
                self.add_tab(sel[0]["uri"])
                return True
        if kv == Gdk.KEY_F3:
            self.btn_dual.set_active(not self.btn_dual.get_active())
            return True
        if kv == Gdk.KEY_F5 and pane:
            pane.refresh()
            return True
        if kv == Gdk.KEY_space and pane and not typing:
            self.btn_preview.set_active(not self.btn_preview.get_active())
            return True
        if kv == Gdk.KEY_F2 and pane:
            sel = pane.selected_entries()
            if len(sel) == 1:
                self._rename_entry(pane, sel[0])
            elif len(sel) > 1:
                self._bulk_rename_dialog(pane, sel)
            return True
        if shift and kv == Gdk.KEY_Delete and pane and not typing:
            sel = pane.selected_entries()
            if sel:
                self._delete_permanently(pane, sel)
            return True
        if kv == Gdk.KEY_Delete and pane and not typing:
            sel = pane.selected_entries()
            if sel:
                self._trash_entries(pane, sel)
            return True
        if ctrl and kv == Gdk.KEY_z and pane and not typing:
            self.undo_last()
            return True
        if ctrl and kv == Gdk.KEY_c and pane and not typing:
            self._copy_entries(pane.selected_entries(), cut=False)
            return True
        if ctrl and kv == Gdk.KEY_x and pane and not typing:
            self._copy_entries(pane.selected_entries(), cut=True)
            return True
        if ctrl and kv == Gdk.KEY_v and pane and not typing:
            self._paste_into(pane)
            return True
        return False

    def _on_clip_selection_get(self, _w: Gtk.Widget, sel: Gtk.SelectionData, info: int, _time: int) -> None:
        if not self.clipboard_uris:
            return
        if info == 1:
            mode = "cut" if self.clipboard_cut else "copy"
            payload = (mode + "\n" + "\n".join(self.clipboard_uris)).encode("utf-8")
            sel.set(Gdk.Atom.intern("x-special/gnome-copied-files", False), 8, payload)
        elif info == 2:
            sel.set_uris(self.clipboard_uris)
        elif info == 3:
            paths = [Gio.File.new_for_uri(u).get_path() or u for u in self.clipboard_uris]
            sel.set_text("\n".join(paths), -1)

    def _on_clip_cleared(self, *_args: Any) -> bool:
        self.clipboard_uris = []
        self.clipboard_cut = False
        return False

    def _read_system_clipboard(self) -> tuple[list[str], bool]:
        if self.clipboard_uris:
            return list(self.clipboard_uris), self.clipboard_cut
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        atom = Gdk.Atom.intern("x-special/gnome-copied-files", False)
        if cb.wait_is_target_available(atom):
            data = cb.wait_for_contents(atom)
            if data:
                lines = [ln.strip() for ln in data.get_data().decode("utf-8", errors="replace").splitlines() if ln.strip()]
                if len(lines) >= 2 and lines[0] in ("copy", "cut"):
                    return lines[1:], lines[0] == "cut"
        if cb.wait_is_uris_available():
            uris = [u for u in (cb.wait_for_uris() or []) if u]
            if uris:
                return uris, False
        return [], False

    def _copy_entries(self, entries: list[dict[str, Any]], cut: bool) -> None:
        if not entries:
            return
        self.clipboard_uris = [e["uri"] for e in entries]
        self.clipboard_cut = cut
        Gtk.selection_owner_set(self._clip_holder, Gdk.SELECTION_CLIPBOARD, Gdk.CURRENT_TIME)

    def _start_progress(self, label: str, cancel_evt: threading.Event | None = None) -> None:
        self._op_cancel = cancel_evt
        self.progress_lbl.set_text(label)
        self.progress_bar.set_fraction(0.0)
        self.progress_bar_box.show_all()

    def _finish_progress(self, msg: str = "") -> None:
        self._op_cancel = None
        self.progress_bar_box.hide()
        self.refresh_all_panes()
        if msg:
            self.status_lbl.set_text(msg)

    def refresh_all_panes(self) -> None:
        for tab in self.tabs:
            tab["pane1"].refresh()
            if tab.get("pane2"):
                tab["pane2"].refresh()

    def _prompt_conflict_sync(self, src: Gio.File, dst: Gio.File) -> tuple[str, bool]:
        """Must be called from a worker thread; blocks until user picks an action on main thread."""
        evt = threading.Event()
        result: dict[str, Any] = {"action": "skip", "all": False}

        def ask_ui() -> bool:
            dlg = Gtk.Dialog(title="Konflik Berkas", transient_for=self, flags=0)
            dlg.add_button("Lewati", 1)
            dlg.add_button("Ganti Nama Otomatis", 2)
            dlg.add_button("Timpa", 3)
            dlg.add_button("Batal Semua", Gtk.ResponseType.CANCEL)
            box = dlg.get_content_area()
            box.set_spacing(8)
            box.set_border_width(12)
            name = dst.get_basename() or src.get_basename() or "berkas"
            lbl = Gtk.Label(
                label=f"Tujuan '{name}' sudah ada di lokasi target.\nPilih tindakan:",
                xalign=0,
                wrap=True,
            )
            chk = Gtk.CheckButton(label="Terapkan ke semua konflik berikutnya")
            box.pack_start(lbl, False, False, 0)
            box.pack_start(chk, False, False, 0)
            dlg.show_all()
            resp = dlg.run()
            apply_all = chk.get_active()
            dlg.destroy()
            mapping = {1: "skip", 2: "rename", 3: "overwrite"}
            result["action"] = mapping.get(resp, "cancel")
            result["all"] = apply_all
            evt.set()
            return False

        GLib.idle_add(ask_ui)
        evt.wait()
        return result["action"], result["all"]

    def run_async_transfer(self, uris: list[str], dest_uri: str, move: bool = False) -> None:
        if not uris or not dest_uri.startswith(("file://", "sftp://", "smb://", "admin://")):
            return
        cancel_evt = threading.Event()
        verb = "Memindahkan" if move else "Menyalin"
        self._start_progress(f"{verb} {len(uris)} item...", cancel_evt)

        def worker() -> None:
            dest_dir = Gio.File.new_for_uri(dest_uri)
            sticky_policy: str | None = None
            errors: list[str] = []
            total = max(1, len(uris))
            moved_pairs: list[tuple[str, str]] = []

            def resolver(s: Gio.File, d: Gio.File) -> str:
                nonlocal sticky_policy
                if sticky_policy:
                    return sticky_policy
                action, apply_all = self._prompt_conflict_sync(s, d)
                if action == "cancel":
                    cancel_evt.set()
                    return "skip"
                if apply_all:
                    sticky_policy = action
                return action

            for idx, src_uri in enumerate(uris):
                if cancel_evt.is_set():
                    break
                src = Gio.File.new_for_uri(src_uri)
                name = src.get_basename() or "salinan"
                dst = dest_dir.get_child(name)

                def on_prog(cur_name: str, _done: int, _tot: int) -> None:
                    frac = min(1.0, (idx + 0.5) / total)
                    GLib.idle_add(
                        lambda c=cur_name, f=frac: (
                            self.progress_lbl.set_text(f"{verb}: {c}"),
                            self.progress_bar.set_fraction(f),
                        )
                        and False
                    )

                try:
                    final_dst = copy_or_move_recursive(
                        src,
                        dst,
                        move=move,
                        conflict_resolver=resolver,
                        on_progress=on_prog,
                        cancel_flag=cancel_evt,
                    )
                    if move and not cancel_evt.is_set():
                        src_parent = src.get_parent()
                        if src_parent:
                            moved_pairs.append((final_dst.get_uri(), src_parent.get_uri()))
                except GLib.Error as err:
                    errors.append(f"{name}: {err.message}")
                GLib.idle_add(lambda i=idx: self.progress_bar.set_fraction((i + 1) / total) and False)

            if moved_pairs:
                self.undo_stack.append({"kind": "move", "pairs": moved_pairs})

            def done_ui() -> bool:
                if errors:
                    self.show_error("Sebagian transfer gagal:\n" + "\n".join(errors[:5]))
                self._finish_progress("Dibatalkan" if cancel_evt.is_set() else "")
                return False

            GLib.idle_add(done_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _paste_into(self, pane: FilePane) -> None:
        uris, cut = self._read_system_clipboard()
        if not uris or not pane.location.startswith(("file://", "sftp://", "smb://", "admin://")):
            return
        if cut:
            self.clipboard_uris = []
            self.clipboard_cut = False
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).clear()
        self.run_async_transfer(uris, pane.location, move=cut)

    def _create_folder(self, pane: FilePane) -> None:
        name = self._prompt_text("Folder Baru")
        if not name:
            return
        try:
            Gio.File.new_for_uri(pane.location).get_child(name).make_directory(None)
            pane.refresh()
        except GLib.Error as err:
            self.show_error(f"Gagal membuat folder: {err.message}")

    def _create_empty_file(self, pane: FilePane) -> None:
        name = self._prompt_text("Nama Berkas Baru", "catatan.txt")
        if not name:
            return
        try:
            stream = Gio.File.new_for_uri(pane.location).get_child(name).create(Gio.FileCreateFlags.NONE, None)
            stream.close(None)
            pane.refresh()
        except GLib.Error as err:
            self.show_error(f"Gagal membuat berkas: {err.message}")

    def _on_sidebar_drop(
        self, context: Gdk.DragContext, selection_data: Gtk.SelectionData, time: int, dest_uri: str
    ) -> None:
        uris = [u for u in (selection_data.get_uris() or []) if u]
        if not uris:
            Gtk.drag_finish(context, False, False, time)
            return
        if dest_uri == "trash:///":
            for u in uris:
                try:
                    Gio.File.new_for_uri(u).trash(None)
                except GLib.Error as err:
                    self.show_error(f"Gagal memindahkan ke Sampah: {err.message}")
            self.refresh_all_panes()
            Gtk.drag_finish(context, True, True, time)
            return
        move = context.get_selected_action() == Gdk.DragAction.MOVE
        self.run_async_transfer(uris, dest_uri, move=move)
        Gtk.drag_finish(context, True, move, time)

    def _bulk_rename_dialog(self, pane: FilePane, entries: list[dict[str, Any]]) -> None:
        dlg = Gtk.Dialog(title=f"Ubah Nama Massal ({len(entries)} item)", transient_for=self, flags=0)
        dlg.add_button("Batal", Gtk.ResponseType.CANCEL)
        dlg.add_button("Terapkan", Gtk.ResponseType.OK)
        dlg.set_default_size(460, 360)

        box = dlg.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)

        grid = Gtk.Grid(column_spacing=8, row_spacing=6)
        e_find = Gtk.Entry()
        e_rep = Gtk.Entry()
        e_pre = Gtk.Entry()
        e_suf = Gtk.Entry()
        chk_num = Gtk.CheckButton(label="Tambahkan nomor urut (_01, _02, ...)")

        for row_i, (lbl_t, wid) in enumerate((
            ("Cari teks:", e_find),
            ("Ganti dengan:", e_rep),
            ("Awalan:", e_pre),
            ("Akhiran:", e_suf),
        )):
            grid.attach(Gtk.Label(label=lbl_t, xalign=0), 0, row_i, 1, 1)
            wid.set_hexpand(True)
            grid.attach(wid, 1, row_i, 1, 1)
        box.pack_start(grid, False, False, 0)
        box.pack_start(chk_num, False, False, 0)

        prev_lbl = Gtk.Label(xalign=0, yalign=0)
        sw = Gtk.ScrolledWindow()
        sw.set_min_content_height(150)
        sw.add(prev_lbl)
        box.pack_start(sw, True, True, 0)

        orig_names = [e["raw_name"] for e in entries]

        def refresh_prev(*_args: Any) -> None:
            new_names = compute_bulk_rename_names(
                orig_names,
                find_txt=e_find.get_text(),
                replace_txt=e_rep.get_text(),
                prefix=e_pre.get_text(),
                suffix=e_suf.get_text(),
                numbering=chk_num.get_active(),
            )
            lines = [f"{o}  →  {n}" for o, n in list(zip(orig_names, new_names))[:30]]
            prev_lbl.set_text("\n".join(lines))

        for w in (e_find, e_rep, e_pre, e_suf):
            w.connect("changed", refresh_prev)
        chk_num.connect("toggled", refresh_prev)
        refresh_prev()

        dlg.show_all()
        resp = dlg.run()
        new_names = compute_bulk_rename_names(
            orig_names,
            find_txt=e_find.get_text(),
            replace_txt=e_rep.get_text(),
            prefix=e_pre.get_text(),
            suffix=e_suf.get_text(),
            numbering=chk_num.get_active(),
        )
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        for ent, new_n in zip(entries, new_names):
            if new_n and new_n != ent["raw_name"]:
                try:
                    Gio.File.new_for_uri(ent["uri"]).set_display_name(new_n, None)
                except GLib.Error as err:
                    self.show_error(f"Gagal mengubah '{ent['name']}': {err.message}")
        pane.refresh()

    def _rename_entry(self, pane: FilePane, entry: dict[str, Any]) -> None:
        new_name = self._prompt_text("Ubah Nama", entry["name"])
        if not new_name or new_name == entry["name"]:
            return
        try:
            new_gf = Gio.File.new_for_uri(entry["uri"]).set_display_name(new_name, None)
            self.undo_stack.append({"kind": "rename", "uri": new_gf.get_uri(), "old_name": entry["name"]})
            pane.refresh()
        except GLib.Error as err:
            self.show_error(f"Gagal mengubah nama: {err.message}")

    def _create_symlink(self, pane: FilePane, entry: dict[str, Any]) -> None:
        src_path = entry.get("path")
        if not src_path:
            return
        dst_gf = unique_dest_file(Gio.File.new_for_uri(pane.location).get_child(f"Tautan ke {entry['name']}"))
        dst_path = dst_gf.get_path()
        if not dst_path:
            return
        try:
            os.symlink(src_path, dst_path)
            pane.refresh()
        except OSError as err:
            self.show_error(f"Gagal membuat tautan: {err}")

    def undo_last(self) -> None:
        if not self.undo_stack:
            self.status_lbl.set_text("Tidak ada aksi yang bisa diurungkan")
            return
        act = self.undo_stack.pop()
        kind = act["kind"]
        if kind == "rename":
            try:
                Gio.File.new_for_uri(act["uri"]).set_display_name(act["old_name"], None)
            except GLib.Error as err:
                self.show_error(f"Gagal mengurungkan ubah nama: {err.message}")
            self.refresh_all_panes()
        elif kind == "move":
            for dst_uri, orig_parent_uri in act["pairs"]:
                src = Gio.File.new_for_uri(dst_uri)
                parent = Gio.File.new_for_uri(orig_parent_uri)
                dst = parent.get_child(src.get_basename() or "item")
                try:
                    copy_or_move_recursive(src, dst, move=True)
                except GLib.Error as err:
                    self.show_error(f"Gagal mengurungkan pemindahan: {err.message}")
            self.refresh_all_panes()
        elif kind == "trash":
            trash_entries = list_directory_entries("trash:///", show_hidden=True)
            by_orig: dict[str, list[str]] = {}
            for te in trash_entries:
                gf = Gio.File.new_for_uri(te["uri"])
                try:
                    info = gf.query_info("trash::orig-path", Gio.FileQueryInfoFlags.NONE, None)
                    op = info.get_attribute_byte_string("trash::orig-path")
                    if op:
                        by_orig.setdefault(op, []).append(te["uri"])
                except GLib.Error:
                    pass
            for op in act["orig_paths"]:
                uris = by_orig.get(op)
                if uris:
                    try:
                        restore_from_trash(uris[-1])
                    except GLib.Error as err:
                        self.show_error(f"Gagal memulihkan: {err.message}")
            self.refresh_all_panes()

    def _duplicate_entry(self, pane: FilePane, entry: dict[str, Any]) -> None:
        src = Gio.File.new_for_uri(entry["uri"])
        parent = src.get_parent()
        if not parent:
            return
        raw_name = entry.get("raw_name") or entry["name"]
        stem = pathlib.Path(raw_name).stem if not entry["is_dir"] else raw_name
        suffix = pathlib.Path(raw_name).suffix if not entry["is_dir"] else ""
        dst = unique_dest_file(parent.get_child(f"{stem} (salinan){suffix}"))
        cancel_evt = threading.Event()
        self._start_progress(f"Menduplikat {entry['name']}...", cancel_evt)

        def worker() -> None:
            err_msg = ""
            try:
                copy_or_move_recursive(src, dst, move=False, cancel_flag=cancel_evt)
            except GLib.Error as err:
                err_msg = err.message

            def done_ui() -> bool:
                if err_msg:
                    self.show_error(f"Gagal menduplikat: {err_msg}")
                self._finish_progress()
                return False

            GLib.idle_add(done_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _trash_entries(self, pane: FilePane, entries: list[dict[str, Any]]) -> None:
        if pane.location == "trash:///":
            self._delete_permanently(pane, entries)
            return
        trashed_paths: list[str] = []
        for ent in entries:
            try:
                Gio.File.new_for_uri(ent["uri"]).trash(None)
                if ent.get("path"):
                    trashed_paths.append(ent["path"])
            except GLib.Error as err:
                self.show_error(f"Gagal memindahkan ke Sampah: {err.message}")
        if trashed_paths:
            self.undo_stack.append({"kind": "trash", "orig_paths": trashed_paths})
        pane.refresh()

    def _delete_permanently(self, pane: FilePane, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        msg = (
            f"Hapus permanen '{entries[0]['name']}'? Tindakan ini tidak bisa dibatalkan."
            if len(entries) == 1
            else f"Hapus permanen {len(entries)} item terpilih? Tindakan ini tidak bisa dibatalkan."
        )
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=msg,
        )
        resp = dlg.run()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        for ent in entries:
            try:
                delete_recursive(Gio.File.new_for_uri(ent["uri"]))
            except GLib.Error as err:
                self.show_error(f"Gagal menghapus permanen: {err.message}")
        pane.refresh()

    def _restore_entries(self, pane: FilePane, entries: list[dict[str, Any]]) -> None:
        for ent in entries:
            try:
                restore_from_trash(ent["uri"])
            except GLib.Error as err:
                self.show_error(f"Gagal memulihkan '{ent['name']}': {err.message}")
        pane.refresh()

    def _empty_trash(self) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text="Kosongkan seluruh isi Sampah secara permanen?",
        )
        resp = dlg.run()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        try:
            empty_trash()
        except GLib.Error as err:
            self.show_error(f"Gagal mengosongkan Sampah: {err.message}")
        self.refresh_all_panes()

    def _compress_entries(self, pane: FilePane, entries: list[dict[str, Any]]) -> None:
        paths = [e["path"] for e in entries if e.get("path")]
        if not paths:
            return
        parent = pathlib.Path(paths[0]).parent
        out_name = self._prompt_text("Nama Arsip (.zip)", f"{pathlib.Path(paths[0]).stem}.zip")
        if not out_name:
            return
        if not out_name.lower().endswith(".zip"):
            out_name += ".zip"
        out_zip = str(parent / out_name)
        self._start_progress(f"Mengompres ke {out_name}...")
        self.progress_bar.pulse()

        def worker() -> None:
            err_msg = ""
            try:
                compress_to_zip(paths, out_zip)
            except Exception as err:
                err_msg = str(err)

            def done_ui() -> bool:
                if err_msg:
                    self.show_error(f"Gagal mengompres: {err_msg}")
                self._finish_progress()
                return False

            GLib.idle_add(done_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _extract_entry(self, pane: FilePane, entry: dict[str, Any], to_subfolder: bool = False) -> None:
        src_path = entry.get("path")
        if not src_path:
            return
        parent = pathlib.Path(src_path).parent
        if to_subfolder:
            stem = pathlib.Path(src_path).name
            for ext in ARCHIVE_EXTS:
                if stem.lower().endswith(ext):
                    stem = stem[: -len(ext)]
                    break
            dest_dir = str(parent / stem)
        else:
            dest_dir = str(parent)
        self._start_progress(f"Mengekstrak {entry['name']}...")
        self.progress_bar.pulse()

        def worker() -> None:
            err_msg = ""
            try:
                extract_archive(src_path, dest_dir)
            except Exception as err:
                err_msg = str(err)

            def done_ui() -> bool:
                if err_msg:
                    self.show_error(f"Gagal mengekstrak: {err_msg}")
                self._finish_progress()
                return False

            GLib.idle_add(done_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _set_tag(self, pane: FilePane, entries: list[dict[str, Any]], tag_name: str) -> None:
        tags = load_tags()
        for ent in entries:
            if tag_name:
                tags[ent["uri"]] = tag_name
            else:
                tags.pop(ent["uri"], None)
        save_tags(tags)
        pane.refresh()

    def _open_terminal(self, path_str: str | None) -> None:
        cwd = path_str if path_str and os.path.isdir(path_str) else str(pathlib.Path.home())
        if shutil.which("gnome-terminal"):
            subprocess.Popen(["gnome-terminal", "--window", f"--working-directory={cwd}"], cwd=cwd, start_new_session=True)
            return
        for term in ("x-terminal-emulator", "xterm"):
            if shutil.which(term):
                subprocess.Popen([term], cwd=cwd, start_new_session=True)
                return

    def _open_as_admin(self, _pane: FilePane, path_str: str | None) -> None:
        if not shutil.which("pkexec"):
            self.show_error("pkexec tidak tersedia di sistem ini.")
            return
        target = path_str if path_str and os.path.isdir(path_str) else "/"
        disp = os.environ.get("DISPLAY", ":0")
        xauth = os.environ.get("XAUTHORITY", str(pathlib.Path.home() / ".Xauthority"))
        subprocess.Popen(
            ["pkexec", "env", f"DISPLAY={disp}", f"XAUTHORITY={xauth}", sys.executable, os.path.abspath(__file__), target],
            start_new_session=True,
        )

    def show_context_menu(self, pane: FilePane, entries: list[dict[str, Any]], event: Gdk.EventButton) -> None:
        menu = Gtk.Menu()

        def add_item(label: str, cb: Any) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        if pane.location == "trash:///":
            if entries:
                add_item("Pulihkan ke Lokasi Asli", lambda: self._restore_entries(pane, entries))
                add_item("Hapus Permanen (Shift+Del)", lambda: self._delete_permanently(pane, entries))
                menu.append(Gtk.SeparatorMenuItem())
            add_item("Kosongkan Sampah", lambda: self._empty_trash())
            add_item("Segarkan (F5)", lambda: pane.refresh())
            menu.show_all()
            menu.popup_at_pointer(event)
            return

        if len(entries) == 1:
            ent = entries[0]
            add_item("Buka", lambda: pane._activate_entry(ent))
            if not ent["is_dir"]:
                add_item("Buka dengan Aplikasi Lain...", lambda: self._open_with_dialog(ent))
                if ent.get("path") and ent["name"].lower().endswith(ARCHIVE_EXTS):
                    add_item("Ekstrak di Sini", lambda: self._extract_entry(pane, ent, to_subfolder=False))
                    add_item("Ekstrak ke Folder...", lambda: self._extract_entry(pane, ent, to_subfolder=True))
            else:
                add_item("Buka di Tab Baru", lambda: self.add_tab(ent["uri"]))
                add_item("Buka di Terminal", lambda: self._open_terminal(ent["path"]))
                if ent.get("path"):
                    add_item("Buka sebagai Administrator", lambda: self._open_as_admin(pane, ent["path"]))
                add_item("Sematkan / Lepas di Sidebar", lambda: (toggle_bookmark(ent["uri"], ent["name"]), self.rebuild_sidebar()))
            menu.append(Gtk.SeparatorMenuItem())
            add_item("Ubah Nama (F2)", lambda: self._rename_entry(pane, ent))
            add_item("Duplikat", lambda: self._duplicate_entry(pane, ent))
            if ent.get("path"):
                add_item("Buat Tautan (Symlink)", lambda: self._create_symlink(pane, ent))
            add_item("Salin Path", lambda: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(ent["path"] or ent["uri"], -1))

        if entries:
            if len(entries) > 1:
                add_item(f"Ubah Nama Massal ({len(entries)} item) (F2)", lambda: self._bulk_rename_dialog(pane, entries))
            add_item("Potong (Ctrl+X)", lambda: self._copy_entries(entries, cut=True))
            add_item("Salin (Ctrl+C)", lambda: self._copy_entries(entries, cut=False))
            cur_tab = self.current_tab()
            if cur_tab and cur_tab.get("pane2"):
                other_pane = cur_tab["pane2"] if pane == cur_tab["pane1"] else cur_tab["pane1"]
                if other_pane.location.startswith(("file://", "sftp://", "smb://")):
                    uris = [e["uri"] for e in entries]
                    add_item("Salin ke Panel Sebelah", lambda: self.run_async_transfer(uris, other_pane.location, move=False))
                    add_item("Pindah ke Panel Sebelah", lambda: self.run_async_transfer(uris, other_pane.location, move=True))
            add_item("Kompres ke ZIP...", lambda: self._compress_entries(pane, entries))
            add_item("Buang ke Sampah (Del)", lambda: self._trash_entries(pane, entries))
            add_item("Hapus Permanen (Shift+Del)", lambda: self._delete_permanently(pane, entries))

            tag_item = Gtk.MenuItem(label="Beri Tag Warna")
            tag_sub = Gtk.Menu()
            for tname in TAG_COLORS:
                ti = Gtk.MenuItem(label=tname)
                ti.connect("activate", lambda _w, tn=tname: self._set_tag(pane, entries, tn))
                tag_sub.append(ti)
            clear_ti = Gtk.MenuItem(label="Hapus Tag")
            clear_ti.connect("activate", lambda *_: self._set_tag(pane, entries, ""))
            tag_sub.append(clear_ti)
            tag_item.set_submenu(tag_sub)
            menu.append(tag_item)
            if len(entries) == 1:
                menu.append(Gtk.SeparatorMenuItem())
                add_item("Properti (Alt+Enter)", lambda: self._show_properties(entries[0]))
        else:
            # Empty space right-click (like Nemo)
            if pane.location not in (HOME_URI, "trash:///") and not pane.location.startswith(TAG_PREFIX):
                add_item("Folder Baru (Ctrl+Shift+N)", lambda: self._create_folder(pane))
                add_item("Berkas Kosong Baru", lambda: self._create_empty_file(pane))
                if self._read_system_clipboard()[0]:
                    add_item("Tempel di Sini (Ctrl+V)", lambda: self._paste_into(pane))
                menu.append(Gtk.SeparatorMenuItem())
                add_item("Pilih Semua (Ctrl+A)", lambda: pane.select_all())
                local_p = Gio.File.new_for_uri(pane.location).get_path()
                add_item("Buka di Terminal", lambda: self._open_terminal(local_p))
                if local_p:
                    add_item("Buka sebagai Administrator", lambda: self._open_as_admin(pane, local_p))
            sort_mi = Gtk.MenuItem(label="Urutkan Berdasarkan")
            sort_sub = Gtk.Menu()
            for lbl_s, skey in (("Nama", "name"), ("Ukuran", "size"), ("Tipe", "mime"), ("Tanggal Diubah", "mtime")):
                si = Gtk.MenuItem(label=lbl_s)
                si.connect("activate", lambda _w, k=skey: pane.set_sort(k))
                sort_sub.append(si)
            sort_mi.set_submenu(sort_sub)
            menu.append(sort_mi)
            add_item("Tampilkan Berkas Tersembunyi (Ctrl+H)", lambda: self._toggle_hidden())
            add_item("Segarkan (F5)", lambda: pane.refresh())

        menu.show_all()
        menu.popup_at_pointer(event)


FILE_MANAGER1_XML = """
<node>
  <interface name="org.freedesktop.FileManager1">
    <method name="ShowFolders">
      <arg type="as" name="URIs" direction="in"/>
      <arg type="s" name="StartupId" direction="in"/>
    </method>
    <method name="ShowItems">
      <arg type="as" name="URIs" direction="in"/>
      <arg type="s" name="StartupId" direction="in"/>
    </method>
    <method name="ShowItemProperties">
      <arg type="as" name="URIs" direction="in"/>
      <arg type="s" name="StartupId" direction="in"/>
    </method>
  </interface>
</node>
"""


def register_file_manager_dbus(win: FlowMintFilesWindow) -> int:
    node_info = Gio.DBusNodeInfo.new_for_xml(FILE_MANAGER1_XML)
    iface_info = node_info.lookup_interface("org.freedesktop.FileManager1")

    def on_method(_conn: Gio.DBusConnection, _sender: str, _obj_path: str, _iface: str, method: str, params: GLib.Variant, inv: Gio.DBusMethodInvocation) -> None:
        uris, _startup_id = params.unpack()
        if method == "ShowFolders":
            for u in uris:
                win.add_tab(u)
            win.present()
        elif method == "ShowItems":
            for u in uris:
                parent = Gio.File.new_for_uri(u).get_parent()
                win.add_tab(parent.get_uri() if parent else u)
            win.present()
        elif method == "ShowItemProperties" and uris:
            gf = Gio.File.new_for_uri(uris[0])
            try:
                info = gf.query_info(
                    "standard::name,standard::display-name,standard::type,standard::size,standard::icon,standard::content-type,time::modified",
                    Gio.FileQueryInfoFlags.NONE,
                    None,
                )
                win._show_properties(_info_to_entry(gf, info, load_tags()))
            except GLib.Error:
                pass
            win.present()
        inv.return_value(None)

    def on_bus_acquired(conn: Gio.DBusConnection, _name: str) -> None:
        conn.register_object("/org/freedesktop/FileManager1", iface_info, on_method, None, None)

    return Gio.bus_own_name(
        Gio.BusType.SESSION,
        "org.freedesktop.FileManager1",
        Gio.BusNameOwnerFlags.NONE,
        on_bus_acquired,
        None,
        None,
    )


def main(argv: list[str] | None = None) -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    args = sys.argv[1:] if argv is None else argv
    initial = HOME_URI
    if args:
        target = os.path.expanduser(args[0])
        if os.path.exists(target):
            initial = Gio.File.new_for_path(os.path.abspath(target)).get_uri()
        elif "://" in args[0]:
            initial = args[0]
    win = FlowMintFilesWindow(initial)
    dbus_owner_id = register_file_manager_dbus(win)
    win.connect("destroy", Gtk.main_quit)
    Gtk.main()
    if dbus_owner_id:
        Gio.bus_unown_name(dbus_owner_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
