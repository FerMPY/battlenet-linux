#!/usr/bin/python3 -I
"""Strip stale Wine security descriptors (user.wine.sd xattr) from files moved between prefixes.

Wine 11 stores a Windows security descriptor per file in the user.wine.sd xattr and derives the
Unix mode from it. Files copied from another prefix carry that prefix's owner SID; whenever a
Windows program (e.g. the Battle.net Agent during an update check) re-applies attributes on such
a file, Wine recomputes the mode without the owner write bit -> the file becomes 555 and WoW can
no longer overwrite it (SavedVariables, Config.wtf, AddOns.txt...).

Usage: WINEPREFIX=... wine-sd-fix.py [--all-stale] DIR...
       WINEPREFIX=... wine-sd-fix.py --print-sid
  default:     fix only files lacking the owner write bit (chmod u+w, then strip the xattr;
               a 555 file cannot have its xattr removed)
  --all-stale: also strip the xattr from writable files whose owner SID is not this prefix's
"""
import os
import re
import stat
import struct
import sys


def sd_owner_machine(b):
    """Return the two machine sub-authorities (S-1-5-21-A-B-...) of the descriptor's owner SID.

    Layout of the xattr: 1 byte version (1), 1 byte hash type (0), then wineserver's
    struct security_descriptor: u32 control, u32 owner_len, u32 group_len, u32 sacl_len,
    u32 dacl_len, followed by the owner SID (byte 22), group SID, SACL, DACL.
    Unknown layouts -> None (file is left alone)."""
    try:
        if b[0] != 1 or b[1] != 0:
            return None
        owner_len = struct.unpack_from("<I", b, 6)[0]
        if not owner_len:
            return None
        o = 22
        cnt = b[o + 1]
        subs = struct.unpack_from("<%dI" % cnt, b, o + 8)
        if subs == (7,):   # S-1-5-7, nobody: left by an update that stopped with BLZBNTAGT00000846
            return ()
        return tuple(subs[1:3]) if cnt >= 3 and subs[0] == 21 else None
    except Exception:
        return None


def prefix_sid(prefix):
    """Machine part of this prefix's user SID, from the ProfileList keys in system.reg.

    Wine also keeps a legacy S-1-5-21-0-0-0-1000 profile; skip all-zero SIDs. If several
    remain, take the most recently written key."""
    best = None
    pat = re.compile(r"^\[Software\\\\Microsoft\\\\Windows NT\\\\CurrentVersion\\\\ProfileList\\\\"
                     r"S-1-5-21-(\d+)-(\d+)-(\d+)-\d+\]\s*(\d*)")
    with open(os.path.join(prefix, "system.reg"), errors="ignore") as f:
        for line in f:
            m = pat.match(line)
            if not m or m.group(1) == m.group(2) == m.group(3) == "0":
                continue
            ts = int(m.group(4) or 0)
            if best is None or ts >= best[0]:
                best = (ts, (int(m.group(1)), int(m.group(2))))
    return best[1] if best else None


def main():
    args = sys.argv[1:]
    prefix = os.environ.get("WINEPREFIX")
    if not prefix:
        print("WINEPREFIX is not set", file=sys.stderr)
        return 2
    if "--print-sid" in args:
        sid = prefix_sid(prefix)
        print("S-1-5-21-%d-%d-..." % sid if sid else "not found")
        return 0 if sid else 1
    all_stale = "--all-stale" in args
    dirs = [a for a in args if not a.startswith("--")]
    cur = None
    if all_stale:
        cur = prefix_sid(prefix)
        if not cur:
            print("could not determine the prefix SID from system.reg", file=sys.stderr)
            return 1
    fixed = stripped = 0
    for d in dirs:
        for root, dnames, fnames in os.walk(d):
            for n in dnames + fnames:
                p = os.path.join(root, n)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    continue
                ro = not (st.st_mode & stat.S_IWUSR)
                stale = False
                if all_stale and not ro:
                    try:
                        stale = sd_owner_machine(os.getxattr(p, "user.wine.sd")) not in (None, cur)
                    except OSError:
                        pass
                if not (ro or stale):
                    continue
                try:
                    if ro:
                        os.chmod(p, st.st_mode | stat.S_IWUSR)
                        fixed += 1
                    try:
                        os.removexattr(p, "user.wine.sd")
                        stripped += 1
                    except OSError:
                        pass
                except OSError as e:
                    print("fail", p, e, file=sys.stderr)
    print("made writable: %d, xattr stripped: %d" % (fixed, stripped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
