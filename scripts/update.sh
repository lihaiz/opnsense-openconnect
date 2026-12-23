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

if [ "$VERSION" != latest ]; then
    URL=https://github.com/$REPO/releases/download/v$VERSION
fi

fetch_quietly()
{
    if command -v fetch >/dev/null 2>&1 &&
            fetch -q -o "$1" "$2" 2>/dev/null && [ -s "$1" ]; then
        return 0
    fi
    rm -f "$1"
    if command -v curl >/dev/null 2>&1; then
        curl -4 -fsSL --http1.1 --retry 5 --retry-all-errors \
            --connect-timeout 20 --max-time 600 -o "$1" "$2"
        return $?
    fi
    return 1
}

if [ "$VERSION" = latest ]; then
    _meta="$WORK/pkg-version.txt"
    fetch_quietly "$_meta" "$URL/pkg-version.txt" || {
        echo "Unable to download release metadata" >&2
        exit 1
    }
    VERSION=$(cat "$_meta")
    [ -n "$VERSION" ] || { echo "Release metadata is empty" >&2; exit 1; }
fi
[ -n "$VERSION" ] || { echo "Unable to determine release version" >&2; exit 1; }
PKG_FILE="os-opensslvpnclient-$VERSION.pkg"

fetch_quietly "$WORK/$PKG_FILE" "$URL/$PKG_FILE" || {
    echo "Package download failed" >&2
    exit 1
}
if fetch_quietly "$WORK/$PKG_FILE.sha256" "$URL/$PKG_FILE.sha256"; then
    (cd "$WORK" && grep " $PKG_FILE$" "$PKG_FILE.sha256" | sha256 -c -) || {
        echo "Package checksum verification failed" >&2
        exit 1
    }
else
    echo "Checksum metadata is unavailable; refusing an unverified package" >&2
    exit 1
fi

"$PKG_BIN" add -f "$WORK/$PKG_FILE"
if [ -f /usr/local/etc/rc.configure_plugins ]; then
    /usr/local/etc/rc.configure_plugins POST_INSTALL || true
fi
if [ -f /usr/local/etc/rc.d/configd ]; then
    /usr/local/etc/rc.d/configd restart
fi
configctl opensslvpnclient sync || true
echo "Updated os-opensslvpnclient to $VERSION"
