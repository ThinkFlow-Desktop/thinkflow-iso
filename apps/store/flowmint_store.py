#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F10 Flow Store — Standalone GTK3 app store (live APT + Flathub search, Wine, APK, uninstall, live log)."""

import html
import json
import os
import pathlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import zipfile

GITHUB_REG_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/github-installed.json"
GITHUB_APP_DIR = pathlib.Path.home() / ".local/share/flowmint/github-apps"
LOCAL_APP_REG_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint/local-apps.json"
LOCAL_APP_DIR = pathlib.Path.home() / ".local/share/flowmint/local-apps"
LOCAL_APP_DESKTOP_DIR = pathlib.Path.home() / ".local/share/applications"
STORE_CACHE_DIR = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache")) / "flowmint/store"
PORTABLE_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar", ".zip")
FLATHUB_LOCAL_ICON_DIRS = (
    pathlib.Path("/var/lib/flatpak/appstream/flathub/x86_64/active/icons/128x128"),
    pathlib.Path("/var/lib/flatpak/appstream/flathub/x86_64/active/icons/64x64"),
    pathlib.Path.home() / ".local/share/flatpak/appstream/flathub/x86_64/active/icons/128x128",
)
META_CACHE_TTL_SEC = 6 * 3600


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


def load_local_registry(path: pathlib.Path = LOCAL_APP_REG_FILE) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_local_registry(reg: dict[str, dict[str, str]], path: pathlib.Path = LOCAL_APP_REG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=2), encoding="utf-8")
    tmp.replace(path)


def _local_app_id(filename: str) -> str:
    base = pathlib.Path(filename).name
    low = base.lower()
    suffix = next((s for s in sorted((*PORTABLE_ARCHIVE_SUFFIXES, ".appimage"), key=len, reverse=True) if low.endswith(s)), "")
    stem = base[:-len(suffix)] if suffix else pathlib.Path(base).stem
    app_id = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-_").lower()[:80]
    if not app_id:
        raise ValueError("Nama file tidak dapat dijadikan nama aplikasi.")
    return app_id


def _archive_target(root: pathlib.Path, member_name: str) -> pathlib.Path:
    relative = pathlib.PurePosixPath(member_name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts or "\\" in member_name:
        raise ValueError(f"Arsip berisi path tidak aman: {member_name}")
    base = root.resolve()
    target = root.joinpath(*relative.parts).resolve()
    if os.path.commonpath((str(base), str(target))) != str(base):
        raise ValueError(f"Arsip berisi path di luar folder: {member_name}")
    return target


def _write_archive_file(target: pathlib.Path, source, executable: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        shutil.copyfileobj(source, out)
    target.chmod(0o755 if executable else 0o644)


def extract_portable_archive(archive_path: pathlib.Path, destination: pathlib.Path) -> pathlib.Path:
    destination.mkdir(parents=True, exist_ok=False)
    try:
        if zipfile.is_zipfile(archive_path):
            with zipfile.ZipFile(archive_path) as archive:
                members = archive.infolist()
                total_size = sum(member.file_size for member in members)
                if total_size > shutil.disk_usage(destination).free:
                    raise ValueError("Arsip lebih besar daripada ruang disk yang tersedia.")
                for member in members:
                    if member.flag_bits & 0x1:
                        raise ValueError(f"Arsip terenkripsi tidak didukung: {member.filename}")
                    target = _archive_target(destination, member.filename)
                    mode = (member.external_attr >> 16) & 0xFFFF
                    file_type = stat.S_IFMT(mode)
                    if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                        raise ValueError(f"Arsip berisi tautan atau file khusus: {member.filename}")
                    if member.is_dir() or file_type == stat.S_IFDIR:
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        with archive.open(member) as source:
                            _write_archive_file(target, source, bool(mode & 0o111))
        else:
            with tarfile.open(archive_path, mode="r:*") as archive:
                members = archive.getmembers()
                total_size = sum(member.size for member in members if member.isfile())
                if total_size > shutil.disk_usage(destination).free:
                    raise ValueError("Arsip lebih besar daripada ruang disk yang tersedia.")
                for member in members:
                    target = _archive_target(destination, member.name)
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif member.isfile():
                        source = archive.extractfile(member)
                        if source is None:
                            raise ValueError(f"Tidak dapat membaca file arsip: {member.name}")
                        with source:
                            _write_archive_file(target, source, bool(member.mode & 0o111))
                    else:
                        raise ValueError(f"Arsip berisi tautan atau file khusus: {member.name}")
        return destination
    except Exception:
        shutil.rmtree(destination)
        raise


def _elf_executables(root: pathlib.Path) -> list[pathlib.Path]:
    candidates = []
    for path in root.rglob("*"):
        try:
            if not path.is_file() or not (path.stat().st_mode & 0o111):
                continue
            with path.open("rb") as stream:
                if stream.read(4) == b"\x7fELF":
                    candidates.append(path)
        except OSError:
            continue
    return candidates


def _desktop_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


def _desktop_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "")


def install_local_linux_app(
    source_path: str | pathlib.Path,
    app_root: pathlib.Path = LOCAL_APP_DIR,
    desktop_dir: pathlib.Path = LOCAL_APP_DESKTOP_DIR,
    registry_path: pathlib.Path = LOCAL_APP_REG_FILE,
) -> dict[str, str]:
    source = pathlib.Path(source_path).expanduser().resolve()
    if not source.is_file():
        raise ValueError("File aplikasi tidak ditemukan.")
    app_id = _local_app_id(source.name)
    registry = load_local_registry(registry_path)
    app_dir = app_root / app_id
    desktop_path = desktop_dir / f"thinkflow-local-{app_id}.desktop"
    if app_id in registry or app_dir.exists() or desktop_path.exists():
        raise ValueError(f"Aplikasi '{app_id}' sudah ada di Store.")

    app_name = re.sub(r"[-_]+", " ", source.name)
    for suffix in sorted((*PORTABLE_ARCHIVE_SUFFIXES, ".appimage"), key=len, reverse=True):
        if app_name.lower().endswith(suffix):
            app_name = app_name[:-len(suffix)]
            break
    app_name = app_name.strip() or app_id

    desktop_created = False
    try:
        app_root.mkdir(parents=True, exist_ok=True)
        if source.name.lower().endswith(".appimage"):
            with source.open("rb") as stream:
                if stream.read(4) != b"\x7fELF":
                    raise ValueError("File ini bukan AppImage ELF yang valid.")
            app_dir.mkdir()
            executable = app_dir / "application.AppImage"
            shutil.copy2(source, executable)
            executable.chmod(0o755)
        elif source.name.lower().endswith(PORTABLE_ARCHIVE_SUFFIXES):
            extract_portable_archive(source, app_dir)
            candidates = _elf_executables(app_dir)
            # shortcut: archives need one identifiable ELF entry point; add a chooser if multi-entry apps are needed.
            preferred = [p for p in candidates if p.name.casefold() == app_id.casefold()]
            if len(preferred) == 1:
                executable = preferred[0]
            elif len(candidates) == 1:
                executable = candidates[0]
            else:
                raise ValueError("Arsip harus berisi satu executable Linux ELF yang dapat dikenali.")
        else:
            raise ValueError("Format belum didukung. Pilih .deb, .AppImage, atau arsip tar/zip.")

        desktop_dir.mkdir(parents=True, exist_ok=True)
        with desktop_path.open("x", encoding="utf-8") as desktop_file:
            desktop_created = True
            desktop_file.write(
                "[Desktop Entry]\n"
                "Type=Application\n"
                f"Name={_desktop_value(app_name)}\n"
                f"Exec={_desktop_quote(str(executable))}\n"
                f"Path={_desktop_value(str(executable.parent))}\n"
                "Icon=application-x-executable\n"
                "Terminal=false\n"
                "Categories=Utility;\n"
            )
        entry = {
            "name": app_name,
            "source_file": source.name,
            "app_dir": str(app_dir),
            "exec": str(executable),
            "desktop": str(desktop_path),
        }
        registry[app_id] = entry
        save_local_registry(registry, registry_path)
        return {"id": app_id, **entry}
    except Exception:
        try:
            if desktop_created:
                desktop_path.unlink(missing_ok=True)
        finally:
            if app_dir.exists():
                shutil.rmtree(app_dir)
        raise


def list_local_apps(registry: dict[str, dict[str, str]] | None = None) -> list[dict[str, str]]:
    apps = registry if registry is not None else load_local_registry()
    return [
        {
            "id": f"local:{app_id}",
            "name": entry.get("name", app_id),
            "category": "Terpasang",
            "source": "local",
            "package": app_id,
            "binary": "",
            "icon": "application-x-executable",
            "description": f"Aplikasi portable dari {entry.get('source_file', 'file lokal')}",
        }
        for app_id, entry in sorted(apps.items())
        if re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", app_id)
    ]


def _github_api_json(url: str) -> Any:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "ThinkFlow-Store/1.0"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _is_https_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parsed.scheme.lower() == "https" and bool(parsed.hostname)


def parse_github_search(data: dict, limit: int = 10) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for repo in (data.get("items") or [])[:limit]:
        full = str(repo.get("full_name", "")).strip()
        if not full:
            continue
        stars = int(repo.get("stargazers_count", 0))
        desc = str(repo.get("description") or "Repositori GitHub").strip()
        owner = repo.get("owner") or {}
        items.append({
            "id": f"github:{full}",
            "name": str(repo.get("name") or full),
            "category": "Hasil Pencarian",
            "source": "github",
            "package": full,
            "binary": "",
            "icon": "emblem-downloads",
            "developer": str(owner.get("login") or full.split("/")[0]),
            "owner_type": str(owner.get("type") or ""),
            "owner_avatar": str(owner.get("avatar_url") or ""),
            "stars": stars,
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
        if not _is_https_url(url) or any(tok in low for tok in bad_tokens):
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
    if src == "local":
        return item.get("package", "") in load_local_registry()
    if src == "wine-prefix":
        return pathlib.Path(item["package"]).is_dir()
    return False


def _resolve_bin(name: str) -> str:
    local = pathlib.Path.home() / ".local/bin" / name
    if local.is_file():
        return str(local)
    found = shutil.which(name) or shutil.which(name.replace("flowmint-", "thinkflow-"))
    if found:
        return found
    usr = pathlib.Path("/usr/bin") / name
    if usr.is_file():
        return str(usr)
    return str(local)


def build_install_command(item: dict[str, str], local_file: str = "") -> list[str]:
    src = item["source"]
    if src == "apt":
        return ["pkexec", "apt-get", "install", "-y", item["package"]]
    if src == "flatpak":
        return ["flatpak", "install", "-y", "flathub", item["package"]]
    if src == "wine":
        return [_resolve_bin("flowmint-wine"), local_file]
    if src == "apk":
        return [_resolve_bin("flowmint-android"), "install", local_file]
    return []


def build_local_deb_install_command(local_file: str | pathlib.Path) -> list[str]:
    return ["pkexec", "apt", "install", "-y", str(pathlib.Path(local_file).resolve())]


def local_file_path_from_uri(uri: str) -> pathlib.Path:
    parsed = urllib.parse.urlsplit(uri)
    if parsed.scheme.lower() != "file" or parsed.netloc not in ("", "localhost") or parsed.query or parsed.fragment:
        raise ValueError("Drop hanya mendukung file lokal.")
    path = pathlib.Path(urllib.request.url2pathname(parsed.path))
    if not path.is_absolute():
        raise ValueError("Lokasi file lokal tidak valid.")
    return path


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


def build_update_command(item: dict[str, Any]) -> list[str]:
    src = item.get("source", "")
    if src == "apt":
        return ["pkexec", "apt-get", "install", "--only-upgrade", "-y", item["package"]]
    if src == "flatpak":
        return ["flatpak", "update", "-y", item["package"]]
    return []


def _exec_from_desktop_entry(pkg: str) -> list[str]:
    if not pkg:
        return []
    app_dirs = (
        pathlib.Path.home() / ".local/share/applications",
        pathlib.Path("/usr/share/applications"),
    )
    for d in app_dirs:
        p = d / f"{pkg}.desktop"
        if not p.is_file():
            continue
        try:
            for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.startswith("Exec="):
                    raw_exec = ln.split("=", 1)[1].strip()
                    parts = [tok for tok in shlex.split(raw_exec) if tok not in ("%u", "%U", "%f", "%F", "%i", "%c", "%k")]
                    if parts and (shutil.which(parts[0]) or os.path.isfile(parts[0])):
                        return parts
        except OSError:
            continue
    return []


def build_launch_command(item: dict[str, Any], gh_reg: dict[str, dict[str, str]] | None = None) -> list[str]:
    src = item.get("source", "")
    if src == "apt":
        cmd = item.get("binary") or item.get("package", "")
        if cmd and shutil.which(cmd):
            return [cmd]
        return _exec_from_desktop_entry(item.get("package", ""))
    if src == "flatpak" and item.get("package"):
        return ["flatpak", "run", item["package"]]
    if src == "github":
        reg = gh_reg if gh_reg is not None else load_github_registry()
        entry = reg.get(item.get("package", ""), {})
        exe = entry.get("exec", "")
        return [exe] if (exe and shutil.which(exe)) or (exe and os.path.isfile(exe)) else []
    if src == "local":
        entry = load_local_registry().get(item.get("package", ""), {})
        exe = pathlib.Path(entry.get("exec", "")).resolve()
        try:
            exe.relative_to(LOCAL_APP_DIR.resolve())
        except ValueError:
            return []
        return [str(exe)] if exe.is_file() and os.access(exe, os.X_OK) else []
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


def _http_get_json(url: str, timeout: int = 6) -> Any:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "ThinkFlow-Store/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def download_cached_asset(url: str, dest: pathlib.Path, timeout: int = 10) -> pathlib.Path | None:
    if not _is_https_url(url):
        return None
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "ThinkFlow-Store/1.0"})
        tmp = dest.with_suffix(".tmp")
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as out_f:
            shutil.copyfileobj(resp, out_f)
        if tmp.stat().st_size > 0:
            tmp.replace(dest)
            return dest
        tmp.unlink(missing_ok=True)
    except Exception:
        pass
    return None


def resolve_local_official_icon(
    item: dict[str, Any],
    icon_dirs: tuple[pathlib.Path, ...] = FLATHUB_LOCAL_ICON_DIRS,
    cache_dir: pathlib.Path = STORE_CACHE_DIR,
) -> pathlib.Path | None:
    app_id = str(item.get("flathub_id") or (item.get("package") if item.get("source") == "flatpak" else "") or "").strip()
    if app_id:
        for base in icon_dirs:
            cand = base / f"{app_id}.png"
            if cand.is_file():
                return cand
        cached = cache_dir / "icons" / f"{app_id}.png"
        if cached.is_file():
            return cached
    if item.get("source") == "github" and item.get("package"):
        safe_slug = str(item["package"]).replace("/", "__")
        cached_gh = cache_dir / "icons" / f"gh_{safe_slug}.png"
        if cached_gh.is_file():
            return cached_gh
    return None


def is_item_official(item: dict[str, Any], meta: dict[str, Any] | None = None) -> tuple[bool, str]:
    if meta and meta.get("verified") is True:
        label = str(meta.get("verified_label") or "").strip()
        return True, (label or "Terverifikasi pengembang resmi")
    if item.get("official") is True:
        dev = str(item.get("developer") or "pengembang").strip()
        return True, f"Resmi dari {dev}"
    if item.get("source") == "github":
        otype = str((meta or {}).get("owner_type") or item.get("owner_type") or "")
        if otype == "Organization":
            owner = str(item.get("package", "")).split("/")[0]
            return True, f"Organisasi resmi GitHub ({owner})"
    return False, ""


def format_user_count(n: int | None) -> str:
    if n is None or n <= 0:
        return "—"
    if n >= 1_000_000:
        val = f"{n / 1_000_000:.1f}".replace(".", ",")
        if val.endswith(",0"):
            val = val[:-2]
        return f"{val} jt"
    if n >= 1_000:
        val = f"{n / 1_000:.1f}".replace(".", ",")
        if val.endswith(",0"):
            val = val[:-2]
        return f"{val} rb"
    return f"{n:,}".replace(",", ".")


def strip_html_description(raw_html: str) -> str:
    if not raw_html:
        return ""
    txt = re.sub(r"<\s*br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    txt = re.sub(r"</\s*p\s*>", "\n\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<\s*li\s*>", "• ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"</\s*li\s*>", "\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt)
    lines = [ln.strip() for ln in txt.splitlines()]
    out: list[str] = []
    prev_blank = False
    for ln in lines:
        if not ln:
            if out and not prev_blank:
                out.append("")
            prev_blank = True
        else:
            out.append(ln)
            prev_blank = False
    return "\n".join(out).strip()


def parse_flathub_appstream_json(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    meta = data.get("metadata") or {}
    urls = data.get("urls") or {}
    releases = data.get("releases") or []
    verified = str(meta.get("flathub::verification::verified", "")).lower() == "true"
    v_site = str(meta.get("flathub::verification::website") or meta.get("flathub::verification::login_name") or "").strip()
    verified_label = f"Terverifikasi resmi ({v_site})" if (verified and v_site) else ("Terverifikasi pengembang resmi" if verified else "")

    screenshots: list[dict[str, str]] = []
    for sc in (data.get("screenshots") or [])[:4]:
        sizes = sc.get("sizes") or []
        if not sizes:
            continue
        sorted_sizes = sorted(sizes, key=lambda s: int(s.get("width") or 0))
        full_src = str(sorted_sizes[-1].get("src") or "")
        thumb_src = full_src
        for sz in sorted_sizes:
            if 500 <= int(sz.get("width") or 0) <= 820:
                thumb_src = str(sz.get("src") or full_src)
                break
        if full_src:
            screenshots.append({
                "url": full_src,
                "thumb": thumb_src,
                "caption": str(sc.get("caption") or "").strip(),
            })

    return {
        "summary": str(data.get("summary") or "").strip(),
        "about": strip_html_description(str(data.get("description") or "")),
        "developer": str(data.get("developer_name") or "").strip(),
        "license": str(data.get("project_license") or "").strip(),
        "homepage": str(urls.get("homepage") or "").strip(),
        "icon_url": str(data.get("icon") or "").strip(),
        "version": str((releases[0] or {}).get("version") or "").strip() if releases else "",
        "verified": verified,
        "verified_site": v_site,
        "verified_label": verified_label,
        "screenshots": screenshots,
    }


def parse_flathub_stats_json(data: dict[str, Any]) -> dict[str, int]:
    if not isinstance(data, dict):
        return {}
    return {
        "installs_total": int(data.get("installs_total") or 0),
        "installs_last_month": int(data.get("installs_last_month") or 0),
        "installs_last_7_days": int(data.get("installs_last_7_days") or 0),
    }


def _read_apt_show_details(pkg: str) -> dict[str, Any]:
    if not pkg:
        return {}
    res = subprocess.run(["apt-cache", "show", pkg], capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout:
        return {}
    info: dict[str, Any] = {}
    desc_lines: list[str] = []
    in_desc = False
    for ln in res.stdout.splitlines():
        if ln == "" and info:
            break
        if in_desc:
            if ln.startswith(" "):
                part = ln.strip()
                desc_lines.append("" if part == "." else part)
                continue
            in_desc = False
        if ln.startswith("Version:") and "version" not in info:
            info["version"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("Maintainer:") and "developer" not in info:
            info["developer"] = ln.split(":", 1)[1].split("<", 1)[0].strip()
        elif ln.startswith("Homepage:") and "homepage" not in info:
            info["homepage"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("Description"):
            in_desc = True
            first = ln.split(":", 1)[1].strip()
            if first:
                desc_lines.append(first)
    if desc_lines:
        info["about"] = "\n".join(desc_lines).strip()
    return info


def fetch_app_details(item: dict[str, Any], cache_dir: pathlib.Path = STORE_CACHE_DIR) -> dict[str, Any]:
    src = str(item.get("source") or "")
    pkg = str(item.get("package") or "")
    flathub_id = str(item.get("flathub_id") or (pkg if src == "flatpak" else "")).strip()
    cache_key = re.sub(r"[^A-Za-z0-9_.-]+", "_", flathub_id or f"{src}_{pkg}")
    meta_file = cache_dir / "meta" / f"{cache_key}.json"

    if meta_file.is_file():
        try:
            if time.time() - meta_file.stat().st_mtime < META_CACHE_TTL_SEC:
                cached = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached:
                    return cached
        except (OSError, json.JSONDecodeError):
            pass

    details: dict[str, Any] = {
        "about": str(item.get("description") or ""),
        "developer": str(item.get("developer") or ""),
        "screenshots": [],
    }

    if flathub_id:
        try:
            app_data = _http_get_json(f"https://flathub.org/api/v2/appstream/{urllib.parse.quote(flathub_id)}")
            details.update({k: v for k, v in parse_flathub_appstream_json(app_data).items() if v != ""})
        except Exception:
            pass
        try:
            stats_data = _http_get_json(f"https://flathub.org/api/v2/stats/{urllib.parse.quote(flathub_id)}")
            details.update(parse_flathub_stats_json(stats_data))
        except Exception:
            pass

    if src == "apt" and pkg:
        apt_info = _read_apt_show_details(pkg)
        for k, v in apt_info.items():
            if not details.get(k):
                details[k] = v

    if src == "github" and pkg:
        try:
            repo = _github_api_json(f"https://api.github.com/repos/{pkg}")
            owner = repo.get("owner") or {}
            details["developer"] = str(owner.get("login") or pkg.split("/")[0])
            details["owner_type"] = str(owner.get("type") or "")
            details["icon_url"] = str(owner.get("avatar_url") or "")
            details["homepage"] = str(repo.get("homepage") or repo.get("html_url") or "")
            details["stars"] = int(repo.get("stargazers_count") or 0)
            lic = repo.get("license") or {}
            details["license"] = str(lic.get("spdx_id") or lic.get("name") or "")
            details["about"] = str(repo.get("description") or details["about"])
            details["screenshots"] = [{
                "thumb": f"https://opengraph.githubassets.com/1/{pkg}",
                "url": f"https://opengraph.githubassets.com/1/{pkg}",
                "caption": f"Pratinjau repositori {pkg}",
            }]
            rel = _github_api_json(f"https://api.github.com/repos/{pkg}/releases/latest")
            details["version"] = str(rel.get("tag_name") or "")
            details["installs_total"] = sum(int(a.get("download_count") or 0) for a in (rel.get("assets") or []))
            if rel.get("body"):
                details["about"] = f"{details['about']}\n\nCatatan rilis {details['version']}:\n{str(rel['body'])[:900]}"
        except Exception:
            pass

    try:
        meta_file.parent.mkdir(parents=True, exist_ok=True)
        meta_file.write_text(json.dumps(details), encoding="utf-8")
    except OSError:
        pass
    return details


def parse_progress_percent(line: str, source: str, current_pct: int = 0) -> tuple[int, str]:
    clean = line.strip()
    if not clean:
        return current_pct, ""
    m = re.search(r"(\d{1,3})\s*%", clean)
    if m:
        pct = max(0, min(100, int(m.group(1))))
        stage = "Mengunduh & memasang..."
        low = clean.lower()
        if "download" in low or "get:" in low:
            stage = "Mengunduh paket..."
        elif "install" in low or "unpacking" in low:
            stage = "Memasang paket..."
        elif "updat" in low:
            stage = "Memperbarui paket..."
        return max(current_pct, pct), stage

    if source == "apt":
        low = clean.lower()
        if low.startswith(("get:", "hit:", "ambil:")):
            return min(45, max(current_pct + 6, 12)), "Mengunduh paket..."
        if "reading database" in low or "membaca basis data" in low:
            return max(current_pct, 50), "Membaca daftar paket..."
        if "unpacking" in low or "membongkar" in low:
            return max(current_pct, 65), "Mengekstrak paket..."
        if "setting up" in low or "menyiapkan" in low:
            return max(current_pct, 85), "Mengonfigurasi paket..."
        if "processing triggers" in low or "memproses pemicu" in low:
            return max(current_pct, 95), "Menyelesaikan pemasangan..."
    return current_pct, ""


def run_gui() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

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
    .fs-verified {
        border-radius: 999px;
        padding: 1px 6px;
        background-color: #1D9BF0;
        color: #FFFFFF;
        font-size: 10px;
        font-weight: 700;
    }
    .fs-pill-update {
        border-radius: 999px;
        padding: 4px 14px;
        background-color: #E2231A;
        background-image: none;
        border: 1px solid #F87171;
        color: #FFFFFF;
        font-weight: 600;
        box-shadow: none;
    }
    .fs-pill-update:hover {
        background-color: #B91C1C;
    }
    .fs-progress-card {
        border-radius: 12px;
        padding: 10px 14px;
        margin: 8px 14px 4px 14px;
        background-color: #14141A;
        border: 1px solid rgba(226, 35, 26, 0.55);
    }
    .fs-progress-card:hover {
        background-color: #1B1B24;
        border-color: #E2231A;
    }
    .fs-meta-tile {
        border-radius: 10px;
        padding: 10px 12px;
        background-color: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.08);
    }
    .fs-preview-frame {
        border-radius: 10px;
        padding: 4px;
        background-color: #121218;
        border: 1px solid rgba(255, 255, 255, 0.10);
    }
    .fs-preview-frame:hover {
        border-color: rgba(226, 35, 26, 0.65);
    }
    .fs-num {
        font-family: "JetBrains Mono", monospace;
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
            super().__init__(title="ThinkFlow Store")
            self.get_style_context().add_class("fs-win")
            self.set_default_size(1060, 680)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_icon_name("system-software-install")
            self.drag_dest_set(
                Gtk.DestDefaults.ALL,
                [Gtk.TargetEntry.new("text/uri-list", 0, 0)],
                Gdk.DragAction.COPY,
            )
            self.connect("drag-data-received", self._on_linux_file_drop)

            self._catalog = load_catalog()
            self._flatpaks = get_installed_flatpaks()
            self._gh_reg = load_github_registry()
            self._active_cat = "Jelajah"
            self._live_results: list[dict[str, Any]] | None = None
            self._updates: list[dict[str, str]] = []
            self._updates_by_pkg: dict[tuple[str, str], dict[str, str]] = {}
            self._busy = False
            self._active_op: dict[str, Any] | None = None
            self._current_detail_item: dict[str, Any] | None = None
            self._detail_req_id = 0
            self._prev_page = "browse"
            self._nav_buttons: dict[str, Gtk.Button] = {}

            hb = Gtk.HeaderBar()
            hb.get_style_context().add_class("fs-header")
            hb.set_show_close_button(True)
            hb.set_title("ThinkFlow Store")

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
                ("Linux (Berkas)", "system-software-install-symbolic", "Berkas Linux"),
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

            # Page 3: Active Installation View (clicked from progress card)
            self._stack.add_named(self._build_install_view(), "install")

            # Page 4: Downloads & Live Log
            log_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            log_page.set_border_width(16)
            log_hdr = Gtk.Label(xalign=0)
            log_hdr.set_markup("<span size='large' weight='bold'>Unduhan &amp; Log Operasi</span>")
            log_page.pack_start(log_hdr, False, False, 0)
            self._log_buf = Gtk.TextBuffer()
            self._log_buf.set_text("Siap. Ketik nama aplikasi lalu tekan Enter untuk mencari seluruh repositori APT, Flathub & GitHub.\n")
            log_view = Gtk.TextView(buffer=self._log_buf)
            log_view.set_editable(False)
            log_view.set_monospace(True)
            log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            log_scroll = Gtk.ScrolledWindow()
            log_scroll.add(log_view)
            log_page.pack_start(log_scroll, True, True, 0)
            self._stack.add_named(log_page, "log")

            # Special Active Download/Update Progress Card (above statusbar)
            self._progress_card_eb = self._build_progress_card()
            self._progress_card_eb.set_no_show_all(True)
            self._progress_card_eb.hide()
            root.pack_end(self._make_statusbar(), False, False, 0)
            root.pack_end(self._progress_card_eb, False, False, 0)

            self._select_category("Jelajah")
            self._check_updates_async(silent=True)

        def _make_statusbar(self) -> Gtk.Box:
            sb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            sb.get_style_context().add_class("fs-statusbar")
            self._status = Gtk.Label(label="Siap.", xalign=0)
            self._spinner = Gtk.Spinner()
            self._spinner.set_no_show_all(True)
            sb.pack_start(self._spinner, False, False, 0)
            sb.pack_start(self._status, True, True, 0)
            return sb

        def _build_progress_card(self) -> Gtk.EventBox:
            eb = Gtk.EventBox()
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.get_style_context().add_class("fs-progress-card")
            self._pc_icon = Gtk.Image.new_from_icon_name("emblem-downloads", Gtk.IconSize.LARGE_TOOLBAR)
            card.pack_start(self._pc_icon, False, False, 0)

            mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self._pc_title = Gtk.Label(xalign=0)
            self._pc_pct = Gtk.Label(label="0%")
            self._pc_pct.get_style_context().add_class("fs-num")
            top_row.pack_start(self._pc_title, True, True, 0)
            top_row.pack_end(self._pc_pct, False, False, 0)
            self._pc_bar = Gtk.ProgressBar()
            self._pc_stage = Gtk.Label(label="Menyiapkan...", xalign=0)
            self._pc_stage.set_opacity(0.78)
            mid.pack_start(top_row, False, False, 0)
            mid.pack_start(self._pc_bar, False, False, 0)
            mid.pack_start(self._pc_stage, False, False, 0)
            card.pack_start(mid, True, True, 0)

            hint = Gtk.Label(label="Klik untuk lihat instalasi →")
            hint.set_opacity(0.75)
            card.pack_end(hint, False, False, 0)

            eb.add(card)
            eb.connect("button-press-event", lambda *_: self._open_install_view())
            return eb

        def _build_install_view(self) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            box.set_border_width(20)
            top_nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            back = Gtk.Button(label="← Kembali")
            back.get_style_context().add_class("fs-pill-subtle")
            back.connect("clicked", lambda *_: self._stack.set_visible_child_name(self._prev_page))
            top_nav.pack_start(back, False, False, 0)
            box.pack_start(top_nav, False, False, 0)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            self._iv_icon = Gtk.Image.new_from_icon_name("system-software-install", Gtk.IconSize.DIALOG)
            hdr.pack_start(self._iv_icon, False, False, 0)

            meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self._iv_title = Gtk.Label(xalign=0)
            self._iv_stage = Gtk.Label(label="Menunggu operasi...", xalign=0)
            self._iv_stage.set_opacity(0.80)
            meta.pack_start(self._iv_title, False, False, 0)
            meta.pack_start(self._iv_stage, False, False, 0)
            hdr.pack_start(meta, True, True, 0)

            self._iv_pct = Gtk.Label(label="0%")
            self._iv_pct.get_style_context().add_class("fs-num")
            self._iv_open_btn = Gtk.Button(label="Buka")
            self._iv_open_btn.get_style_context().add_class("fs-pill-open")
            self._iv_open_btn.set_no_show_all(True)
            self._iv_open_btn.hide()
            self._iv_open_btn.connect("clicked", self._on_iv_open_clicked)
            hdr.pack_end(self._iv_open_btn, False, False, 0)
            hdr.pack_end(self._iv_pct, False, False, 0)
            box.pack_start(hdr, False, False, 0)

            self._iv_bar = Gtk.ProgressBar()
            box.pack_start(self._iv_bar, False, False, 0)

            self._iv_log_buf = Gtk.TextBuffer()
            iv_view = Gtk.TextView(buffer=self._iv_log_buf)
            iv_view.set_editable(False)
            iv_view.set_monospace(True)
            iv_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self._iv_log_view = iv_view
            sc = Gtk.ScrolledWindow()
            sc.add(iv_view)
            box.pack_start(sc, True, True, 0)
            return box

        def _open_install_view(self):
            cur = self._stack.get_visible_child_name()
            if cur and cur != "install":
                self._prev_page = cur
            self._stack.set_visible_child_name("install")

        def _on_iv_open_clicked(self, _btn):
            if self._active_op and self._active_op.get("item"):
                cmd = build_launch_command(self._active_op["item"], self._gh_reg)
                if cmd:
                    subprocess.Popen(cmd, start_new_session=True)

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
            self._updates_by_pkg = {(u["source"], u["package"]): u for u in upds if u.get("package")}
            if upds:
                self._upd_badge.set_text(str(len(upds)))
                self._upd_badge.show()
            else:
                self._upd_badge.hide()
            if not silent:
                self._spinner.stop()
                self._spinner.hide()
                self._status.set_text(f"{len(upds)} pembaruan tersedia." if upds else "Semua aplikasi sudah terbaru.")
            if self._stack.get_visible_child_name() == "detail" and self._current_detail_item:
                self._open_detail(self._current_detail_item)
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
                items.extend(list_local_apps())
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

        def _set_image_from_file(self, img: Gtk.Image, path: pathlib.Path, size: int) -> bool:
            if img.get_parent() is None:
                return False
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), size, size, True)
                img.set_from_pixbuf(pb)
            except Exception:
                pass
            return False

        def _make_app_icon(self, item: dict[str, Any], size: int = 48, remote_url: str = "") -> Gtk.Image:
            img = Gtk.Image()
            local_p = resolve_local_official_icon(item)
            if local_p is not None:
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(local_p), size, size, True)
                    img.set_from_pixbuf(pb)
                    return img
                except Exception:
                    pass

            icon_name = str(item.get("icon") or "application-x-executable")
            theme = Gtk.IconTheme.get_default()
            if theme and theme.has_icon(icon_name):
                try:
                    pb = theme.load_icon(icon_name, size, 0)
                    if pb:
                        img.set_from_pixbuf(pb)
                except Exception:
                    img.set_from_icon_name(icon_name, Gtk.IconSize.DIALOG)
            else:
                img.set_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)

            url = remote_url or str(item.get("owner_avatar") or "")
            app_id = str(item.get("flathub_id") or (item.get("package") if item.get("source") == "flatpak" else "") or "").strip()
            dest: pathlib.Path | None = None
            if url and app_id:
                dest = STORE_CACHE_DIR / "icons" / f"{app_id}.png"
            elif url and item.get("source") == "github" and item.get("package"):
                safe_slug = str(item["package"]).replace("/", "__")
                dest = STORE_CACHE_DIR / "icons" / f"gh_{safe_slug}.png"
            if url and dest is not None and not dest.is_file():
                def dl():
                    got = download_cached_asset(url, dest)
                    if got:
                        GLib.idle_add(self._set_image_from_file, img, got, size)
                threading.Thread(target=dl, daemon=True).start()
            return img

        def _make_verified_badge(self, item: dict[str, Any], meta: dict[str, Any] | None = None) -> Gtk.Label | None:
            official, reason = is_item_official(item, meta)
            if not official:
                return None
            badge = Gtk.Label(label="✓")
            badge.get_style_context().add_class("fs-verified")
            badge.set_tooltip_text(reason)
            badge.set_valign(Gtk.Align.CENTER)
            return badge

        def _is_active_item(self, item: dict[str, Any]) -> bool:
            if not self._active_op or self._active_op.get("done"):
                return False
            op_it = self._active_op.get("item") or {}
            return op_it.get("source") == item.get("source") and op_it.get("package") == item.get("package") and op_it.get("id") == item.get("id")

        def _get_item_state(self, item: dict[str, Any]) -> str:
            if self._is_active_item(item):
                return "busy"
            installed = is_app_installed(item, self._flatpaks, self._gh_reg)
            has_upd = bool(item.get("package")) and (item.get("source", ""), item.get("package", "")) in self._updates_by_pkg
            if installed and has_upd:
                return "update"
            if installed:
                return "installed"
            return "available"

        def _make_action_controls(self, item: dict[str, Any], detail: bool = False) -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            state = self._get_item_state(item)
            if state == "busy":
                pct = int((self._active_op or {}).get("percent", 0))
                prog_btn = Gtk.Button(label=f"Memasang {pct}%")
                prog_btn.get_style_context().add_class("fs-pill-subtle")
                prog_btn.connect("clicked", lambda *_: self._open_install_view())
                box.pack_start(prog_btn, False, False, 0)
                return box

            if state == "update":
                upd_btn = Gtk.Button(label="Perbarui")
                upd_btn.get_style_context().add_class("fs-pill-update")
                upd_btn.set_sensitive(not self._busy)
                upd_btn.connect("clicked", lambda _b, it=item: self._on_update(it))
                box.pack_start(upd_btn, False, False, 0)

            if state in ("installed", "update"):
                launch_cmd = build_launch_command(item, self._gh_reg)
                if launch_cmd:
                    open_btn = Gtk.Button(label="Buka Aplikasi" if detail else "Buka")
                    open_btn.get_style_context().add_class("fs-pill-open")
                    open_btn.connect("clicked", lambda _b, c=launch_cmd: subprocess.Popen(c, start_new_session=True))
                    box.pack_start(open_btn, False, False, 0)
                elif state == "installed":
                    lbl = Gtk.Label(label="Terpasang")
                    lbl.get_style_context().add_class("fs-badge")
                    box.pack_start(lbl, False, False, 0)

                if detail:
                    rm_btn = Gtk.Button(label="Hapus")
                    rm_btn.get_style_context().add_class("fs-pill-subtle")
                    rm_btn.set_sensitive(not self._busy)
                    rm_btn.connect("clicked", lambda _b, it=item: self._on_uninstall(it))
                    box.pack_end(rm_btn, False, False, 0)
                else:
                    rm_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.MENU)
                    rm_btn.get_style_context().add_class("fs-pill-subtle")
                    rm_btn.set_tooltip_text("Hapus aplikasi")
                    rm_btn.set_sensitive(not self._busy)
                    rm_btn.connect("clicked", lambda _b, it=item: self._on_uninstall(it))
                    box.pack_end(rm_btn, False, False, 0)
                return box

            btn_label = "Pilih File..." if item["source"] in ("wine", "apk", "portable") else ("Pasang Sekarang" if detail else "Dapatkan")
            get_btn = Gtk.Button(label=btn_label)
            get_btn.get_style_context().add_class("fs-pill-get")
            get_btn.set_sensitive(not self._busy)
            get_btn.connect("clicked", lambda _b, it=item: self._on_install(it))
            box.pack_start(get_btn, False, False, 0)
            return box

        def _make_app_card(self, item: dict[str, Any]) -> Gtk.Widget:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.get_style_context().add_class("fs-card")
            card.set_size_request(255, 138)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            ico = self._make_app_icon(item, size=44)
            top.pack_start(ico, False, False, 0)

            meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            name_lbl = Gtk.Label(xalign=0)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            name_lbl.set_markup(f"<b>{GLib.markup_escape_text(item['name'])}</b>")
            title_row.pack_start(name_lbl, False, True, 0)
            v_badge = self._make_verified_badge(item)
            if v_badge:
                title_row.pack_start(v_badge, False, False, 0)

            sub_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            badge_lbl = Gtk.Label(label=item["source"].upper(), xalign=0)
            badge_lbl.get_style_context().add_class("fs-badge")
            sub_row.pack_start(badge_lbl, False, False, 0)
            if item.get("developer"):
                dev_lbl = Gtk.Label(label=str(item["developer"]), xalign=0)
                dev_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                dev_lbl.set_opacity(0.68)
                sub_row.pack_start(dev_lbl, True, True, 0)

            meta.pack_start(title_row, False, False, 0)
            meta.pack_start(sub_row, False, False, 0)
            top.pack_start(meta, True, True, 0)

            eb = Gtk.EventBox()
            eb.add(top)
            eb.connect("button-press-event", lambda _w, _e, it=item: self._open_detail(it))
            card.pack_start(eb, False, False, 0)

            desc = Gtk.Label(label=item["description"], xalign=0, yalign=0, wrap=True)
            desc.set_lines(2)
            desc.set_ellipsize(Pango.EllipsizeMode.END)
            desc.set_opacity(0.78)
            eb_desc = Gtk.EventBox()
            eb_desc.add(desc)
            eb_desc.connect("button-press-event", lambda _w, _e, it=item: self._open_detail(it))
            card.pack_start(eb_desc, True, True, 0)

            actions = self._make_action_controls(item, detail=False)
            card.pack_end(actions, False, False, 0)
            return card

        def _make_meta_tile(self, title: str, value: str, sub: str = "") -> Gtk.Box:
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tile.get_style_context().add_class("fs-meta-tile")
            tile.set_size_request(140, -1)
            tl = Gtk.Label(xalign=0)
            tl.set_markup(f"<small><span alpha='70%'>{GLib.markup_escape_text(title)}</span></small>")
            vl = Gtk.Label(xalign=0)
            vl.set_ellipsize(Pango.EllipsizeMode.END)
            vl.set_markup(f"<span font_family='JetBrains Mono' weight='bold'>{GLib.markup_escape_text(value)}</span>")
            tile.pack_start(tl, False, False, 0)
            tile.pack_start(vl, False, False, 0)
            if sub:
                sl = Gtk.Label(label=sub, xalign=0)
                sl.set_ellipsize(Pango.EllipsizeMode.END)
                sl.set_opacity(0.68)
                tile.pack_start(sl, False, False, 0)
            return tile

        def _show_preview_lightbox(self, img_path: pathlib.Path, caption: str):
            dlg = Gtk.Dialog(title=caption or "Pratinjau Aplikasi", transient_for=self, flags=Gtk.DialogFlags.MODAL)
            dlg.add_button("Tutup", Gtk.ResponseType.CLOSE)
            box = dlg.get_content_area()
            box.set_border_width(10)
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(img_path), 900, 540, True)
                box.add(Gtk.Image.new_from_pixbuf(pb))
            except Exception:
                box.add(Gtk.Label(label="Gagal memuat gambar pratinjau."))
            dlg.show_all()
            dlg.run()
            dlg.destroy()

        def _populate_detail_meta(self, req_id: int, item: dict[str, Any], details: dict[str, Any]):
            if req_id != self._detail_req_id:
                return False

            if details.get("icon_url") and self._detail_icon_box.get_children():
                old_ico = self._detail_icon_box.get_children()[0]
                if resolve_local_official_icon(item) is None:
                    self._detail_icon_box.remove(old_ico)
                    self._detail_icon_box.pack_start(self._make_app_icon(item, size=72, remote_url=str(details["icon_url"])), False, False, 0)
                    self._detail_icon_box.show_all()

            for c in self._detail_badge_box.get_children():
                self._detail_badge_box.remove(c)
            vb = self._make_verified_badge(item, details)
            if vb:
                self._detail_badge_box.pack_start(vb, False, False, 0)
                self._detail_badge_box.show_all()

            dev_name = str(details.get("developer") or item.get("developer") or "Komunitas")
            v_site = str(details.get("verified_site") or "")
            dev_line = f"oleh {dev_name}" + (f" ({v_site})" if v_site else "")
            self._detail_dev_lbl.set_text(dev_line)

            for c in self._detail_stats_row.get_children():
                self._detail_stats_row.remove(c)
            installs = details.get("installs_total")
            stars = details.get("stars")
            if installs and int(installs) > 0:
                u_val = format_user_count(int(installs))
                u_sub = "Unduhan GitHub" if item["source"] == "github" else "Unduhan Flathub"
            elif stars and int(stars) > 0:
                u_val = f"★ {format_user_count(int(stars))}"
                u_sub = "Bintang GitHub"
            else:
                u_val = "—"
                u_sub = "Statistik resmi"

            self._detail_stats_row.pack_start(self._make_meta_tile("Pengguna Resmi", u_val, u_sub), True, True, 0)
            self._detail_stats_row.pack_start(self._make_meta_tile("Versi", str(details.get("version") or "Terbaru")), True, True, 0)
            self._detail_stats_row.pack_start(self._make_meta_tile("Lisensi", str(details.get("license") or "Open Source / Standar")), True, True, 0)
            self._detail_stats_row.pack_start(self._make_meta_tile("Sumber", item["source"].upper(), item.get("package") or "Lokal"), True, True, 0)
            self._detail_stats_row.show_all()

            about_txt = str(details.get("about") or item.get("description") or "").strip()
            self._detail_about_lbl.set_text(about_txt)

            homepage = str(details.get("homepage") or "").strip()
            for c in self._detail_links_box.get_children():
                self._detail_links_box.remove(c)
            if homepage.startswith(("https://", "http://")):
                site_btn = Gtk.Button(label="Buka Situs Resmi ↗")
                site_btn.get_style_context().add_class("fs-pill-subtle")
                site_btn.connect("clicked", lambda _b, u=homepage: subprocess.Popen(["xdg-open", u], start_new_session=True))
                self._detail_links_box.pack_start(site_btn, False, False, 0)
                self._detail_links_box.show_all()

            for c in self._detail_preview_row.get_children():
                self._detail_preview_row.remove(c)
            shots = details.get("screenshots") or []
            if not shots:
                empty_p = Gtk.Label(label="Pratinjau gambar tidak tersedia untuk paket ini.", xalign=0)
                empty_p.set_opacity(0.65)
                self._detail_preview_row.pack_start(empty_p, False, False, 0)
                self._detail_preview_row.show_all()
                return False

            for idx, sc in enumerate(shots):
                thumb_url = str(sc.get("thumb") or sc.get("url") or "")
                full_url = str(sc.get("url") or thumb_url)
                caption = str(sc.get("caption") or item["name"])
                if not thumb_url:
                    continue
                frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                frame.get_style_context().add_class("fs-preview-frame")
                img_w = Gtk.Image.new_from_icon_name("image-x-generic", Gtk.IconSize.DIALOG)
                img_w.set_size_request(300, 174)
                frame.pack_start(img_w, False, False, 0)
                eb = Gtk.EventBox()
                eb.add(frame)
                eb.set_tooltip_text(caption or "Klik untuk perbesar")
                self._detail_preview_row.pack_start(eb, False, False, 0)

                key = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{item.get('flathub_id') or item.get('package') or item['id']}_{idx}")
                t_dest = STORE_CACHE_DIR / "previews" / f"{key}_thumb.png"
                f_dest = STORE_CACHE_DIR / "previews" / f"{key}_full.png"

                def load_shot(t_u=thumb_url, f_u=full_url, td=t_dest, fd=f_dest, iw=img_w, box_eb=eb, cap=caption, rid=req_id):
                    got = download_cached_asset(t_u, td, timeout=12)
                    if not got or rid != self._detail_req_id:
                        return
                    def apply_shot():
                        if rid != self._detail_req_id or iw.get_parent() is None:
                            return False
                        try:
                            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(got), 320, 186, True)
                            iw.set_from_pixbuf(pb)
                        except Exception:
                            return False
                        def on_click(_w, _e):
                            target = got
                            if f_u != t_u:
                                full_got = download_cached_asset(f_u, fd, timeout=12)
                                if full_got:
                                    target = full_got
                            self._show_preview_lightbox(target, cap)
                        box_eb.connect("button-press-event", on_click)
                        return False
                    GLib.idle_add(apply_shot)

                threading.Thread(target=load_shot, daemon=True).start()

            self._detail_preview_row.show_all()
            return False

        def _open_detail(self, item: dict[str, Any]):
            self._current_detail_item = item
            self._detail_req_id += 1
            req_id = self._detail_req_id

            for c in self._detail_box.get_children():
                self._detail_box.remove(c)
            back = Gtk.Button(label="← Kembali")
            back.get_style_context().add_class("fs-pill-subtle")
            back.set_halign(Gtk.Align.START)
            back.connect("clicked", lambda *_: self._stack.set_visible_child_name("browse"))
            self._detail_box.pack_start(back, False, False, 0)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
            self._detail_icon_box = Gtk.Box()
            self._detail_icon_box.pack_start(self._make_app_icon(item, size=72), False, False, 0)
            hdr.pack_start(self._detail_icon_box, False, False, 0)

            info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            t = Gtk.Label(xalign=0)
            t.set_markup(f"<span size='xx-large' weight='bold'>{GLib.markup_escape_text(item['name'])}</span>")
            title_row.pack_start(t, False, False, 0)
            self._detail_badge_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            vb = self._make_verified_badge(item)
            if vb:
                self._detail_badge_box.pack_start(vb, False, False, 0)
            title_row.pack_start(self._detail_badge_box, False, False, 0)

            self._detail_dev_lbl = Gtk.Label(
                label=f"oleh {item.get('developer') or 'Memuat info pengembang...'}",
                xalign=0,
            )
            self._detail_dev_lbl.set_opacity(0.78)
            info_col.pack_start(title_row, False, False, 0)
            info_col.pack_start(self._detail_dev_lbl, False, False, 0)
            hdr.pack_start(info_col, True, True, 0)

            hdr.pack_end(self._make_action_controls(item, detail=True), False, False, 0)
            self._detail_box.pack_start(hdr, False, False, 0)

            self._detail_stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            self._detail_stats_row.pack_start(self._make_meta_tile("Pengguna Resmi", "Memuat...", item["source"].upper()), True, True, 0)
            self._detail_stats_row.pack_start(self._make_meta_tile("Versi", "—"), True, True, 0)
            self._detail_stats_row.pack_start(self._make_meta_tile("Lisensi", "—"), True, True, 0)
            self._detail_stats_row.pack_start(self._make_meta_tile("Sumber", item["source"].upper(), item.get("package") or "Lokal"), True, True, 0)
            self._detail_box.pack_start(self._detail_stats_row, False, False, 0)

            prev_hdr = Gtk.Label(xalign=0)
            prev_hdr.set_markup("<span size='large' weight='bold'>Pratinjau Aplikasi</span>")
            self._detail_box.pack_start(prev_hdr, False, False, 0)

            self._detail_preview_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            loading_prev = Gtk.Label(label="Mengambil pratinjau resmi...", xalign=0)
            loading_prev.set_opacity(0.68)
            self._detail_preview_row.pack_start(loading_prev, False, False, 0)
            prev_scroll = Gtk.ScrolledWindow()
            prev_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            prev_scroll.set_min_content_height(194)
            prev_scroll.add(self._detail_preview_row)
            self._detail_box.pack_start(prev_scroll, False, False, 0)

            self._detail_box.pack_start(Gtk.Separator(), False, False, 4)
            about_hdr = Gtk.Label(xalign=0)
            about_hdr.set_markup("<span size='large' weight='bold'>Tentang Aplikasi</span>")
            self._detail_box.pack_start(about_hdr, False, False, 0)

            self._detail_about_lbl = Gtk.Label(label=item["description"], xalign=0, wrap=True)
            self._detail_about_lbl.set_selectable(True)
            self._detail_box.pack_start(self._detail_about_lbl, False, False, 0)

            self._detail_links_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self._detail_box.pack_start(self._detail_links_box, False, False, 0)

            self._detail_box.show_all()
            self._stack.set_visible_child_name("detail")

            def worker():
                details = fetch_app_details(item)
                GLib.idle_add(self._populate_detail_meta, req_id, item, details)

            threading.Thread(target=worker, daemon=True).start()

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
            for buf in (self._log_buf, self._iv_log_buf):
                end = buf.get_end_iter()
                buf.insert(end, text)
            if hasattr(self, "_iv_log_view"):
                end_iv = self._iv_log_buf.get_end_iter()
                mark = self._iv_log_buf.create_mark(None, end_iv, False)
                self._iv_log_view.scroll_mark_onscreen(mark)
            return False

        def _start_active_op(self, item: dict[str, Any], title: str, action: str):
            self._active_op = {
                "item": item,
                "title": title,
                "action": action,
                "percent": 2,
                "stage": "Menyiapkan...",
                "done": False,
                "rc": None,
            }
            self._iv_log_buf.set_text(f"=== {title} ===\n")
            self._log_buf.set_text(f"=== {title} ===\n")
            self._iv_open_btn.hide()
            local_ico = resolve_local_official_icon(item)
            for img, sz in ((self._pc_icon, 32), (self._iv_icon, 56)):
                if local_ico:
                    try:
                        img.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(local_ico), sz, sz, True))
                        continue
                    except Exception:
                        pass
                img.set_from_icon_name(str(item.get("icon") or "emblem-downloads"), Gtk.IconSize.DIALOG)

            self._pc_title.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
            self._iv_title.set_markup(f"<span size='x-large' weight='bold'>{GLib.markup_escape_text(title)}</span>")
            self._progress_card_eb.show_all()
            self._update_active_op_ui(2, "Menyiapkan...")

        def _update_active_op_ui(self, pct: int, stage: str = ""):
            if not self._active_op:
                return False
            pct = max(0, min(100, int(pct)))
            self._active_op["percent"] = pct
            if stage:
                self._active_op["stage"] = stage
            cur_stage = self._active_op["stage"]
            frac = pct / 100.0
            self._pc_bar.set_fraction(frac)
            self._iv_bar.set_fraction(frac)
            self._pc_pct.set_text(f"{pct}%")
            self._iv_pct.set_text(f"{pct}%")
            self._pc_stage.set_text(cur_stage)
            self._iv_stage.set_text(cur_stage)
            return False

        def _run_stream(self, cmd: list[str], title: str, item: dict[str, Any], action: str = "install"):
            self._busy = True
            self._spinner.show()
            self._spinner.start()
            self._start_active_op(item, title, action)
            self._render_items()
            if self._stack.get_visible_child_name() == "detail" and self._current_detail_item:
                self._open_detail(self._current_detail_item)
            self._status.set_text(title)

            def worker():
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                assert proc.stdout is not None
                fd = proc.stdout.fileno()
                buf = ""
                pct = 2
                src = str(item.get("source") or "")
                while True:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        break
                    text = chunk.decode("utf-8", errors="replace")
                    buf += text
                    while "\n" in buf or "\r" in buf:
                        n_idx = buf.find("\n")
                        r_idx = buf.find("\r")
                        sep_idx = min([i for i in (n_idx, r_idx) if i >= 0])
                        line = buf[:sep_idx]
                        buf = buf[sep_idx + 1:]
                        if line.strip():
                            GLib.idle_add(self._append_log, line + "\n")
                            new_pct, stage = parse_progress_percent(line, src, pct)
                            if new_pct != pct or stage:
                                pct = new_pct
                                GLib.idle_add(self._update_active_op_ui, pct, stage)
                if buf.strip():
                    GLib.idle_add(self._append_log, buf + "\n")
                rc = proc.wait()
                GLib.idle_add(self._on_op_done, title, rc, item, action)

            threading.Thread(target=worker, daemon=True).start()

        def _on_op_done(self, title: str, rc: int, item: dict[str, Any] | None = None, action: str = "install"):
            self._busy = False
            self._spinner.stop()
            self._spinner.hide()
            self._flatpaks = get_installed_flatpaks()
            self._gh_reg = load_github_registry()

            if rc == 0 and item and action == "update" and item.get("package"):
                key = (item.get("source", ""), item.get("package", ""))
                self._updates_by_pkg.pop(key, None)
                self._updates = [u for u in self._updates if (u.get("source", ""), u.get("package", "")) != key]
                if self._updates:
                    self._upd_badge.set_text(str(len(self._updates)))
                    self._upd_badge.show()
                else:
                    self._upd_badge.hide()

            if self._active_op:
                self._active_op["done"] = True
                self._active_op["rc"] = rc
                if rc == 0:
                    self._update_active_op_ui(100, f"Selesai: {title}")
                    if action != "remove" and item and build_launch_command(item, self._gh_reg):
                        self._iv_open_btn.show()
                else:
                    self._update_active_op_ui(self._active_op.get("percent", 0), f"Dibatalkan/gagal: {title}")

            self._status.set_text(f"Selesai: {title}" if rc == 0 else f"Dibatalkan/gagal: {title}")
            self._render_items()
            if self._stack.get_visible_child_name() == "detail" and self._current_detail_item:
                self._open_detail(self._current_detail_item)
            self._check_updates_async(silent=True)
            return False

        def _on_update(self, item: dict[str, Any]):
            if item["source"] == "github":
                self._install_github_release(item, is_update=True)
                return
            cmd = build_update_command(item)
            if cmd:
                self._run_stream(cmd, f"Memperbarui {item['name']} ({item['source']})", item, action="update")

        def _install_local_portable(self, local_file: str):
            self._busy = True
            self._spinner.show()
            self._spinner.start()
            self._status.set_text("Memeriksa dan menyiapkan aplikasi lokal...")
            self._render_items()

            def worker():
                try:
                    entry = install_local_linux_app(local_file)
                except Exception as exc:
                    GLib.idle_add(self._local_portable_done, None, str(exc))
                else:
                    GLib.idle_add(self._local_portable_done, entry, "")

            threading.Thread(target=worker, daemon=True).start()

        def _local_portable_done(self, entry: dict[str, str] | None, error: str):
            self._busy = False
            self._spinner.stop()
            self._spinner.hide()
            if entry is None:
                self._status.set_text(f"Gagal memasang file lokal: {error}")
                self._render_items()
            else:
                self._status.set_text(f"Aplikasi lokal terpasang: {entry['name']}")
                self._select_category("Terpasang")
            return False

        def _install_local_linux_file(self, local_file: str) -> bool:
            path = pathlib.Path(local_file)
            if not path.is_file():
                self._status.set_text("File lokal tidak ditemukan atau bukan file biasa.")
                return False
            lower_name = path.name.lower()
            if lower_name.endswith(".deb"):
                try:
                    package = subprocess.run(
                        ["dpkg-deb", "-f", str(path), "Package"],
                        capture_output=True, text=True, check=True,
                    ).stdout.strip()
                except (OSError, subprocess.CalledProcessError) as exc:
                    self._status.set_text(f"File .deb tidak valid atau dpkg-deb tidak tersedia: {exc}")
                    return False
                if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", package):
                    self._status.set_text("Nama paket .deb tidak valid.")
                    return False
                deb_item = {
                    "id": f"apt:{package}", "name": package, "category": "Terpasang",
                    "source": "apt", "package": package, "binary": "",
                    "icon": "package-x-generic", "description": "Paket lokal yang dipasang melalui APT.",
                }
                self._run_stream(
                    build_local_deb_install_command(path),
                    f"Memasang {package} (.deb lokal)",
                    deb_item,
                    action="install",
                )
                return True
            if lower_name.endswith((".appimage", *PORTABLE_ARCHIVE_SUFFIXES)):
                self._install_local_portable(str(path))
                return True
            self._status.set_text("Format tidak didukung. Pilih .deb, .AppImage, atau arsip tar/zip.")
            return False

        def _on_linux_file_drop(self, _widget, context, _x, _y, selection_data, _info, time):
            uris = [uri for uri in (selection_data.get_uris() or []) if uri]
            success = False
            if self._busy:
                self._status.set_text("Tunggu pemasangan saat ini selesai sebelum menambahkan file lain.")
            elif len(uris) != 1:
                self._status.set_text("Lepaskan satu file Linux saja ke Store.")
            else:
                try:
                    local_path = local_file_path_from_uri(uris[0])
                except ValueError as exc:
                    self._status.set_text(str(exc))
                else:
                    success = self._install_local_linux_file(str(local_path))
            Gtk.drag_finish(context, success, False, time)
            return False

        def _on_install(self, item: dict[str, Any]):
            local_file = ""
            if item["source"] == "portable":
                fc = Gtk.FileChooserDialog(
                    title="Pilih paket atau aplikasi Linux",
                    parent=self,
                    action=Gtk.FileChooserAction.OPEN,
                )
                fc.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
                flt = Gtk.FileFilter()
                flt.set_name("Paket Linux (.deb, AppImage, tar, zip)")
                for pattern in (
                    "*.deb", "*.AppImage", "*.appimage", "*.tar.gz", "*.tgz",
                    "*.tar.xz", "*.tar.bz2", "*.tar", "*.zip",
                ):
                    flt.add_pattern(pattern)
                fc.add_filter(flt)
                resp = fc.run()
                local_file = fc.get_filename() or ""
                fc.destroy()
                if resp != Gtk.ResponseType.OK or not local_file:
                    return
                self._install_local_linux_file(local_file)
                return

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
                self._install_github_release(item, is_update=False)
                return

            cmd = build_install_command(item, local_file=local_file)
            if item["source"] in ("wine", "apk"):
                subprocess.Popen(cmd)
                self._status.set_text(f"Menjalankan {item['name']}...")
                return
            self._run_stream(cmd, f"Memasang {item['name']} ({item['source']})", item, action="install")

        def _install_github_release(self, item: dict[str, Any], is_update: bool = False):
            slug = item["package"]
            action = "update" if is_update else "install"
            verb = "Memperbarui" if is_update else "Memasang"
            title = f"{verb} {item['name']} (GitHub)"
            self._busy = True
            self._spinner.show()
            self._spinner.start()
            self._start_active_op(item, title, action)
            self._render_items()
            if self._stack.get_visible_child_name() == "detail" and self._current_detail_item:
                self._open_detail(self._current_detail_item)
            self._status.set_text(f"Mengambil info rilis {slug}...")

            def worker():
                try:
                    GLib.idle_add(self._update_active_op_ui, 5, f"Memeriksa rilis terbaru {slug}...")
                    rel = _github_api_json(f"https://api.github.com/repos/{slug}/releases/latest")
                    asset = pick_github_linux_asset(rel)
                    if not asset:
                        GLib.idle_add(self._append_log, "Tidak ditemukan aset Linux (.deb / .AppImage) x86_64 pada rilis terbaru.\n")
                        GLib.idle_add(self._on_op_done, title, 1, item, action)
                        return

                    GLib.idle_add(self._append_log, f"Rilis {asset['tag']}: mengunduh {asset['name']}...\n")
                    safe_slug = slug.replace("/", "__")
                    app_dir = GITHUB_APP_DIR / safe_slug
                    app_dir.mkdir(parents=True, exist_ok=True)
                    dest = app_dir / asset["name"]
                    req = urllib.request.Request(asset["url"], headers={"User-Agent": "ThinkFlow-Store/1.0"})
                    with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out_f:
                        total_len = int(resp.headers.get("Content-Length") or 0)
                        dl_bytes = 0
                        last_pct = 8
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out_f.write(chunk)
                            dl_bytes += len(chunk)
                            if total_len > 0:
                                pct = 8 + int((dl_bytes / total_len) * 62)
                                if pct > last_pct:
                                    last_pct = pct
                                    GLib.idle_add(self._update_active_op_ui, pct, f"Mengunduh {asset['name']} ({pct}%)...")

                    reg = load_github_registry()
                    if asset["kind"] == "deb":
                        GLib.idle_add(self._update_active_op_ui, 75, "Memasang paket .deb via apt...")
                        GLib.idle_add(self._append_log, "Memasang paket .deb via apt...\n")
                        deb_pkg = subprocess.run(
                            ["dpkg-deb", "-f", str(dest), "Package"], capture_output=True, text=True, check=False
                        ).stdout.strip()
                        proc = subprocess.Popen(
                            ["pkexec", "apt-get", "install", "-y", str(dest)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                        )
                        assert proc.stdout is not None
                        pct = 75
                        for line in proc.stdout:
                            GLib.idle_add(self._append_log, line)
                            new_pct, st = parse_progress_percent(line, "apt", pct)
                            if new_pct > pct:
                                pct = new_pct
                                GLib.idle_add(self._update_active_op_ui, pct, st or "Memasang paket .deb...")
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
                        GLib.idle_add(self._on_op_done, f"{verb} {item['name']} ({asset['tag']})", rc, item, action)
                    else:
                        GLib.idle_add(self._update_active_op_ui, 85, "Menyiapkan AppImage & peluncur...")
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
                        GLib.idle_add(self._on_op_done, f"{verb} {item['name']} ({asset['tag']})", 0, item, action)
                except Exception as exc:
                    GLib.idle_add(self._append_log, f"Galat GitHub: {exc}\n")
                    GLib.idle_add(self._on_op_done, title, 1, item, action)

            threading.Thread(target=worker, daemon=True).start()

        def _on_uninstall(self, item: dict[str, Any]):
            dlg = Gtk.MessageDialog(
                transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.YES_NO, text=f"Hapus '{item['name']}'?",
            )
            details = (
                "Folder aplikasi lokal akan dihapus, termasuk data yang disimpan di sana."
                if item["source"] == "local"
                else f"Sumber: {item['source']} ({item['package']})"
            )
            dlg.format_secondary_text(details)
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

            if item["source"] == "local":
                app_id = item.get("package", "")
                if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", app_id):
                    self._status.set_text("ID aplikasi lokal tidak valid.")
                    return
                registry = load_local_registry()
                if app_id not in registry:
                    self._status.set_text("Aplikasi lokal tidak ditemukan di registry.")
                    return
                app_dir = LOCAL_APP_DIR / app_id
                desktop_path = LOCAL_APP_DESKTOP_DIR / f"thinkflow-local-{app_id}.desktop"
                try:
                    if app_dir.is_dir():
                        shutil.rmtree(app_dir)
                    desktop_path.unlink(missing_ok=True)
                    registry.pop(app_id)
                    save_local_registry(registry)
                except OSError as exc:
                    self._status.set_text(f"Gagal menghapus aplikasi lokal: {exc}")
                    return
                self._status.set_text(f"Aplikasi lokal dihapus: {item['name']}")
                self._render_items()
                return

            if item["source"] == "github":
                reg = load_github_registry()
                entry = reg.pop(item["package"], {})
                save_github_registry(reg)
                self._gh_reg = reg
                if entry.get("kind") == "appimage":
                    app_dir = GITHUB_APP_DIR / item["package"].replace("/", "__")
                    if app_dir.is_dir():
                        shutil.rmtree(app_dir)
                    if entry.get("desktop"):
                        pathlib.Path(entry["desktop"]).unlink(missing_ok=True)
                    self._status.set_text(f"Aplikasi GitHub dihapus: {item['name']}")
                    self._render_items()
                    if self._stack.get_visible_child_name() == "detail" and self._current_detail_item:
                        self._open_detail(self._current_detail_item)
                    return
                if entry.get("kind") == "deb" and entry.get("deb_pkg"):
                    self._run_stream(["pkexec", "apt-get", "remove", "-y", entry["deb_pkg"]], f"Menghapus {item['name']}", item, action="remove")
                    return
                self._render_items()
                return

            cmd = build_uninstall_command(item)
            if cmd:
                self._run_stream(cmd, f"Menghapus {item['name']} ({item['source']})", item, action="remove")

    win = FlowStoreWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui())
