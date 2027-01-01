#!/usr/bin/python3 -I
"""Installed Blizzard games as JSON, for the launcher window:
   [{"uid", "name", "art", "dir", "played", "ready", "code", "account"}], last played first.
"account" is the WoW account it used last, for people with several; else null.
"code" makes Battle.net start the game; null if there is none for this version of it.
With a uid as argument: prints that game's code if it can be played, else nothing.
With --updates: what Battle.net, which has to be open, is doing about updates:
   {uid: {"state": "available|waiting|running|paused", "progress": 0..1, "seconds": left or null}}

Only reads what Battle.net itself keeps on disk, nothing is downloaded:
  Agent/product.db        what is installed, where, and whether it can be played
  Battle.net.config       when each game was last played
  Battle.net/Cache        its catalog: names and posters
  Logs of both programs   updates and WoW accounts; asking Agent itself needs a login that only Battle.net has
Run it as `battlenet-session.sh games`, which sets WINEPREFIX from the config.
"""
import glob
import json
import os
import re
import sys

C = os.path.join(os.environ.get("WINEPREFIX") or os.path.expanduser("~/Games/battlenet"), "drive_c")
NOT_GAMES = {"agent", "battle.net", "bna"}
# A code shared by several versions of a game always starts the same one: with Classic Era
# selected, "launch WoWC" still started Mists. The catalog doesn't say which, so these are from
# trying it. Era, Anniversary and the old Warcraft III have no code that starts them.
SHARED_CODES = {"WoWC": "wow_classic", "WoWF": "wowf"}


def message(b):
    """Fields of a protobuf message as {number: [values]}; raises ValueError if b isn't one."""
    def varint(i):
        r = s = 0
        while i < len(b) and s < 70:
            r |= (b[i] & 127) << s
            s += 7
            i += 1
            if b[i - 1] < 128:
                return r, i
        raise ValueError("bad varint")
    out, i = {}, 0
    while i < len(b):
        k, i = varint(i)
        if k & 7 == 0:
            v, i = varint(i)
        elif k & 7 in (1, 5):
            n = 8 if k & 7 == 1 else 4
            v, i = b[i:i + n], i + n
        elif k & 7 == 2:
            n, i = varint(i)
            v, i = b[i:i + n], i + n
        else:
            raise ValueError("bad field")
        if i > len(b):
            raise ValueError("cut off")
        out.setdefault(k >> 3, []).append(v)
    return out


def installed():
    with open(C + "/ProgramData/Battle.net/Agent/product.db", "rb") as f:
        db = message(f.read())
    for raw in db.get(1, []):
        try:
            p = message(raw)
            uid, settings = p[1][0].decode(), message(p[3][0])
            base = message(message(p[4][0])[1][0])
            path = settings[1][0].decode().replace("\\", "/").rstrip("/")
            sub = settings.get(13, [b""])[0].decode()
        except (ValueError, KeyError, IndexError, AttributeError, UnicodeDecodeError):
            continue
        if uid not in NOT_GAMES and base.get(1) == [1]:
            yield uid, f"{path}/{sub}".rstrip("/"), base.get(2) == [1]


def last_played():
    out = {}
    for p in glob.glob(glob.escape(C) + "/users/*/AppData/Roaming/Battle.net/Battle.net.config"):
        try:
            with open(p, encoding="utf-8") as f:
                for uid, g in json.load(f).get("Games", {}).items():
                    out[uid] = max(out.get(uid, 0), int(g.get("LastPlayed") or 0))
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    return out


def catalog():
    """{uid: (name, path of the poster, code)} from the newest copy of each catalog file."""
    newest, files, texts, out = {}, {}, {}, {}
    for p in glob.iglob(glob.escape(C) + "/users/*/AppData/Local/Battle.net/Cache/*/*/*"):
        try:
            with open(p, "rb") as f:
                if f.read(1) != b"{":
                    continue
                j = json.loads(b"{" + f.read())
            key, t = j.get("fragment_id"), os.path.getmtime(p)
        except (OSError, ValueError):
            continue
        if key and isinstance(j.get("products"), list) and t > newest.get(key, (0,))[0]:
            newest[key] = t, j, os.path.dirname(os.path.dirname(os.path.dirname(p)))
    # "starcraft_ii" before its variations such as "starcraft_ii_gamepass".
    order = [newest[k] for k in sorted(newest, key=len)]
    for _, j, cache in order:
        for k, v in j.get("files", {}).get("default", {}).items():
            h = v.get("hash", "")
            files.setdefault(k, f"{cache}/{h[:2]}/{h[2:4]}/{h}")
        for k, v in j.get("strings", {}).get("default", {}).items():
            texts.setdefault(k, v)
    for _, j, _ in order:
        for product in j["products"]:
            base = product.get("base", {})
            for kind, own in base.get("types", {}).items():
                uid = own.get("uid") or (str(product.get("id")).lower() if kind == base.get("default_product_type") else None)
                both, code = {**base, **own}, own.get("override_product_id")
                if kind == base.get("default_product_type"):
                    code = code or base.get("override_product_id") or product.get("id")
                elif SHARED_CODES.get(code) != uid:
                    code = None
                name = texts.get(own.get("selector_display_name")) or texts.get(both.get("name"))
                art = files.get(both.get("install_background"))
                if uid and name and uid not in out:
                    out[uid] = name, art if art and os.path.exists(art) else None, code
    return out


def newest(pattern):
    return sorted(glob.glob(glob.escape(C) + pattern), key=os.path.basename, reverse=True)


def accounts():
    """{uid: WoW account of its last selection or start}, empty if there is only one account.
    Battle.net keeps the choice itself in an encrypted file, but logs it."""
    last, names = {}, set()
    for p in newest("/users/*/AppData/Local/Battle.net/Logs/battle.net-2*.log"):
        here, uid = {}, None
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    if "GameAccount(WoW:" in line:
                        m = re.search(r"GameAccount\(WoW:(\w+) .*\bname=([^)]+)\)", line)
                        if m:
                            names.add(m[2])
                            if "New selection for" in line:
                                here["wow" if m[1] == "retail" else m[1]] = m[2]
                    elif "LaunchBinary: uid=" in line:
                        uid = re.search(r"uid=(\w+)", line)[1]
                    elif "programId=WoW GAME_ACCOUNT=" in line and uid:
                        here[uid] = re.search(r"GAME_ACCOUNT=(\S+)", line)[1]
        except OSError:
            continue
        last = {**here, **last}
    return last if len(names) > 1 else {}


def updates():
    games, out = {}, {}
    for p in newest("/users/*/AppData/Local/Battle.net/Logs/battle.net-2*.log"):
        # Only what changed is logged, so add it all up. Logs without this are from
        # commands that were sent to Battle.net.
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.search(r"\bInstallState \((\w+)\): (.*)", line)
                if m:
                    games.setdefault(m[1], {}).update(re.findall(r"\b(currentOperation|currentOperationStatus|installed|progress)=([\w.]+)", m[2]))
        if games:
            break
    names = {"New": "available", "Waiting": "waiting", "Queued": "waiting", "Initializing": "waiting", "Running": "running", "Finalizing": "running", "Paused": "paused"}
    for uid, g in games.items():
        if uid not in NOT_GAMES and g.get("installed") == "1" and g.get("currentOperation") == "Update" and g.get("currentOperationStatus") in names:
            out[uid] = {"state": names[g["currentOperationStatus"]], "progress": 0, "seconds": None}
    logs = newest("/ProgramData/Battle.net/Agent/Agent.*/Logs/Agent-2*.log")
    if logs and out:
        with open(logs[0], "rb") as f:   # an answer is 2-3 kB, one or two a second
            f.seek(max(0, os.path.getsize(logs[0]) - 400_000))
            tail = f.read().decode("utf-8", "replace")
        for uid, answer in re.findall(r"Request GET /update/(\w+) *\r?\nResponse 200 [^{\n]*(\{\r?\n.*?^\})", tail, re.S | re.M):
            try:
                a = json.loads(answer)
                if uid in out:
                    out[uid]["progress"] = min(1, max(0, float(a.get("progress") or 0)))
                    out[uid]["seconds"] = int(a.get("estimated_time_in_sec") or 0) or None if out[uid]["state"] == "running" else None
            except (ValueError, TypeError, AttributeError):
                pass
    return out


def main():
    if sys.argv[1:] == ["--updates"]:
        json.dump(updates(), sys.stdout)
        return
    try:
        games = list(installed())
    except (OSError, ValueError) as e:
        sys.exit(f"battlenet-games: no list of installed games: {e}")
    played, known, out = last_played(), catalog() if games else {}, []
    account = accounts() if len(sys.argv) == 1 else {}
    for uid, path, ready in games:
        name, art, code = known.get(uid) or (next((x for x in reversed(path.split("/")) if not re.fullmatch(r"_\w+_", x)), uid), None, None)
        out.append({"uid": uid, "name": name, "art": art, "dir": path, "played": played.get(uid, 0), "ready": ready, "code": code,
                    "account": account.get(uid)})
    if len(sys.argv) > 1:
        print(next((g["code"] or "" for g in out if g["uid"] == sys.argv[1] and g["ready"]), ""))
        return
    out.sort(key=lambda g: (-g["played"], g["name"]))
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
