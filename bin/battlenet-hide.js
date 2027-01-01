// KWin script, loaded by battlenet-session.sh when it starts a game: keeps Battle.net's main window
// minimized until the game is up, and when it comes back as the game ends. Battle.net has no
// option for either. Its other windows (sign-in, errors) have other titles and are left alone.
const GAME = /^(wow(classic)?[a-z]?|warcraft iii|sc2(_x64)?|starcraft|diablo i(ii(64)?|v)|d2r|overwatch|hearthstone|heroesofthestorm(_x64)?)\.exe$/i;
const isMain = w => /^battle\.net\.exe$/i.test(String(w.resourceClass)) && w.caption === "Battle.net";
const isGame = w => GAME.test(String(w.resourceClass));
let active = true, started = false;

const timer = new QTimer();
timer.singleShot = true;
timer.timeout.connect(() => {
    active = false;
    // No game after all that time: Battle.net may be asking something.
    if (!started) for (const w of workspace.windowList()) if (isMain(w)) { w.opacity = 1; w.minimized = false; workspace.activeWindow = w; }
});
function hideFor(ms) { active = true; timer.start(ms); }
// Transparent while it goes down, or the desktop's minimize animation shows it for a moment.
const shown = new QTimer();
shown.singleShot = true;
shown.timeout.connect(() => { for (const w of workspace.windowList()) if (isMain(w)) w.opacity = 1; });
function check(w) {
    if (!active || !isMain(w) || w.minimized) return;
    w.opacity = 0;
    w.minimized = true;
    shown.start(700);
}
function follow(w) {
    if (isGame(w)) { started = true; hideFor(10000); }
    if (!/^battle\.net\.exe$/i.test(String(w.resourceClass))) return;
    w.captionChanged.connect(() => check(w));   // it can get its title after it opens
    w.minimizedChanged.connect(() => check(w));
    check(w);
}
workspace.windowAdded.connect(follow);
workspace.windowActivated.connect(w => { if (w) check(w); });
workspace.windowRemoved.connect(w => { if (isGame(w)) hideFor(10000); });
hideFor(70000);
workspace.windowList().forEach(follow);
