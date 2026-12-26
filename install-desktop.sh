#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"

mkdir -p "$DESKTOP_DIR" "$ICON_DIR"
chmod +x "$APP_DIR/radiclegit"

cp "$APP_DIR/radiclegit_app/web/icon.svg" "$ICON_DIR/io.github.rwnicholas.RadicleGIT.svg"

cat > "$DESKTOP_DIR/io.github.rwnicholas.RadicleGIT.desktop" <<EOF
[Desktop Entry]
Name=RadicleGIT
GenericName=Git & Radicle Client
Comment=GitHub Desktop-style client with complete Git and Radicle CLI parity
Exec=$APP_DIR/radiclegit
Icon=io.github.rwnicholas.RadicleGIT
Terminal=false
Type=Application
Categories=Development;RevisionControl;
Keywords=Git;Radicle;P2P;Version Control;Patches;Issues;Diff;
StartupWMClass=io.github.rwnicholas.RadicleGIT
EOF

echo "Installed desktop entry at $DESKTOP_DIR/io.github.rwnicholas.RadicleGIT.desktop"
