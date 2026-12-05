#!/bin/sh
# Supervised runner for one OpenConnect instance (args: <iface>).
#
# Started under daemon(8).  Instead of exec-ing openconnect once, this script
# loops:  when openconnect exits (crash, reconnect timeout, server restart,
# WAN blip) it cleans up the stale tunnel interface and reconnects after a
# short backoff.  It also detects a hung openconnect (session ended by the
# server but the process never exits, or the tunnel lost its address/routes)
# and kills it so the loop can reconnect.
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

# Health probe: the tunnel is "up" only if it has our address and at least
# one route points at it.  A server-side kick can end the session while the
# process lingers; without this check the runner would wait forever.
tunnel_healthy()
{
    ifconfig "$IFACE" 2>/dev/null | grep -q "inet " || return 1
    netstat -rn -f inet 2>/dev/null | awk -v i="$IFACE" "\$NF == i" | grep -q . || return 1
    return 0
}

attempt=0
while :; do
    rm -f "$STOPFLAG" 2>/dev/null

    /usr/local/sbin/openconnect \
        --script=/usr/local/opnsense/scripts/OPNsense/Openconnect/vpnc-instance.sh \
        --config="${CONF}" "https://${SERVER}" < "${SECRET}" &
    OCPID=$!
    # Keep the manager-facing pidfile current: status/Services widget and
    # stop_instance() both read this file, and after a respawn the child
    # pid changes while the daemon wrapper pid stays the same.
    echo "$OCPID" > "/var/run/openconnect.${IFACE}.pid"

    # Watch the child: exit on stop flag, hang (no tunnel) or death.
    # grace: give openconnect time to establish the session (incl. the
    # vpnc connect script) before health checks start firing.
    grace=60
    while :; do
        if ! kill -0 "$OCPID" 2>/dev/null; then
            wait "$OCPID"
            break
        fi
        if [ -e "$STOPFLAG" ]; then
            kill -TERM "$OCPID" 2>/dev/null
            wait "$OCPID" 2>/dev/null
            rm -f "$STOPFLAG" 2>/dev/null
            exit 0
        fi
        if [ "$grace" -le 0 ]; then
            tunnel_healthy || {
                logger -t openconnect -p user.err \
                    "instance ${IFACE}: tunnel unhealthy while process alive; killing pid ${OCPID}"
                kill -9 "$OCPID" 2>/dev/null
                # also reap any stuck vpnc-script child holding the device
                pkill -KILL -P "$OCPID" 2>/dev/null
                wait "$OCPID" 2>/dev/null
                break
            }
        else
            grace=$((grace - 5))
        fi
        sleep 5
    done

    # If openconnect exited without disconnecting cleanly (crash), the tunnel
    # interface may still exist and would break the next tunN -> IFACE rename.
    # Safe here: openconnect is gone, so no fd blocks ifconfig destroy.
    ifconfig "$IFACE" destroy >/dev/null 2>&1

    attempt=$((attempt + 1))
    # 10s, 20s, 30s... capped at 60s
    delay=$((attempt * 10))
    [ "$delay" -gt 60 ] && delay=60
    logger -t openconnect -p user.notice \
        "instance ${IFACE}: openconnect ended; reconnect in ${delay}s"
    sleep "$delay"
done