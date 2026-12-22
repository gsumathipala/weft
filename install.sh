#!/usr/bin/env bash
# Installs Weft (visual Nextflow studio) for the current user (no root needed).
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DEST="$DATA/weft"
BIN="$HOME/.local/bin"
PY="${PYTHON:-python3}"

echo "Installing to $DEST"
mkdir -p "$DEST" "$BIN" "$DATA/applications" "$DATA/icons/hicolor/scalable/apps" "$DATA/mime/packages"

if [ ! -x "$DEST/venv/bin/python" ]; then
  echo "Creating virtual environment…"
  "$PY" -m venv "$DEST/venv"
fi
"$DEST/venv/bin/pip" install --quiet --upgrade pip
"$DEST/venv/bin/pip" install --quiet -r "$SRC/requirements.txt"

rm -rf "$DEST/app"
cp -r "$SRC/app" "$DEST/app"
find "$DEST/app" -name __pycache__ -prune -exec rm -rf {} +

cat > "$BIN/weft" <<LAUNCH
#!/usr/bin/env bash
export PYTHONPATH="$DEST/app\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$DEST/venv/bin/python" -m weft "\$@"
LAUNCH
chmod +x "$BIN/weft"

cp "$SRC/app/weft/icon.svg" "$DATA/icons/hicolor/scalable/apps/weft.svg"

cat > "$DATA/mime/packages/weft.xml" <<'MIME'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-weft-project">
    <comment>Weft pipeline project</comment>
    <sub-class-of type="application/json"/>
    <glob pattern="*.weft"/>
    <icon name="weft"/>
  </mime-type>
</mime-info>
MIME

cat > "$DATA/applications/weft.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Weft
GenericName=Nextflow Pipeline Studio
Comment=Design, generate, lint and run Nextflow DSL2 pipelines visually
Exec=$BIN/weft %f
Icon=weft
Terminal=false
Categories=Science;Biology;Qt;
Keywords=nextflow;pipeline;workflow;nf-core;bioinformatics;DSL2;sequencing;
MimeType=application/x-weft-project;
StartupWMClass=weft
Actions=manual;tutorial;

[Desktop Action manual]
Name=User manual
Exec=$BIN/weft --manual

[Desktop Action tutorial]
Name=Tutorial: build a bacterial genome pipeline
Exec=$BIN/weft --tutorial
DESK

mkdir -p "$DATA/man/man1"
gzip -9n -c "$SRC/packaging/weft.1" > "$DATA/man/man1/weft.1.gz"

update-mime-database "$DATA/mime" >/dev/null 2>&1 || true
update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
gtk-update-icon-cache -q "$DATA/icons/hicolor" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true

echo "Done. Start it from the application menu (Science › Weft) or run: weft"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: $BIN is not on your PATH.";; esac
command -v nextflow >/dev/null || echo "Note: nextflow was not found on PATH; set its location in Weft › Settings."
