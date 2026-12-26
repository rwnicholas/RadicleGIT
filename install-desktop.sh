#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"

mkdir -p "$DESKTOP_DIR" "$ICON_DIR"
chmod +x "$APP_DIR/radiclegit"

cp "$APP_DIR/radiclegit_app/web/icon.svg" "$ICON_DIR/radiclegit.svg"

cat > "$DESKTOP_DIR/radiclegit.desktop" <<EOF
[Desktop Entry]
Name=RadicleGIT
Comment=GitHub Desktop-style client with complete Git & Radicle CLI integration
Exec=$APP_DIR/radiclegit
Icon=radiclegit
Terminal=false
Type=Application
Categories=Development;RevisionControl;
StartupWMClass=radiclegit
EOF

echo "Installed desktop entry at $DESKTOP_DIR/radiclegit.desktop"
