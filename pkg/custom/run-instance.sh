#!/bin/sh
# Supervised runner for one OpenConnect instance (args: <iface>).
#
# Started under daemon(8).  Instead of exec-ing openconnect once, this script
# loops:  when openconnect exits (crash, reconnect timeout, server restart,
# WAN blip) it cleans up the stale tunnel interface and reconnects after a
# short backoff.  This is what makes the plugin auto-recover; daemon(8) alone
# only restarts when the *whole* runner exits, and a hung exit path previously
# left dead instances with nobody watching.
#
# Re-opens the secret file on every (re)start so each attempt gets a fresh
# password on stdin.
IFACE="$1"
[ -n "$IFACE" ] || exit 1

CONF="/usr/local/etc/openconnect/${IFACE}.conf"
SECRET="/usr/local/etc/openconnect/${IFACE}.secret"
SERVER_FILE="/usr/local/etc/openconnect/${IFACE}.server"
[ -s "$SERVER_FILE" ] || exit 1
SERVER=$(cat "$SERVER_FILE")

export OC_IFACE="$IFACE"

# Stop flag written by run_instances.py stop_instance(): a plain child kill
# cannot interrupt this loop before the next respawn, so the manager tells us
# explicitly and we exit without reconnecting.
STOPFLAG="/var/run/openconnect.${IFACE}.stop"

attempt=0
while :; do
    rm -f "$STOPFLAG" 2>/dev/null

    /usr/local/sbin/openconnect \
        --script=/usr/local/opnsense/scripts/OPNsense/Openconnect/vpnc-instance.sh \
        --config="${CONF}" "https://${SERVER}" < "${SECRET}"
    rc=$?

    # Manager asked us to stop (or the flag appeared while we ran): do not
    # reconnect.  vpnc-instance.sh already restored the WAN default route and
    # destroyed the tunnel interface on disconnect.
    if [ -e "$STOPFLAG" ]; then
        rm -f "$STOPFLAG" 2>/dev/null
        exit 0
    fi

    # If openconnect exited without disconnecting cleanly (crash), the tunnel
    # interface may still exist and would break the next tunN -> IFACE rename.
    ifconfig "$IFACE" destroy >/dev/null 2>&1

    attempt=$((attempt + 1))
    # 10s, 20s, 30s... capped at 60s
    delay=$((attempt * 10))
    [ "$delay" -gt 60 ] && delay=60
    syslog -s -l user.notice -k openconnect "instance ${IFACE}: openconnect exited rc=${rc}; reconnect in ${delay}s"
    sleep "$delay"
done