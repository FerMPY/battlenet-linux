// KWin script, loaded by battlenet-session.sh when it starts a game. Unloads itself as soon as the
// game has a window, so "is it loaded?" tells whether the game is still loading: WoW runs for 15 s
// or more before it shows anything.
const GAME = /^(wow(classic)?[a-z]?|warcraft iii|sc2(_x64)?|starcraft|diablo i(ii(64)?|v)|d2r|overwatch|hearthstone|heroesofthestorm(_x64)?)\.exe$/i;
workspace.windowAdded.connect(w => {
    if (GAME.test(String(w.resourceClass)))
        callDBus("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "battlenet-wait");
});
