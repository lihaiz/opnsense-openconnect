#!/bin/sh
set -eu

# Build a native FreeBSD/OPNsense package inside an OPNsense-compatible host.
# The repository is staged on the target and this script is executed there.

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PORTDIR="$ROOT/ports/security/opensslvpnclient"
VERSION=${VERSION:-2.0.2}
OUTDIR=${OUTDIR:-"$ROOT/dist"}

mkdir -p "$OUTDIR"
rm -rf "$PORTDIR/work"

PKG_BIN=$(command -v pkg 2>/dev/null || true)
if [ -z "$PKG_BIN" ]; then
    echo "This build must run on FreeBSD/OPNsense (pkg is unavailable)" >&2
    exit 1
fi

"$PKG_BIN" info -e openconnect || "$PKG_BIN" install -y openconnect
"$PKG_BIN" info -e vpnc-scripts || "$PKG_BIN" install -y vpnc-scripts

# Stage exactly the same layout that OPNsense's plugin Makefile installs.
STAGE=$(mktemp -d)
PKGDIR=$(mktemp -d)
trap 'rm -rf "$STAGE" "$PKGDIR"' EXIT HUP INT TERM

(
    cd "$PORTDIR/src"
    find . -type f -print | while IFS= read -r file; do
        case "$file" in
            */__pycache__/*|*.pyc|*.pyo) continue ;;
        esac
        relative=${file#./}
        mkdir -p "$STAGE/usr/local/$(dirname "$relative")"
        cp -p "$file" "$STAGE/usr/local/$relative"
    done
)

# Keep the package metadata tied to the requested release version rather than
# leaving a stale version JSON file inside every future build.
cat > "$STAGE/usr/local/opnsense/version/opensslvpnclient" <<EOF
{
    "product_abi": "26.7",
    "product_arch": "amd64",
    "product_conflicts": "os-opensslvpnclient-devel",
    "product_email": "lihaiz",
    "product_hash": "github-release",
    "product_id": "os-opensslvpnclient",
    "product_name": "opensslvpnclient",
    "product_tier": "3",
    "product_version": "$VERSION",
    "product_website": "https://github.com/lihaiz/opnsense-openconnect"
}
EOF

cat > "$STAGE/+MANIFEST" <<EOF
name: "os-opensslvpnclient"
version: "$VERSION"
origin: "opnsense/os-opensslvpnclient"
comment: "Multi-instance OpenConnect and UniSpoke VPN client"
maintainer: "lihaiz"
www: "https://github.com/lihaiz/opnsense-openconnect"
abi: "FreeBSD:15:amd64"
arch: "freebsd:15:x86:64"
desc: "An independent multi-instance SSL VPN client for OPNsense."
prefix: "/usr/local"
licenselogic: "single"
licenses: ["BSD2CLAUSE"]
deps: {
    openconnect: { origin: "security/openconnect", version: "9" },
    vpnc-scripts: { origin: "net/vpnc-scripts", version: "20220510" }
}
categories: ["security"]
annotations: {
    product_abi: "26.7",
    product_arch: "amd64",
    product_id: "os-opensslvpnclient",
    product_name: "opensslvpnclient",
    product_version: "$VERSION",
    product_tier: "3",
    product_email: "lihaiz",
    product_website: "https://github.com/lihaiz/opnsense-openconnect"
}
EOF

cat > "$STAGE/+DESC" <<'EOF'
An independent, multi-instance SSL VPN client for OPNsense.

This plugin provides OpenConnect protocols and Huawei SecoClient support via
its own os-opensslvpnclient package, namespace and configuration tree.

WWW: https://github.com/lihaiz/opnsense-openconnect
EOF

cat > "$STAGE/+POST_INSTALL" <<'EOF'
if [ -f /usr/local/etc/rc.d/configd ]; then
    /usr/local/etc/rc.d/configd restart
fi
if [ -f /usr/local/opnsense/mvc/script/run_migrations.php ]; then
    /usr/local/opnsense/mvc/script/run_migrations.php OPNsense/Opensslvpnclient || true
fi
if [ -x /usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/migrate_legacy.py ]; then
    /usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/migrate_legacy.py
fi
if [ -f /usr/local/etc/rc.configure_plugins ]; then
    /usr/local/etc/rc.configure_plugins POST_INSTALL
fi
if [ -f /usr/local/sbin/configctl ]; then
    /usr/local/sbin/configctl template reload OPNsense/Opensslvpnclient || true
fi
if [ -x /usr/local/sbin/opensslvpnclient-update ]; then
    chmod 0755 /usr/local/sbin/opensslvpnclient-update
fi
EOF

cat > "$STAGE/+POST_DEINSTALL" <<'EOF'
if [ -f /usr/local/etc/rc.configure_plugins ]; then
    /usr/local/etc/rc.configure_plugins POST_DEINSTALL
fi
EOF

cat > "$STAGE/usr/local/sbin/opensslvpnclient-update" <<'EOF'
#!/bin/sh
exec /usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/update.sh "$@"
EOF

# The updater is installed with the package so upgrades do not require
# downloading and running the bootstrap installer again.
cp "$ROOT/scripts/update.sh" \
    "$STAGE/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/update.sh"

chmod 0755 "$STAGE/usr/local/etc/rc.d/opnsense-opensslvpnclient"
chmod 0755 "$STAGE/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/"*.sh
chmod 0755 "$STAGE/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/"*.py
chmod 0755 "$STAGE/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/generate_certs.php"
chmod 0755 "$STAGE/usr/local/sbin/unispoke"
chmod 0755 "$STAGE/usr/local/sbin/opensslvpnclient-update"
chmod 0755 "$STAGE/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/update.sh"

(cd "$STAGE" && find usr -type f | sed 's#^#/#' | sort) > "$STAGE/plist"

mkdir -p "$PKGDIR"
PORTSDIR="$ROOT" "$PKG_BIN" create -v -m "$STAGE" -r "$STAGE" \
    -p "$STAGE/plist" -o "$PKGDIR"
cp "$PKGDIR/os-opensslvpnclient-$VERSION.pkg" \
    "$OUTDIR/os-opensslvpnclient-$VERSION.pkg"
sha256 "$OUTDIR/os-opensslvpnclient-$VERSION.pkg" > \
    "$OUTDIR/os-opensslvpnclient-$VERSION.pkg.sha256"
printf '%s\n' "$VERSION" > "$OUTDIR/pkg-version.txt"
cat > "$OUTDIR/version.json" <<EOF
{
    "name": "os-opensslvpnclient",
    "version": "$VERSION",
    "tag": "v$VERSION",
    "package": "os-opensslvpnclient-$VERSION.pkg",
    "sha256": "$(awk '{print $4}' "$OUTDIR/os-opensslvpnclient-$VERSION.pkg.sha256")"
}
EOF
cp "$ROOT/scripts/install.sh" "$OUTDIR/install.sh"
echo "built $OUTDIR/os-opensslvpnclient-$VERSION.pkg"
