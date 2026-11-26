#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint Files — Modern GTK3 File Manager combining files-community/Files UX with GIO/GVfs Linux backend."""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

APP_TITLE = "FlowMint Files"
HOME_URI = "__flowmint_home__"
TAG_PREFIX = "__flowmint_tag__:"
BOOKMARKS_FILE = pathlib.Path.home() / ".config/gtk-3.0/bookmarks"
TAGS_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/files-tags.json"

TAG_COLORS: dict[str, tuple[str, str]] = {
    "Penting": ("#E2231A", "Penting"),
    "Kerja": ("#3B82F6", "Kerja"),
    "Pribadi": ("#10B981", "Pribadi"),
    "Arsip": ("#F59E0B", "Arsip"),
    "Proyek": ("#A855F7", "Proyek"),
}

CSS = b"""
window.fm-files-win {
    background-color: #111114;
    color: #F2F2F5;
}
.fm-tabbar {
    background-color: #0B0B0D;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    padding: 4px 8px 0 8px;
}
.fm-tab {
    background-color: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom: none;
    border-radius: 8px 8px 0 0;
    padding: 4px 10px;
    color: #A0A0AA;
}
.fm-tab-active {
    background-color: #18181C;
    border-color: rgba(255, 255, 255, 0.14);
    border-top: 2px solid #E2231A;
    color: #FFFFFF;
    font-weight: bold;
}
.fm-toolbar {
    background-color: #18181C;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    padding: 6px 10px;
}
.fm-crumb-box {
    background-color: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 8px;
    padding: 2px 6px;
}
.fm-crumb-btn {
    background: transparent;
    border: none;
    padding: 2px 6px;
    border-radius: 5px;
    color: #E4E4EA;
}
.fm-crumb-btn:hover {
    background-color: rgba(226, 35, 26, 0.22);
    color: #FFFFFF;
}
.fm-sidebar {
    background-color: #141417;
    border-right: 1px solid rgba(255, 255, 255, 0.08);
    padding: 8px 6px;
}
.fm-side-heading {
    color: #8A8A94;
    font-size: 10px;
    font-weight: bold;
    padding: 8px 8px 4px 8px;
}
.fm-side-btn {
    background: transparent;
    border: none;
    border-radius: 7px;
    padding: 5px 8px;
    color: #E4E4EA;
}
.fm-side-btn:hover {
    background-color: rgba(255, 255, 255, 0.07);
}
.fm-side-btn-active {
    background-color: rgba(226, 35, 26, 0.22);
    border-left: 3px solid #E2231A;
    color: #FFFFFF;
    font-weight: bold;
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
    padding: 4px 12px;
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
    padding: 4px 12px;
    font-size: 11px;
    color: #A0A0AA;
}
.fm-miller-col {
    border-right: 1px solid rgba(255, 255, 255, 0.08);
}
progressbar.fm-drive-bar trough {
    min-height: 6px;
    border-radius: 3px;
    background-color: rgba(255, 255, 255, 0.12);
}
progressbar.fm-drive-bar progress {
    min-height: 6px;
    border-radius: 3px;
    background-color: #E2231A;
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


def get_git_summary(path_str: str | None) -> str | None:
    """Return short branch + dirty count if path_str is inside a Git worktree."""
    if not path_str or not os.path.isdir(path_str):
        return None
    try:
        top = subprocess.run(
            ["git", "-C", path_str, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=0.8, check=False,
        )
        if top.returncode != 0:
            return None
        branch = top.stdout.strip()
        st = subprocess.run(
            ["git", "-C", path_str, "status", "--porcelain"],
            capture_output=True, text=True, timeout=0.8, check=False,
        )
        dirty = len([ln for ln in st.stdout.splitlines() if ln.strip()])
        return f"Git: {branch}  •  {dirty} perubahan" if dirty else f"Git: {branch}  •  bersih"
    except Exception:
        return None


def list_drives() -> list[dict[str, Any]]:
    """Collect root filesystem and mounted GVfs volumes."""
    drives: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def add_mount(name: str, path: str | None, uri: str, icon_name: str, can_unmount: bool, mount_obj: Any = None) -> None:
        if path and path in seen_paths:
            return
        if path:
            seen_paths.add(path)
        total, used, free = 0, 0, 0
        if path and os.path.exists(path):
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
            "can_unmount": can_unmount,
            "mount": mount_obj,
        })

    add_mount("Sistem (/)", "/", "file:///", "drive-harddisk", False)
    mon = Gio.VolumeMonitor.get()
    for m in mon.get_mounts():
        root = m.get_root()
        add_mount(
            m.get_name(),
            root.get_path(),
            root.get_uri(),
            "drive-removable-media" if m.can_unmount() else "drive-harddisk",
            m.can_unmount(),
            m,
        )
    return drives


def list_directory_entries(
    location: str,
    *,
    show_hidden: bool = False,
    query: str = "",
    tags_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """List entries for a file:// URI, trash:// URI, or __flowmint_tag__:<tag>."""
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
        entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))
        return entries

    gf = Gio.File.new_for_uri(location) if "://" in location else Gio.File.new_for_path(location)
    attrs = (
        "standard::name,standard::display-name,standard::type,standard::size,"
        "standard::icon,standard::content-type,standard::is-hidden,time::modified"
    )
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
    entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))
    return entries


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
    }


def _pixbuf_for_entry(entry: dict[str, Any], size: int) -> GdkPixbuf.Pixbuf | None:
    path = entry.get("path")
    mime = entry.get("mime", "")
    if path and mime.startswith("image/") and size >= 32 and os.path.getsize(path) < 8 * 1024 * 1024:
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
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


class FilePane(Gtk.Box):
    """Single independent navigation pane (Home, Grid, Details/List, or Miller Columns)."""

    def __init__(self, app: "FlowMintFilesWindow", initial_uri: str = HOME_URI) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app = app
        self.location = initial_uri
        self.history: list[str] = [initial_uri]
        self.hist_idx = 0
        self.view_mode = "grid"  # grid | details | columns
        self.show_hidden = False
        self.search_query = ""
        self.entries: list[dict[str, Any]] = []
        self.path_edit_mode = False

        # Toolbar: nav + breadcrumb/entry + search + view buttons
        tb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tb.get_style_context().add_class("fm-toolbar")
        self.pack_start(tb, False, False, 0)

        self.btn_back = self._icon_btn("go-previous-symbolic", "Kembali (Alt+Left)", lambda *_: self.go_back())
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
        self.addr_stack.add_named(self.addr_entry, "entry")
        tb.pack_start(self.addr_stack, True, True, 0)

        btn_edit_path = self._icon_btn("document-edit-symbolic", "Ketik alamat path (Ctrl+L)", lambda *_: self.set_path_edit_mode(True))
        tb.pack_start(btn_edit_path, False, False, 0)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Cari di folder...")
        self.search_entry.set_width_chars(16)
        self.search_entry.connect("search-changed", self._on_search_changed)
        tb.pack_start(self.search_entry, False, False, 0)

        for mode, icon, tip in (
            ("grid", "view-grid-symbolic", "Tampilan Kisi (Grid)"),
            ("details", "view-list-symbolic", "Tampilan Detail (List)"),
            ("columns", "view-column-symbolic", "Tampilan Kolom (Miller Columns)"),
        ):
            b = self._icon_btn(icon, tip, lambda _w, m=mode: self.set_view_mode(m))
            tb.pack_start(b, False, False, 0)

        # Git context bar (shown only inside git repos)
        self.git_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.git_bar.get_style_context().add_class("fm-gitbar")
        self.git_lbl = Gtk.Label(xalign=0)
        self.git_bar.pack_start(self.git_lbl, True, True, 0)
        self.pack_start(self.git_bar, False, False, 0)

        # Content stack: Home dashboard | Grid | Details | Miller Columns
        self.content_stack = Gtk.Stack()
        self.pack_start(self.content_stack, True, True, 0)

        self.home_scroll = Gtk.ScrolledWindow()
        self.home_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.home_box.set_border_width(16)
        self.home_scroll.add(self.home_box)
        self.content_stack.add_named(self.home_scroll, "home")

        # Grid View
        self.grid_store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, object)
        self.grid_view = Gtk.IconView(model=self.grid_store)
        self.grid_view.set_pixbuf_column(0)
        self.grid_view.set_text_column(1)
        self.grid_view.set_item_width(104)
        self.grid_view.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self.grid_view.connect("item-activated", self._on_grid_activated)
        self.grid_view.connect("selection-changed", self._on_selection_changed)
        self.grid_view.connect("button-press-event", self._on_view_button_press)
        grid_scroll = Gtk.ScrolledWindow()
        grid_scroll.add(self.grid_view)
        self.content_stack.add_named(grid_scroll, "grid")

        # Details / List View
        self.list_store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, str, str, str, object)
        self.list_view = Gtk.TreeView(model=self.list_store)
        self.list_view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.list_view.connect("row-activated", self._on_list_activated)
        self.list_view.get_selection().connect("changed", self._on_selection_changed)
        self.list_view.connect("button-press-event", self._on_view_button_press)

        col_name = Gtk.TreeViewColumn("Nama")
        r_pix = Gtk.CellRendererPixbuf()
        r_txt = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        col_name.pack_start(r_pix, False)
        col_name.pack_start(r_txt, True)
        col_name.add_attribute(r_pix, "pixbuf", 0)
        col_name.add_attribute(r_txt, "text", 1)
        col_name.set_expand(True)
        col_name.set_resizable(True)
        self.list_view.append_column(col_name)

        for idx, title, w in ((2, "Diubah", 130), (3, "Tipe", 150), (4, "Ukuran", 90)):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
            col.set_min_width(w)
            col.set_resizable(True)
            self.list_view.append_column(col)

        list_scroll = Gtk.ScrolledWindow()
        list_scroll.add(self.list_view)
        self.content_stack.add_named(list_scroll, "details")

        # Miller Columns View
        self.columns_scroll = Gtk.ScrolledWindow()
        self.columns_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.columns_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.columns_scroll.add(self.columns_box)
        self.content_stack.add_named(self.columns_scroll, "columns")

        self.navigate(initial_uri, record=False)

    def _icon_btn(self, icon_name: str, tip: str, cb: Any) -> Gtk.Button:
        b = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
        b.set_tooltip_text(tip)
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.connect("clicked", cb)
        return b

    def title_label(self) -> str:
        if self.location == HOME_URI:
            return "Beranda"
        if self.location == "trash:///":
            return "Sampah"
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
        if raw.startswith(("file://", "trash://", TAG_PREFIX)) or raw == HOME_URI:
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
        self.refresh()

    def navigate(self, uri: str, record: bool = True) -> None:
        self.app.active_pane = self
        if uri not in (HOME_URI,) and "://" not in uri and not uri.startswith(TAG_PREFIX):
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
            self.hist_idx -= 1
            self.navigate(self.history[self.hist_idx], record=False)

    def go_forward(self) -> None:
        if self.hist_idx + 1 < len(self.history):
            self.hist_idx += 1
            self.navigate(self.history[self.hist_idx], record=False)

    def go_up(self) -> None:
        if self.location in (HOME_URI, "trash:///") or self.location.startswith(TAG_PREFIX):
            self.navigate(HOME_URI)
            return
        gf = Gio.File.new_for_uri(self.location)
        parent = gf.get_parent()
        if parent:
            self.navigate(parent.get_uri())
        else:
            self.navigate(HOME_URI)

    def refresh(self) -> None:
        self.btn_back.set_sensitive(self.hist_idx > 0)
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
            self.entries = []
            self._build_home()
            self.content_stack.set_visible_child_name("home")
            self.app.update_status(self, [])
            return

        try:
            self.entries = list_directory_entries(
                self.location,
                show_hidden=self.show_hidden,
                query=self.search_query,
            )
        except GLib.Error as err:
            self.entries = []
            self.app.show_error(f"Tidak dapat membuka lokasi: {err.message}")

        if self.view_mode == "grid":
            self._populate_grid()
            self.content_stack.set_visible_child_name("grid")
        elif self.view_mode == "details":
            self._populate_details()
            self.content_stack.set_visible_child_name("details")
        else:
            self._populate_columns()
            self.content_stack.set_visible_child_name("columns")

        self.app.update_status(self, [])

    def _rebuild_breadcrumbs(self) -> None:
        for child in self.crumb_box.get_children():
            self.crumb_box.remove(child)

        def add_crumb(label: str, target_uri: str) -> None:
            b = Gtk.Button(label=label)
            b.get_style_context().add_class("fm-crumb-btn")
            b.connect("clicked", lambda *_: self.navigate(target_uri))
            self.crumb_box.pack_start(b, False, False, 0)

        add_crumb("Beranda", HOME_URI)
        if self.location == HOME_URI:
            self.crumb_box.show_all()
            return
        if self.location == "trash:///":
            self.crumb_box.pack_start(Gtk.Label(label="›"), False, False, 0)
            add_crumb("Sampah", "trash:///")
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
                    label = "Sistem (/)" if part == "/" else part
                    add_crumb(label, Gio.File.new_for_path(acc).get_uri())
            else:
                self.crumb_box.pack_start(Gtk.Label(label="›"), False, False, 0)
                add_crumb(self.location, self.location)
        self.crumb_box.show_all()

    def _build_home(self) -> None:
        for c in self.home_box.get_children():
            self.home_box.remove(c)

        # Quick Access folders
        hdr1 = Gtk.Label(label="Akses Cepat", xalign=0)
        hdr1.set_markup("<b>Akses Cepat</b>")
        self.home_box.pack_start(hdr1, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(4)
        flow.set_column_spacing(10)
        flow.set_row_spacing(10)
        home = pathlib.Path.home()
        quick_folders = [
            ("Desktop", home / "Desktop", "user-desktop"),
            ("Documents", home / "Documents", "folder-documents"),
            ("Downloads", home / "Downloads", "folder-download"),
            ("Pictures", home / "Pictures", "folder-pictures"),
            ("Music", home / "Music", "folder-music"),
            ("Videos", home / "Videos", "folder-videos"),
        ]
        for label, p, icon_name in quick_folders:
            if not p.exists():
                continue
            card = Gtk.Button()
            card.get_style_context().add_class("fm-card")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.DND), False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t = Gtk.Label(label=label, xalign=0)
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

        # Drives & Disk Capacity Cards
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
            lbl = Gtk.Label(xalign=0)
            lbl.set_markup(f"<b>{GLib.markup_escape_text(drv['name'])}</b>")
            col.pack_start(lbl, False, False, 0)
            pbar = Gtk.ProgressBar()
            pbar.get_style_context().add_class("fm-drive-bar")
            frac = (drv["used"] / drv["total"]) if drv["total"] > 0 else 0.0
            pbar.set_fraction(max(0.0, min(1.0, frac)))
            col.pack_start(pbar, False, False, 0)
            info_txt = f"{human_size(drv['free'])} bebas dari {human_size(drv['total'])}" if drv["total"] > 0 else "Terpasang"
            sub = Gtk.Label(label=info_txt, xalign=0)
            sub.set_opacity(0.75)
            col.pack_start(sub, False, False, 0)
            box.pack_start(col, True, True, 0)
            card.add(box)
            card.connect("clicked", lambda _w, u=drv["uri"]: self.navigate(u))
            dflow.add(card)
        self.home_box.pack_start(dflow, False, False, 0)
        self.home_box.show_all()

    def _populate_grid(self) -> None:
        self.grid_store.clear()
        for entry in self.entries:
            pix = _pixbuf_for_entry(entry, 48)
            label = f"● {entry['name']}" if entry["tag"] else entry["name"]
            self.grid_store.append([pix, label, entry])

    def _populate_details(self) -> None:
        self.list_store.clear()
        for entry in self.entries:
            pix = _pixbuf_for_entry(entry, 20)
            label = f"[{entry['tag']}] {entry['name']}" if entry["tag"] else entry["name"]
            self.list_store.append([pix, label, entry["mod_str"], entry["mime"], entry["size_str"], entry])

    def _populate_columns(self) -> None:
        for c in self.columns_box.get_children():
            self.columns_box.remove(c)

        path = Gio.File.new_for_uri(self.location).get_path()
        if not path:
            self._populate_details()
            self.content_stack.set_visible_child_name("details")
            return

        # Build up to the last 4 directory levels as Miller Columns
        parts = pathlib.Path(path).parts
        chain: list[str] = []
        acc = ""
        for idx, part in enumerate(parts):
            acc = "/" if idx == 0 and part == "/" else os.path.join(acc, part)
            chain.append(acc)
        chain = chain[-4:]

        for col_path in chain:
            col_uri = Gio.File.new_for_path(col_path).get_uri()
            try:
                col_entries = list_directory_entries(col_uri, show_hidden=self.show_hidden, query="")
            except GLib.Error:
                col_entries = []
            sw = Gtk.ScrolledWindow()
            sw.set_size_request(220, -1)
            sw.get_style_context().add_class("fm-miller-col")
            lb = Gtk.ListBox()
            for ent in col_entries:
                row = Gtk.ListBoxRow()
                row._entry = ent  # type: ignore[attr-defined]
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                box.set_border_width(4)
                pix = _pixbuf_for_entry(ent, 18)
                if pix:
                    box.pack_start(Gtk.Image.new_from_pixbuf(pix), False, False, 0)
                lbl = Gtk.Label(label=ent["name"], xalign=0)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                box.pack_start(lbl, True, True, 0)
                if ent["is_dir"]:
                    box.pack_end(Gtk.Label(label="›"), False, False, 0)
                row.add(box)
                lb.add(row)
            lb.connect("row-activated", self._on_miller_row_activated)
            sw.add(lb)
            self.columns_box.pack_start(sw, False, False, 0)
        self.columns_box.show_all()

    def _on_miller_row_activated(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        ent = getattr(row, "_entry", None)
        if not ent:
            return
        self.app.update_preview(ent)
        if ent["is_dir"]:
            self.navigate(ent["uri"])
        else:
            self.app.open_uri(ent["uri"])

    def _on_grid_activated(self, _iv: Gtk.IconView, path: Gtk.TreePath) -> None:
        ent = self.grid_store[self.grid_store.get_iter(path)][2]
        self._activate_entry(ent)

    def _on_list_activated(self, _tv: Gtk.TreeView, path: Gtk.TreePath, _col: Gtk.TreeViewColumn) -> None:
        ent = self.list_store[self.list_store.get_iter(path)][5]
        self._activate_entry(ent)

    def _activate_entry(self, ent: dict[str, Any]) -> None:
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
        return []

    def _on_selection_changed(self, *_args: Any) -> None:
        self.app.active_pane = self
        sel = self.selected_entries()
        self.app.update_status(self, sel)
        if len(sel) == 1:
            self.app.update_preview(sel[0])

    def _on_view_button_press(self, widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        self.app.active_pane = self
        if event.button != 3:
            return False
        if isinstance(widget, Gtk.IconView):
            tp = widget.get_path_at_pos(int(event.x), int(event.y))
            if tp and not widget.path_is_selected(tp):
                widget.unselect_all()
                widget.select_path(tp)
        elif isinstance(widget, Gtk.TreeView):
            hit = widget.get_path_at_pos(int(event.x), int(event.y))
            if hit:
                tp = hit[0]
                sel = widget.get_selection()
                if not sel.path_is_selected(tp):
                    sel.unselect_all()
                    sel.select_path(tp)
        self.app.show_context_menu(self, self.selected_entries(), event)
        return True


class FlowMintFilesWindow(Gtk.Window):
    def __init__(self, initial_uri: str = HOME_URI) -> None:
        super().__init__(title=APP_TITLE)
        self.set_default_size(1060, 660)
        self.get_style_context().add_class("fm-files-win")
        self.set_icon_name("system-file-manager")

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.clipboard_uris: list[str] = []
        self.clipboard_cut = False
        self.tabs: list[dict[str, Any]] = []
        self.active_pane: FilePane | None = None
        self.sidebar_buttons: dict[str, Gtk.Button] = {}

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # 1. Top Tab Bar + Dual Pane & Preview Toggles
        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_bar.get_style_context().add_class("fm-tabbar")
        root.pack_start(top_bar, False, False, 0)

        self.tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_bar.pack_start(self.tabs_box, False, False, 0)

        btn_new_tab = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
        btn_new_tab.set_relief(Gtk.ReliefStyle.NONE)
        btn_new_tab.set_tooltip_text("Tab Baru (Ctrl+T)")
        btn_new_tab.connect("clicked", lambda *_: self.add_tab(HOME_URI))
        top_bar.pack_start(btn_new_tab, False, False, 2)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        top_bar.pack_start(spacer, True, True, 0)

        self.btn_dual = Gtk.ToggleButton(label="Dual Pane")
        self.btn_dual.set_tooltip_text("Panel Ganda (F3)")
        self.btn_dual.connect("toggled", lambda *_: self.toggle_dual_pane())
        top_bar.pack_end(self.btn_dual, False, False, 2)

        self.btn_preview = Gtk.ToggleButton(label="Pratinjau")
        self.btn_preview.set_tooltip_text("Panel Pratinjau Cepat (Spasi)")
        self.btn_preview.connect("toggled", lambda *_: self.toggle_preview_pane())
        top_bar.pack_end(self.btn_preview, False, False, 2)

        # 2. Main Split: Sidebar | Tab Content | Quick Preview Pane
        body = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        root.pack_start(body, True, True, 0)

        side_scroll = Gtk.ScrolledWindow()
        side_scroll.set_size_request(195, -1)
        side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.sidebar_box.get_style_context().add_class("fm-sidebar")
        side_scroll.add(self.sidebar_box)
        body.pack1(side_scroll, False, False)

        right_split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        body.pack2(right_split, True, False)

        self.tab_stack = Gtk.Stack()
        right_split.pack1(self.tab_stack, True, False)

        # Quick Preview Pane (hidden by default)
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

        # 3. Bottom Status Bar
        sb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        sb.get_style_context().add_class("fm-statusbar")
        self.status_lbl = Gtk.Label(xalign=0)
        sb.pack_start(self.status_lbl, True, True, 0)
        root.pack_end(sb, False, False, 0)

        self.vol_monitor = Gio.VolumeMonitor.get()
        self.vol_monitor.connect("mount-added", lambda *_: self.rebuild_sidebar())
        self.vol_monitor.connect("mount-removed", lambda *_: self.rebuild_sidebar())

        self.connect("key-press-event", self._on_key_press)
        self.rebuild_sidebar()
        self.add_tab(initial_uri)
        self.show_all()
        self.preview_box.hide()

    def rebuild_sidebar(self) -> None:
        for c in self.sidebar_box.get_children():
            self.sidebar_box.remove(c)
        self.sidebar_buttons.clear()

        def heading(txt: str) -> None:
            l = Gtk.Label(label=txt, xalign=0)
            l.get_style_context().add_class("fm-side-heading")
            self.sidebar_box.pack_start(l, False, False, 0)

        def side_btn(label: str, icon_name: str, uri: str, color_hex: str | None = None) -> None:
            b = Gtk.Button()
            b.get_style_context().add_class("fm-side-btn")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            if color_hex:
                dot = Gtk.Label()
                dot.set_markup(f'<span foreground="{color_hex}">●</span>')
                row.pack_start(dot, False, False, 0)
            else:
                row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
            lbl = Gtk.Label(label=label, xalign=0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            row.pack_start(lbl, True, True, 0)
            b.add(row)
            b.connect("clicked", lambda _w, u=uri: self.active_pane and self.active_pane.navigate(u))
            self.sidebar_buttons[uri] = b
            self.sidebar_box.pack_start(b, False, False, 0)

        home_uri = Gio.File.new_for_path(str(pathlib.Path.home())).get_uri()
        side_btn("Beranda", "user-home", HOME_URI)
        side_btn("Folder Pribadi", "folder-home", home_uri)
        side_btn("Sampah", "user-trash", "trash:///")

        heading("DISEMATKAN (NEMO SYNC)")
        for uri, label in load_bookmarks():
            side_btn(label, "folder", uri)

        heading("PERANGKAT & DRIVE")
        for drv in list_drives():
            free_txt = f" ({human_size(drv['free'])})" if drv["total"] > 0 else ""
            side_btn(f"{drv['name']}{free_txt}", drv["icon"], drv["uri"])

        heading("TAG WARNA")
        for tag_name, (hex_col, label) in TAG_COLORS.items():
            side_btn(label, "tag", f"{TAG_PREFIX}{tag_name}", color_hex=hex_col)

        self.sidebar_box.show_all()
        if self.active_pane:
            self.sync_sidebar_selection(self.active_pane.location)

    def sync_sidebar_selection(self, uri: str) -> None:
        for u, btn in self.sidebar_buttons.items():
            ctx = btn.get_style_context()
            if u == uri:
                ctx.add_class("fm-side-btn-active")
            else:
                ctx.remove_class("fm-side-btn-active")

    def add_tab(self, uri: str = HOME_URI) -> None:
        tab_id = f"tab_{len(self.tabs)}_{id(object())}"
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        pane1 = FilePane(self, uri)
        paned.pack1(pane1, True, True)
        self.tab_stack.add_named(paned, tab_id)

        tab_btn = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tab_btn.get_style_context().add_class("fm-tab")
        sel_btn = Gtk.Button(label=pane1.title_label())
        sel_btn.set_relief(Gtk.ReliefStyle.NONE)
        close_btn = Gtk.Button(label="×")
        close_btn.set_relief(Gtk.ReliefStyle.NONE)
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

    def close_tab(self, rec: dict[str, Any]) -> None:
        if len(self.tabs) <= 1:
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
        if path and not entry["is_dir"] and (entry["mime"].startswith("text/") or entry["mime"] in ("application/json", "application/x-shellscript")):
            try:
                snippet = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")[:700]
                self.preview_text.set_text(snippet)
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
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as err:
            self.show_error(f"Gagal membuka file: {err.message}")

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
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        kv = event.keyval
        pane = self.active_pane
        if ctrl and kv == Gdk.KEY_t:
            self.add_tab(pane.location if pane else HOME_URI)
            return True
        if ctrl and kv == Gdk.KEY_w:
            cur = self.current_tab()
            if cur:
                self.close_tab(cur)
            return True
        if ctrl and kv == Gdk.KEY_l and pane:
            pane.set_path_edit_mode(True)
            return True
        if ctrl and kv == Gdk.KEY_f and pane:
            pane.search_entry.grab_focus()
            return True
        if ctrl and kv == Gdk.KEY_h and pane:
            pane.show_hidden = not pane.show_hidden
            pane.refresh()
            return True
        if ctrl and shift and kv == Gdk.KEY_N and pane:
            self._create_folder(pane)
            return True
        if kv == Gdk.KEY_F3:
            self.btn_dual.set_active(not self.btn_dual.get_active())
            return True
        if kv == Gdk.KEY_F5 and pane:
            pane.refresh()
            return True
        if kv == Gdk.KEY_space and pane and not pane.path_edit_mode and not pane.search_entry.has_focus():
            self.btn_preview.set_active(not self.btn_preview.get_active())
            return True
        if kv == Gdk.KEY_F2 and pane:
            sel = pane.selected_entries()
            if len(sel) == 1:
                self._rename_entry(pane, sel[0])
            return True
        if kv == Gdk.KEY_Delete and pane:
            sel = pane.selected_entries()
            if sel:
                self._trash_entries(pane, sel)
            return True
        if ctrl and kv == Gdk.KEY_c and pane:
            self._copy_entries(pane.selected_entries(), cut=False)
            return True
        if ctrl and kv == Gdk.KEY_x and pane:
            self._copy_entries(pane.selected_entries(), cut=True)
            return True
        if ctrl and kv == Gdk.KEY_v and pane:
            self._paste_into(pane)
            return True
        return False

    def _copy_entries(self, entries: list[dict[str, Any]], cut: bool) -> None:
        if not entries:
            return
        self.clipboard_uris = [e["uri"] for e in entries]
        self.clipboard_cut = cut

    def _paste_into(self, pane: FilePane) -> None:
        if not self.clipboard_uris or not pane.location.startswith("file://"):
            return
        dest_dir = Gio.File.new_for_uri(pane.location)
        for src_uri in self.clipboard_uris:
            src = Gio.File.new_for_uri(src_uri)
            name = src.get_basename() or "salinan"
            dst = dest_dir.get_child(name)
            try:
                if self.clipboard_cut:
                    src.move(dst, Gio.FileCopyFlags.NONE, None, None, None)
                else:
                    src.copy(dst, Gio.FileCopyFlags.NONE, None, None, None)
            except GLib.Error as err:
                self.show_error(f"Gagal menempel '{name}': {err.message}")
        if self.clipboard_cut:
            self.clipboard_uris = []
            self.clipboard_cut = False
        pane.refresh()

    def _create_folder(self, pane: FilePane) -> None:
        if not pane.location.startswith("file://"):
            return
        name = self._prompt_text("Folder Baru")
        if not name:
            return
        try:
            Gio.File.new_for_uri(pane.location).get_child(name).make_directory(None)
            pane.refresh()
        except GLib.Error as err:
            self.show_error(f"Gagal membuat folder: {err.message}")

    def _rename_entry(self, pane: FilePane, entry: dict[str, Any]) -> None:
        new_name = self._prompt_text("Ubah Nama", entry["name"])
        if not new_name or new_name == entry["name"]:
            return
        try:
            Gio.File.new_for_uri(entry["uri"]).set_display_name(new_name, None)
            pane.refresh()
        except GLib.Error as err:
            self.show_error(f"Gagal mengubah nama: {err.message}")

    def _trash_entries(self, pane: FilePane, entries: list[dict[str, Any]]) -> None:
        for ent in entries:
            try:
                Gio.File.new_for_uri(ent["uri"]).trash(None)
            except GLib.Error as err:
                self.show_error(f"Gagal memindahkan ke Sampah: {err.message}")
        pane.refresh()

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
        for term in ("gnome-terminal", "x-terminal-emulator", "xterm"):
            if shutil.which(term):
                subprocess.Popen([term], cwd=cwd, start_new_session=True)
                return

    def show_context_menu(self, pane: FilePane, entries: list[dict[str, Any]], event: Gdk.EventButton) -> None:
        menu = Gtk.Menu()

        def add_item(label: str, cb: Any) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        if len(entries) == 1:
            ent = entries[0]
            add_item("Buka", lambda: pane._activate_entry(ent))
            if ent["is_dir"]:
                add_item("Buka di Tab Baru", lambda: self.add_tab(ent["uri"]))
                add_item("Sematkan / Lepas di Sidebar", lambda: (toggle_bookmark(ent["uri"], ent["name"]), self.rebuild_sidebar()))
            add_item("Ubah Nama (F2)", lambda: self._rename_entry(pane, ent))
            add_item("Salin Path", lambda: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(ent["path"] or ent["uri"], -1))

        if entries:
            add_item("Salin (Ctrl+C)", lambda: self._copy_entries(entries, cut=False))
            add_item("Potong (Ctrl+X)", lambda: self._copy_entries(entries, cut=True))
            add_item("Buang ke Sampah (Del)", lambda: self._trash_entries(pane, entries))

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

        if self.clipboard_uris and pane.location.startswith("file://"):
            add_item("Tempel di Sini (Ctrl+V)", lambda: self._paste_into(pane))

        if pane.location.startswith("file://"):
            menu.append(Gtk.SeparatorMenuItem())
            add_item("Folder Baru (Ctrl+Shift+N)", lambda: self._create_folder(pane))
            local_p = Gio.File.new_for_uri(pane.location).get_path()
            add_item("Buka di Terminal", lambda: self._open_terminal(local_p))

        menu.show_all()
        menu.popup_at_pointer(event)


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
    win.connect("destroy", Gtk.main_quit)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
