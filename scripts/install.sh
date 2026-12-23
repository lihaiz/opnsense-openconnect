#!/bin/sh
# Bootstrap installer for os-opensslvpnclient.
#
# Usage:
#   fetch -o /tmp/opensslvpnclient-install.sh \
#     https://github.com/lihaiz/opnsense-openconnect/releases/latest/download/install.sh
#   sh /tmp/opensslvpnclient-install.sh
set -eu

REPO=${REPO:-lihaiz/opnsense-openconnect}
VERSION=${VERSION:-latest}
WORK=${WORK:-/tmp/opensslvpnclient-install.$$}
BASE=https://github.com/$REPO/releases
PKG_BIN=/usr/sbin/pkg

[ -x "$PKG_BIN" ] || PKG_BIN=/usr/local/sbin/pkg
[ -x "$PKG_BIN" ] || {
    echo "pkg is unavailable" >&2
    exit 1
}

if [ "$VERSION" = latest ]; then
    URL="$BASE/latest/download"
else
    URL="$BASE/download/v$VERSION"
fi

mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT HUP INT TERM

fetch_quietly()
{
    # FreeBSD fetch can report "No error: 0" after a TLS EOF. curl provides
    # useful retries and HTTP redirect handling on the same hosts.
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

fetch_metadata()
{
    _tmp="$WORK/metadata.$$"
    fetch_quietly "$_tmp" "$1" || return 1
    cat "$_tmp"
    rm -f "$_tmp"
}

echo "Downloading os-opensslvpnclient package metadata..."
if [ "$VERSION" = latest ]; then
    # GitHub rewrites the latest/download URL. Keeping VERSION=latest avoids
    # probing version.json simply to discover the package filename.
    VERSION=$(fetch_metadata "$URL/pkg-version.txt")
fi
[ -n "$VERSION" ] || { echo "Unable to determine release version" >&2; exit 1; }
PKG_FILE="os-opensslvpnclient-$VERSION.pkg"

echo "Downloading $PKG_FILE..."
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

# The old release overlays official os-openconnect files. Stop its manager
# first, migrate instances, then reinstall os-openconnect so its package
# restores pristine files. The new package is independent of that plugin.
echo "Stopping the previous manager (if present)..."
if [ -x /usr/local/opnsense/scripts/OPNsense/Openconnect/run_instances.py ]; then
    /usr/local/bin/python3 \
        /usr/local/opnsense/scripts/OPNsense/Openconnect/run_instances.py stop || true
fi
if [ -x /usr/local/etc/rc.d/opnsense-openconnect ]; then
    /usr/local/etc/rc.d/opnsense-openconnect onestop || true
fi

if "$PKG_BIN" info -e os-openconnect >/dev/null 2>&1; then
    echo "Restoring official os-openconnect files..."
    "$PKG_BIN" install -fy os-openconnect || true
fi

# Older releases left timestamped rc.d backups behind. FreeBSD boots every
# executable script carrying PROVIDE, so keep them outside the boot directory.
for stale in /usr/local/etc/rc.d/opnsense-openconnect.*; do
    [ -e "$stale" ] || continue
    mkdir -p /usr/local/etc/rc.d.disabled-opensslvpnclient-backups
    mv "$stale" /usr/local/etc/rc.d.disabled-opensslvpnclient-backups/
done

echo "Installing independent os-opensslvpnclient..."
"$PKG_BIN" add -f "$WORK/$PKG_FILE"

if [ -x /usr/local/sbin/opensslvpnclient-update ]; then
    chmod 0755 /usr/local/sbin/opensslvpnclient-update
fi

echo "Migrating legacy configuration..."
if [ -x /usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/migrate_legacy.py ]; then
    /usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/migrate_legacy.py || true
fi

# Packages updated with pkg add do not run their POST_INSTALL hook. Perform
# the plugin registration steps here so a bootstrap install is complete even
# when it replaces an existing package version.
if [ -f /usr/local/opnsense/mvc/script/run_migrations.php ]; then
    /usr/local/opnsense/mvc/script/run_migrations.php OPNsense/Opensslvpnclient || true
fi
if [ -f /usr/local/etc/rc.configure_plugins ]; then
    /usr/local/etc/rc.configure_plugins POST_INSTALL || true
fi

if [ -f /usr/local/etc/rc.d/configd ]; then
    /usr/local/etc/rc.d/configd restart
fi
/usr/local/sbin/configctl interface reconfigure || true
/usr/local/sbin/configctl template reload OPNsense/Opensslvpnclient || true
/usr/local/sbin/configctl opensslvpnclient sync || true

echo "Installed. Open VPN -> OpenSSL VPN Client in the OPNsense UI."
