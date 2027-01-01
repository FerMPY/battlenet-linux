# Shared by battlenet-hdr.sh and battlenet-resume-watch.sh (sourced, not run).

BNL_BIN_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
BNL_CONFIG="${BNL_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/battlenet-linux/config}"
# shellcheck source=/dev/null
[ -f "$BNL_CONFIG" ] && . "$BNL_CONFIG"

# install.sh may put umu-run in ~/.local/bin, which menu/systemd launches don't always have in PATH.
case ":$PATH:" in
    *":${XDG_BIN_HOME:-$HOME/.local/bin}:"*) ;;
    *) PATH="$PATH:${XDG_BIN_HOME:-$HOME/.local/bin}" ;;
esac

: "${WINEPREFIX:=$HOME/Games/battlenet}"
: "${PROTON_ENABLE_WAYLAND:=1}"
: "${PROTON_ENABLE_HDR:=1}"
: "${BNET_RESUME_MIN_GAP:=180}"
: "${BNET_MINIMIZED:=1}"
if [ -z "${PROTONPATH:-}" ]; then
    # Newest GE-Proton installed for Steam; umu also accepts PROTONPATH=GE-Proton (auto-download).
    PROTONPATH=$(ls -1d "$HOME"/.local/share/Steam/compatibilitytools.d/GE-Proton* 2>/dev/null | sort -V | tail -1)
    : "${PROTONPATH:=GE-Proton}"
fi
# X11 session: Wine's Wayland driver has nothing to connect to, and HDR needs it.
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -n "${DISPLAY:-}" ]; then
    PROTON_ENABLE_WAYLAND=0 PROTON_ENABLE_HDR=0
fi
export WINEPREFIX PROTONPATH PROTON_ENABLE_WAYLAND PROTON_ENABLE_HDR

BNET_EXE="$WINEPREFIX/drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"

# Process patterns are anchored on how Wine processes look in ps ("C:\..." or
# "C:/..."), so a shell or script whose command line merely contains the exe
# name (an install script, a grep, a wait loop) can never match.
BNL_PAT_CLIENT='^[A-Za-z]:[\\/].*Battle\.net\.exe'
# Games: Wow.exe (retail, Forever), WowClassic.exe (Classic, Era, Anniversary), both also
# spelled "WoW...", WowB/WowT/WowClassicB... (beta/PTR), and Blizzard's other games. Not helpers
# like WowVoiceProxy.exe.
BNL_PAT_GAME='^[A-Za-z]:[\\/].*[\\/](Wo[wW](Classic)?[A-Z]?|Warcraft III|SC2(_x64)?|StarCraft|Diablo I(II(64)?|V)|D2R|Overwatch|Hearthstone|HeroesOfTheStorm(_x64)?)\.exe'
BNL_PAT_UMU='^[^ ]*python[^ ]*( -[^ ]+)* [^ ]*umu-run .*Battle\.net Launcher\.exe'

# Battle.net starting: the launcher script itself, then umu-run, then Proton's first Windows process.
BNL_PAT_SCRIPT='^[^ ]*bash .*/battlenet-hdr\.sh$'
# A `battlenet-session.sh play` still waiting to start its game.
BNL_PAT_PLAY='^[^ ]*bash /[^;&|]*/battlenet-session\.sh (play|account) [A-Za-z0-9_-]+$'
BNL_PAT_WINE='^[A-Za-z]:\\windows\\system32\\umu\.exe .*Battle\.net Launcher\.exe'

# Seconds since the oldest process matching $1 started; fails if there is none.
bnl_age() {
    local pid
    pid=$(pgrep -of "$1") && ps -o etimes= -p "$pid" | tr -d ' ' | grep .
}

# Has the client that started $1 seconds ago put its window up? It says so in its log. There can
# be newer logs: each command sent to it writes one. The names have the start time, in UTC.
bnl_client_visible() {
    local log since
    since=$(date -u -d "@$(($(date +%s) - $1 - 3))" +battle.net-%Y%m%dT%H%M%S)
    for log in "$WINEPREFIX/drive_c/users/"*/AppData/Local/Battle.net/Logs/battle.net-2*.log; do
        [[ "${log##*/}" > "$since" ]] && grep -q 'Attempting to show main window' "$log" && return 0
    done
    return 1
}

# umu asks Valve for a newer container runtime at every start, often for 3-5 s. Once a day
# is enough, so otherwise let that request fail at once: umu then uses what is installed.
bnl_umu_fast() {
    local stamp="${XDG_STATE_HOME:-$HOME/.local/state}/battlenet-linux/runtime-check"
    [ -d "$PROTONPATH" ] && [ -z "${UMU_HTTP_TIMEOUT:-}${UMU_HTTP_RETRIES:-}" ] || return 0
    if [ -n "$(find "$stamp" -mmin -1440 2>/dev/null)" ]; then
        export UMU_HTTP_TIMEOUT=0.001 UMU_HTTP_RETRIES=0
    else
        mkdir -p "$(dirname "$stamp")" && touch "$stamp"
    fi
}

# Call a method of KWin's script interface (KDE). Fails on other desktops.
bnl_kwin() {
    local path=$1 method=$2; shift 2
    command -v gdbus >/dev/null && gdbus call --session --timeout 3 --dest org.kde.KWin \
        --object-path "$path" --method "org.kde.kwin.$method" "$@" 2>/dev/null
}

# Load ("on") or unload ("off") bin/NAME.js in KWin; does nothing on other desktops.
#   battlenet-hide  keep Battle.net's window down while a game starts and ends
#   battlenet-wait  loaded until the game's window shows
bnl_kwin_script() {
    local id
    bnl_kwin /Scripting Scripting.unloadScript "$1" >/dev/null || return 0
    [ "$2" = on ] || return 0
    id=$(bnl_kwin /Scripting Scripting.loadScript "$BNL_BIN_DIR/$1.js" "$1")
    [[ "$id" =~ ^\(([0-9]+), ]] && bnl_kwin "/Scripting/Script${BASH_REMATCH[1]}" Script.run >/dev/null
    return 0
}

# Is the running game still loading, without a window? Other desktops can't tell, so there it is a guess.
bnl_game_loading() {
    local age loaded
    age=$(bnl_age "$BNL_PAT_GAME") && [ "$age" -lt 90 ] || return 1
    if loaded=$(bnl_kwin /Scripting Scripting.isScriptLoaded battlenet-wait); then [ "$loaded" = "(true,)" ]
    else [ "$age" -lt 15 ]
    fi
}

# wineserver PIDs belonging to this prefix only (other Proton games keep theirs).
bnl_wineservers() {
    # umu sets STEAM_COMPAT_DATA_PATH=<prefix> and WINEPREFIX=<prefix>/pfx/ (a symlink).
    local pid re
    re=$(printf '%s' "${WINEPREFIX%/}" | sed 's/[][\.*^$(){}+?|]/\\&/g')
    for pid in $(pgrep -f '/wineserver( |$)'); do
        tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null \
            | grep -qxE "(STEAM_COMPAT_DATA_PATH|WINEPREFIX)=$re(/pfx)?/?" && echo "$pid"
    done
}

# Is there a systemd user session to run units in?
bnl_have_systemd() { systemctl --user show-environment >/dev/null 2>&1; }

bnl_notify() {
    command -v notify-send >/dev/null && notify-send -a Battle.net "Battle.net" "$1" 2>/dev/null
    echo "$1"
}

# Yes/no dialog. Returns 1 (no) if there is no dialog tool, so callers stay safe.
bnl_confirm() {
    if command -v kdialog >/dev/null; then
        kdialog --title Battle.net --yesno "$1" 2>/dev/null
    elif command -v zenity >/dev/null; then
        zenity --question --title=Battle.net --text="$1" 2>/dev/null
    else
        return 1
    fi
}

# Established TCP connections of this prefix's Wine processes, as
# "<local-ip> <peer-ip>" lines, loopback excluded. Wine sockets are fds of the
# wineserver, so matching its PIDs catches every client and game process.
bnl_session_sockets() {
    local pids
    pids=$(bnl_wineservers | paste -sd'|')
    [ -n "$pids" ] || return 0
    ss -tnpH state established 2>/dev/null | grep -E "[,=]pid=($pids)," | awk '
        function ip(a) { sub(/:[0-9]+$/, "", a); gsub(/[][]/, "", a); sub(/^::ffff:/, "", a); return a }
        { l = ip($3); p = ip($4)
          if (l ~ /^127\./ || l == "::1" || p ~ /^127\./ || p == "::1") next
          print l, p }'
}

# Does the running session hold connections that can never work again?
# Wine has no network-change notification: when a VPN connects or disconnects
# (or the PC moves to another network) the client keeps its old sockets, bound
# to an address the kernel no longer routes from. Battle.net then shows as
# running but never reconnects, and games get stuck at login. A connection is
# dead when its local address differs from the source address `ip route get`
# picks for the same peer now. Prints "<dead> of <total>"; returns 0 if any is
# dead. Inconclusive (no sockets, no route) counts as healthy.
bnl_net_stale() {
    local l p src dead=0 total=0
    while read -r l p; do
        [ -n "$p" ] || continue
        total=$((total + 1))
        src=$(ip -o route get "$p" 2>/dev/null | sed -n 's/.* src \([^ ]*\).*/\1/p')
        [ -n "$src" ] && [ "$src" != "$l" ] && dead=$((dead + 1))
    done < <(bnl_session_sockets)
    echo "$dead of $total connections"
    [ "$dead" -gt 0 ]
}

# End `battlenet-session.sh play` runs still waiting to start a game, except PID $1.
bnl_forget_play() {
    local p pids
    pids=$(pgrep -f "$BNL_PAT_PLAY")
    for p in $pids; do [ "$p" = "$1" ] || kill "$p" 2>/dev/null; done
}

# Stop every Battle.net session on this prefix (client, games, crash dialogs),
# except the launcher unit this script runs in. Waits for the wineserver so the
# next umu-run doesn't block in `wineserver -w`.
bnl_stop_session() {
    local self_unit u
    self_unit=$(sed -n 's#.*/\(app-battlenet[^/]*\.service\).*#\1#p' /proc/self/cgroup 2>/dev/null)
    for u in $(bnl_units | grep -vxF "${self_unit:-none}"); do
        systemctl --user stop "$u" 2>/dev/null
    done
    bnl_forget_play "$$"
    pgrep -f "$BNL_PAT_UMU" | grep -vx "$$" | xargs -r kill 2>/dev/null
    pkill -f "$BNL_PAT_GAME" 2>/dev/null
    pkill -f "$BNL_PAT_CLIENT" 2>/dev/null
    pkill -f '^[A-Za-z]:[\\/].*BlizzardError\.exe' 2>/dev/null
    for _ in $(seq 1 20); do
        [ -n "$(bnl_wineservers)" ] || break
        sleep 0.5
    done
    bnl_wineservers | xargs -r kill -9 2>/dev/null
}

# Active launcher units (KDE menu: app-battlenet\x2dhdr@<id>.service; ours: app-battlenet-hdr-<ts>.service).
bnl_units() {
    systemctl --user list-units --plain --no-legend --state=active,activating 'app-battlenet*' 2>/dev/null \
        | awk '$1 ~ /\.service$/ {print $1}'
}

# Directories Battle.net / the games write into, used by the read-only guard.
bnl_game_dirs() {
    local c="$WINEPREFIX/drive_c" d
    for d in "Program Files/World of Warcraft" "Program Files (x86)/World of Warcraft" \
             "Program Files (x86)/Warcraft III" "Program Files/Warcraft III" \
             "Program Files/Warcraft III (Legacy)" "Program Files (x86)/Warcraft III (Legacy)" \
             "Program Files/StarCraft II" "Program Files (x86)/StarCraft II" \
             "Program Files (x86)/Battle.net" "ProgramData/Battle.net"; do
        [ -d "$c/$d" ] && printf '%s\n' "$c/$d"
    done
}

# Optional settings the game's environment needs (the required ones are exported above).
bnl_export_env() {
    [ -n "${PROTON_WAYLAND_MONITOR:-}" ] && export PROTON_WAYLAND_MONITOR
    # obs-vkcapture: lets OBS "Game Capture" grab the Vulkan swapchain. Near-zero cost when OBS is closed.
    [ -n "${OBS_VKCAPTURE:-}" ] && export OBS_VKCAPTURE
    [ -n "${MANGOHUD:-}" ] && export MANGOHUD
    # GE-Proton fetches a list of upscalers (DLSS, FSR4...) from GitHub at every start, used or
    # not. Where IPv6 is set up but dead that hangs for 12 s. Skip it unless one is wanted.
    if [ -z "${PROTONFIXES_DISABLE_UPSCALERS:-}" ] && ! compgen -e | grep -qE '^PROTON_(.*_UPGRADE|USE_OPTISCALER)$'; then
        export PROTONFIXES_DISABLE_UPSCALERS=1
    fi
    return 0
}

# Strip stale Wine security descriptors and restore the owner write bit in the game folders.
bnl_fix_readonly() {
    local game_dirs
    mapfile -t game_dirs < <(bnl_game_dirs)
    [ ${#game_dirs[@]} -gt 0 ] || return 0
    "$BNL_BIN_DIR/wine-sd-fix.py" --all-stale "${game_dirs[@]}" 2>&1 | sed "s/^/wine-sd-fix: /"
    find "${game_dirs[@]}" -user "$USER" ! -type l ! -perm -u+w -exec chmod u+w {} + 2>/dev/null
}

# Pin WoW's HDR paper-white / peak nits. Only while WoW is closed: it rewrites Config.wtf on exit.
bnl_sync_hdr() {
    [ "$PROTON_ENABLE_HDR" = 1 ] || return 0
    local hdr_args=()
    [ -n "${WOW_HDR_PAPER_NITS:-}" ] && export WOW_HDR_PAPER_NITS
    [ -n "${WOW_HDR_PEAK_NITS:-}" ] && export WOW_HDR_PEAK_NITS
    [ -n "${PROTON_WAYLAND_MONITOR:-}" ] && hdr_args=(--output "$PROTON_WAYLAND_MONITOR")
    "$BNL_BIN_DIR/wow-hdr-sync.py" "${hdr_args[@]}" \
        "$WINEPREFIX/drive_c/Program Files/World of Warcraft/"_*_/WTF/Config.wtf \
        "$WINEPREFIX/drive_c/Program Files (x86)/World of Warcraft/"_*_/WTF/Config.wtf \
        2>&1 | sed "s/^/wow-hdr-sync: /"
}
