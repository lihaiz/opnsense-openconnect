#!/bin/sh
set -eu

REPO=${REPO:-lihaiz/opnsense-openconnect}
URL=https://github.com/$REPO/releases/latest/download
VERSION=${VERSION:-latest}
WORK=$(mktemp -d)
PKG_BIN=/usr/sbin/pkg
trap 'rm -rf "$WORK"' EXIT HUP INT TERM

[ -x "$PKG_BIN" ] || PKG_BIN=/usr/local/sbin/pkg
[ -x "$PKG_BIN" ] || {
    echo "pkg is unavailable" >&2
    exit 1
}

if [ "$VERSION" = latest ]; then
    VERSION=$(fetch -q -o - "$URL/pkg-version.txt")
else
    URL=https://github.com/$REPO/releases/download/v$VERSION
fi
[ -n "$VERSION" ] || { echo "Unable to determine release version" >&2; exit 1; }
PKG_FILE="os-opensslvpnclient-$VERSION.pkg"

fetch -q -o "$WORK/$PKG_FILE" "$URL/$PKG_FILE"
if fetch -q -o "$WORK/$PKG_FILE.sha256" "$URL/$PKG_FILE.sha256" 2>/dev/null; then
    (cd "$WORK" && grep " $PKG_FILE$" "$PKG_FILE.sha256" | sha256 -c -) || {
        echo "Package checksum verification failed" >&2
        exit 1
    }
fi

"$PKG_BIN" add -f "$WORK/$PKG_FILE"
if [ -f /usr/local/etc/rc.configure_plugins ]; then
    /usr/local/etc/rc.configure_plugins POST_INSTALL || true
fi
/usr/local/sbin/configctl configd restart || true
configctl opensslvpnclient sync || true
echo "Updated os-opensslvpnclient to $VERSION"
