#!/bin/bash
# State of the Battle.net session, for the launcher window.
#   battlenet-session.sh status   state=missing|stopped|starting|client|game|dead, game=<exe>, stale=0|1
#                                 starting: step=1 files, 2 Proton,
#                                 3 Battle.net starts, 4 signing in (ends when its window shows)
#   battlenet-session.sh start    start Battle.net detached from the caller (a systemd user unit if there is systemd)
#   battlenet-session.sh stop     close Battle.net and any game on this prefix
#   battlenet-session.sh log      launcher output of the last sessions
. "$(dirname "$(readlink -f "$0")")/battlenet-common.sh"
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/battlenet-linux/session.log"   # only used without systemd

case "${1:-status}" in
    status)
        game=$(pgrep -af "$BNL_PAT_GAME" | head -1 | cut -d' ' -f2- | sed 's/\(\.exe\).*/\1/')
        if [ -n "$game" ]; then echo state=game; echo "game=$game"
        elif age=$(bnl_age "$BNL_PAT_CLIENT"); then
            # The time limit: an unexpected log must not leave it "starting" forever.
            if [ "$age" -lt 45 ] && ! bnl_client_visible "$age"; then echo state=starting; echo step=4; exit 0; fi
            echo state=client
        elif age=$(bnl_age "$BNL_PAT_UMU"); then
            if pgrep -f "$BNL_PAT_WINE" >/dev/null; then step=3 limit=90
            else step=2 limit=300   # may be downloading Proton or the runtime
            fi
            if [ "$age" -lt "$limit" ]; then echo state=starting; echo "step=$step"; exit 0; fi
            echo state=dead   # left over
        elif pgrep -f "$BNL_PAT_SCRIPT" >/dev/null; then echo state=starting; echo step=1; exit 0
        elif [ ! -f "$BNET_EXE" ]; then echo state=missing; exit 0
        else echo state=stopped; exit 0
        fi
        if bnl_net_stale >/dev/null; then echo stale=1; else echo stale=0; fi
        ;;
    start)
        # Not every compositor hands its display variables to systemd, so pass them on.
        env_args=()
        for v in DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE BNL_CONFIG; do
            [ -n "${!v:-}" ] && env_args+=("--setenv=$v=${!v}")
        done
        if bnl_have_systemd; then
            exec systemd-run --user --quiet --collect --unit="app-battlenet-hdr-$(date +%s)" "${env_args[@]}" \
                --description='Battle.net (Wayland HDR)' "$BNL_BIN_DIR/battlenet-hdr.sh"
        fi
        mkdir -p "$(dirname "$LOG")"
        # Not the variables common.sh exported: the launcher reads the config itself.
        env -u WINEPREFIX -u PROTONPATH -u PROTON_ENABLE_WAYLAND -u PROTON_ENABLE_HDR \
            setsid "$BNL_BIN_DIR/battlenet-hdr.sh" >"$LOG" 2>&1 </dev/null &
        ;;
    stop) bnl_stop_session ;;
    log)
        if bnl_have_systemd; then journalctl --user -u 'app-battlenet*' -u 'app-*battlenet*hdr*' -n 300 --no-pager -o short-iso
        elif [ -f "$LOG" ]; then tail -n 300 "$LOG"
        fi
        ;;
    *) echo "usage: battlenet-session.sh status|start|stop|log" >&2; exit 2 ;;
esac
