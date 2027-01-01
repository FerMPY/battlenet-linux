# Troubleshooting

Each entry: what you see, why it happens, what fixes it (and whether this repo already does).

## Battle.net stuck after waking the PC: Play does nothing, Exit hangs

**Symptoms.** Battle.net was left open across a long suspend (hours). After waking: friends list /
presence don't update, Play starts the game and it immediately quits or never shows up, closing
the window hangs forever. Battle.net log shows a run of
`ERROR_RPC_REQUEST_TIMED_OUT (3006)` (presence, then `GenerateAuthToken` / `SSO Token generation
error` when you press Play) and `Pending game launch expired before Agent reported it running`.

**Cause.** During the sleep Blizzard's servers drop the client's persistent login connection.
On Windows the client gets a network-change notification and reconnects; under Wine it never
notices (CEF logs `WSALookupServiceBegin failed`) and keeps sending on the dead connection.
Short naps of a few seconds survive; sleeps of hours don't.

**Fix (automatic).** `battlenet-resume-watch` restarts Battle.net after any suspend longer than
`BNET_RESUME_MIN_GAP` (180 s) if no game is running, and only notifies if one is. By hand:
`systemctl --user stop 'app-battlenet*'` and launch again.

## Battle.net takes 30 seconds or more to open

**Cause.** Two online checks run before Windows even starts: umu asks Valve for a newer runtime, and
GE-Proton fetches a list of upscalers (DLSS, FSR4...) from GitHub, used or not. Neither tries IPv4 and
IPv6 side by side, so where IPv6 is configured but doesn't reach the internet they wait for a timeout:
about 4 s and 12 s. Check with `curl -6 https://github.github.io`.

**Fix (automatic).** The launcher skips the upscaler list (`PROTONFIXES_DISABLE_UPSCALERS=1`) unless a
`PROTON_*_UPGRADE` or `PROTON_USE_OPTISCALER` variable is set, and asks for runtime updates once a day.
The dead IPv6 itself is a router or provider problem and slows down other programs too.

## Clicking the launcher does nothing (silent hang)

**Cause.** Proton runs `wineserver -w` before starting and waits for any previous wineserver on
the prefix to exit. A leftover crash dialog (`BlizzardError.exe`, often invisible) or a hung client
keeps the old one alive forever.

**Fix (automatic).** The launcher's guard: if Battle.net or a game is running (and its network
connections are still valid, see above) it just exits; if an
old launcher session exists without a client, it stops it, kills `BlizzardError.exe`, waits up to
10 s for this prefix's wineserver and then launches.

Process detection is anchored on the Wine command-line shape (`C:\...\Battle.net.exe`), so a shell
or script that merely mentions the exe name doesn't fool the guard.

## Clicking the launcher does nothing after a VPN turned on or off

**Symptoms.** You connected or disconnected a VPN (or the PC switched networks) while Battle.net
was open. Now WoW hangs at "Retrieving character list" or shows huge latency, and clicking the
launcher again only says "Already running".

**Cause.** Same root as the suspend case: Wine has no network-change notification. The client and
game keep their TCP connections bound to the old local address, which the kernel no longer routes
from, so they never get an answer and never reconnect.

**Fix (automatic).** A connection is dead when its local address differs from the source
address `ip route get <peer>` picks now (`bnl_net_stale`). `battlenet-resume-watch` checks this
after every route/address change: with no game open it restarts Battle.net, with a game open it
notifies once. Clicking the launcher while the session is dead restarts it as well, after asking
if a game is open. Check without acting: `BNET_DRY_RUN=1 battlenet-hdr.sh`.

## WoW settings / addon settings don't save; update fails with BLZBNTAGT00000846

**Symptoms.** Changes to addon options, keybinds or `Config.wtf` are gone on the next login in one
game flavor; `SavedVariables/*.lua`, `Config.wtf`, `AddOns.txt` are mode `555`. Battle.net update
fails with "tried to make a file writable but failed". `chmod u+w` helps for a minute, then the
files are read-only again.

**Cause.** Wine 11 (GE-Proton 11) stores a Windows security descriptor per file in the
`user.wine.sd` extended attribute and derives the Unix mode from it. Files moved in from another
prefix carry that prefix's owner SID. Whenever the Battle.net Agent re-applies attributes (on login
and after every game exit), Wine recomputes such files without the owner write bit. WoW can't
rename over read-only files, so saves fail silently.

**Fix (automatic).** Every launch runs `wine-sd-fix.py --all-stale` over the game folders: it reads
this prefix's SID from `system.reg` (`ProfileList`), restores `u+w` on read-only files and strips
any descriptor owned by a different SID or by nobody, `S-1-5-7` (~0.5 s for 40k files). Files Wine writes fresh have no
xattr and are fine. Check by hand:

```sh
WINEPREFIX=~/Games/battlenet wine-sd-fix.py --print-sid
find ~/Games/battlenet/drive_c/Program\ Files*/World\ of\ Warcraft ! -perm -u+w | head
```

Unrelated cause of lost addon changes: WoW only writes SavedVariables on `/reload`, logout or a
clean exit, so a crashed session loses them.

## Battle.net's window comes up when a game starts

Battle.net only starts a game for a command sent while it is open, and any command brings up its
window. Two of its own settings (Settings > App) keep it out of the way: the one to launch
Battle.net minimized, and the one that minimizes it when a game is launched. In
`Battle.net.config` (edit it only while Battle.net is closed) they are, under `Client`:

```json
"AutoStartMinimized": "true",
"GameLaunchWindowBehavior": "1",
```

That still leaves it on screen for some seconds before the game runs, and it comes back when the
game ends. On KDE the scripts load `battlenet-hide.js` into KWin, which minimizes it at once in
both cases (launcher setting "Keep Battle.net hidden"). If no game comes up within 70 seconds, it
shows the window, as Battle.net may be asking something. Other desktops have no such script yet.

## WoW versions update again and again, to the version they already have

Retail, Classic, Era and Anniversary share one `Data` folder. In the Battle.net Agent's `bc-*.log`:

- `Detected truncated resident span in archive N; aborting compaction`, then `needs repair`: a data
  file is damaged. Use Scan and Repair on one of the versions; it checks the whole folder.
- No such error, but after one version updates another one misses files (`Loose files check failed`
  in `Agent-*.log`): cause unknown, Windows players report it too. Updating less helps: turn off
  automatic updates, or uninstall the versions you don't play.

Don't close Battle.net while it updates.

## WoW HDR looks dark / washed out

**Cause.** WoW auto-detects paper-white and peak brightness from what Windows (here Wine + DXVK)
reports for the monitor, which doesn't match what the compositor tone-maps to. Forever has no HDR
brightness slider, but the client has hidden cvars `useHDRBrightness` / `HDRBrightness` (paper
white, nits) and `useHDRPeakBrightness` / `HDRPeakBrightness`.

**Fix (automatic).** Before each launch `wow-hdr-sync.py` writes KDE's *SDR brightness* and peak
(override if set) for the configured monitor into every `World of Warcraft/_*_/WTF/Config.wtf`
that has `HDROutput "1"`. KDE is the source of truth: changing the cvars in game with `/console`
gets overwritten next launch, so change brightness in KDE's display settings instead. Non-KDE:
set `WOW_HDR_PAPER_NITS` / `WOW_HDR_PEAK_NITS` in the config.

Requirements for HDR at all: KDE HDR enabled on the output, `PROTON_ENABLE_WAYLAND=1`,
`PROTON_ENABLE_HDR=1` (the launcher sets both), `HDROutput 1` in WoW.

## Warcraft III: Reforged shows a black window forever

**Cause.** `seenintromovie=0` in `Documents/Warcraft III/War3Preferences.txt` makes the game play
the Reforged intro video first; it never decodes under Proton and never hands over to the menu.

**Fix.** In `<prefix>/drive_c/users/steamuser/Documents/Warcraft III/War3Preferences.txt` set
`seenintromovie=1` and `seenRebirthIntroMovie=true`.

Related: Warcraft III login failing (crypt32 certificate error) is fixed in GE-Proton 11-7+.
Things that are *not* needed and should be undone if present: Lutris d3d_extras DLL symlinks in
`system32`/`syswow64`, and a `HKCU\Software\Wine\AppDefaults\BlizzardBrowser.exe` override
disabling d3d11/dxgi.

## WoW Classic Beta: ERROR #134 "CAS system was unable to initialize ... COULDNT_RESOLVE_HOST"

The URL has an empty region (`https://.version.battle.net/...`). That's Blizzard's beta patch
service, not this setup; it comes and goes. Nothing to fix locally.

## WowUp shows WoW Forever as "Beta"

WowUp-CF 2.24+ knows Forever (client type 5), but entries saved by 2.23 stay "Beta" (type 4).
Remove the installation in WowUp and add it again.

## OBS Game Capture shows nothing

Needs obs-vkcapture in OBS and `OBS_VKCAPTURE=1` in the game's environment (the launcher sets it
by default; `OBS_VKCAPTURE=` in the config turns it off). In OBS, pick `Wow.exe` as the capture
target.
