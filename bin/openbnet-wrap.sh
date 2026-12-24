#!/bin/bash
# Run an OpenBattlenet (openbnet) game with this repo's settings and fixes:
# Wayland/HDR/monitor/OBS environment, read-only file fix, WoW HDR brightness
# sync, CPU pinning. Set it as the game's launch options in openbnet:
#   WINEPREFIX=/home/you/Games/battlenet /home/you/.local/bin/openbnet-wrap.sh %command%
# WINEPREFIX has to be there too, not just in our config: openbnet reads it from
# that line to know which prefix the game runs in.
# Values set by openbnet (PROTONPATH, GAMEID, PROTON_VERB...) win over the config.
. "$(dirname "$(readlink -f "$0")")/battlenet-common.sh"

[ $# -gt 0 ] || { echo "usage: openbnet-wrap.sh COMMAND [ARGS...]" >&2; exit 2; }

export DXVK_LOG_LEVEL="${DXVK_LOG_LEVEL:-error}"
bnl_export_env

# A second game beside the first: leave the files of the running one alone.
if ! pgrep -f "$BNL_PAT_GAME" >/dev/null; then
    bnl_fix_readonly
    bnl_sync_hdr
fi

[ -n "${BNET_CPUS:-}" ] && exec taskset -c "$BNET_CPUS" "$@"
exec "$@"
