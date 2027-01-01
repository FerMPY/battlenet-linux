#!/bin/bash
# Install battlenet-linux for the current user.
#   ./install.sh              symlink scripts into ~/.local/bin, install menu entry, resume watcher + GE-Proton check
#   ./install.sh --copy       copy instead of symlink (repo can be deleted afterwards)
#   ./install.sh --no-enable  install the units but do not enable/start them
#   ./install.sh --yes        install missing dependencies without asking
#   ./install.sh --no-deps    never install dependencies, only warn about them
# Missing dependencies (umu-run, python3, gdbus) are offered for install: from the
# distro with sudo (dnf, pacman, apt, zypper), and umu-launcher as the official
# self-contained zipapp in ~/.local/share/umu-launcher where the distro lacks it.
# Existing files that are not our symlinks are moved to <name>.bak-YYYY-MM-DD first.
# Respects HOME / XDG_* so it can be test-installed into a scratch home.
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/battlenet-linux"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UMU_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/umu-launcher"
MODE=link ENABLE=1 DEPS=ask
HAVE_SYSTEMD=1; systemctl --user show-environment >/dev/null 2>&1 || HAVE_SYSTEMD=0
for a in "$@"; do
    case "$a" in
        --copy) MODE=copy ;;
        --no-enable) ENABLE=0 ;;
        --yes|-y) DEPS=yes ;;
        --no-deps) DEPS=no ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "unknown option: $a" >&2; exit 2 ;;
    esac
done

say()  { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
have() { command -v "$1" >/dev/null || [ -x "$BIN/$1" ]; }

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

mkdir -p "$BIN" "$CFG_DIR" "$APPS" "$UNITS"

# --- dependencies ------------------------------------------------------------
PM=
for p in dnf pacman apt-get zypper; do command -v "$p" >/dev/null && { PM=$p; break; }; done

pkg_for() {  # tool -> distro package (empty: not packaged there, umu falls back to the zipapp)
    case "$PM:$1" in
        dnf:umu-run|pacman:umu-run) echo umu-launcher ;;
        *:umu-run) ;;
        pacman:python3) echo python ;;
        *:python3) echo python3 ;;
        apt-get:gdbus) echo libglib2.0-bin ;;
        zypper:gdbus) echo glib2-tools ;;
        *:gdbus) echo glib2 ;;
    esac
}

pm_install() {
    case "$PM" in
        dnf)     sudo dnf install -y "$@" ;;
        pacman)  sudo pacman -S --needed --noconfirm "$@" ;;
        apt-get) sudo apt-get update -q && sudo apt-get install -y "$@" ;;
        zypper)  sudo zypper --non-interactive install "$@" ;;
    esac
}

install_umu_zipapp() {  # official self-contained umu-run, no root needed (it only needs python3)
    local api=https://api.github.com/repos/Open-Wine-Components/umu-launcher/releases/latest tag tmp
    command -v curl >/dev/null || { warn "curl not found, cannot download umu-launcher"; return 1; }
    tag=$(curl -fsSL "$api" | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1)
    [ -n "$tag" ] || { warn "could not look up the latest umu-launcher release"; return 1; }
    tmp=$(mktemp -d)
    if ! curl -fsSL -o "$tmp/umu.tar" \
        "https://github.com/Open-Wine-Components/umu-launcher/releases/download/$tag/umu-launcher-$tag-zipapp.tar"; then
        rm -rf "$tmp"; warn "umu-launcher $tag download failed"; return 1
    fi
    rm -rf "$UMU_DIR"; mkdir -p "$UMU_DIR"
    tar -xf "$tmp/umu.tar" -C "$UMU_DIR" --strip-components=1
    rm -rf "$tmp"
    chmod 755 "$UMU_DIR/umu-run"
    backup "$BIN/umu-run"
    ln -s "$UMU_DIR/umu-run" "$BIN/umu-run"
    say "umu-launcher $tag -> $UMU_DIR (zipapp), linked as $BIN/umu-run"
}

missing=()
for t in umu-run python3 gdbus; do have "$t" || missing+=("$t"); done
if [ ${#missing[@]} -gt 0 ] && [ "$DEPS" != no ]; then
    say "missing dependencies: ${missing[*]}"
    if [ "$DEPS" = ask ]; then
        if [ -t 0 ]; then
            read -rp "Install them now? [Y/n] " a
            case "$a" in [nN]*) DEPS=no ;; *) DEPS=yes ;; esac
        else
            DEPS=no; say "(not a terminal: rerun with --yes to install them)"
        fi
    fi
    if [ "$DEPS" = yes ]; then
        pkgs=()
        for t in "${missing[@]}"; do p=$(pkg_for "$t"); [ -n "$p" ] && pkgs+=("$p"); done
        if [ -z "$PM" ]; then
            [ ${#pkgs[@]} -eq 0 ] || warn "no supported package manager found; install these yourself: ${pkgs[*]}"
        else
            # one at a time, so a package missing from the enabled repos doesn't block the others
            for p in ${pkgs[@]+"${pkgs[@]}"}; do pm_install "$p" || warn "could not install $p"; done
        fi
        # umu-launcher isn't packaged everywhere (and not in every Arch/Fedora repo set either).
        have umu-run || install_umu_zipapp || true
    fi
fi
if ! /usr/bin/python3 -Ic 'import PySide6.QtWidgets, PySide6.QtNetwork' 2>/dev/null; then
    case "$PM" in
        dnf) p=python3-pyside6 ;; pacman) p=pyside6 ;; apt-get) p="python3-pyside6.qtwidgets python3-pyside6.qtnetwork" ;; zypper) p=python3-PySide6 ;; *) p= ;;
    esac
    { [ "$DEPS" = yes ] && [ -n "$p" ] && pm_install $p; } \
        || warn "PySide6 not found: the launcher window needs it (${p:-PySide6}); everything else works without"
fi
have umu-run || warn "umu-run not found: https://github.com/Open-Wine-Components/umu-launcher/releases"
have python3 || warn "python3 not found: the launcher's fix-up scripts and umu-run need it"
have gdbus   || warn "gdbus not found (glib2 tools): the resume watcher needs it"
case ":$PATH:" in *":$BIN:"*) ;; *) say "note: $BIN is not in PATH; the launcher adds it itself, but add it to your shell profile to run the scripts by name" ;; esac
ls -d "$HOME"/.local/share/Steam/compatibilitytools.d/GE-Proton* >/dev/null 2>&1 \
    || say "note: no GE-Proton in ~/.local/share/Steam/compatibilitytools.d: umu downloads the latest GE-Proton on first launch (or install one with ProtonUp-Qt)"
have kscreen-doctor || say "note: kscreen-doctor (KDE) not found: set WOW_HDR_PAPER_NITS/WOW_HDR_PEAK_NITS in the config for WoW HDR brightness"

# --- scripts -----------------------------------------------------------------
for f in battlenet-common.sh battlenet-hdr.sh openbnet-wrap.sh battlenet-resume-watch.sh battlenet-proton.sh battlenet-session.sh battlenet-hide.js battlenet-wait.js battlenet-games.py battlenet-launcher.py wine-sd-fix.py wow-hdr-sync.py; do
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
# Not "battlenet-*": KDE names an app's unit after its menu entry, and the launcher
# treats every app-battlenet* unit as a Battle.net session it may stop.
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mkdir -p "$ICONS"
install -m 644 "$REPO/share/bnet-launcher.svg" "$ICONS/bnet-launcher.svg"
render "$REPO/share/bnet-launcher.desktop" "$APPS/bnet-launcher.desktop" "$icon"
command -v update-desktop-database >/dev/null && update-desktop-database -q "$APPS" 2>/dev/null || true
say "menu entries -> $APPS/bnet-launcher.desktop (window), battlenet-hdr.desktop (starts Battle.net directly)"

if [ "$HAVE_SYSTEMD" = 0 ] && [ "$ENABLE" = 1 ]; then
    ENABLE=0
    say "note: no systemd user session: no automatic reconnect after sleep and no weekly GE-Proton check"
fi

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

# --- weekly GE-Proton check (only notifies) ------------------------------------
for u in battlenet-proton-check.service battlenet-proton-check.timer; do
    render "$REPO/systemd/$u" "$UNITS/$u" ""
done
if [ "$ENABLE" = 1 ]; then
    systemctl --user daemon-reload
    systemctl --user enable --now battlenet-proton-check.timer
    say "GE-Proton check enabled (weekly, notifies only; update with battlenet-proton.sh update)"
fi

say "done. Launch \"Battle.net (Wayland HDR)\" from the menu, or $BIN/battlenet-hdr.sh"
