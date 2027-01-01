#!/bin/bash
# Battle.net via umu-run (GE-Proton) with Wine's native Wayland driver and HDR.
# No Lutris: its process monitor burned ~90% of a core, and it re-injects
# d3d_extras DLLs into the prefix on every launch (breaks Warcraft III).
# Machine-specific settings live in ~/.config/battlenet-linux/config.
. "$(dirname "$(readlink -f "$0")")/battlenet-common.sh"

export GAMEID="${GAMEID:-umu-default}"
export DXVK_LOG_LEVEL="${DXVK_LOG_LEVEL:-error}"
bnl_export_env

if [ ! -f "$BNET_EXE" ]; then
    bnl_notify "Battle.net is not installed in $WINEPREFIX (see README: Prefix setup)."
    exit 1
fi

# --- Stale-session guard -----------------------------------------------------
# Proton runs `wineserver -w` before starting and blocks until any previous
# wineserver on this prefix exits. A crash dialog (BlizzardError.exe) or a hung
# client can keep the old wineserver alive forever, so a fresh click would hang
# silently. Four cases:
#   1. Client or a game is running, network unchanged -> do nothing, it's already up.
#   2. Client or a game is running, but the network changed since it started
#      (VPN on/off, other network) -> its connections are dead and Wine never
#      reconnects, so restart it. Asks first if a game is open.
#   3. Old launcher session but no client    -> dead session, stop it and go on.
#   4. Nothing running                       -> normal launch.
# BNET_DRY_RUN=1 prints the decision and exits without touching anything.
DRY_RUN="${BNET_DRY_RUN:-0}"
if pgrep -f "$BNL_PAT_CLIENT" >/dev/null || pgrep -f "$BNL_PAT_GAME" >/dev/null; then
    if ! net=$(bnl_net_stale); then
        [ "$DRY_RUN" = 1 ] && { echo "dry run: running, network unchanged ($net); would do nothing"; exit 0; }
        bnl_notify "Already running (or a game is open); not starting a second copy."
        exit 0
    fi
    if pgrep -f "$BNL_PAT_GAME" >/dev/null; then
        [ "$DRY_RUN" = 1 ] && { echo "dry run: game open, network changed ($net dead); would ask to restart"; exit 0; }
        if ! bnl_confirm "The network changed since Battle.net started (VPN turned on or off?), so the game and Battle.net lost their connection to Blizzard ($net dead).

Close the game and Battle.net and start Battle.net again?"; then
            bnl_notify "Left the running session alone. Restart Battle.net yourself if login hangs."
            exit 0
        fi
    elif [ "$DRY_RUN" = 1 ]; then
        echo "dry run: client open, network changed ($net dead); would restart it"
        exit 0
    fi
    bnl_notify "Network changed since Battle.net started; restarting it ($net dead)."
    bnl_stop_session
elif [ -n "$(bnl_units)" ] || pgrep -f "$BNL_PAT_UMU" >/dev/null; then
    self_unit=$(sed -n 's#.*/\(app-battlenet[^/]*\.service\).*#\1#p' /proc/self/cgroup 2>/dev/null)
    if [ -n "$(bnl_units | grep -vxF "${self_unit:-none}")" ] || pgrep -f "$BNL_PAT_UMU" >/dev/null; then
        [ "$DRY_RUN" = 1 ] && { echo "dry run: dead launcher session without client; would clean it up"; exit 0; }
        bnl_notify "Cleaning up a dead Battle.net session before launching."
        bnl_stop_session
    fi
fi
[ "$DRY_RUN" = 1 ] && { echo "dry run: nothing running; would launch"; exit 0; }

# --- Read-only file guard ----------------------------------------------------
# Wine 11 keeps a Windows security descriptor per file in the user.wine.sd
# xattr and derives the Unix mode from it. Files moved in from another prefix
# carry that prefix's owner SID; every Battle.net Agent update walk then flips
# them to mode 555 and WoW silently stops saving SavedVariables / Config.wtf,
# and updates fail with BLZBNTAGT00000846. Strip stale descriptors and restore
# the write bit (~0.5 s for 40k files). See docs/troubleshooting.md.
bnl_fix_readonly

# --- HDR brightness sync -----------------------------------------------------
# WoW auto-detects paper-white/peak nits from what Wine/DXVK reports, which does
# not match what the compositor tone-maps to -> the game looks dark. Pin the
# cvars to KDE's SDR brightness / peak (or WOW_HDR_PAPER_NITS / WOW_HDR_PEAK_NITS).
bnl_sync_hdr

bnl_umu_fast

# --- Optional CPU pinning ----------------------------------------------------
# e.g. BNET_CPUS=0-7,16-23 keeps Battle.net + games on one CCD of a dual-CCD
# Ryzen so OBS (pinned to the other CCD) never evicts the game's L3.
# BNL_HIDDEN=1 (from battlenet-session.sh): start as Battle.net does with Windows, which puts it in
# the system tray without a window if its option "Launch Battle.net minimized" is on.
args=("$BNET_EXE")
[ "${BNL_HIDDEN:-}" = 1 ] && args+=(--autostarted)
if [ -n "${BNET_CPUS:-}" ]; then
    exec taskset -c "$BNET_CPUS" umu-run "${args[@]}"
fi
exec umu-run "${args[@]}"
