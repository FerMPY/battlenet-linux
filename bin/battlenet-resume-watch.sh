#!/bin/bash
# Restart the Battle.net client after a long suspend.
#
# Why: during a long sleep Blizzard's servers drop the client's persistent
# login connection, but under Wine the client never notices (Wine has no
# network-change notification; CEF logs "WSALookupServiceBegin failed").
# After resume every RPC times out (ERROR_RPC_REQUEST_TIMED_OUT 3006), Play
# fails on the SSO token so the game starts and quits, and Exit hangs.
# Naps of a few seconds are fine; sleeps of hours break it.
#
# What: listen for logind PrepareForSleep. On resume after >= BNET_RESUME_MIN_GAP
# seconds, if the client is open and no game is running, wait for network +
# DNS, stop the launcher unit(s) and start a fresh one. If a game is running,
# only notify (stopping the unit would kill the game, it shares the cgroup).
#
# Also restarts it after a network change (VPN on/off, other network): the
# client keeps sockets bound to the old address and never reconnects. Watches
# `ip monitor` for route/address changes and acts only if bnl_net_stale finds
# dead connections, with the same rules (no game: restart, game: notify once).
#
# Manual test: battlenet-resume-watch.sh --handle-resume <gap_seconds>
#              battlenet-resume-watch.sh --handle-net-change
#              BNET_RESUME_DRY_RUN=1 logs what would happen without acting.
. "$(dirname "$(readlink -f "$0")")/battlenet-common.sh"

DRY_RUN="${BNET_RESUME_DRY_RUN:-0}"

handle_resume() {
    local gap=$1 units
    if [ "$gap" -lt "$BNET_RESUME_MIN_GAP" ]; then
        echo "resume after ${gap}s (< ${BNET_RESUME_MIN_GAP}s), nothing to do"
        return
    fi
    if ! pgrep -f "$BNL_PAT_CLIENT" >/dev/null; then
        echo "resume after ${gap}s, client not running, nothing to do"
        return
    fi
    if pgrep -f "$BNL_PAT_GAME" >/dev/null; then
        echo "resume after ${gap}s, a game is running, not restarting"
        [ "$DRY_RUN" = 1 ] || bnl_notify "Woke from a long sleep with a game open. If Play or login fails later, restart Battle.net."
        return
    fi

    # Network and DNS come back a few seconds after resume.
    command -v nm-online >/dev/null && nm-online -q -t 60
    for _ in $(seq 1 30); do
        getent hosts us.actual.battle.net >/dev/null && break
        sleep 2
    done

    echo "resume after ${gap}s, restarting client"
    restart_client "Restarting Battle.net after sleep (its login connection goes stale)."
}

restart_client() {
    local units
    units=$(bnl_units)
    echo "restarting client (units: ${units:-none})"
    if [ "$DRY_RUN" = 1 ]; then
        echo "dry run, not acting"
        return
    fi
    bnl_notify "$1"
    for u in $units; do
        systemctl --user stop "$u"
    done
    pkill -f "$BNL_PAT_CLIENT" 2>/dev/null   # anything not started from a unit
    for _ in $(seq 1 30); do
        [ -n "$(bnl_wineservers)" ] || break
        sleep 0.5
    done
    systemd-run --user --collect --unit="app-battlenet-hdr-$(date +%s)" --setenv=BNL_HIDDEN="$BNET_MINIMIZED" \
        --description='Battle.net (Wayland HDR)' "$BNL_BIN_DIR/battlenet-hdr.sh"
}

NET_NOTIFIED=""   # wineserver PIDs of the session we already warned about

handle_net_change() {
    local net session
    pgrep -f "$BNL_PAT_CLIENT" >/dev/null || return
    if ! net=$(bnl_net_stale); then
        echo "network change, session still fine ($net)"
        return
    fi
    if pgrep -f "$BNL_PAT_GAME" >/dev/null; then
        session=$(bnl_wineservers | paste -sd,)
        echo "network change, $net dead, a game is running, not restarting"
        if [ "$DRY_RUN" != 1 ] && [ "$NET_NOTIFIED" != "$session" ]; then
            NET_NOTIFIED=$session
            bnl_notify "Network changed (VPN on/off?) with a game open: it lost its connection to Blizzard. Close the game and click the Battle.net launcher to restart it."
        fi
        return
    fi
    # Let a VPN or DHCP finish settling before reconnecting.
    for _ in $(seq 1 30); do
        getent hosts us.actual.battle.net >/dev/null && break
        sleep 2
    done
    echo "network change, $net dead"
    restart_client "Network changed (VPN on/off?); restarting Battle.net so it reconnects."
}

if [ "${1:-}" = "--handle-resume" ]; then
    handle_resume "${2:-99999}"
    exit 0
fi
if [ "${1:-}" = "--handle-net-change" ]; then
    handle_net_change
    exit 0
fi

# Network changes: VPN up/down and DHCP/roaming show up as route/address events,
# usually several in a burst. Wait until 5 s pass without one, then check.
if command -v ip >/dev/null; then
    (
        stdbuf -oL ip -o monitor route address 2>/dev/null |
        while read -r _; do
            while read -r -t 5 _; do :; done
            handle_net_change
        done
    ) &
fi

sleep_start=""
# gdbus prints e.g. "/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)"
stdbuf -oL gdbus monitor --system --dest org.freedesktop.login1 --object-path /org/freedesktop/login1 |
while read -r line; do
    case "$line" in
        *PrepareForSleep\ \(true*)
            sleep_start=$(date +%s)   # wall clock: advances across suspend
            echo "going to sleep"
            ;;
        *PrepareForSleep\ \(false*)
            if [ -n "$sleep_start" ]; then
                handle_resume $(( $(date +%s) - sleep_start ))
            else
                echo "resume without a recorded sleep start, skipping"
            fi
            sleep_start=""
            ;;
    esac
done
