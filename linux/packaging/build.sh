#!/bin/sh
# Baut reolink-kamera_<ver>_all.deb und reolink-kamera-<ver>-1.noarch.rpm (reines Python, keine eingebetteten Bibliotheken).
# Aufruf: linux/packaging/build.sh <version> <ausgabeordner>
set -eu
VERSION="$1"
OUT="$(realpath "${2:-.}")"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$(cd "$HERE/.." && pwd)"
REPO="$(cd "$SRC/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"

# ---------- gemeinsamer Dateibaum
ROOT="$WORK/root"
install -d "$ROOT/usr/share/reolink-kamera/reolink_kamera" "$ROOT/usr/bin" "$ROOT/usr/share/applications" \
  "$ROOT/usr/share/icons/hicolor/scalable/apps" "$ROOT/usr/share/doc/reolink-kamera"
for f in "$SRC"/reolink_kamera/*.py; do install -m 644 "$f" "$ROOT/usr/share/reolink-kamera/reolink_kamera/"; done
printf 'VERSION = "%s"\n' "$VERSION" > "$ROOT/usr/share/reolink-kamera/reolink_kamera/version.py"
install -m 755 "$HERE/reolink-kamera" "$ROOT/usr/bin/reolink-kamera"
install -m 644 "$HERE/at.reolinkpanel.Kamera.desktop" "$ROOT/usr/share/applications/"
PYTHONPATH="$SRC" python3 -c 'from reolink_kamera.icons import APP_ICON_SVG; print(APP_ICON_SVG)' \
  > "$ROOT/usr/share/icons/hicolor/scalable/apps/at.reolinkpanel.Kamera.svg"
install -m 644 "$REPO/NOTICE" "$ROOT/usr/share/doc/reolink-kamera/NOTICE"
install -m 644 "$REPO/third_party/ks-reolink-doorbell-intercom/LICENSE" "$ROOT/usr/share/doc/reolink-kamera/LICENSE.ks-reolink-doorbell-intercom"
install -m 644 "$HERE/copyright" "$ROOT/usr/share/doc/reolink-kamera/copyright"

# ---------- .deb
DEB="$WORK/deb"
cp -a "$ROOT" "$DEB"
install -d "$DEB/DEBIAN"
SIZE=$(du -sk "$DEB/usr" | cut -f1)
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" "$HERE/debian-control" > "$DEB/DEBIAN/control"
cat > "$DEB/DEBIAN/postinst" <<'X'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
exit 0
X
cp "$DEB/DEBIAN/postinst" "$DEB/DEBIAN/postrm"
chmod 755 "$DEB/DEBIAN/postinst" "$DEB/DEBIAN/postrm"
find "$DEB" -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group --build "$DEB" "$OUT/reolink-kamera_${VERSION}_all.deb"

# ---------- .rpm
RPMTOP="$WORK/rpm"
install -d "$RPMTOP/SOURCES" "$RPMTOP/SPECS" "$RPMTOP/BUILD" "$RPMTOP/RPMS" "$RPMTOP/SRPMS"
tar -C "$ROOT" -czf "$RPMTOP/SOURCES/reolink-kamera-root.tar.gz" .
sed -e "s/@VERSION@/$VERSION/" "$HERE/reolink-kamera.spec" > "$RPMTOP/SPECS/reolink-kamera.spec"
rpmbuild --define "_topdir $RPMTOP" --define "_build_id_links none" -bb "$RPMTOP/SPECS/reolink-kamera.spec"
cp "$RPMTOP"/RPMS/noarch/*.rpm "$OUT/"
ls -l "$OUT"
