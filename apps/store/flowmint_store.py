#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F10 Flow Store — Standalone GTK3 app store (live APT + Flathub search, Wine, APK, uninstall, live log)."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

GITHUB_REG_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/github-installed.json"
GITHUB_APP_DIR = pathlib.Path.home() / ".local/share/flowmint/github-apps"


def locate_catalog() -> pathlib.Path:
    candidates = [
        pathlib.Path(__file__).resolve().parent / "catalog.json",
        pathlib.Path.home() / ".local/share/flowmint/store/catalog.json",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return candidates[0]


def load_catalog(path: pathlib.Path | None = None) -> list[dict[str, str]]:
    target = path or locate_catalog()
    return json.loads(target.read_text(encoding="utf-8"))


def get_wine_root() -> pathlib.Path:
    env = os.environ.get("FLOWMINT_WINE_ROOT", "").strip()
    return pathlib.Path(env).expanduser() if env else (pathlib.Path.home() / ".local/share/flowmint/wine-prefixes")


def list_wine_prefixes(root: pathlib.Path | None = None) -> list[dict[str, str]]:
    base = root or get_wine_root()
    if not base.is_dir():
        return []
    out = []
    for p in sorted(base.iterdir()):
        if p.is_dir():
            out.append({
                "id": f"wine:{p.name}",
                "name": f"Wine Prefix: {p.name}",
                "category": "Terpasang",
                "source": "wine-prefix",
                "package": str(p),
                "binary": "",
                "icon": "application-x-ms-dos-executable",
                "description": f"Prefix aplikasi Windows terisolasi di {p}",
            })
    return out


def get_installed_flatpaks() -> dict[str, str]:
    """Return {app_id: display_name} for installed Flatpak apps."""
    if not shutil.which("flatpak"):
        return {}
    res = subprocess.run(
        ["flatpak", "list", "--app", "--columns=application,name"],
        capture_output=True, text=True, check=False,
    )
    out: dict[str, str] = {}
    for ln in res.stdout.splitlines():
        cols = ln.strip().split("\t")
        if cols and cols[0]:
            out[cols[0]] = cols[1] if len(cols) > 1 and cols[1] else cols[0]
    return out


def parse_apt_search(raw: str, limit: int = 25) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for line in raw.splitlines():
        if " - " not in line:
            continue
        pkg, desc = line.split(" - ", 1)
        pkg = pkg.strip()
        if not pkg or pkg.startswith(("lib", "gir1.2-")):
            continue
        items.append({
            "id": f"apt:{pkg}",
            "name": pkg,
            "category": "Hasil Pencarian",
            "source": "apt",
            "package": pkg,
            "binary": pkg,
            "icon": "package-x-generic",
            "description": desc.strip(),
        })
        if len(items) >= limit:
            break
    return items


def parse_flatpak_search(raw: str, limit: int = 20) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for line in raw.splitlines():
        cols = line.split("\t")
        if len(cols) < 2 or not cols[1].strip():
            continue
        name = cols[0].strip()
        app_id = cols[1].strip()
        desc = cols[2].strip() if len(cols) > 2 else ""
        items.append({
            "id": f"flatpak:{app_id}",
            "name": name or app_id,
            "category": "Hasil Pencarian",
            "source": "flatpak",
            "package": app_id,
            "binary": "",
            "icon": "system-software-install",
            "description": desc or f"Aplikasi Flathub ({app_id})",
        })
        if len(items) >= limit:
            break
    return items


def load_github_registry(path: pathlib.Path = GITHUB_REG_FILE) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_github_registry(reg: dict[str, dict[str, str]], path: pathlib.Path = GITHUB_REG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=2), encoding="utf-8")
    tmp.replace(path)


def _github_api_json(url: str) -> Any:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "FlowMint-Store/1.0"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_github_search(data: dict, limit: int = 10) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for repo in (data.get("items") or [])[:limit]:
        full = str(repo.get("full_name", "")).strip()
        if not full:
            continue
        stars = int(repo.get("stargazers_count", 0))
        desc = str(repo.get("description") or "Repositori GitHub").strip()
        items.append({
            "id": f"github:{full}",
            "name": str(repo.get("name") or full),
            "category": "Hasil Pencarian",
            "source": "github",
            "package": full,
            "binary": "",
            "icon": "emblem-downloads",
            "description": f"★ {stars:,} • {full} — {desc}",
        })
    return items


def search_github_repos(query: str) -> list[dict[str, str]]:
    q = query.strip()
    m = re.match(r"^(?:https?://github\.com/)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/.*)?$", q)
    if m:
        slug = m.group(1)
        try:
            repo = _github_api_json(f"https://api.github.com/repos/{slug}")
            return parse_github_search({"items": [repo]}, limit=1)
        except Exception:
            pass
    try:
        url = f"https://api.github.com/search/repositories?q={urllib.parse.quote(q)}&sort=stars&per_page=10"
        return parse_github_search(_github_api_json(url), limit=10)
    except Exception:
        return []


def pick_github_linux_asset(release_data: dict) -> dict[str, str] | None:
    tag = str(release_data.get("tag_name") or "").strip()
    assets = release_data.get("assets") or []
    best_deb: dict[str, str] | None = None
    best_appimg: dict[str, str] | None = None
    bad_tokens = ("arm64", "aarch64", "armv7", "i386", "win32", "win64", "windows", "macos", "darwin", ".sha256", ".sig", ".asc", ".zsync")

    for ast_item in assets:
        name = str(ast_item.get("name") or "")
        url = str(ast_item.get("browser_download_url") or "")
        low = name.lower()
        if not url or any(tok in low for tok in bad_tokens):
            continue
        if low.endswith(".deb"):
            if "amd64" in low or "x86_64" in low or best_deb is None:
                best_deb = {"tag": tag, "name": name, "url": url, "kind": "deb"}
        elif low.endswith(".appimage"):
            if "x86_64" in low or "amd64" in low or best_appimg is None:
                best_appimg = {"tag": tag, "name": name, "url": url, "kind": "appimage"}
    return best_deb or best_appimg


def search_live_repos(query: str) -> list[dict[str, str]]:
    q = query.strip()
    if len(q) < 2:
        return []
    results: list[dict[str, str]] = []

    apt_res = subprocess.run(["apt-cache", "search", "--names-only", q], capture_output=True, text=True, check=False)
    results.extend(parse_apt_search(apt_res.stdout, limit=25))

    if shutil.which("flatpak"):
        fp_res = subprocess.run(
            ["flatpak", "search", "--columns=name,application,description", q],
            capture_output=True, text=True, check=False,
        )
        results.extend(parse_flatpak_search(fp_res.stdout, limit=20))

    results.extend(search_github_repos(q))
    return results


def is_app_installed(item: dict[str, str], flatpaks: dict[str, str], gh_reg: dict[str, dict[str, str]] | None = None) -> bool:
    src = item.get("source", "")
    if src == "apt":
        bin_name = item.get("binary", "")
        if bin_name and shutil.which(bin_name):
            return True
        res = subprocess.run(["dpkg", "-s", item["package"]], capture_output=True, check=False)
        return res.returncode == 0
    if src == "flatpak":
        return item["package"] in flatpaks or (bool(item.get("binary")) and bool(shutil.which(item["binary"])))
    if src == "github":
        reg = gh_reg if gh_reg is not None else load_github_registry()
        return item["package"] in reg
    if src == "wine-prefix":
        return pathlib.Path(item["package"]).is_dir()
    return False


def build_install_command(item: dict[str, str], local_file: str = "") -> list[str]:
    src = item["source"]
    if src == "apt":
        return ["pkexec", "apt-get", "install", "-y", item["package"]]
    if src == "flatpak":
        return ["flatpak", "install", "-y", "flathub", item["package"]]
    if src == "wine":
        return [str(pathlib.Path.home() / ".local/bin/flowmint-wine"), local_file]
    if src == "apk":
        return [str(pathlib.Path.home() / ".local/bin/flowmint-android"), "install", local_file]
    return []


def build_uninstall_command(item: dict[str, str], gh_reg: dict[str, dict[str, str]] | None = None) -> list[str]:
    src = item["source"]
    if src == "apt":
        return ["pkexec", "apt-get", "remove", "-y", item["package"]]
    if src == "flatpak":
        return ["flatpak", "uninstall", "-y", item["package"]]
    if src == "github":
        reg = gh_reg if gh_reg is not None else load_github_registry()
        entry = reg.get(item["package"], {})
        if entry.get("kind") == "deb" and entry.get("deb_pkg"):
            return ["pkexec", "apt-get", "remove", "-y", entry["deb_pkg"]]
    return []


def build_launch_command(item: dict[str, str], gh_reg: dict[str, dict[str, str]] | None = None) -> list[str]:
    src = item.get("source", "")
    if src == "apt":
        cmd = item.get("binary") or item.get("package", "")
        return [cmd] if cmd and shutil.which(cmd) else []
    if src == "flatpak" and item.get("package"):
        return ["flatpak", "run", item["package"]]
    if src == "github":
        reg = gh_reg if gh_reg is not None else load_github_registry()
        entry = reg.get(item.get("package", ""), {})
        exe = entry.get("exec", "")
        return [exe] if exe and shutil.which(exe) or (exe and os.path.isfile(exe)) else []
    return []


def parse_flatpak_updates(raw: str) -> list[dict[str, str]]:
    updates: list[dict[str, str]] = []
    for ln in raw.splitlines():
        cols = ln.strip().split("\t")
        if len(cols) >= 2 and cols[1].strip():
            updates.append({
                "id": f"flatpak:{cols[1].strip()}",
                "name": cols[0].strip() or cols[1].strip(),
                "source": "flatpak",
                "package": cols[1].strip(),
                "version": cols[2].strip() if len(cols) > 2 else "",
                "icon": "system-software-install",
                "description": f"Pembaruan Flatpak tersedia ({cols[2].strip() if len(cols) > 2 else 'terbaru'})",
            })
    return updates


def list_github_updates(reg: dict[str, dict[str, str]] | None = None) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    loaded = reg if reg is not None else load_github_registry()
    for slug, info in loaded.items():
        cur_tag = str(info.get("tag") or "")
        try:
            rel = _github_api_json(f"https://api.github.com/repos/{slug}/releases/latest")
            asset = pick_github_linux_asset(rel)
            if asset and asset["tag"] and asset["tag"] != cur_tag:
                items.append({
                    "id": f"github:{slug}",
                    "name": info.get("name") or slug,
                    "source": "github",
                    "package": slug,
                    "version": f"{cur_tag or '?'} → {asset['tag']}",
                    "icon": "emblem-downloads",
                    "description": f"Rilis baru GitHub tersedia: {asset['tag']} ({asset['name']})",
                })
        except Exception:
            continue
    return items


def list_available_updates() -> list[dict[str, str]]:
    updates: list[dict[str, str]] = []
    if shutil.which("flatpak"):
        res = subprocess.run(
            ["flatpak", "remote-ls", "--updates", "--columns=name,application,version"],
            capture_output=True, text=True, check=False,
        )
        updates.extend(parse_flatpak_updates(res.stdout))
    if shutil.which("apt"):
        res = subprocess.run(["apt", "list", "--upgradable"], capture_output=True, text=True, check=False)
        for ln in res.stdout.splitlines()[1:]:
            if "/" not in ln:
                continue
            pkg = ln.split("/", 1)[0].strip()
            ver = ln.split()[1] if len(ln.split()) > 1 else ""
            if pkg:
                updates.append({
                    "id": f"apt:{pkg}",
                    "name": pkg,
                    "source": "apt",
                    "package": pkg,
                    "version": ver,
                    "icon": "package-x-generic",
                    "description": f"Pembaruan APT tersedia ({ver})",
                })
    updates.extend(list_github_updates())
    return updates


def run_gui() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk, Pango

    CSS = b"""
    window.fs-win {
        background-color: #09090D;
        color: #F2F2F5;
    }
    headerbar.fs-header {
        background-color: #0E0E14;
        background-image: none;
        border-bottom: 1px solid rgba(255, 255, 255, 0.06);
        padding: 4px 10px;
    }
    .fs-search {
        border-radius: 999px;
        background-color: rgba(255, 255, 255, 0.06);
        border: 1px solid rgba(255, 255, 255, 0.09);
        padding: 4px 12px;
        color: #F2F2F5;
    }
    .fs-search:focus {
        border-color: rgba(226, 35, 26, 0.8);
    }
    .fs-sidebar {
        background-color: #0B0B10;
        padding: 12px 8px;
        border-right: 1px solid rgba(255, 255, 255, 0.06);
    }
    .fs-nav-btn {
        border-radius: 8px;
        padding: 8px 12px;
        border: 1px solid transparent;
        background-image: none;
        background-color: transparent;
        color: #B4B4BE;
        box-shadow: none;
    }
    .fs-nav-btn:hover {
        background-color: rgba(255, 255, 255, 0.06);
        color: #FFFFFF;
    }
    .fs-nav-active {
        background-color: rgba(226, 35, 26, 0.16);
        border: 1px solid rgba(226, 35, 26, 0.42);
        color: #FFFFFF;
        font-weight: 600;
    }
    .fs-hero-main {
        border-radius: 14px;
        padding: 20px 22px;
        background-image: linear-gradient(135deg, rgba(226, 35, 26, 0.42), rgba(59, 130, 246, 0.25) 60%, rgba(17, 17, 24, 0.95));
        border: 1px solid rgba(255, 255, 255, 0.10);
    }
    .fs-hero-side-a {
        border-radius: 12px;
        padding: 14px 16px;
        background-image: linear-gradient(135deg, rgba(168, 85, 247, 0.28), rgba(17, 17, 24, 0.92));
        border: 1px solid rgba(255, 255, 255, 0.08);
    }
    .fs-hero-side-b {
        border-radius: 12px;
        padding: 14px 16px;
        background-image: linear-gradient(135deg, rgba(16, 185, 129, 0.26), rgba(17, 17, 24, 0.92));
        border: 1px solid rgba(255, 255, 255, 0.08);
    }
    .fs-card {
        border-radius: 12px;
        padding: 12px 14px;
        background-color: rgba(255, 255, 255, 0.035);
        border: 1px solid rgba(255, 255, 255, 0.07);
    }
    .fs-card:hover {
        background-color: rgba(255, 255, 255, 0.07);
        border-color: rgba(226, 35, 26, 0.45);
    }
    .fs-pill-get {
        border-radius: 999px;
        padding: 4px 14px;
        background-color: rgba(226, 35, 26, 0.85);
        background-image: none;
        border: none;
        color: #FFFFFF;
        font-weight: 600;
        box-shadow: none;
    }
    .fs-pill-get:hover {
        background-color: #E2231A;
    }
    .fs-pill-open {
        border-radius: 999px;
        padding: 4px 14px;
        background-color: rgba(59, 130, 246, 0.22);
        background-image: none;
        border: 1px solid rgba(59, 130, 246, 0.55);
        color: #DBEAFE;
        font-weight: 600;
        box-shadow: none;
    }
    .fs-pill-open:hover {
        background-color: rgba(59, 130, 246, 0.36);
    }
    .fs-pill-subtle {
        border-radius: 999px;
        padding: 4px 10px;
        background-color: rgba(255, 255, 255, 0.06);
        background-image: none;
        border: 1px solid rgba(255, 255, 255, 0.10);
        color: #E5E7EB;
        box-shadow: none;
    }
    .fs-badge {
        border-radius: 6px;
        padding: 1px 6px;
        background-color: rgba(255, 255, 255, 0.08);
        color: #9CA3AF;
        font-size: 10px;
    }
    .fs-statusbar {
        padding: 6px 14px;
        background-color: #0C0C11;
        border-top: 1px solid rgba(255, 255, 255, 0.06);
    }
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    class FlowStoreWindow(Gtk.Window):
        def __init__(self):
            super().__init__(title="FlowMint Store")
            self.get_style_context().add_class("fs-win")
            self.set_default_size(1060, 680)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("system-software-install")

            self._catalog = load_catalog()
            self._flatpaks = get_installed_flatpaks()
            self._active_cat = "Jelajah"
            self._live_results: list[dict[str, str]] | None = None
            self._updates: list[dict[str, str]] = []
            self._busy = False
            self._nav_buttons: dict[str, Gtk.Button] = {}

            hb = Gtk.HeaderBar()
            hb.get_style_context().add_class("fs-header")
            hb.set_show_close_button(True)
            hb.set_title("FlowMint Store")

            search_box = Gtk.Box(spacing=6)
            self._search = Gtk.SearchEntry()
            self._search.get_style_context().add_class("fs-search")
            self._search.set_placeholder_text("Cari aplikasi atau owner/repo (Enter untuk APT, Flathub & GitHub)...")
            self._search.set_size_request(380, -1)
            self._search.connect("search-changed", self._on_search_local)
            self._search.connect("activate", lambda _w: self._on_search_live())
            search_btn = Gtk.Button(label="Cari Repo")
            search_btn.get_style_context().add_class("fs-pill-subtle")
            search_btn.connect("clicked", lambda _w: self._on_search_live())
            search_box.pack_start(self._search, True, True, 0)
            search_box.pack_start(search_btn, False, False, 0)
            hb.set_custom_title(search_box)
            self.set_titlebar(hb)

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self.add(root)

            body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            root.pack_start(body, True, True, 0)

            sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            sidebar.get_style_context().add_class("fs-sidebar")
            sidebar.set_size_request(196, -1)

            nav_specs = [
                ("Jelajah", "starred-symbolic", "Jelajah"),
                ("Semua", "view-grid-symbolic", "Semua Aplikasi"),
                ("Produktivitas", "accessories-text-editor-symbolic", "Kerja & Produktivitas"),
                ("Multimedia", "applications-multimedia-symbolic", "Kreasi & Media"),
                ("Pengembangan", "applications-development-symbolic", "Pengembangan"),
                ("Browser", "web-browser-symbolic", "Peramban"),
                ("Windows (Wine)", "application-x-executable-symbolic", "Windows (Wine)"),
                ("Android (APK)", "phone-symbolic", "Android (APK)"),
            ]
            for cat_id, icon_name, label in nav_specs:
                sidebar.pack_start(self._make_nav_btn(cat_id, icon_name, label), False, False, 0)

            sidebar.pack_start(Gtk.Separator(), False, False, 6)
            for cat_id, icon_name, label in [
                ("Terpasang", "folder-download-symbolic", "Perpustakaan"),
                ("Pembaruan", "software-update-available-symbolic", "Pembaruan"),
                ("Log", "utilities-terminal-symbolic", "Unduhan & Log"),
            ]:
                sidebar.pack_start(self._make_nav_btn(cat_id, icon_name, label), False, False, 0)

            body.pack_start(sidebar, False, False, 0)

            self._stack = Gtk.Stack()
            self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self._stack.set_transition_duration(120)
            body.pack_start(self._stack, True, True, 0)

            # Page 1: Main Browse (Hero + FlowBox Grid)
            self._browse_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
            self._browse_box.set_border_width(18)
            browse_scroll = Gtk.ScrolledWindow()
            browse_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            browse_scroll.add(self._browse_box)
            self._stack.add_named(browse_scroll, "browse")

            # Page 2: Detail View
            self._detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            self._detail_box.set_border_width(22)
            detail_scroll = Gtk.ScrolledWindow()
            detail_scroll.add(self._detail_box)
            self._stack.add_named(detail_scroll, "detail")

            # Page 3: Downloads & Live Log
            log_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            log_page.set_border_width(16)
            log_hdr = Gtk.Label(xalign=0)
            log_hdr.set_markup("<span size='large' weight='bold'>Unduhan &amp; Log Operasi</span>")
            log_page.pack_start(log_hdr, False, False, 0)
            self._log_buf = Gtk.TextBuffer()
            self._log_buf.set_text("Siap. Ketik nama aplikasi lalu tekan Enter untuk mencari seluruh repositori APT & Flathub.\n")
            log_view = Gtk.TextView(buffer=self._log_buf)
            log_view.set_editable(False)
            log_view.set_monospace(True)
            log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            log_scroll = Gtk.ScrolledWindow()
            log_scroll.add(log_view)
            log_page.pack_start(log_scroll, True, True, 0)
            self._stack.add_named(log_page, "log")

            # Bottom Status + Progress Bar
            sb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            sb.get_style_context().add_class("fs-statusbar")
            self._status = Gtk.Label(label="Siap.", xalign=0)
            self._spinner = Gtk.Spinner()
            self._spinner.set_no_show_all(True)
            sb.pack_start(self._spinner, False, False, 0)
            sb.pack_start(self._status, True, True, 0)
            root.pack_end(sb, False, False, 0)

            self._select_category("Jelajah")
            self._check_updates_async(silent=True)

        def _make_nav_btn(self, cat_id: str, icon_name: str, label: str) -> Gtk.Button:
            btn = Gtk.Button()
            btn.get_style_context().add_class("fs-nav-btn")
            row = Gtk.Box(spacing=10)
            row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
            lbl = Gtk.Label(label=label, xalign=0)
            row.pack_start(lbl, True, True, 0)
            if cat_id == "Pembaruan":
                self._upd_badge = Gtk.Label(label="")
                self._upd_badge.get_style_context().add_class("fs-badge")
                self._upd_badge.set_no_show_all(True)
                row.pack_end(self._upd_badge, False, False, 0)
            btn.add(row)
            btn.connect("clicked", lambda _w, c=cat_id: self._select_category(c))
            self._nav_buttons[cat_id] = btn
            return btn

        def _select_category(self, cat: str):
            self._active_cat = cat
            self._live_results = None
            for cid, btn in self._nav_buttons.items():
                ctx = btn.get_style_context()
                if cid == cat:
                    ctx.add_class("fs-nav-active")
                else:
                    ctx.remove_class("fs-nav-active")
            if cat == "Log":
                self._stack.set_visible_child_name("log")
                return
            self._stack.set_visible_child_name("browse")
            if cat == "Pembaruan":
                self._check_updates_async(silent=False)
            self._render_items()

        def _on_search_local(self, entry):
            if not entry.get_text().strip():
                self._live_results = None
            if self._active_cat in ("Log", "Pembaruan"):
                self._select_category("Semua")
            else:
                self._stack.set_visible_child_name("browse")
                self._render_items()

        def _on_search_live(self):
            q = self._search.get_text().strip()
            if len(q) < 2:
                self._status.set_text("Masukkan minimal 2 huruf untuk mencari di APT & Flathub.")
                return
            self._spinner.show()
            self._spinner.start()
            self._status.set_text(f"Mencari '{q}' di seluruh repositori APT & Flathub...")

            def worker():
                found = search_live_repos(q)
                GLib.idle_add(self._on_live_results, q, found)

            threading.Thread(target=worker, daemon=True).start()

        def _on_live_results(self, q: str, items: list[dict[str, str]]):
            self._spinner.stop()
            self._spinner.hide()
            self._live_results = items
            self._stack.set_visible_child_name("browse")
            self._status.set_text(f"Ditemukan {len(items)} paket untuk '{q}' (APT & Flathub).")
            self._render_items()
            return False

        def _check_updates_async(self, silent: bool = False):
            if not silent:
                self._spinner.show()
                self._spinner.start()
                self._status.set_text("Memeriksa pembaruan APT & Flatpak...")

            def worker():
                upds = list_available_updates()
                GLib.idle_add(self._on_updates_loaded, upds, silent)

            threading.Thread(target=worker, daemon=True).start()

        def _on_updates_loaded(self, upds: list[dict[str, str]], silent: bool):
            self._updates = upds
            if upds:
                self._upd_badge.set_text(str(len(upds)))
                self._upd_badge.show()
            else:
                self._upd_badge.hide()
            if not silent:
                self._spinner.stop()
                self._spinner.hide()
                self._status.set_text(f"{len(upds)} pembaruan tersedia." if upds else "Semua aplikasi sudah terbaru.")
                if self._active_cat == "Pembaruan":
                    self._render_items()
            return False

        def _collect_display_items(self) -> list[dict[str, str]]:
            q = self._search.get_text().strip().lower()
            if self._live_results is not None:
                return self._live_results
            if self._active_cat == "Pembaruan":
                return self._updates
            if self._active_cat == "Terpasang":
                items: list[dict[str, str]] = []
                seen: set[str] = set()
                for it in self._catalog:
                    if it["source"] in ("apt", "flatpak") and is_app_installed(it, self._flatpaks):
                        items.append(it)
                        seen.add(it["package"])
                for app_id, name in sorted(self._flatpaks.items(), key=lambda kv: kv[1].lower()):
                    if app_id not in seen:
                        items.append({
                            "id": f"flatpak:{app_id}",
                            "name": name,
                            "category": "Terpasang",
                            "source": "flatpak",
                            "package": app_id,
                            "binary": "",
                            "icon": "system-software-install",
                            "description": f"Terpasang via Flatpak ({app_id})",
                        })
                for slug, ginfo in sorted(load_github_registry().items(), key=lambda kv: kv[1].get("name", kv[0]).lower()):
                    items.append({
                        "id": f"github:{slug}",
                        "name": ginfo.get("name", slug),
                        "category": "Terpasang",
                        "source": "github",
                        "package": slug,
                        "binary": "",
                        "icon": "emblem-downloads",
                        "description": f"GitHub Release ({ginfo.get('tag', 'terpasang')}) • {slug}",
                    })
                items.extend(list_wine_prefixes())
                if q:
                    items = [i for i in items if q in i["name"].lower() or q in i["description"].lower()]
                return items

            out = []
            for it in self._catalog:
                if self._active_cat not in ("Jelajah", "Semua") and it["category"] != self._active_cat:
                    continue
                if q and q not in it["name"].lower() and q not in it["description"].lower():
                    continue
                out.append(it)
            return out

        def _build_hero_bento(self) -> Gtk.Box:
            bento = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)

            hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            hero.get_style_context().add_class("fs-hero-main")
            h_tag = Gtk.Label(xalign=0)
            h_tag.set_markup("<small>PILIHAN FLOWMINT</small>")
            h_title = Gtk.Label(xalign=0, wrap=True)
            h_title.set_markup("<span size='x-large' weight='bold'>Ekosistem Lintas-Dunia</span>")
            h_sub = Gtk.Label(label="Pasang aplikasi Linux (APT & Flathub), Windows (.exe), dan Android (.apk) dari satu toko terpadu.", xalign=0, wrap=True)
            h_btn = Gtk.Button(label="Jelajahi Semua")
            h_btn.get_style_context().add_class("fs-pill-subtle")
            h_btn.set_halign(Gtk.Align.START)
            h_btn.connect("clicked", lambda *_: self._select_category("Semua"))
            hero.pack_start(h_tag, False, False, 0)
            hero.pack_start(h_title, False, False, 0)
            hero.pack_start(h_sub, True, True, 0)
            hero.pack_end(h_btn, False, False, 0)
            bento.pack_start(hero, True, True, 0)

            right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            right_col.set_size_request(280, -1)
            for cls, title, sub, target_cat in (
                ("fs-hero-side-a", "Kerja & Produktivitas", "LibreOffice, Obsidian, catatan & dokumen", "Produktivitas"),
                ("fs-hero-side-b", "Kreasi & Studio", "OBS Studio, GIMP, VLC Media Player", "Multimedia"),
            ):
                eb = Gtk.EventBox()
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                card.get_style_context().add_class(cls)
                tl = Gtk.Label(xalign=0)
                tl.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
                sl = Gtk.Label(label=sub, xalign=0, wrap=True)
                sl.set_opacity(0.82)
                card.pack_start(tl, False, False, 0)
                card.pack_start(sl, False, False, 0)
                eb.add(card)
                eb.connect("button-press-event", lambda _w, _e, c=target_cat: self._select_category(c))
                right_col.pack_start(eb, True, True, 0)
            bento.pack_start(right_col, False, False, 0)
            return bento

        def _make_app_card(self, item: dict[str, str]) -> Gtk.Widget:
            installed = is_app_installed(item, self._flatpaks)
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.get_style_context().add_class("fs-card")
            card.set_size_request(255, 132)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            ico = Gtk.Image.new_from_icon_name(item.get("icon", "application-x-executable"), Gtk.IconSize.DIALOG)
            top.pack_start(ico, False, False, 0)

            meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            name_lbl = Gtk.Label(xalign=0)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            name_lbl.set_markup(f"<b>{GLib.markup_escape_text(item['name'])}</b>")
            badge_lbl = Gtk.Label(label=item["source"].upper(), xalign=0)
            badge_lbl.get_style_context().add_class("fs-badge")
            badge_lbl.set_halign(Gtk.Align.START)
            meta.pack_start(name_lbl, False, False, 0)
            meta.pack_start(badge_lbl, False, False, 0)
            top.pack_start(meta, True, True, 0)

            eb = Gtk.EventBox()
            eb.add(top)
            eb.connect("button-press-event", lambda _w, _e, it=item: self._open_detail(it))
            card.pack_start(eb, False, False, 0)

            desc = Gtk.Label(label=item["description"], xalign=0, yalign=0, wrap=True)
            desc.set_lines(2)
            desc.set_ellipsize(Pango.EllipsizeMode.END)
            desc.set_opacity(0.78)
            card.pack_start(desc, True, True, 0)

            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            if self._active_cat == "Pembaruan":
                upd_btn = Gtk.Button(label="Perbarui")
                upd_btn.get_style_context().add_class("fs-pill-get")
                upd_btn.set_sensitive(not self._busy)
                upd_btn.connect("clicked", lambda _b, it=item: self._on_install(it))
                actions.pack_end(upd_btn, False, False, 0)
            elif installed:
                launch_cmd = build_launch_command(item)
                if launch_cmd:
                    open_btn = Gtk.Button(label="Buka")
                    open_btn.get_style_context().add_class("fs-pill-open")
                    open_btn.connect("clicked", lambda _b, c=launch_cmd: subprocess.Popen(c, start_new_session=True))
                    actions.pack_start(open_btn, False, False, 0)
                rm_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.MENU)
                rm_btn.get_style_context().add_class("fs-pill-subtle")
                rm_btn.set_tooltip_text("Hapus aplikasi")
                rm_btn.set_sensitive(not self._busy)
                rm_btn.connect("clicked", lambda _b, it=item: self._on_uninstall(it))
                actions.pack_end(rm_btn, False, False, 0)
            else:
                btn_label = "Pilih File..." if item["source"] in ("wine", "apk") else "Dapatkan"
                get_btn = Gtk.Button(label=btn_label)
                get_btn.get_style_context().add_class("fs-pill-get")
                get_btn.set_sensitive(not self._busy)
                get_btn.connect("clicked", lambda _b, it=item: self._on_install(it))
                actions.pack_start(get_btn, False, False, 0)
            card.pack_end(actions, False, False, 0)
            return card

        def _open_detail(self, item: dict[str, str]):
            for c in self._detail_box.get_children():
                self._detail_box.remove(c)
            back = Gtk.Button(label="← Kembali")
            back.get_style_context().add_class("fs-pill-subtle")
            back.set_halign(Gtk.Align.START)
            back.connect("clicked", lambda *_: self._stack.set_visible_child_name("browse"))
            self._detail_box.pack_start(back, False, False, 0)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
            hdr.pack_start(Gtk.Image.new_from_icon_name(item.get("icon", "application-x-executable"), Gtk.IconSize.DIALOG), False, False, 0)
            info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            t = Gtk.Label(xalign=0)
            t.set_markup(f"<span size='xx-large' weight='bold'>{GLib.markup_escape_text(item['name'])}</span>")
            sub = Gtk.Label(label=f"Sumber: {item['source'].upper()}  •  Paket: {item.get('package') or 'Lokal'}", xalign=0)
            sub.set_opacity(0.75)
            info_col.pack_start(t, False, False, 0)
            info_col.pack_start(sub, False, False, 0)
            hdr.pack_start(info_col, True, True, 0)

            installed = is_app_installed(item, self._flatpaks)
            if installed:
                rm_btn = Gtk.Button(label="Hapus")
                rm_btn.get_style_context().add_class("fs-pill-subtle")
                rm_btn.set_sensitive(not self._busy)
                rm_btn.connect("clicked", lambda _b, it=item: self._on_uninstall(it))
                hdr.pack_end(rm_btn, False, False, 0)
                launch_cmd = build_launch_command(item)
                if launch_cmd:
                    open_btn = Gtk.Button(label="Buka Aplikasi")
                    open_btn.get_style_context().add_class("fs-pill-open")
                    open_btn.connect("clicked", lambda _b, c=launch_cmd: subprocess.Popen(c, start_new_session=True))
                    hdr.pack_end(open_btn, False, False, 0)
            else:
                btn_label = "Pilih File..." if item["source"] in ("wine", "apk") else "Pasang Sekarang"
                get_btn = Gtk.Button(label=btn_label)
                get_btn.get_style_context().add_class("fs-pill-get")
                get_btn.set_sensitive(not self._busy)
                get_btn.connect("clicked", lambda _b, it=item: self._on_install(it))
                hdr.pack_end(get_btn, False, False, 0)

            self._detail_box.pack_start(hdr, False, False, 0)
            self._detail_box.pack_start(Gtk.Separator(), False, False, 4)
            desc = Gtk.Label(label=item["description"], xalign=0, wrap=True)
            self._detail_box.pack_start(desc, False, False, 0)
            self._detail_box.show_all()
            self._stack.set_visible_child_name("detail")

        def _render_items(self):
            for child in self._browse_box.get_children():
                self._browse_box.remove(child)

            q = self._search.get_text().strip()
            if self._active_cat == "Jelajah" and not q and self._live_results is None:
                self._browse_box.pack_start(self._build_hero_bento(), False, False, 0)

            sec_title = Gtk.Label(xalign=0)
            heading = f"Hasil Pencarian '{q}'" if self._live_results is not None else (
                "Aplikasi Pilihan & Esensial" if self._active_cat == "Jelajah" else self._active_cat
            )
            sec_title.set_markup(f"<span size='large' weight='bold'>{GLib.markup_escape_text(heading)}</span>")
            self._browse_box.pack_start(sec_title, False, False, 0)

            items = self._collect_display_items()
            if not items:
                lbl = Gtk.Label(label="Tidak ada item ditemukan. Tekan Enter pada kotak pencarian untuk mencari di APT & Flathub.", xalign=0)
                lbl.set_opacity(0.75)
                self._browse_box.pack_start(lbl, False, False, 0)
                self._browse_box.show_all()
                return

            flow = Gtk.FlowBox()
            flow.set_valign(Gtk.Align.START)
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_min_children_per_line(2)
            flow.set_max_children_per_line(4)
            flow.set_column_spacing(12)
            flow.set_row_spacing(12)
            for item in items:
                flow.add(self._make_app_card(item))
            self._browse_box.pack_start(flow, True, True, 0)
            self._browse_box.show_all()

        def _append_log(self, text: str):
            end = self._log_buf.get_end_iter()
            self._log_buf.insert(end, text)
            return False

        def _run_stream(self, cmd: list[str], title: str):
            self._busy = True
            self._spinner.show()
            self._spinner.start()
            self._render_items()
            self._log_buf.set_text(f"=== {title} ===\n")
            self._status.set_text(title)

            def worker():
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                assert proc.stdout is not None
                for line in proc.stdout:
                    GLib.idle_add(self._append_log, line)
                rc = proc.wait()
                GLib.idle_add(self._on_op_done, title, rc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_op_done(self, title: str, rc: int):
            self._busy = False
            self._spinner.stop()
            self._spinner.hide()
            self._flatpaks = get_installed_flatpaks()
            self._status.set_text(f"Selesai: {title}" if rc == 0 else f"Dibatalkan/gagal: {title}")
            self._render_items()
            self._check_updates_async(silent=True)
            return False

        def _on_install(self, item: dict[str, str]):
            local_file = ""
            if item["source"] in ("wine", "apk"):
                fc = Gtk.FileChooserDialog(
                    title=f"Pilih file untuk {item['name']}",
                    parent=self,
                    action=Gtk.FileChooserAction.OPEN,
                )
                fc.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
                flt = Gtk.FileFilter()
                if item["source"] == "wine":
                    flt.set_name("Installer Windows (*.exe, *.msi)")
                    flt.add_pattern("*.exe")
                    flt.add_pattern("*.msi")
                else:
                    flt.set_name("Paket Android (*.apk)")
                    flt.add_pattern("*.apk")
                fc.add_filter(flt)
                resp = fc.run()
                local_file = fc.get_filename() or ""
                fc.destroy()
                if resp != Gtk.ResponseType.OK or not local_file:
                    return

            if item["source"] == "github":
                self._install_github_release(item)
                return

            cmd = build_install_command(item, local_file=local_file)
            if item["source"] in ("wine", "apk"):
                subprocess.Popen(cmd)
                self._status.set_text(f"Menjalankan {item['name']}...")
                return
            self._run_stream(cmd, f"Memasang {item['name']} ({item['source']})")

        def _install_github_release(self, item: dict[str, str]):
            slug = item["package"]
            self._busy = True
            self._spinner.show()
            self._spinner.start()
            self._render_items()
            self._log_buf.set_text(f"=== Mengunduh rilis terbaru GitHub: {slug} ===\n")
            self._status.set_text(f"Mengambil info rilis {slug}...")

            def worker():
                try:
                    rel = _github_api_json(f"https://api.github.com/repos/{slug}/releases/latest")
                    asset = pick_github_linux_asset(rel)
                    if not asset:
                        GLib.idle_add(self._append_log, "Tidak ditemukan aset Linux (.deb / .AppImage) x86_64 pada rilis terbaru.\n")
                        GLib.idle_add(self._on_op_done, f"Pasang {slug}", 1)
                        return

                    GLib.idle_add(self._append_log, f"Rilis {asset['tag']}: mengunduh {asset['name']}...\n")
                    safe_slug = slug.replace("/", "__")
                    app_dir = GITHUB_APP_DIR / safe_slug
                    app_dir.mkdir(parents=True, exist_ok=True)
                    dest = app_dir / asset["name"]
                    req = urllib.request.Request(asset["url"], headers={"User-Agent": "FlowMint-Store/1.0"})
                    with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out_f:
                        shutil.copyfileobj(resp, out_f)

                    reg = load_github_registry()
                    if asset["kind"] == "deb":
                        GLib.idle_add(self._append_log, f"Memasang paket .deb via apt...\n")
                        deb_pkg = subprocess.run(
                            ["dpkg-deb", "-f", str(dest), "Package"], capture_output=True, text=True, check=False
                        ).stdout.strip()
                        proc = subprocess.Popen(
                            ["pkexec", "apt-get", "install", "-y", str(dest)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                        )
                        assert proc.stdout is not None
                        for line in proc.stdout:
                            GLib.idle_add(self._append_log, line)
                        rc = proc.wait()
                        if rc == 0:
                            reg[slug] = {
                                "name": item["name"],
                                "tag": asset["tag"],
                                "asset": asset["name"],
                                "kind": "deb",
                                "deb_pkg": deb_pkg,
                                "exec": deb_pkg,
                            }
                            save_github_registry(reg)
                        GLib.idle_add(self._on_op_done, f"Pasang {item['name']} ({asset['tag']})", rc)
                    else:
                        dest.chmod(0o755)
                        desk = pathlib.Path.home() / f".local/share/applications/flowmint-gh-{safe_slug}.desktop"
                        desk.parent.mkdir(parents=True, exist_ok=True)
                        desk.write_text(
                            f"[Desktop Entry]\nType=Application\nName={item['name']}\nExec={dest}\nIcon=emblem-downloads\nTerminal=false\nCategories=Utility;\n",
                            encoding="utf-8",
                        )
                        reg[slug] = {
                            "name": item["name"],
                            "tag": asset["tag"],
                            "asset": asset["name"],
                            "kind": "appimage",
                            "exec": str(dest),
                            "desktop": str(desk),
                        }
                        save_github_registry(reg)
                        GLib.idle_add(self._append_log, f"AppImage terpasang di {dest}\n")
                        GLib.idle_add(self._on_op_done, f"Pasang {item['name']} ({asset['tag']})", 0)
                except Exception as exc:
                    GLib.idle_add(self._append_log, f"Galat GitHub: {exc}\n")
                    GLib.idle_add(self._on_op_done, f"Pasang {slug}", 1)

            threading.Thread(target=worker, daemon=True).start()

        def _on_uninstall(self, item: dict[str, str]):
            dlg = Gtk.MessageDialog(
                transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.YES_NO, text=f"Hapus '{item['name']}'?",
            )
            dlg.format_secondary_text(f"Sumber: {item['source']} ({item['package']})")
            resp = dlg.run()
            dlg.destroy()
            if resp != Gtk.ResponseType.YES:
                return

            if item["source"] == "wine-prefix":
                target = pathlib.Path(item["package"])
                if target.is_dir():
                    shutil.rmtree(target)
                self._status.set_text(f"Prefix Wine dihapus: {target.name}")
                self._render_items()
                return

            if item["source"] == "github":
                reg = load_github_registry()
                entry = reg.pop(item["package"], {})
                save_github_registry(reg)
                if entry.get("kind") == "appimage":
                    app_dir = GITHUB_APP_DIR / item["package"].replace("/", "__")
                    if app_dir.is_dir():
                        shutil.rmtree(app_dir)
                    if entry.get("desktop"):
                        pathlib.Path(entry["desktop"]).unlink(missing_ok=True)
                    self._status.set_text(f"Aplikasi GitHub dihapus: {item['name']}")
                    self._render_items()
                    return
                if entry.get("kind") == "deb" and entry.get("deb_pkg"):
                    self._run_stream(["pkexec", "apt-get", "remove", "-y", entry["deb_pkg"]], f"Menghapus {item['name']}")
                    return
                self._render_items()
                return

            cmd = build_uninstall_command(item)
            if cmd:
                self._run_stream(cmd, f"Menghapus {item['name']} ({item['source']})")

    win = FlowStoreWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui())
