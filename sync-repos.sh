#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Sync local ThinkFlow monorepo to 10 modular GitHub repositories under ThinkFlow-Desktop.
# Usage:
#   ./sync-repos.sh                # Create missing repos & push main to all 10 repos
#   ./sync-repos.sh --tag v1.0.0   # Also create & push release tag to trigger .deb GitHub Releases
#   ./sync-repos.sh --dry-run      # Assemble all 9 component staging repos & test .deb builds locally

set -euo pipefail
umask 022

OWNER="ThinkFlow-Desktop"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAGE_BASE="/tmp/thinkflow-repos"
DRY_RUN=0
TAG_NAME=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --tag)
            TAG_NAME="${2:-}"
            if [[ -z "$TAG_NAME" ]]; then
                echo "Error: --tag membutuhkan nama tag (mis. v1.0.0)" >&2
                exit 1
            fi
            shift 2
            ;;
        *)
            echo "Argumen tidak dikenal: $1" >&2
            exit 1
            ;;
    esac
done

declare -A REPO_DESC=(
    ["thinkflow-iso"]="ThinkFlow universal Debian/Ubuntu Liquid Glass desktop monorepo & meta-packages"
    ["thinkflow-shell"]="ThinkFlow liquid glass Cinnamon shell, themes, Monochrome Line icons, cursors, and applets"
    ["thinkflow-hud"]="ThinkFlow HUD widgets: Clock Hub, Conky, Cava Visualizer, Lyrics, and Eco Mode"
    ["thinkflow-files"]="ThinkFlow Files — modern GTK3 multi-tab dual-pane file manager"
    ["thinkflow-store"]="ThinkFlow Store — curated APT, Flathub, Wine, and APK application store"
    ["thinkflow-taskmanager"]="ThinkFlow Task Manager — GTK3 process, performance, services, and ports monitor"
    ["thinkflow-settings"]="ThinkFlow Settings & Power Management — universal GTK3 system settings"
    ["thinkflow-drivers"]="ThinkFlow Drivers — universal Debian/Ubuntu hardware & driver inspector"
    ["thinkflow-update"]="ThinkFlow Update — GTK3 APT + Flatpak updater, history, and cache cleaner"
    ["thinkflow-runtime"]="ThinkFlow Runtime — unified Linux, Windows (Wine), and Android (Waydroid) launchers"
)

COMPONENTS=(
    thinkflow-shell
    thinkflow-hud
    thinkflow-files
    thinkflow-store
    thinkflow-taskmanager
    thinkflow-settings
    thinkflow-drivers
    thinkflow-update
    thinkflow-runtime
)

ensure_github_repo() {
    local repo="$1"
    local desc="${REPO_DESC[$repo]}"
    if ! gh repo view "${OWNER}/${repo}" >/dev/null 2>&1; then
        echo "Membuat repository GitHub: ${OWNER}/${repo} ..."
        gh repo create "${OWNER}/${repo}" --public --description "$desc"
    fi
}

write_component_workflow() {
    local dest="$1" pkg="$2"
    mkdir -p "${dest}/.github/workflows"
    cat > "${dest}/.github/workflows/release-deb.yml" <<EOF
name: Build & Release ${pkg} (.deb)

on:
  push:
    tags:
      - "v*"
  workflow_dispatch:
    inputs:
      version:
        description: "Package version (without leading v)"
        required: false
        default: "1.0.0"

permissions:
  contents: write

jobs:
  build-deb:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Install dpkg-deb
        run: sudo apt-get update && sudo apt-get install -y dpkg

      - name: Determine version
        id: ver
        run: |
          if [[ "\${GITHUB_REF}" == refs/tags/v* ]]; then
            echo "version=\${GITHUB_REF#refs/tags/v}" >> "\$GITHUB_OUTPUT"
          else
            echo "version=\${{ github.event.inputs.version || '1.0.0' }}" >> "\$GITHUB_OUTPUT"
          fi

      - name: Build .deb package
        run: |
          chmod +x build-deb.sh packaging/build-debs.sh
          ./build-deb.sh "\${{ steps.ver.outputs.version }}" ./dist
          for f in ./dist/*.deb; do
            dpkg-deb --info "\$f"
            dpkg-deb --contents "\$f" | head -n 30
          done

      - name: Upload Release Assets
        if: startsWith(github.ref, 'refs/tags/v')
        uses: softprops/action-gh-release@v2
        with:
          files: dist/*.deb
          generate_release_notes: true
EOF
}

stage_component() {
    local pkg="$1"
    local stage="${STAGE_BASE}/${pkg}"
    rm -rf "$stage"
    mkdir -p "$stage/packaging"

    cp "${REPO_ROOT}/LICENSE" "$stage/LICENSE"
    cp "${REPO_ROOT}/packaging/build-debs.sh" "$stage/packaging/build-debs.sh"
    chmod +x "$stage/packaging/build-debs.sh"

    cat > "$stage/build-deb.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec ./packaging/build-debs.sh "${pkg}" "\${1:-1.0.0}" "\${2:-./dist}"
EOF
    chmod +x "$stage/build-deb.sh"

    cat > "$stage/.gitignore" <<'EOF'
dist/
__pycache__/
*.pyc
EOF

    cat > "$stage/README.md" <<EOF
# ${pkg}

${REPO_DESC[$pkg]}

Bagian dari proyek **ThinkFlow** (kompatibel universal Debian/Ubuntu).

## Build \`.deb\` Lokal

\`\`\`bash
./build-deb.sh 1.0.0 ./dist
sudo apt install ./dist/${pkg}_1.0.0_all.deb
\`\`\`

## Lisensi

GPL-3.0-or-later — lihat [LICENSE](LICENSE).
EOF

    write_component_workflow "$stage" "$pkg"

    case "$pkg" in
        thinkflow-shell)
            mkdir -p "$stage/shell" "$stage/assets" "$stage/scripts"
            cp -a "${REPO_ROOT}/shell/." "$stage/shell/"
            cp -a "${REPO_ROOT}/assets/menus" "$stage/assets/"
            cp -a "${REPO_ROOT}/assets/wallpapers" "$stage/assets/"
            cp -a "${REPO_ROOT}/assets/logo" "$stage/assets/"
            cp -a "${REPO_ROOT}/scripts/flowmint-mode" "$stage/scripts/"
            ;;
        thinkflow-hud)
            mkdir -p "$stage/desktop"
            cp -a "${REPO_ROOT}/desktop/." "$stage/desktop/"
            ;;
        thinkflow-files)
            mkdir -p "$stage/apps/files" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/files/." "$stage/apps/files/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-files.desktop" "$stage/assets/desktop/"
            ;;
        thinkflow-store)
            mkdir -p "$stage/apps/store" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/store/." "$stage/apps/store/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-store.desktop" "$stage/assets/desktop/"
            ;;
        thinkflow-taskmanager)
            mkdir -p "$stage/apps/task-manager" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/task-manager/." "$stage/apps/task-manager/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-taskmanager.desktop" "$stage/assets/desktop/"
            ;;
        thinkflow-settings)
            mkdir -p "$stage/apps/settings" "$stage/apps/power" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/settings/." "$stage/apps/settings/"
            cp -a "${REPO_ROOT}/apps/power/." "$stage/apps/power/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-settings.desktop" "$stage/assets/desktop/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-power.desktop" "$stage/assets/desktop/"
            ;;
        thinkflow-drivers)
            mkdir -p "$stage/apps/drivers" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/drivers/." "$stage/apps/drivers/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-drivers.desktop" "$stage/assets/desktop/"
            ;;
        thinkflow-update)
            mkdir -p "$stage/apps/update" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/update/." "$stage/apps/update/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-update.desktop" "$stage/assets/desktop/"
            ;;
        thinkflow-runtime)
            mkdir -p "$stage/apps/app-worlds" "$stage/assets/desktop"
            cp -a "${REPO_ROOT}/apps/app-worlds/." "$stage/apps/app-worlds/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-wine-handler.desktop" "$stage/assets/desktop/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-android-handler.desktop" "$stage/assets/desktop/"
            cp -a "${REPO_ROOT}/assets/desktop/flowmint-android-window.desktop" "$stage/assets/desktop/"
            ;;
    esac

    find "$stage" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
}

push_staged_repo() {
    local repo="$1"
    local stage="${STAGE_BASE}/${repo}"
    local remote_url="https://github.com/${OWNER}/${repo}.git"
    local src_sha
    src_sha="$(git -C "$REPO_ROOT" rev-parse --short HEAD)"

    ensure_github_repo "$repo"
    git -C "$stage" init -b main >/dev/null
    git -C "$stage" add -A
    git -C "$stage" commit -m "sync(${repo}): update from thinkflow-iso (${src_sha})" >/dev/null
    git -C "$stage" remote add origin "$remote_url"
    git -C "$stage" push -u origin main --force
    if [[ -n "$TAG_NAME" ]]; then
        git -C "$stage" tag -f "$TAG_NAME"
        git -C "$stage" push -f origin "$TAG_NAME"
    fi
}

if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "=== DRY RUN: merakit 9 repo komponen & menguji build .deb ==="
    for pkg in "${COMPONENTS[@]}"; do
        stage_component "$pkg"
        (cd "${STAGE_BASE}/${pkg}" && ./build-deb.sh 1.0.0 ./dist)
    done
    echo "Dry-run berhasil untuk semua 9 komponen di ${STAGE_BASE}"
    exit 0
fi

gh auth setup-git >/dev/null 2>&1 || true

echo "=== 1. Sinkronisasi repo induk: ${OWNER}/thinkflow-iso ==="
ensure_github_repo "thinkflow-iso"
if git -C "$REPO_ROOT" remote get-url origin >/dev/null 2>&1; then
    git -C "$REPO_ROOT" remote set-url origin "https://github.com/${OWNER}/thinkflow-iso.git"
else
    git -C "$REPO_ROOT" remote add origin "https://github.com/${OWNER}/thinkflow-iso.git"
fi
git -C "$REPO_ROOT" push -u origin main
if [[ -n "$TAG_NAME" ]]; then
    git -C "$REPO_ROOT" tag -f "$TAG_NAME"
    git -C "$REPO_ROOT" push -f origin "$TAG_NAME"
fi

echo "=== 2. Sinkronisasi 9 repo komponen ThinkFlow ==="
for pkg in "${COMPONENTS[@]}"; do
    echo "--- Memproses ${OWNER}/${pkg} ---"
    stage_component "$pkg"
    push_staged_repo "$pkg"
done

echo "=== Selesai! Semua 10 repositori ThinkFlow telah disinkronkan ke GitHub (${OWNER}). ==="
