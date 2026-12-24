# battlenet-linux

Run Battle.net (World of Warcraft, Warcraft III: Reforged, StarCraft II) on Linux with
[umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) + GE-Proton, Wine's native
Wayland driver and HDR. No Lutris, no Steam. Includes fixes for every problem I hit while
running it day to day, each explained in [docs/troubleshooting.md](docs/troubleshooting.md).

| Piece | What it does |
|---|---|
| `bin/battlenet-hdr.sh` | Launcher. Sets up Proton (Wayland, HDR, monitor, obs-vkcapture), clears dead sessions (including ones left dead by a VPN/network change) so a click never hangs, fixes read-only game files, syncs WoW HDR brightness, optionally pins CPUs, then `umu-run`s Battle.net. |
| `bin/battlenet-resume-watch.sh` + user service | After a long suspend or a network change (VPN on/off), restarts Battle.net (its connections go stale under Wine). Only notifies if a game is open. |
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
- `systemd --user` with a desktop that starts `graphical-session.target` (KDE Plasma and GNOME do)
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
4. From now on start it with the **Battle.net (Wayland HDR)** menu entry or `battlenet-hdr.sh`.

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
  `WOW_HDR_PEAK_NITS` in the config to your monitor's values instead, otherwise WoW keeps its own
  (usually too dark) defaults. HDR itself needs a compositor with Wayland HDR support
  (tested on KDE Plasma 6); on SDR set `PROTON_ENABLE_HDR=0`.
- Tested on AMD only; NVIDIA is untested.
- Battle.net and its games are Blizzard's; this only launches them. Nothing here touches game
  files beyond WoW's `Config.wtf` HDR values and Wine's file permission xattrs.

## Uninstall

```sh
systemctl --user disable --now battlenet-resume-watch.service
rm ~/.config/systemd/user/battlenet-resume-watch.service ~/.local/share/applications/battlenet-hdr.desktop
rm ~/.local/bin/{battlenet-common.sh,battlenet-hdr.sh,battlenet-resume-watch.sh,openbnet-wrap.sh,wine-sd-fix.py,wow-hdr-sync.py}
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
