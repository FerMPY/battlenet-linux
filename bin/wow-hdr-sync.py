#!/usr/bin/python3 -I
"""Sync WoW's HDR brightness cvars with KDE's HDR settings for one output.

WoW (Forever 1.60+) auto-detects paper white / peak nits from what Windows
(here: Wine + DXVK/vkd3d-proton) reports for the monitor, which does not match
the brightness KWin actually tone-maps to, so the game renders too dark.
This pins:
  useHDRBrightness 1      / HDRBrightness     = KDE "SDR brightness" (nits)
  useHDRPeakBrightness 1  / HDRPeakBrightness = KDE peak (override if set)
in every Config.wtf given that has HDROutput "1". Keeps CRLF line endings.
Run only while the game is closed (WoW rewrites Config.wtf on exit).

Usage: wow-hdr-sync.py [--output DP-2] Config.wtf [...]
  --output: KDE output name; default = first output with HDR enabled.
Env overrides: WOW_HDR_PAPER_NITS, WOW_HDR_PEAK_NITS (both set -> kscreen-doctor not needed,
which is the route for non-KDE desktops).
"""
import os
import re
import subprocess
import sys


def kde_nits(output=None):
    """(sdr_nits, peak_nits) for `output`, or for the first HDR-enabled output if None."""
    try:
        txt = subprocess.run(["kscreen-doctor", "-o"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    txt = re.sub(r"\x1b\[[0-9;]*m", "", txt)
    for block in re.findall(r"Output: \d+ \S+ .*?(?=\nOutput: |\Z)", txt, re.S):
        name = block.split()[2]
        if output and name != output:
            continue
        if not re.search(r"HDR: enabled", block):
            if output:
                return None, None
            continue
        sdr = re.search(r"SDR brightness: (\d+) nits", block)
        peak = re.search(r"Peak brightness: \d+ nits, overridden with: (\d+) nits", block) or \
            re.search(r"Peak brightness: (\d+) nits", block)
        return (int(sdr.group(1)) if sdr else None, int(peak.group(1)) if peak else None)
    return None, None


def set_cvars(path, values):
    with open(path, "rb") as f:
        data = f.read().decode("utf-8")
    nl = "\r\n" if "\r\n" in data else "\n"
    lines = data.split(nl)
    if lines and lines[-1] == "":
        lines.pop()
    if not any(re.fullmatch(r'SET HDROutput "1"', l) for l in lines):
        return False
    changed = False
    for name, val in values.items():
        new = f'SET {name} "{val}"'
        for i, l in enumerate(lines):
            if re.match(rf"SET {name} ", l, re.I):
                if l != new:
                    lines[i] = new
                    changed = True
                break
        else:
            lines.append(new)
            changed = True
    if changed:
        tmp = path + ".hdrsync.tmp"
        with open(tmp, "wb") as f:
            f.write((nl.join(lines) + nl).encode("utf-8"))
        os.replace(tmp, path)
    return changed


def main(argv):
    output = None
    if len(argv) > 2 and argv[1] == "--output":
        output, argv = argv[2], [argv[0]] + argv[3:]
    env_sdr, env_peak = os.environ.get("WOW_HDR_PAPER_NITS"), os.environ.get("WOW_HDR_PEAK_NITS")
    sdr, peak = (None, None) if (env_sdr and env_peak) else kde_nits(output)
    sdr = int(env_sdr or sdr or 0)
    peak = int(env_peak or peak or 0)
    if not sdr or not peak:
        print(f"HDR not enabled on {output or 'any output'} (or no nits reported); leaving Config.wtf alone")
        return 0
    vals = {"useHDRBrightness": 1, "HDRBrightness": sdr,
            "useHDRPeakBrightness": 1, "HDRPeakBrightness": peak}
    for p in argv[1:]:
        if os.path.isfile(p):
            if set_cvars(p, vals):
                print(f"{p}: HDRBrightness={sdr} HDRPeakBrightness={peak}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
