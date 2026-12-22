#!/usr/bin/env bash
# Removes Weft. Settings are kept unless --purge is given. Your projects are never touched.
set -euo pipefail
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DEST="$DATA/weft"
rm -f "$HOME/.local/bin/weft" "$DATA/applications/weft.desktop" "$DATA/man/man1/weft.1.gz" \
      "$DATA/icons/hicolor/scalable/apps/weft.svg" "$DATA/mime/packages/weft.xml"
rm -rf "$DEST"
if [ "${1:-}" = "--purge" ]; then
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/weft"
  echo "Removed app and settings."
else
  echo "Removed app. Settings remain in ${XDG_CONFIG_HOME:-$HOME/.config}/weft (use --purge to delete them)."
fi
update-mime-database "$DATA/mime" >/dev/null 2>&1 || true
update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
