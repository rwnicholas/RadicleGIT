#!/usr/bin/env bash
# Helper to pin the published GitHub Release tarball's SHA-256 & size into
# io.github.rwnicholas.RadicleGIT.yml and optionally sync the package into a
# local flatpark/flatpark checkout.
#
# Usage:
#   ./packaging/flatpak/sync-to-flatpark.sh [PATH_TO_FLATPARK_CHECKOUT]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="rwnicholas/RadicleGIT"
APP_ID="io.github.rwnicholas.RadicleGIT"

rel="$(curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} \
        "https://api.github.com/repos/$REPO/releases/latest")"
version="$(jq -r '.tag_name | ltrimstr("v")' <<<"$rel")"
release_date="$(jq -r '.published_at | split("T")[0]' <<<"$rel")"
asset_json="$(jq -e --arg v "$version" \
  '[.assets[] | select(.name == ("radiclegit-v" + $v + ".tar.gz"))] |
   if length == 1 then .[0] else error("asset not found") end' <<<"$rel")"

app_url="$(jq -r '.browser_download_url' <<<"$asset_json")"
app_size="$(jq -r '.size' <<<"$asset_json")"
app_sha="$(jq -r '(.digest // "") | ltrimstr("sha256:")' <<<"$asset_json")"

if [ -z "$app_sha" ]; then
  tmp_tar="$(mktemp)"
  trap 'rm -f "$tmp_tar"' EXIT
  curl -fsSL "$app_url" -o "$tmp_tar"
  app_sha="$(sha256sum "$tmp_tar" | awk '{print $1}')"
  app_size="$(stat -c%s "$tmp_tar")"
fi

echo "Resolved RadicleGIT v${version} (${release_date}): sha256=${app_sha} size=${app_size}"

# Update the manifest pins in-place
python3 - "$SCRIPT_DIR/${APP_ID}.yml" "$app_url" "$app_sha" "$app_size" <<'PY'
import re, sys
from pathlib import Path

manifest_path, url, sha, size = sys.argv[1:5]
text = Path(manifest_path).read_text(encoding="utf-8")

def repl_block(m):
    block = m.group(0)
    block = re.sub(r'(url:\s*).*', rf'\g<1>{url}', block)
    block = re.sub(r'(sha256:\s*).*', rf'\g<1>{sha}', block)
    block = re.sub(r'(size:\s*).*', rf'\g<1>{size}', block)
    return block

updated = re.sub(
    r'- type: extra-data\n\s+filename: radiclegit\.tar\.gz\n(?:\s+.*\n){4,6}?(?=\s+- type:|\s+# END)',
    repl_block,
    text,
)
Path(manifest_path).write_text(updated, encoding="utf-8")
PY

if [ "${1:-}" != "" ]; then
  dest="$1/registry/${APP_ID}"
  mkdir -p "$dest"
  for f in \
    flatpark.yml \
    "${APP_ID}.yml" \
    "${APP_ID}.desktop" \
    "${APP_ID}.metainfo.xml" \
    "${APP_ID}.svg" \
    apply_extra.sh \
    radiclegit-wrapper \
    resolve-update.sh
  do
    cp "$SCRIPT_DIR/$f" "$dest/$f"
  done
  chmod +x "$dest/apply_extra.sh" "$dest/radiclegit-wrapper" "$dest/resolve-update.sh"
  echo "Copied FlatPark package to $dest"
fi
