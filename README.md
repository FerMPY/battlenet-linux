# battlenet-linux

Run Battle.net (World of Warcraft, Warcraft III: Reforged, StarCraft II) on Linux with
[umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) + GE-Proton, Wine's native
Wayland driver and HDR. No Lutris, no Steam. Includes fixes for every problem I hit while
running it day to day, each explained in [docs/troubleshooting.md](docs/troubleshooting.md).

| Piece | What it does |
|---|---|
| `bin/battlenet-launcher.py` | **Battle.net Launcher** window: your installed games with their posters; pick one and it opens Battle.net and starts the game (WoW Classic Era, Anniversary and the old Warcraft III have no start command, so those get selected and you press Play in Battle.net). Battle.net starts without its window; on desktops other than KDE, starting a game brings that up for a few seconds (see "Battle.net's window comes up" in [troubleshooting](docs/troubleshooting.md)). Shows the progress of game updates, and which WoW account a game uses; change that one in Battle.net, which remembers it. Also settings, GE-Proton updates and the log. Only a front end for the scripts below. |
| `bin/battlenet-session.sh` | Session status/start/stop/log, used by the window. `battlenet-session.sh play wowf` starts a game directly. |
| `bin/battlenet-hide.js` | KWin script (KDE only) that keeps Battle.net's window minimized while a game starts and when it ends. |
| `bin/battlenet-wait.js` | KWin script (KDE only) that tells the launcher window when the game is on screen; WoW loads for 15 s or more before that. Elsewhere it is a guess. |
| `bin/battlenet-games.py` | Lists the installed games (`battlenet-session.sh games`) from the files Battle.net keeps in the prefix: names, posters, last played. Downloads nothing. |
| `bin/battlenet-hdr.sh` | Launcher. Sets up Proton (Wayland, HDR, monitor, obs-vkcapture), clears dead sessions (including ones left dead by a VPN/network change) so a click never hangs, fixes read-only game files, syncs WoW HDR brightness, optionally pins CPUs, then `umu-run`s Battle.net. |
| `bin/battlenet-resume-watch.sh` + user service | After a long suspend or a network change (VPN on/off), restarts Battle.net (its connections go stale under Wine). Only notifies if a game is open. |
| `bin/battlenet-proton.sh` + weekly user timer | Updates GE-Proton with a way back (see below). The timer only notifies. |
| `bin/wine-sd-fix.py` | Strips stale Wine security descriptors (`user.wine.sd` xattr) that make files flip to read-only, so WoW addon settings and Config.wtf actually save. |
| `bin/wow-hdr-sync.py` | Pins WoW's HDR paper-white / peak nits to what KDE uses, so HDR doesn't look dark. |
| `bin/openbnet-wrap.sh` | Applies the same settings and fixes to games started from OpenBattlenet (see below). |
| `install.sh` | Installs all of the above for the current user. |

Tested on Nobara (Fedora 44), KDE Plasma 6 Wayland, AMD RX 9070 XT, GE-Proton11-7, WoW Forever /
Classic, Warcraft III: Reforged.

## Requirements

- `umu-run`, `python3` and `gdbus` (glib2). `install.sh` offers to install whichever are missing:
  through the distro package manager (dnf, pacman, apt, zypper; asks for sudo), and umu-launcher
  as the official self-contained zipapp in `~/.local/share/umu-launcher` when the distro package
  isn't available. `--yes` installs without asking, `--no-deps` never does.
- GE-Proton: nothing to do. With none in `~/.local/share/Steam/compatibilitytools.d/` umu downloads
  the latest on first launch; pin one with `PROTONPATH` in the config. GE-Proton 11-7 or newer is
  needed for the Warcraft III login fix.
- Any desktop, Wayland or X11 (on X11 the Wayland driver and HDR switch themselves off).
  For the reconnect watcher and weekly update check: `systemd --user` with a desktop that starts `graphical-session.target` (KDE Plasma and GNOME do)
- Optional: PySide6 (`python3-pyside6` on Fedora) for the launcher window
- Optional: `kscreen-doctor` (KDE) for the HDR brightness sync, `nm-online`, `notify-send`

## Install

```sh
git clone https://github.com/FerMPY/battlenet-linux.git ~/battlenet-linux
cd ~/battlenet-linux
./install.sh            # symlinks into ~/.local/bin, so `git pull` updates the install
```

Then edit `~/.config/battlenet-linux/config` (prefix path, monitor name from `kscreen-doctor -o`,
HDR on/off, CPU pinning). Every value can also be overridden from the environment for a single
launch: `PROTON_ENABLE_HDR=0 battlenet-hdr.sh`.

Options: `--copy` (copy instead of symlink), `--no-enable` (don't start the resume watcher),
`--yes` / `--no-deps` (dependencies, see above).
Existing files are moved to `*.bak-YYYY-MM-DD` before being replaced.

## Prefix setup (new machine)

1. Download `Battle.net-Setup.exe` from blizzard.com.
2. Create the prefix by running the installer through umu:
   ```sh
   WINEPREFIX=~/Games/battlenet GAMEID=umu-default \
   PROTONPATH=~/.local/share/Steam/compatibilitytools.d/GE-Proton11-7-x86_64 \
     umu-run ~/Downloads/Battle.net-Setup.exe
   ```
3. Optional, for a HiDPI screen: make Battle.net render at 150 %: set `LogPixels` to 144
   (`dword:00000090`) under `HKCU\Control Panel\Desktop` with `umu-run regedit` (same env as above).
4. From now on start it from the **Battle.net Launcher** window, or directly with the
   **Battle.net (Wayland HDR)** menu entry or `battlenet-hdr.sh`.
   For a shortcut that starts one game directly, copy `bnet-launcher.desktop` in
   `~/.local/share/applications` and add `--play ID` to its `Exec` line, e.g. `--play wowf` (the
   IDs are in `battlenet-session.sh games`). The window then closes once the game runs.

**Moving existing game installs in** (from another prefix, Windows disk, or a backup) instead of
downloading again:

- Move the game folders to the same paths inside the new prefix's `drive_c`, then use
  *Locate the game* in Battle.net. Copying the old prefix's `ProgramData/Battle.net/Agent/product.db`
  also works and makes Battle.net show them as installed right away.
- Copy saves from the old prefix's `users/<name>/Documents` to `users/steamuser/Documents`.
- The launcher's read-only guard cleans up the moved files' old security descriptors on first
  launch (see troubleshooting: *settings don't save*).

**Don't** launch this prefix through Lutris: it re-links ~90 d3dcompiler/d3dx DLLs to its own
runtime on every launch, which breaks Warcraft III.

## Updating

- **GE-Proton**: `battlenet-proton.sh` shows the current and the latest version, and the changelog
  lines about Battle.net and its games. With Battle.net closed, `battlenet-proton.sh update` downloads
  and verifies the new version, saves the prefix's Wine files, and switches the config to it;
  `battlenet-proton.sh rollback` undoes that. A release is only offered after 7 days as the latest
  (`BNET_PROTON_MIN_AGE`), because broken ones are usually replaced within days; `update --now` or
  `update GE-Proton11-20` skips the wait. Nothing is ever switched automatically.
  Don't go back by editing `PROTONPATH` alone: the older Proton would run on the newer one's Wine files.
  Old versions stay in `~/.local/share/Steam/compatibilitytools.d` (~1.6 GB each) until you delete them.
- **Battle.net and the games** update themselves. **umu-launcher** comes with the distro's updates.
- **This repo**: `git pull && ./install.sh`.

## With OpenBattlenet (experimental)

[OpenBattlenet](https://github.com/GloriousEggroll/openbnet) is an unofficial client that starts the
games without Blizzard's app. Read its `docs/ACCOUNT-SAFETY.md` first: Blizzard has not authorized
it, and its optional online services break the license agreement. To use it with this prefix, set each
game's "Additional command line arguments" to (absolute paths, `~` is not expanded for the script):

```
WINEPREFIX=/home/you/Games/battlenet /home/you/.local/bin/openbnet-wrap.sh %command%
```

Keep only one of the two clients open at a time; both update the same game folders.

## Known limits

- **HDR brightness sync is KDE-only.** `wow-hdr-sync.py` reads the monitor's paper-white and peak
  nits from `kscreen-doctor`. On GNOME, Sway and others, set `WOW_HDR_PAPER_NITS` and
  `WOW_HDR_PEAK_NITS` in the config (or in the launcher window) to your monitor's values instead, otherwise WoW keeps its own
  (usually too dark) defaults. HDR itself needs a compositor with Wayland HDR support
  (tested on KDE Plasma 6); on SDR set `PROTON_ENABLE_HDR=0`.
- Tested on AMD only; NVIDIA is untested.
- Battle.net and its games are Blizzard's; this only launches them. Nothing here touches game
  files beyond WoW's `Config.wtf` HDR values and Wine's file permission xattrs.

## Uninstall

```sh
systemctl --user disable --now battlenet-resume-watch.service battlenet-proton-check.timer
rm ~/.config/systemd/user/battlenet-{resume-watch.service,proton-check.service,proton-check.timer} ~/.local/share/applications/{battlenet-hdr,bnet-launcher}.desktop
rm ~/.local/share/icons/hicolor/scalable/apps/bnet-launcher.svg
rm ~/.local/bin/{battlenet-common.sh,battlenet-hdr.sh,battlenet-resume-watch.sh,battlenet-proton.sh,battlenet-session.sh,battlenet-games.py,battlenet-launcher.py,openbnet-wrap.sh,wine-sd-fix.py,wow-hdr-sync.py}
rm -r ~/.config/battlenet-linux     # the prefix in ~/Games/battlenet is left alone
rm -rf ~/.local/share/umu-launcher ~/.local/bin/umu-run   # only if install.sh put umu there
```

## Debugging

```sh
systemctl --user list-units 'app-battlenet*'          # launcher sessions
journalctl --user -u 'app-battlenet*' -e               # launcher output (wine-sd-fix, hdr sync)
journalctl --user -u battlenet-resume-watch -e         # resume watcher decisions
battlenet-resume-watch.sh --handle-resume 9999         # force the post-sleep restart once
```

Battle.net logs: `<prefix>/drive_c/users/steamuser/AppData/Local/Battle.net/Logs/`,
Agent logs: `<prefix>/drive_c/ProgramData/Battle.net/Agent/Agent.*/Logs/`.

## License

MIT, see [LICENSE](LICENSE).
