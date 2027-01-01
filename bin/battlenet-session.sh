#!/bin/bash
# State of the Battle.net session, for the launcher window.
#   battlenet-session.sh status   state=missing|stopped|starting|client|game|dead, game=<exe>, stale=0|1
#                                 starting: step=1 files, 2 Proton,
#                                 3 Battle.net starts, 4 signing in (ends when its window shows)
#   battlenet-session.sh start    start Battle.net detached from the caller (a systemd user unit if there is systemd)
#   battlenet-session.sh games    installed games as JSON, see battlenet-games.py
#   battlenet-session.sh play ID  start a game (its "uid" in that list) through Battle.net, opening that first
#   battlenet-session.sh stop     close Battle.net and any game on this prefix
#   battlenet-session.sh log      launcher output of the last sessions
. "$(dirname "$(readlink -f "$0")")/battlenet-common.sh"
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/battlenet-linux/session.log"   # only used without systemd
PLAY_LOG="$(dirname "$LOG")/play.log"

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
    games) exec "$BNL_BIN_DIR/battlenet-games.py" ;;
    play)
        [[ "${2:-}" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "usage: battlenet-session.sh play ID (see: battlenet-session.sh games)" >&2; exit 2; }
        bnl_forget_play "$$"   # only the last one asked for
        mkdir -p "$(dirname "$LOG")"
        exec > >(tee "$PLAY_LOG") 2>&1
        echo "$(date '+%F %T') play $2"
        if pgrep -f "$BNL_PAT_CLIENT" >/dev/null && ! pgrep -f "$BNL_PAT_GAME" >/dev/null && bnl_net_stale; then
            bnl_stop_session   # its connections are dead, the game couldn't log in
        fi
        pgrep -f "$BNL_PAT_CLIENT" >/dev/null || "$BNL_BIN_DIR/battlenet-session.sh" start || exit 1
        # Sent any earlier, Battle.net ignores the command.
        for _ in $(seq 1 360); do
            age=$(bnl_age "$BNL_PAT_CLIENT") && { [ "$age" -ge 45 ] || bnl_client_visible "$age"; } && break
            age=
            sleep 0.5
        done
        [ -n "$age" ] || { echo "Battle.net didn't open"; exit 1; }
        # A second Battle.net.exe in the same session hands its command to the first one and ends.
        # launch_uid only selects the game (and puts its update first); "launch CODE" starts it,
        # but not every version of a game has a code. Only one command each, so cmd runs it twice,
        # which is quicker than two containers. "ver" is there because cmd would strip the quotes of a first path.
        # "runinprefix": Proton must leave the files of the running session alone.
        exe='C:\Program Files (x86)\Battle.net\Battle.net.exe'
        cmd=(ver '&' "$exe" "--exec=launch_uid $2")
        code=$("$BNL_BIN_DIR/battlenet-games.py" "$2")
        if [[ "$code" =~ ^[A-Za-z0-9_]+$ ]]; then cmd+=('&' "$exe" "--exec=launch $code")
        else echo "needs an update, or has no start code: only selecting it in Battle.net"
        fi
        bnl_export_env
        bnl_umu_fast
        GAMEID="${GAMEID:-umu-default}" PROTON_VERB=runinprefix timeout 60 \
            umu-run cmd /c "${cmd[@]}"
        echo "$(date '+%F %T') sent ($?)"
        ;;
    stop) bnl_stop_session ;;
    log)
        if bnl_have_systemd; then journalctl --user -u 'app-battlenet*' -u 'app-*battlenet*hdr*' -n 300 --no-pager -o short-iso
        elif [ -f "$LOG" ]; then tail -n 300 "$LOG"
        fi
        if [ -f "$PLAY_LOG" ]; then echo; echo "--- last game started from the launcher"; cat "$PLAY_LOG"; fi
        ;;
    *) echo "usage: battlenet-session.sh status|start|games|play ID|stop|log" >&2; exit 2 ;;
esac
