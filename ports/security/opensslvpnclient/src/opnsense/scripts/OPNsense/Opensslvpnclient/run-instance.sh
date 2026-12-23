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

CONF="/usr/local/etc/opensslvpnclient/${IFACE}.conf"
SECRET="/usr/local/etc/opensslvpnclient/${IFACE}.secret"
SERVER_FILE="/usr/local/etc/opensslvpnclient/${IFACE}.server"
[ -s "$SERVER_FILE" ] || exit 1
SERVER=$(cat "$SERVER_FILE")

export OC_IFACE="$IFACE"

# Stop flag written by run_instances.py stop_instance(): a plain child kill
# cannot interrupt this loop before the next respawn, so the manager tells us
# explicitly and we exit without reconnecting.
STOPFLAG="/var/run/opensslvpnclient.${IFACE}.stop"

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
    # The manager owns this flag. Never delete it here: doing so races a
    # concurrent stop and allows a new client to start after the stop began.
    if [ -e "$STOPFLAG" ]; then
        exit 0
    fi

    /usr/local/sbin/openconnect \
        --script=/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/vpnc-instance.sh \
        --config="${CONF}" "https://${SERVER}" < "${SECRET}" &
    OCPID=$!

    # The supervisor restarts the client on its own, without going through
    # the manager.  Source NAT is derived from the routes the server pushes,
    # so it has to be reconciled for every new session: without this the
    # tunnel is up while the remote LAN stays unreachable until somebody runs
    # a manager action by hand.
    (
        _wait=0
        while [ "$_wait" -lt 90 ]; do
            if [ -e "$STOPFLAG" ]; then
                exit 0
            fi
            if tunnel_healthy; then
                break
            fi
            sleep 5
            _wait=$((_wait + 5))
        done
        if [ ! -e "$STOPFLAG" ] && tunnel_healthy; then
            /usr/local/bin/python3 \
                /usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/run_instances.py nat \
                >/dev/null 2>&1
        fi
    ) &
    # Keep the manager-facing pidfile current: status/Services widget and
    # stop_instance() both read this file, and after a respawn the child
    # pid changes while the daemon wrapper pid stays the same.
    printf '%s\n' "$OCPID" > "/var/run/opensslvpnclient.${IFACE}.client.pid.tmp"
    mv -f "/var/run/opensslvpnclient.${IFACE}.client.pid.tmp" \
        "/var/run/opensslvpnclient.${IFACE}.client.pid"
    printf '%s\n' "$OCPID" > "/var/run/opensslvpnclient.${IFACE}.pid.tmp"
    mv -f "/var/run/opensslvpnclient.${IFACE}.pid.tmp" \
        "/var/run/opensslvpnclient.${IFACE}.pid"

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
            exit 0
        fi
        if [ "$grace" -le 0 ]; then
            tunnel_healthy || {
                logger -t opensslvpnclient -p user.err \
                    "instance ${IFACE}: tunnel unhealthy while process alive; killing pid ${OCPID}"
                kill -9 "$OCPID" 2>/dev/null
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
    # Bound the destroy: a duplicate client can still own the tun fd, in which
    # case ifconfig waits forever in the kernel.
    /usr/bin/timeout 5 /sbin/ifconfig "$IFACE" destroy >/dev/null 2>&1 || \
        logger -t opensslvpnclient -p user.err \
            "instance ${IFACE}: tunnel interface is still owned by another process"

    attempt=$((attempt + 1))
    # 10s, 20s, 30s... capped at 60s
    delay=$((attempt * 10))
    [ "$delay" -gt 60 ] && delay=60
    logger -t opensslvpnclient -p user.notice \
        "instance ${IFACE}: openconnect ended; reconnect in ${delay}s"
    sleep "$delay"
    if [ -e "$STOPFLAG" ]; then
        exit 0
    fi
done
