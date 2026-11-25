#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F10 Flow Store — Standalone GTK3 app store (live APT + Flathub search, Wine, APK, uninstall, live log)."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading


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
    return results


def is_app_installed(item: dict[str, str], flatpaks: dict[str, str]) -> bool:
    src = item.get("source", "")
    if src == "apt":
        bin_name = item.get("binary", "")
        if bin_name and shutil.which(bin_name):
            return True
        res = subprocess.run(["dpkg", "-s", item["package"]], capture_output=True, check=False)
        return res.returncode == 0
    if src == "flatpak":
        return item["package"] in flatpaks or (bool(item.get("binary")) and bool(shutil.which(item["binary"])))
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


def build_uninstall_command(item: dict[str, str]) -> list[str]:
    src = item["source"]
    if src == "apt":
        return ["pkexec", "apt-get", "remove", "-y", item["package"]]
    if src == "flatpak":
        return ["flatpak", "uninstall", "-y", item["package"]]
    return []


def run_gui() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    class FlowStoreWindow(Gtk.Window):
        def __init__(self):
            super().__init__(title="FlowMint Store")
            self.set_default_size(940, 580)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("system-software-install")

            self._catalog = load_catalog()
            self._flatpaks = get_installed_flatpaks()
            self._active_cat = "Semua"
            self._live_results: list[dict[str, str]] | None = None
            self._busy = False

            hb = Gtk.HeaderBar()
            hb.set_show_close_button(True)
            hb.set_title("FlowMint Store")

            search_box = Gtk.Box(spacing=6)
            self._search = Gtk.SearchEntry()
            self._search.set_placeholder_text("Cari katalog atau tekan Enter untuk cari seluruh APT & Flathub...")
            self._search.set_size_request(360, -1)
            self._search.connect("search-changed", self._on_search_local)
            self._search.connect("activate", lambda _w: self._on_search_live())
            search_btn = Gtk.Button(label="Cari Semua")
            search_btn.connect("clicked", lambda _w: self._on_search_live())
            search_box.pack_start(self._search, True, True, 0)
            search_box.pack_start(search_btn, False, False, 0)
            hb.set_custom_title(search_box)
            self.set_titlebar(hb)

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self.add(root)

            body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            root.pack_start(body, True, True, 0)

            cats = [
                "Semua",
                "Terpasang",
                "Browser",
                "Produktivitas",
                "Multimedia",
                "Pengembangan",
                "Windows (Wine)",
                "Android (APK)",
            ]
            sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            sidebar.set_border_width(10)
            sidebar.set_size_request(175, -1)
            for cat in cats:
                btn = Gtk.Button(label=cat)
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.connect("clicked", lambda _w, c=cat: self._select_category(c))
                sidebar.pack_start(btn, False, False, 0)

            body.pack_start(sidebar, False, False, 0)
            body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

            paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
            paned.set_position(370)

            self._list_box = Gtk.ListBox()
            self._list_box.set_selection_mode(Gtk.SelectionMode.NONE)
            scroll = Gtk.ScrolledWindow()
            scroll.add(self._list_box)
            paned.pack1(scroll, True, False)

            self._log_buf = Gtk.TextBuffer()
            self._log_buf.set_text("Siap. Ketik nama aplikasi lalu tekan Enter untuk mencari seluruh repositori APT & Flathub.")
            log_view = Gtk.TextView(buffer=self._log_buf)
            log_view.set_editable(False)
            log_view.set_monospace(True)
            log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            log_scroll = Gtk.ScrolledWindow()
            log_scroll.add(log_view)
            paned.pack2(log_scroll, True, False)

            body.pack_start(paned, True, True, 0)

            self._status = Gtk.Label(label="Siap.", xalign=0)
            self._status.set_margin_start(12)
            self._status.set_margin_top(6)
            self._status.set_margin_bottom(6)
            root.pack_start(Gtk.Separator(), False, False, 0)
            root.pack_start(self._status, False, False, 0)

            self._render_items()

        def _select_category(self, cat: str):
            self._active_cat = cat
            self._live_results = None
            self._render_items()

        def _on_search_local(self, entry):
            if not entry.get_text().strip():
                self._live_results = None
            self._render_items()

        def _on_search_live(self):
            q = self._search.get_text().strip()
            if len(q) < 2:
                self._status.set_text("Masukkan minimal 2 huruf untuk mencari di APT & Flathub.")
                return
            self._status.set_text(f"Mencari '{q}' di seluruh repositori APT & Flathub...")

            def worker():
                found = search_live_repos(q)
                GLib.idle_add(self._on_live_results, q, found)

            threading.Thread(target=worker, daemon=True).start()

        def _on_live_results(self, q: str, items: list[dict[str, str]]):
            self._live_results = items
            self._status.set_text(f"Ditemukan {len(items)} paket untuk '{q}' (APT & Flathub).")
            self._render_items()
            return False

        def _collect_display_items(self) -> list[dict[str, str]]:
            q = self._search.get_text().strip().lower()
            if self._live_results is not None:
                return self._live_results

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
                items.extend(list_wine_prefixes())
                if q:
                    items = [i for i in items if q in i["name"].lower() or q in i["description"].lower()]
                return items

            out = []
            for it in self._catalog:
                if self._active_cat != "Semua" and it["category"] != self._active_cat:
                    continue
                if q and q not in it["name"].lower() and q not in it["description"].lower():
                    continue
                out.append(it)
            return out

        def _render_items(self):
            for child in self._list_box.get_children():
                self._list_box.remove(child)

            items = self._collect_display_items()
            if not items:
                lbl = Gtk.Label(label="Tidak ada hasil. Tekan Enter untuk mencari di seluruh repositori APT & Flathub.")
                lbl.set_margin_top(24)
                self._list_box.add(lbl)
                self._list_box.show_all()
                return

            for item in items:
                installed = is_app_installed(item, self._flatpaks)
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                row.set_border_width(8)
                row.pack_start(
                    Gtk.Image.new_from_icon_name(item.get("icon", "application-x-executable"), Gtk.IconSize.DND),
                    False, False, 0,
                )

                text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                title = Gtk.Label(xalign=0)
                badge = item["source"].upper()
                title.set_markup(f"<b>{GLib.markup_escape_text(item['name'])}</b>  <small>[{badge}]</small>")
                desc = Gtk.Label(label=item["description"], xalign=0)
                desc.set_line_wrap(True)
                text_col.pack_start(title, False, False, 0)
                text_col.pack_start(desc, False, False, 0)
                row.pack_start(text_col, True, True, 0)

                if installed:
                    rm_btn = Gtk.Button(label="Hapus")
                    rm_btn.get_style_context().add_class("destructive-action")
                    rm_btn.set_sensitive(not self._busy)
                    rm_btn.connect("clicked", lambda _b, it=item: self._on_uninstall(it))
                    row.pack_end(rm_btn, False, False, 0)
                else:
                    btn_label = "Pilih File..." if item["source"] in ("wine", "apk") else "Pasang"
                    btn = Gtk.Button(label=btn_label)
                    btn.get_style_context().add_class("suggested-action")
                    btn.set_sensitive(not self._busy)
                    btn.connect("clicked", lambda _b, it=item: self._on_install(it))
                    row.pack_end(btn, False, False, 0)

                self._list_box.add(row)
            self._list_box.show_all()

        def _append_log(self, text: str):
            end = self._log_buf.get_end_iter()
            self._log_buf.insert(end, text)
            return False

        def _run_stream(self, cmd: list[str], title: str):
            self._busy = True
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
            self._flatpaks = get_installed_flatpaks()
            self._status.set_text(f"Selesai: {title}" if rc == 0 else f"Dibatalkan/gagal: {title}")
            self._render_items()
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

            cmd = build_install_command(item, local_file=local_file)
            if item["source"] in ("wine", "apk"):
                subprocess.Popen(cmd)
                self._status.set_text(f"Menjalankan {item['name']}...")
                return
            self._run_stream(cmd, f"Memasang {item['name']} ({item['source']})")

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
