#!/bin/bash
# Install battlenet-linux for the current user.
#   ./install.sh              symlink scripts into ~/.local/bin, install menu entry + resume watcher
#   ./install.sh --copy       copy instead of symlink (repo can be deleted afterwards)
#   ./install.sh --no-enable  install the watcher unit but do not enable/start it
# Existing files that are not our symlinks are moved to <name>.bak-YYYY-MM-DD first.
# Respects HOME / XDG_* so it can be test-installed into a scratch home.
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/battlenet-linux"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
MODE=link ENABLE=1
for a in "$@"; do
    case "$a" in
        --copy) MODE=copy ;;
        --no-enable) ENABLE=0 ;;
        -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
        *) echo "unknown option: $a" >&2; exit 2 ;;
    esac
done

say()  { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }

# --- dependencies (warn only: the prefix may be set up later) ----------------
command -v umu-run >/dev/null || warn "umu-run not found (Fedora/Nobara: dnf install umu-launcher; others: see https://github.com/Open-Wine-Components/umu-launcher)"
command -v python3 >/dev/null || warn "python3 not found"
command -v gdbus   >/dev/null || warn "gdbus not found (glib2): the resume watcher needs it"
ls -d "$HOME"/.local/share/Steam/compatibilitytools.d/GE-Proton* >/dev/null 2>&1 \
    || warn "no GE-Proton in ~/.local/share/Steam/compatibilitytools.d (install with ProtonUp-Qt, or set PROTONPATH=GE-Proton in the config to let umu download it)"
command -v kscreen-doctor >/dev/null || say "note: kscreen-doctor not found; set WOW_HDR_PAPER_NITS/WOW_HDR_PEAK_NITS in the config for WoW HDR brightness"

# --- helpers -----------------------------------------------------------------
backup() {  # move a real file out of the way (our own symlink is just replaced)
    local dest=$1
    if [ -L "$dest" ]; then rm -f "$dest"
    elif [ -e "$dest" ]; then mv "$dest" "$dest.bak-$(date +%F)"; say "backed up $dest -> $dest.bak-$(date +%F)"
    fi
}
place() {  # place SRC at DEST (symlink or copy)
    local src=$1 dest=$2
    backup "$dest"
    if [ "$MODE" = link ]; then ln -s "$src" "$dest"; else install -m 755 "$src" "$dest"; fi
}
render() {  # render a @BIN@/@ICON@ template to DEST
    local src=$1 dest=$2 icon=$3 new
    new=$(sed -e "s#@BIN@#$BIN#g" -e "s#@ICON@#$icon#g" "$src")
    [ -f "$dest" ] && [ ! -L "$dest" ] && [ "$(cat "$dest")" = "$new" ] && return 0
    backup "$dest"
    printf '%s\n' "$new" > "$dest"
}

# --- scripts -----------------------------------------------------------------
mkdir -p "$BIN" "$CFG_DIR" "$APPS" "$UNITS"
for f in battlenet-common.sh battlenet-hdr.sh battlenet-resume-watch.sh wine-sd-fix.py wow-hdr-sync.py; do
    place "$REPO/bin/$f" "$BIN/$f"
done
say "scripts -> $BIN ($MODE)"

# --- config ------------------------------------------------------------------
if [ -f "$CFG_DIR/config" ]; then
    say "config kept: $CFG_DIR/config"
else
    cp "$REPO/config.example" "$CFG_DIR/config"
    say "config created: $CFG_DIR/config (edit WINEPREFIX / monitor / CPUs as needed)"
fi

# --- menu entry ----------------------------------------------------------------
icon=applications-games
for i in "${XDG_DATA_HOME:-$HOME/.local/share}"/icons/hicolor/*/apps/battlenet.png; do
    [ -f "$i" ] && icon=$i
done
render "$REPO/share/battlenet-hdr.desktop" "$APPS/battlenet-hdr.desktop" "$icon"
command -v update-desktop-database >/dev/null && update-desktop-database -q "$APPS" 2>/dev/null || true
say "menu entry -> $APPS/battlenet-hdr.desktop"

# --- resume watcher --------------------------------------------------------------
render "$REPO/systemd/battlenet-resume-watch.service" "$UNITS/battlenet-resume-watch.service" ""
if [ "$ENABLE" = 1 ]; then
    systemctl --user daemon-reload
    systemctl --user enable --now battlenet-resume-watch.service
    systemctl --user restart battlenet-resume-watch.service   # pick up new script versions
    say "resume watcher enabled (journalctl --user -u battlenet-resume-watch)"
else
    say "resume watcher installed, not enabled: systemctl --user enable --now battlenet-resume-watch.service"
fi

say "done. Launch \"Battle.net (Wayland HDR)\" from the menu, or $BIN/battlenet-hdr.sh"
