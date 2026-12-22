#!/usr/bin/env bash
# Builds dist/weft_<version>-1_all.deb: the app, the manual, the tutorial, examples,
# desktop entry, icon, file type and man page in one package.
# Python dependencies come from Ubuntu (python3-pyside6.*, python3-yaml), so no venv or pip.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/app/weft/__init__.py")"
REV=1
PKG="weft_${VERSION}-${REV}_all"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
D="$STAGE/$PKG"

install -d "$D/DEBIAN" "$D/usr/bin" "$D/usr/lib/weft" "$D/usr/share/applications" \
  "$D/usr/share/icons/hicolor/scalable/apps" "$D/usr/share/mime/packages" \
  "$D/usr/share/doc/weft" "$D/usr/share/man/man1" "$D/usr/share/metainfo"

# --- application (Python package, with docs/ inside for the in-app viewer)
cp -r "$ROOT/app/weft" "$D/usr/lib/weft/weft"
find "$D/usr/lib/weft" -name __pycache__ -prune -exec rm -rf {} +
find "$D/usr/lib/weft" -type f -exec chmod 644 {} +
find "$D/usr/lib/weft" -type d -exec chmod 755 {} +

cat > "$D/usr/bin/weft" <<'EOF'
#!/bin/sh
# Weft launcher (Debian package). Uses the system Python and Ubuntu's PySide6.
export PYTHONPATH="/usr/lib/weft${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m weft "$@"
EOF
chmod 755 "$D/usr/bin/weft"

# --- desktop integration
install -m 644 "$ROOT/app/weft/icon.svg" "$D/usr/share/icons/hicolor/scalable/apps/weft.svg"
cat > "$D/usr/share/mime/packages/weft.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-weft-project">
    <comment>Weft pipeline project</comment>
    <sub-class-of type="application/json"/>
    <glob pattern="*.weft"/>
    <icon name="weft"/>
  </mime-type>
</mime-info>
EOF
cat > "$D/usr/share/applications/weft.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Weft
GenericName=Nextflow Pipeline Studio
Comment=Design, generate, lint and run Nextflow DSL2 pipelines visually
Exec=weft %f
Icon=weft
Terminal=false
Categories=Science;Biology;Qt;
Keywords=nextflow;pipeline;workflow;nf-core;bioinformatics;DSL2;sequencing;
MimeType=application/x-weft-project;
StartupWMClass=weft
Actions=manual;tutorial;

[Desktop Action manual]
Name=User manual
Exec=weft --manual

[Desktop Action tutorial]
Name=Tutorial: build a bacterial genome pipeline
Exec=weft --tutorial
EOF
cat > "$D/usr/share/metainfo/weft.metainfo.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>weft</id>
  <name>Weft</name>
  <summary>Visual studio for Nextflow DSL2 pipelines</summary>
  <metadata_license>CC0-1.0</metadata_license>
  <project_license>MIT</project_license>
  <url type="homepage">https://github.com/gsumathipala/weft</url>
  <description>
    <p>Build Nextflow DSL2 bioinformatics pipelines by drawing them as graphs. Weft generates
    nf-core-style code, validates and lints it, stub-tests and runs it with live progress.</p>
  </description>
  <developer id="local.weft"><name>Weft</name></developer>
  <content_rating type="oars-1.1"/>
  <launchable type="desktop-id">weft.desktop</launchable>
  <categories><category>Science</category><category>Biology</category></categories>
  <releases><release version="$VERSION" date="$(date +%F)"/></releases>
</component>
EOF

# --- documentation
install -m 644 "$ROOT/README.md" "$D/usr/share/doc/weft/README.md"
for f in manual.md tutorial.md tutorial-pipeline.png; do
  ln -s "/usr/lib/weft/weft/docs/$f" "$D/usr/share/doc/weft/$f"
done
install -m 644 "$ROOT/packaging/copyright" "$D/usr/share/doc/weft/copyright"
printf 'weft (%s-%s) unstable; urgency=low\n\n  * App, user manual, tutorial and examples in one package.\n\n -- Saranga Sumathipala <7769916+gsumathipala@users.noreply.github.com>  %s\n' \
  "$VERSION" "$REV" "$(date -R)" | gzip -9n > "$D/usr/share/doc/weft/changelog.Debian.gz"
gzip -9n -c "$ROOT/packaging/weft.1" > "$D/usr/share/man/man1/weft.1.gz"
chmod 644 "$D/usr/share/man/man1/weft.1.gz" "$D/usr/share/doc/weft/changelog.Debian.gz"

# --- control
SIZE="$(du -sk "$D" | cut -f1)"
cat > "$D/DEBIAN/control" <<EOF
Package: weft
Version: ${VERSION}-${REV}
Architecture: all
Maintainer: Saranga Sumathipala <7769916+gsumathipala@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.11), python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets,
 python3-pyside6.qtnetwork, python3-yaml, qt6-svg-plugins
Recommends: default-jre-headless | java-runtime-headless, git
Suggests: docker.io | podman, apptainer
Section: science
Priority: optional
Homepage: https://github.com/gsumathipala/weft
Description: visual studio for Nextflow DSL2 bioinformatics pipelines
 Weft lets you build Nextflow DSL2 pipelines by drawing them as graphs, and
 turns them into standard nf-core-style pipelines: modules, subworkflows,
 configuration, parameter schema, test profile and nf-test file. It checks
 them with its own validator and with nextflow lint, stub-tests and runs them,
 and shows live task progress on every node.
 .
 Includes a full user manual and a 14-lesson tutorial (Help menu, F1), six
 example pipelines, an nf-core module library browser and process templates.
 The optional AI helper talks only to a model on this computer or the local
 network.
 .
 Nextflow itself is not packaged by Ubuntu: install it from nextflow.io.
EOF

cat > "$D/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
  python3 -m compileall -q /usr/lib/weft >/dev/null 2>&1 || true
fi
exit 0
EOF
cat > "$D/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
find /usr/lib/weft -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
exit 0
EOF
chmod 755 "$D/DEBIAN/postinst" "$D/DEBIAN/prerm"

mkdir -p "$ROOT/dist"
fakeroot dpkg-deb --build -Zxz "$D" "$ROOT/dist/$PKG.deb" >/dev/null
echo "$ROOT/dist/$PKG.deb"
