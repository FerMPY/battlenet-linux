#!/bin/bash
# Update the GE-Proton that Battle.net runs on, with a way back.
#   battlenet-proton.sh                    current and latest version, relevant changes
#   battlenet-proton.sh update [--now]     switch to the latest (--now: even if it is only days old)
#   battlenet-proton.sh update VERSION     switch to that one, e.g. GE-Proton11-20
#   battlenet-proton.sh rollback           back to the version before (run again to redo)
#   battlenet-proton.sh check              desktop notification if an update is ready (weekly timer)
#
# Why a snapshot: a new Proton upgrades the prefix's Wine files and registry, and
# an older one doesn't undo that. So update saves them (drive_c/windows, *.reg,
# Proton's own bookkeeping) in <prefix>.proton-backup and rollback puts them back.
# Games, saves and Battle.net itself are never touched.
set -uo pipefail
unset PROTONPATH   # the configured version, not one overridden for a single launch
. "$(dirname "$(readlink -f "$0")")/battlenet-common.sh"

TOOLS="$HOME/.local/share/Steam/compatibilitytools.d"
API="https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases"
BACKUP="${WINEPREFIX%/}.proton-backup"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/battlenet-linux"
MIN_AGE="${BNET_PROTON_MIN_AGE:-7}"
ARCH=$(uname -m)
CURRENT="$PROTONPATH"

die() { echo "battlenet-proton: $*" >&2; exit 1; }
ver() { local v; v=$(basename "$1"); echo "${v%-"$ARCH"}"; }

require_closed() {
    [ -d "$WINEPREFIX/drive_c/windows" ] || die "no Wine prefix in $WINEPREFIX"
    if pgrep -f "$BNL_PAT_CLIENT" >/dev/null || pgrep -f "$BNL_PAT_GAME" >/dev/null || [ -n "$(bnl_wineservers)" ]; then
        die "Battle.net or a game is running; close it first (Exit in its menu, not just the window)"
    fi
}

# Sets LATEST and AGE (days since release).
fetch_latest() {
    local json published
    json=$(curl -fsSL --max-time 30 "$API/latest") || die "could not reach GitHub"
    IFS=$'\t' read -r LATEST published < <(python3 -Ic '
import json, sys
r = json.load(sys.stdin)
print(r["tag_name"], r["published_at"], sep="\t")' <<<"$json")
    check_name "$LATEST"
    AGE=$(( ($(date +%s) - $(date -d "$published" +%s)) / 86400 ))
}

check_name() { [[ "$1" =~ ^GE-Proton[0-9]+-[0-9]+$ ]] || die "not a GE-Proton version: $1"; }

newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n' "$1" "$2" | sort -V | tail -1)" = "$1" ]; }

# Changelog lines about Blizzard's games between the current version and LATEST.
show_changes() {
    curl -fsSL --max-time 30 "$API?per_page=30" 2>/dev/null | python3 -Ic '
import json, re, sys
num = lambda t: [int(n) for n in re.findall(r"\d+", t)]
cur, last = num(sys.argv[1]), num(sys.argv[2])
for r in json.load(sys.stdin):
    if not cur < num(r["tag_name"]) <= last: continue
    for l in (r["body"] or "").splitlines():
        if re.search(r"battle\.net|world of warcraft|warcraft iii|starcraft ii\b|\bwow\b|do not use", l, re.I):
            l = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", l).strip(" -*#")
            print("  " + r["tag_name"] + ": " + (l if len(l) < 200 else l[:197] + "..."))
' "$1" "$2"
}

install_version() {  # download + verify VERSION unless installed; sets NEWPATH
    local v=$1 name="$1-$ARCH" url tmp
    for NEWPATH in "$TOOLS/$name" "$TOOLS/$v"; do [ -x "$NEWPATH/proton" ] && return 0; done
    NEWPATH="$TOOLS/$name"
    [ -e "$NEWPATH" ] && die "$NEWPATH exists but is incomplete; remove it first"
    url="https://github.com/GloriousEggroll/proton-ge-custom/releases/download/$v"
    mkdir -p "$TOOLS"
    tmp=$(mktemp -d "$TOOLS/.battlenet-proton.XXXXXX") || die "cannot write to $TOOLS"
    # shellcheck disable=SC2064
    trap "rm -rf '$tmp'" EXIT
    echo "Downloading $name (about 600 MB)..."
    curl -fL --progress-bar -o "$tmp/$name.tar.gz" "$url/$name.tar.gz" || die "download of $name failed"
    curl -fsSL -o "$tmp/$name.sha512sum" "$url/$name.sha512sum" || die "download of the checksum failed"
    echo "Verifying..."
    (cd "$tmp" && sha512sum -c --quiet "$name.sha512sum") || die "checksum mismatch, not installing $name"
    echo "Unpacking..."
    mkdir "$tmp/x"
    tar -xzf "$tmp/$name.tar.gz" -C "$tmp/x" || die "unpacking $name failed"
    set -- "$tmp"/x/*
    [ $# = 1 ] && [ -x "$1/proton" ] || die "unexpected archive layout in $name"
    mv -T "$1" "$NEWPATH" || die "installing to $NEWPATH failed"
    rm -rf "$tmp"
    echo "Installed $NEWPATH"
}

# Save the Wine side of the prefix in DIR, with the Proton it belongs to.
snapshot() {
    local dir=$1 f
    rm -rf "$dir"
    mkdir -p "$dir/drive_c" || return 1
    cp -a --reflink=auto "$WINEPREFIX/drive_c/windows" "$dir/drive_c/" || return 1
    for f in system.reg user.reg userdef.reg version tracked_files config_info .update-timestamp; do
        [ ! -e "$WINEPREFIX/$f" ] || cp -a "$WINEPREFIX/$f" "$dir/" || return 1
    done
    printf '%s\n' "$CURRENT" > "$dir/protonpath"   # last: marks the snapshot complete
}

restore() {
    local dir=$1 f old="$WINEPREFIX/drive_c/windows.replaced"
    # Copy first, then swap, so a full disk can't leave the prefix without its Wine files.
    rm -rf "$old" "$old.new"
    cp -a --reflink=auto "$dir/drive_c/windows" "$old.new" || return 1
    mv -T "$WINEPREFIX/drive_c/windows" "$old" && mv -T "$old.new" "$WINEPREFIX/drive_c/windows" || return 1
    for f in system.reg user.reg userdef.reg version tracked_files config_info .update-timestamp; do
        [ ! -e "$dir/$f" ] || cp -a "$dir/$f" "$WINEPREFIX/$f" || return 1
    done
    rm -rf "$old"
}

set_config() {  # point the config's PROTONPATH line at $1
    local p=$1 new
    # shellcheck disable=SC2016
    case "$p" in "$HOME"/*) p="\$HOME/${p#"$HOME"/}" ;; esac
    mkdir -p "$(dirname "$BNL_CONFIG")"; touch "$BNL_CONFIG"
    new=$(LINE="PROTONPATH=\"\${PROTONPATH:-$p}\"" awk '
        /^[ \t]*(export[ \t]+)?PROTONPATH=/ { if (!done) print ENVIRON["LINE"]; done = 1; next }
        { print }
        END { if (!done) print ENVIRON["LINE"] }' "$BNL_CONFIG") || return 1
    printf '%s\n' "$new" > "$BNL_CONFIG"
}

openbnet_note() {
    local s="${XDG_CONFIG_HOME:-$HOME/.config}/openbnet/settings.json"
    if [ -f "$s" ] && grep -q '"proton"' "$s" && ! grep -qF "\"$(basename "$1")\"" "$s"; then
        echo "Note: OpenBattlenet is set to another Proton version. If you use it with this prefix, pick $(ver "$1") there too."
    fi
}

# For the launcher window: key=value lines, then one "change=" line per change.
cmd_porcelain() {
    echo "current=$(ver "$CURRENT")"
    if [ -f "$BACKUP/protonpath" ]; then echo "rollback=$(ver "$(cat "$BACKUP/protonpath")")"; fi
    case "$CURRENT" in /*) ;; *) echo auto=1; return ;; esac   # umu picks the version at every start
    fetch_latest
    echo "latest=$LATEST"; echo "age=$AGE"; echo "min_age=$MIN_AGE"
    if newer "$LATEST" "$(ver "$CURRENT")"; then
        echo newer=1
        show_changes "$(ver "$CURRENT")" "$LATEST" | sed 's/^  /change=/'
    fi
}

cmd_status() {
    echo "Current: $(ver "$CURRENT")"
    if [ -f "$BACKUP/protonpath" ]; then echo "Rollback: $(ver "$(cat "$BACKUP/protonpath")")"; fi
    fetch_latest
    echo "Latest:  $LATEST ($AGE days old)"
    newer "$LATEST" "$(ver "$CURRENT")" || { echo "Up to date."; return; }
    echo; echo "Changes about Battle.net and its games:"
    show_changes "$(ver "$CURRENT")" "$LATEST"
    echo
    if [ "$AGE" -ge "$MIN_AGE" ]; then echo "Update with: battlenet-proton.sh update"
    else echo "Ready in $((MIN_AGE - AGE)) days if nothing replaces it; to not wait: battlenet-proton.sh update --now"; fi
}

cmd_check() {
    local seen="$STATE/proton-notified"
    case "$CURRENT" in /*) ;; *) echo "PROTONPATH=$CURRENT: umu updates it by itself"; return ;; esac
    fetch_latest
    if ! newer "$LATEST" "$(ver "$CURRENT")"; then echo "up to date ($(ver "$CURRENT"))"; return; fi
    if [ "$AGE" -lt "$MIN_AGE" ]; then echo "$LATEST is $AGE days old, waiting for $MIN_AGE"; return; fi
    if [ "$(cat "$seen" 2>/dev/null)" = "$LATEST" ]; then echo "$LATEST: already notified"; return; fi
    bnl_notify "$LATEST is ready (you have $(ver "$CURRENT")). Update it from Battle.net Launcher, or run: battlenet-proton.sh update"
    mkdir -p "$STATE" && echo "$LATEST" > "$seen"
}

cmd_update() {
    local want=${1:-}
    require_closed
    case "$want" in
        ""|--now)
            fetch_latest
            newer "$LATEST" "$(ver "$CURRENT")" || { echo "Already on $(ver "$CURRENT"); latest is $LATEST."; return; }
            if [ -z "$want" ] && [ "$AGE" -lt "$MIN_AGE" ]; then
                die "$LATEST is only $AGE days old, and broken releases are usually replaced within days. Wait, or use: update --now"
            fi
            want=$LATEST ;;
        *) check_name "$want" ;;
    esac
    [ "$want" != "$(ver "$CURRENT")" ] || { echo "Already on $want."; return; }
    # An unpinned config means "newest installed": pin it, so a launch during the
    # download can't start on the new version before the snapshot.
    set_config "$CURRENT" || die "cannot write $BNL_CONFIG"
    install_version "$want"
    require_closed   # it may have been started during the download
    echo "Saving the current Windows files..."
    snapshot "$BACKUP.new" || die "saving the prefix's Wine files failed; nothing changed"
    rm -rf "$BACKUP" && mv -T "$BACKUP.new" "$BACKUP" || die "saving the prefix's Wine files failed; nothing changed"
    set_config "$NEWPATH" || die "cannot write $BNL_CONFIG"
    echo "Battle.net now uses $want (was $(ver "$CURRENT")). Start it as usual; the first start takes a little longer."
    echo "Problems? Close it and run: battlenet-proton.sh rollback"
    openbnet_note "$NEWPATH"
}

cmd_rollback() {
    local prev
    require_closed
    [ -f "$BACKUP/protonpath" ] || die "nothing to roll back to"
    prev=$(cat "$BACKUP/protonpath")
    case "$prev" in /*) [ -x "$prev/proton" ] || die "$prev is no longer installed; reinstall it first" ;; esac
    echo "Saving the current Windows files..."
    snapshot "$BACKUP.new" || die "saving the current Wine files failed; nothing changed"
    echo "Restoring the Windows files of $(ver "$prev")..."
    restore "$BACKUP" || die "restoring failed; the saved files are still in $BACKUP"
    set_config "$prev" || die "cannot write $BNL_CONFIG"
    rm -rf "$BACKUP" && mv -T "$BACKUP.new" "$BACKUP"
    echo "Battle.net is back on $(ver "$prev") (was $(ver "$CURRENT")). Run rollback again to redo."
    openbnet_note "$prev"
}

case "${1:-status}" in
    status) if [ "${2:-}" = --porcelain ]; then cmd_porcelain; else cmd_status; fi ;;
    check) cmd_check ;;
    update) cmd_update "${2:-}" ;;
    rollback) cmd_rollback ;;
    -h|--help) sed -n '2,8p' "$0" ;;
    *) die "unknown command: $1 (see --help)" ;;
esac
