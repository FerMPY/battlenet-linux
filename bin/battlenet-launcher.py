#!/usr/bin/python3 -I
"""Battle.net Launcher: a window for the scripts in this repo.

Every action runs one of the shell scripts next to this file; nothing about
sessions or Proton is decided here. Settings are written to the same config file.

It has no look of its own: widgets, colors, font and icons come from the user's
theme, and the few painted parts (round button, switches) read the palette each
time they paint, so a theme change shows up at once. Don't add stylesheets or
fixed colors here.
"""
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    from PySide6.QtCore import QEvent, QPointF, QProcess, QRectF, QSize, Qt, QTimer
    from PySide6.QtGui import (
        QColor, QFont, QFontDatabase, QIcon, QImageReader, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF)
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import (
        QAbstractButton, QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout,
        QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QStyle, QTextBrowser, QVBoxLayout, QWidget)
except ImportError as e:
    msg = (f"The launcher window needs PySide6 ({e}). Install python3-pyside6 (Fedora), pyside6 (Arch) or "
           "python3-pyside6.qtwidgets and python3-pyside6.qtnetwork (Debian, Ubuntu).")
    if shutil.which("notify-send"):   # started from a menu there is no terminal to read
        subprocess.run(["notify-send", "-a", "Battle.net", "Battle.net Launcher", msg], check=False)
    sys.exit(msg)

BIN = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("BNL_CONFIG") or
              Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "battlenet-linux/config")
APP_ID = "bnet-launcher"   # must not start with "battlenet", see install.sh
WATCHER = "battlenet-resume-watch.service"
TIMES = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "battlenet-linux/start-times.json"
# What happens after pressing the button, with typical seconds until this PC's own are known.
# The numbers of the steps are those of `battlenet-session.sh status`.
START_STEPS = [("Check game files", 2), ("Get Proton ready", 3), ("Start Battle.net", 3), ("Sign in", 11)]
GAME_STEPS = [("Start {}", 4), ("Load the game", 18)]
GAME_TIMEOUT = 75

WOW = {"_retail_": "World of Warcraft", "_forever_": "WoW: Forever", "_classic_": "WoW Classic",
       "_classic_era_": "WoW Classic Era", "_anniversary_": "WoW Anniversary"}


def game_name(exe):
    parts = re.split(r"[\\/]", exe)
    if "World of Warcraft" in parts:
        return next((WOW.get(p, "World of Warcraft (test)") for p in parts if re.fullmatch(r"_\w+_", p)), "World of Warcraft")
    return "StarCraft II" if parts[-1].startswith("SC2") else parts[-1].removesuffix(".exe")


def read_setting(name):
    """Default value in a `NAME="${NAME:-value}"` (or plain NAME=value) config line."""
    try:
        text = CONFIG.read_text()
    except OSError:
        return None
    m = re.search(rf'^{name}="\$\{{{name}:-([^}}]*)\}}"', text, re.M) or re.search(rf'^{name}="?([^"#\s]*)"?', text, re.M)
    return m.group(1) if m else None


def write_setting(name, value):
    text = CONFIG.read_text() if CONFIG.exists() else ""
    line = f'{name}="${{{name}:-{value}}}"'
    # Keep a trailing comment.
    new, n = re.subn(rf'^{name}=(?:"[^"\n]*"|[^\s#]*)', lambda _: line, text, count=1, flags=re.M)
    if not n:
        new = text + ("" if not text or text.endswith("\n") else "\n") + line + "\n"
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(new)


def fields(text):
    out = {"change": []}
    for l in text.splitlines():
        k, sep, v = l.partition("=")
        if sep and k == "change":
            out["change"].append(v)
        elif sep:
            out[k] = v
    return out


# --- theme ------------------------------------------------------------------------
Role = QPalette.ColorRole


def mix(a, b, t):
    """t of color a over color b."""
    return QColor.fromRgbF(*(x * t + y * (1 - t) for x, y in zip(a.getRgbF()[:3], b.getRgbF()[:3])))


def luminance(c):
    r, g, b = (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c.getRgbF()[:3])
    return .2126 * r + .7152 * g + .0722 * b


def readable_on(c, pal):
    """What to draw on color c: a color of the theme if it is legible there, else black or white.
    A theme's own text color for its accent isn't always legible."""
    def contrast(x):
        a, b = sorted((luminance(x), luminance(c)))
        return (b + .05) / (a + .05)
    best = max((pal.color(QPalette.ColorGroup.Active, r) for r in (Role.Window, Role.WindowText, Role.Base)), key=contrast)
    return best if contrast(best) >= 4.5 else max((QColor("black"), QColor("white")), key=contrast)


def is_kde():
    return "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")


def negative(pal):
    """The theme's color for errors: KDE's own, otherwise a red that suits the background."""
    if is_kde():
        try:
            text = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kdeglobals").read_text()
            m = re.search(r"^\[Colors:Window\]$[^\[]*?^ForegroundNegative=(\d+), *(\d+), *(\d+)", text, re.M | re.S)
            if m:
                return QColor(*map(int, m.groups()))
        except OSError:
            pass
    return QColor("#ff938c" if luminance(pal.color(Role.Window)) < .18 else "#b3261e")


class Muted(QLabel):
    """Secondary text: the theme's text color, toned down."""
    def __init__(self, text="", **kw):
        super().__init__(text, wordWrap=True, **kw)

    def paintEvent(self, _):
        pal = self.palette()
        p = QPainter(self)
        p.setPen(mix(pal.color(Role.WindowText), pal.color(Role.Window), .74))
        p.drawText(self.contentsRect(), int(self.alignment()) | int(Qt.TextFlag.TextWordWrap), self.text())


class Themed(QAbstractButton):
    """Base for the painted controls: hover, focus and accent from the palette."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.keyboard = False
        self.back = Role.Window   # what it is painted on

    def focusInEvent(self, e):
        self.keyboard = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)

    def colors(self):
        # The active colors even when disabled: the ring still has to be seen while a game runs.
        bg, fg, acc = (self.palette().color(QPalette.ColorGroup.Active, r) for r in (self.back, Role.WindowText, Role.Accent))
        if self.isEnabled() and self.underMouse():
            acc = mix(fg, acc, .14)
        return bg, fg, acc

    def painter(self):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        return p


class Switch(Themed):
    def __init__(self, name, **kw):
        super().__init__(checkable=True, accessibleName=name, **kw)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        h = round(self.fontMetrics().height() * 1.25)
        return QSize(round(h * 1.85) + 6, h + 6)

    def paintEvent(self, _):
        bg, fg, acc = self.colors()
        p, r = self.painter(), QRectF(self.rect()).adjusted(3, 3, -3, -3)
        if not self.isEnabled():
            p.setOpacity(.45)
        if self.hasFocus() and self.keyboard:
            p.setPen(QPen(fg, 1.5))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), r.height() / 2 + 2, r.height() / 2 + 2)
        on, rad = self.isChecked(), r.height() / 2
        # Off is an outline, on is filled: the two differ without relying on color.
        p.setPen(Qt.PenStyle.NoPen if on else QPen(mix(fg, bg, .55), 1.5))
        p.setBrush(acc if on else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r if on else r.adjusted(.75, .75, -.75, -.75), rad, rad)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(readable_on(acc, self.palette()) if on else mix(fg, bg, .7))
        k = rad * (.66 if on else .52)
        p.drawEllipse(QPointF(r.right() - rad if on else r.left() + rad, r.center().y()), k, k)


class Orb(Themed):
    """The round main button. Its ring shows what is going on: it fills up while something
    is under way, with the seconds or percent inside, and is whole while Battle.net is open."""
    IDLE, BUSY, RUNNING, RESTART, OFF = range(5)

    def __init__(self):
        super().__init__(accessibleName="Open Battle.net")
        self.mode, self.progress, self.label, self.angle = self.OFF, None, "", -48.0
        self.back = Role.Base
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.spin = QTimer(self, interval=33)
        self.spin.timeout.connect(self.step)

    def sizeHint(self):
        d = self.fontMetrics().height() * 10
        return QSize(d, d)

    def set(self, mode, progress=None, label=""):
        self.mode, self.progress, self.label = mode, progress, label
        on = mode in (self.IDLE, self.RESTART)
        if self.window().focusWidget() is self and not on:
            self.clearFocus()   # else Qt moves it to some other button
        self.setEnabled(on)
        if on and not self.window().focusWidget():
            self.setFocus()
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.isEnabled() else Qt.CursorShape.ArrowCursor)
        # Animation duration 0 is how desktops say "no animations".
        moving = mode == self.BUSY and progress is None and \
            self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self) > 0
        if moving != self.spin.isActive():
            self.spin.start() if moving else self.spin.stop()
        self.update()

    def step(self):
        self.angle = (self.angle + 4) % 360
        if self.isVisible():
            self.update()

    def hitButton(self, pos):
        c = QPointF(self.rect().center())
        return math.hypot(pos.x() - c.x(), pos.y() - c.y()) <= self.width() / 2

    def paintEvent(self, _):
        bg, fg, acc = self.colors()
        p, u = self.painter(), self.width() / 100   # drawn on a 100 x 100 grid
        p.translate(QRectF(self.rect()).center())
        p.scale(u, u)
        busy, running = self.mode == self.BUSY, self.mode == self.RUNNING
        # orbit
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(acc if running else mix(acc, bg, .3), 2.5))
        p.drawEllipse(QPointF(0, 0), 45, 45)
        if self.progress is not None:
            p.setPen(QPen(acc, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(-45, -45, 90, 90), 90 * 16, round(-360 * 16 * self.progress))
        elif self.mode != self.OFF:
            a = math.radians(self.angle if busy else -48)
            p.setPen(QPen(bg, 2.5))
            p.setBrush(acc)
            p.drawEllipse(QPointF(45 * math.cos(a), 45 * math.sin(a)), 5.5, 5.5)
        # disk
        r = 32 if self.isDown() else 34
        fill = acc if self.isEnabled() else mix(acc if running else fg, bg, .16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawEllipse(QPointF(0, 0), r, r)
        if self.hasFocus() and self.keyboard:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(fg, 1.5))
            p.drawEllipse(QPointF(0, 0), 38, 38)
        # sign
        ink = readable_on(acc, self.palette()) if self.isEnabled() else (acc if running else mix(fg, bg, .5))
        pen = QPen(ink, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if self.label:
            f = QFont(self.font())
            f.setPixelSize(17)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.setPen(fg)
            p.drawText(QRectF(-34, -34, 68, 68), Qt.AlignmentFlag.AlignCenter, self.label)
        elif running:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.drawPolyline(QPolygonF([QPointF(-13, 1), QPointF(-4, 10), QPointF(14, -10)]))
        elif self.mode == self.RESTART:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.drawArc(QRectF(-14, -14, 28, 28), 20 * 16, 290 * 16)
            p.drawPolyline(QPolygonF([QPointF(14, -13.5), QPointF(13.2, -4.8), QPointF(4.6, -5.6)]))
        elif not busy:
            p.setBrush(ink)
            p.setPen(QPen(ink, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolygon(QPolygonF([QPointF(-8, -13), QPointF(-8, 13), QPointF(14, 0)]))


class StepMark(QWidget):
    """Done: a check on the accent color. Now: a turning arc. Still to come: an empty ring."""
    TODO, NOW, DONE = range(3)

    def __init__(self):
        super().__init__()
        self.state, self.angle = self.TODO, 0
        d = round(self.fontMetrics().height() * 1.5)
        self.setFixedSize(d, d)

    def paintEvent(self, _):
        pal = self.palette()
        bg, fg, acc = (pal.color(QPalette.ColorGroup.Active, r) for r in (Role.Window, Role.WindowText, Role.Accent))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(QRectF(self.rect()).center())
        p.scale(self.width() / 24, self.width() / 24)
        cap, join = Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
        if self.state == self.DONE:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(acc)
            p.drawEllipse(QPointF(0, 0), 11, 11)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(readable_on(acc, pal), 2.4, Qt.PenStyle.SolidLine, cap, join))
            p.drawPolyline(QPolygonF([QPointF(-4.5, .5), QPointF(-1.3, 3.7), QPointF(5, -3.5)]))
            return
        p.setPen(QPen(mix(fg, bg, .28), 2.2))
        p.drawEllipse(QPointF(0, 0), 9.8, 9.8)
        if self.state == self.NOW:
            p.setPen(QPen(acc, 2.8, Qt.PenStyle.SolidLine, cap))
            p.drawArc(QRectF(-9.8, -9.8, 19.6, 19.6), round(-self.angle * 16), 100 * 16)


class Steps(QWidget):
    """Takes the place of the settings while something is under way, and lists it step by step."""
    def __init__(self):
        super().__init__()
        self.title = QLabel(wordWrap=True)
        self.list = QVBoxLayout()
        self.list.setSpacing(18)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        box.addWidget(self.title)
        box.addSpacing(22)
        box.addLayout(self.list)
        box.addStretch()
        self.rows, self.now = [], -1
        self.spin = QTimer(self, interval=33)
        self.spin.timeout.connect(self.step)

    def begin(self, names, title=""):
        self.title.setText(title)
        self.names = list(names)
        while len(self.rows) < len(names):
            mark, name, took = StepMark(), QLabel(wordWrap=True), QLabel()
            line = QHBoxLayout()
            line.setSpacing(14)
            line.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(name, 1)
            line.addWidget(took)
            self.list.addLayout(line)
            self.rows.append((mark, name, took))
        for i, (mark, name, took) in enumerate(self.rows):
            for w in (mark, name, took):
                w.setVisible(i < len(names))
            took.setText("")
        self.started = time.monotonic()
        self.times, self.now = [0.0] * len(names), -1
        self.go(0)
        if self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self) > 0:
            self.spin.start()

    def go(self, now):
        """Step number `now` is under way; len(names) = all done."""
        if now == self.now:
            return
        t = time.monotonic()
        if 0 <= self.now < len(self.names):
            self.times[self.now] += t - self.entered
        self.entered, self.now = t, now
        for i, (mark, name, took) in enumerate(self.rows[:len(self.names)]):
            mark.state = mark.DONE if i < now else mark.NOW if i == now else mark.TODO
            name.setText(self.names[i])
            f = QFont(QApplication.font())
            f.setWeight(QFont.Weight.DemiBold if i == now else QFont.Weight.Normal)
            name.setFont(f)
            took.setText(f"{max(1, round(self.times[i]))} s" if i < now else "")
            for w in (name, took):
                w.setEnabled(i <= now)   # the theme's own look for "not yet"
            mark.update()
        if now >= len(self.names):
            self.spin.stop()

    def elapsed(self):
        return time.monotonic() - self.started

    def step(self):
        if 0 <= self.now < len(self.names) and self.isVisible():
            mark = self.rows[self.now][0]
            mark.angle = (mark.angle + 9) % 360
            mark.update()


class ThemeIcon(QWidget):
    """An icon of the user's icon theme, looked up again whenever it paints. Symbolic
    ones are tinted like the text, since only some desktops recolor them."""
    def __init__(self, *names):
        super().__init__()
        self.names = [f"{n}-symbolic" for n in names] + list(names)
        d = round(self.fontMetrics().height() * 1.35)
        self.setFixedSize(d, d)

    def paintEvent(self, _):
        name = next((n for n in self.names if QIcon.hasThemeIcon(n)), None)
        if not name:
            return
        dpr, pal = self.devicePixelRatioF(), self.palette()
        pm = QPixmap(self.size() * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        QIcon.fromTheme(name).paint(p, self.rect())
        if name.endswith("-symbolic"):
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            p.fillRect(self.rect(), mix(pal.color(Role.WindowText), pal.color(Role.Window), .8))
        p.end()
        QPainter(self).drawPixmap(0, 0, pm)


class Row(QWidget):
    """Icon, title, one line of explanation, and controls on the right."""
    def __init__(self, icons, title, sub, *controls):
        super().__init__()
        self.title, self.sub = QLabel(title), Muted(sub)
        self.text = text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(self.title)
        text.addWidget(self.sub)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(14)
        line.addWidget(ThemeIcon(*icons), 0, Qt.AlignmentFlag.AlignTop)
        line.addLayout(text, 1)
        self.toggle = next((c for c in controls if isinstance(c, Switch)), None)
        for c in controls:
            line.addWidget(c, 0, Qt.AlignmentFlag.AlignVCenter)

    def mouseReleaseEvent(self, e):   # the whole row works, not just the small switch
        if self.toggle and self.toggle.isEnabled() and self.rect().contains(e.position().toPoint()):
            self.toggle.click()


class GameCard(Themed):
    """Poster and name of a game. One is always chosen; the round button plays it."""
    def __init__(self, game):
        super().__init__(checkable=True, accessibleName=game["name"], toolTip=game["name"])
        self.game, self.cache, self.update_info = game, None, None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        h = self.fontMetrics().height()
        return QSize(h * 7 + 8, round(h * 7 * 1.4) + 8 + round(h * 2.2))   # two lines of text

    def poster(self, size):
        """Scaled once per size and screen; the top part, which has the logo."""
        dpr = self.devicePixelRatioF()
        if not self.cache or self.cache[0] != (size, dpr):
            pm = QPixmap()
            if self.game.get("art"):
                img = QImageReader(self.game["art"]).read()
                if not img.isNull():
                    img = img.copy(0, 0, img.width(), min(img.height(), round(img.width() * size.height() / size.width())))
                    pm = QPixmap.fromImage(img.scaled(size * dpr, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                      Qt.TransformationMode.SmoothTransformation))
                    pm.setDevicePixelRatio(dpr)
            self.cache = (size, dpr), pm
        return self.cache[1]

    def paintEvent(self, _):
        bg, fg, acc = self.colors()
        p, h = self.painter(), self.fontMetrics().height()
        r = QRectF(4, 4, self.width() - 8, round(h * 7 * 1.4))
        shape = QPainterPath()
        shape.addRoundedRect(r, 7, 7)
        pm = self.poster(r.size().toSize())
        p.save()
        p.setClipPath(shape)
        p.fillRect(r, mix(fg, bg, .12))
        if not pm.isNull():
            p.drawPixmap(r.topLeft(), pm)
        else:
            f = QFont(self.font())
            f.setPointSizeF(f.pointSizeF() * 1.3)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.setPen(fg)
            p.drawText(r.adjusted(8, 8, -8, -8), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.game["name"])
        p.setFont(self.font())
        u = self.update_info or (None if self.game["ready"] else {"state": "available", "progress": 0})
        if u:
            tag, part = QRectF(r.left(), r.bottom() - h * 1.5, r.width(), h * 1.5), int(u["progress"] * 100)
            text = ("Needs an update" if u["state"] == "available" else "Finishing update" if part > 98 else
                    f"Updating {part}%" if u["state"] == "running" else
                    f"Paused at {part}%" if u["state"] == "paused" and part else
                    "Update paused" if u["state"] == "paused" else "Update waiting")
            # The tag is the progress bar; each part has the text in a color that shows on it.
            x = tag.left() + tag.width() * (1 if u["state"] == "available" else u["progress"])
            for area, color in ((QRectF(tag.topLeft(), QPointF(x, tag.bottom())), acc),
                                (QRectF(QPointF(x, tag.top()), tag.bottomRight()), mix(fg, bg, .2))):
                p.save()
                p.setClipRect(area, Qt.ClipOperation.IntersectClip)
                p.fillRect(area, color)
                p.setPen(readable_on(color, self.palette()))
                p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)
                p.restore()
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.isChecked() or self.underMouse() or (self.hasFocus() and self.keyboard):
            p.setPen(QPen(acc if self.isChecked() else mix(fg, bg, .55), 3 if self.isChecked() else 2))
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 9, 9)
        p.setPen(fg if self.isChecked() else mix(fg, bg, .74))
        p.drawText(QRectF(0, r.bottom() + 5, self.width(), h * 2.1),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap), self.game["name"])


class Shelf(QScrollArea):
    """The games, in as many columns as fit."""
    def __init__(self):
        super().__init__(widgetResizable=True, frameShape=QFrame.Shape.NoFrame,
                         horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inside = QWidget()
        self.grid = QGridLayout(inside)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(10)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setWidget(inside)
        self.viewport().setAutoFillBackground(False)
        inside.setAutoFillBackground(False)
        self.group, self.cards, self.columns = QButtonGroup(self), [], 0

    def fill(self, games):
        for c in self.cards:
            self.group.removeButton(c)
            c.hide()
            c.deleteLater()
        self.cards, self.columns = [GameCard(g) for g in games], 0
        for c in self.cards:
            self.group.addButton(c)
        self.arrange()

    def arrange(self):
        if self.cards:
            n = max(1, (self.viewport().width() + 10) // (self.cards[0].sizeHint().width() + 10))
            if n != self.columns:
                self.columns = n
                for i, c in enumerate(self.cards):
                    self.grid.addWidget(c, i // n, i % n)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.arrange()

    def room_for(self, columns, rows):
        c = self.cards[0].sizeHint() if self.cards else QSize(0, 0)
        return QSize(columns * (c.width() + 10) - 10, rows * (c.height() + 10) - 10)


class Side(QWidget):
    """Left panel, in the color the theme uses behind lists."""
    def paintEvent(self, _):
        QPainter(self).fillRect(self.rect(), self.palette().color(Role.Base))


class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Battle.net Launcher")
        self.state, self.stopping, self.took, self.failed = {}, False, None, False
        self.before = None       # state at the last check
        self.wanted = None       # uid to play as soon as the state is known (--play)
        self.leave = False       # close this window once that game runs
        self.opening = None      # start_progress() data while Battle.net or a game opens
        self.games, self.game, self.trouble = [], None, ""   # installed; the chosen one; why it didn't start
        self.games_text = None
        self.updates, self.asking_updates = {}, False   # by uid, see battlenet-games.py
        self.proton, self.busy, self.procs = {}, "", set()   # busy: what is being done to GE-Proton
        self.download = None   # 0..1 while GE-Proton downloads

        # --- left: what is going on, and the button
        self.play = Orb()
        self.play.clicked.connect(self.on_play)
        self.status = QLabel("Checking…", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.detail = Muted(alignment=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.account = QPushButton(flat=True, visible=False, toolTip="Choose another account in Battle.net")
        self.account.clicked.connect(self.on_account)
        self.stop = QPushButton("Close Battle.net")
        self.stop.clicked.connect(self.on_stop)
        self.only = QPushButton("Only open Battle.net", visible=False)
        self.only.clicked.connect(lambda: self.show_bnet() if self.state.get("state") in ("client", "game") else self.open(None))
        self.gear = QPushButton("Settings", flat=True, checkable=True, visible=False)
        self.gear.toggled.connect(lambda _: self.refresh())
        self.log = log = QPushButton("View log", flat=True)
        log.clicked.connect(lambda: self.run("battlenet-session.sh", ["log"], self.show_log))
        mid = Qt.AlignmentFlag.AlignHCenter
        side = self.side = Side()
        left = QVBoxLayout(side)
        left.setContentsMargins(22, 26, 22, 14)
        left.setSpacing(8)
        left.addStretch(2)
        left.addWidget(self.play, 0, mid)
        left.addSpacing(10)
        left.addWidget(self.status)
        left.addWidget(self.detail)
        left.addWidget(self.account, 0, mid)
        left.addSpacing(6)
        left.addWidget(self.only, 0, mid)
        left.addWidget(self.stop, 0, mid)
        left.addStretch(3)
        left.addWidget(self.gear, 0, mid)
        left.addWidget(log, 0, mid)

        # --- right: GE-Proton
        self.update_btn = QPushButton("Update", visible=False)
        self.update_btn.clicked.connect(self.on_update)
        self.changes_btn = QPushButton("What's new", visible=False)
        self.changes_btn.clicked.connect(self.show_changes)
        self.back_btn = QPushButton("Roll back", visible=False)
        self.back_btn.clicked.connect(self.on_rollback)
        self.check_btn = QPushButton("Check for updates")
        self.check_btn.clicked.connect(self.check_proton)
        proton = Row(["applications-games", "input-gaming"], "GE-Proton", "Checking…")
        self.pver, self.pinfo = proton.title, proton.sub
        self.close_first = Muted("Close Battle.net to update.", visible=False)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.setContentsMargins(self.pver.fontMetrics().height() * 27 // 20 + 14, 0, 0, 0)
        for b in (self.update_btn, self.changes_btn, self.back_btn, self.check_btn):
            buttons.addWidget(b)
        buttons.addStretch()

        # --- right: settings
        rows = []
        for icons, text, name, on, off, sub in (
                (["display-brightness", "brightness-high", "weather-clear"],
                 "HDR", "PROTON_ENABLE_HDR", "1", "0", "Needs HDR turned on in your display settings"),
                (["speedometer", "power-profile-performance", "utilities-system-monitor"],
                 "Performance overlay", "MANGOHUD", "1", "", "Shows FPS and frame times over the game"),
                (["window-minimize", "view-hidden", "go-down"],
                 "Keep Battle.net hidden", "BNET_MINIMIZED", "1", "0", "Its window stays out of the way when a game starts or ends" if is_kde() else
                 "Its window only shows for a moment when a game starts"),
                (["camera-video", "media-record"],
                 "OBS game capture", "OBS_VKCAPTURE", "1", "", "Lets OBS record the game directly")):
            sw = Switch(text)
            cur = read_setting(name)
            sw.setChecked(cur == on or (cur is None and name in ("PROTON_ENABLE_HDR", "BNET_MINIMIZED")))
            sw.toggled.connect(lambda v, n=name, a=on, b=off: self.save(n, a if v else b))
            rows.append(Row(icons, text, sub, sw))
        self.watch = Switch("Reconnect by itself", enabled=False)
        self.watch.clicked.connect(self.on_watch)
        rows.append(Row(["network-wired", "network-connect"], "Reconnect by itself",
                        "Restarts Battle.net after sleep or a VPN change, never during a game", self.watch))
        self.monitor = QComboBox(accessibleName="Monitor")
        self.monitor.addItem("Automatic", "")
        for scr in QApplication.screens():
            self.monitor.addItem(f"{scr.model() or scr.name()} ({scr.name()})", scr.name())
        cur = read_setting("PROTON_WAYLAND_MONITOR") or ""
        if self.monitor.findData(cur) < 0:
            self.monitor.addItem(f"{cur} (not connected)", cur)
        self.monitor.setCurrentIndex(self.monitor.findData(cur))
        self.monitor.activated.connect(lambda _: self.save("PROTON_WAYLAND_MONITOR", self.monitor.currentData()))
        rows.append(Row(["video-display", "computer"], "Monitor", "Where games open", self.monitor))
        # KDE reports the monitor's HDR brightness to wow-hdr-sync.py; elsewhere it has to be entered.
        if not shutil.which("kscreen-doctor"):
            for text, sub, name in (("WoW brightness in HDR", "Normal white, usually 200 to 300 nits", "WOW_HDR_PAPER_NITS"),
                                    ("WoW peak brightness", "The most your monitor can do in HDR", "WOW_HDR_PEAK_NITS")):
                val = read_setting(name) or ""
                sb = QSpinBox(minimum=0, maximum=10000, singleStep=10, suffix=" nits", specialValueText="Not set",
                              keyboardTracking=False, accessibleName=text)
                sb.setValue(int(val) if val.isdigit() else 0)
                sb.valueChanged.connect(lambda v, n=name: self.save(n, v or ""))
                rows.append(Row(["display-brightness", "brightness-high", "weather-clear"], text, sub, sb))
        self.saved = Muted("Changes apply the next time Battle.net starts.")

        settings = QWidget()
        right = QVBoxLayout(settings)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(16)
        top = QVBoxLayout()
        top.setSpacing(10)
        top.addWidget(proton)
        proton.text.addWidget(self.close_first)
        top.addLayout(buttons)
        right.addLayout(top)
        right.addSpacing(10)
        for r in rows:
            right.addWidget(r)
        right.addStretch()
        right.addWidget(self.saved)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(side)
        self.steps = Steps()
        self.pages = QStackedWidget()
        self.pages.addWidget(settings)
        self.pages.addWidget(self.steps)
        self.shelf = Shelf()
        self.pages.addWidget(self.shelf)
        frame = QVBoxLayout()
        frame.setContentsMargins(28, 24, 28, 18)
        frame.addWidget(self.pages)
        root.addLayout(frame, 1)
        self.clock = QTimer(self, interval=200)   # seconds and ring while something is under way
        self.clock.timeout.connect(self.tick)
        side.setFixedWidth(self.fontMetrics().height() * 15)
        self.setMinimumWidth(self.fontMetrics().height() * 40)
        self.apply_theme()
        # Not on the play button: a key meant for another window, typed while this one opens, would start a game.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setFocus()

        self.timer = QTimer(self, interval=3000)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.poll()
        # Wait for the games (0.3 s) so that the window opens with them and at the right size.
        try:
            r = subprocess.run([BIN / "battlenet-session.sh", "games"], capture_output=True, text=True, timeout=5)
            self.on_games(r.returncode, r.stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.check_proton()
        self.exec("systemctl", ["--user", "is-enabled", WATCHER], self.watch_state)

    # --- helpers ------------------------------------------------------------
    def exec(self, program, args, done, output=None):
        """Run a command; done(exit_code, text) when it ends, output(text) as it prints."""
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        buf = []

        def read():
            t = bytes(p.readAllStandardOutput()).decode("utf-8", "replace")
            buf.append(t)
            if output:
                output(t)

        def end(code):
            if p in self.procs:
                self.procs.discard(p)
                read()
                done(code, "".join(buf))
                p.deleteLater()

        p.readyReadStandardOutput.connect(read)
        p.finished.connect(lambda code, st: end(code if st == QProcess.ExitStatus.NormalExit else 1))
        p.errorOccurred.connect(lambda e: end(127) if e == QProcess.ProcessError.FailedToStart else None)
        self.procs.add(p)
        p.start(program, args)

    def run(self, script, args, done, output=None):
        self.exec(str(BIN / script), args, done, output)

    def apply_theme(self):
        """Sizes and colors that Qt doesn't carry over from the theme by itself."""
        f = QFont(QApplication.font())
        f.setPointSizeF(f.pointSizeF() * 1.6)
        f.setWeight(QFont.Weight.DemiBold)
        self.status.setFont(f)
        self.steps.title.setFont(f)
        f = QFont(QApplication.font())
        f.setWeight(QFont.Weight.DemiBold)
        self.pver.setFont(f)
        # Outside KDE, Qt may not know the desktop's accent color; the portal does.
        if not is_kde() and shutil.which("gdbus"):
            self.exec("gdbus", ["call", "--session", "--timeout", "3", "--dest", "org.freedesktop.portal.Desktop",
                                "--object-path", "/org/freedesktop/portal/desktop", "--method",
                                "org.freedesktop.portal.Settings.ReadOne", "org.freedesktop.appearance", "accent-color"],
                      self.on_accent)

    def on_accent(self, code, text):
        rgb = [float(x) for x in re.findall(r"-?\d+\.\d+(?:e-?\d+)?", text)]
        if code or len(rgb) != 3 or not all(0 <= x <= 1 for x in rgb):
            return   # not supported, or no accent chosen
        c = QColor.fromRgbF(*rgb)
        if c.rgb() != QApplication.palette().color(Role.Accent).rgb():
            pal = QPalette()   # only these roles; the rest keeps following the theme
            pal.setColor(Role.Accent, c)
            pal.setColor(Role.Highlight, c)
            pal.setColor(Role.HighlightedText, readable_on(c, QApplication.palette()))
            QApplication.setPalette(pal)

    def fit(self):
        """Grow with the text: a window's minimum size ignores wrapped lines."""
        self.layout().activate()
        self.setMinimumHeight(max(self.layout().totalHeightForWidth(self.width()), self.layout().totalMinimumSize().height()))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange:
            # Behind a game this window should cost nothing noticeable.
            self.timer.setInterval(self.pace())
            if self.isActiveWindow():
                self.poll()
                self.load_games()
                self.apply_theme()
        elif e.type() in (QEvent.Type.ApplicationFontChange, QEvent.Type.ThemeChange, QEvent.Type.StyleChange):
            QTimer.singleShot(0, self.apply_theme)
        elif e.type() == QEvent.Type.PaletteChange:
            QTimer.singleShot(0, self.refresh)   # the error color
        super().changeEvent(e)

    def closeEvent(self, e):
        if self.busy:
            QMessageBox.information(self, "GE-Proton", "GE-Proton is being changed. Please wait until it is done.")
            e.ignore()

    def ask(self, title, text, yes):
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        ok = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton(QMessageBox.StandardButton.Cancel))
        box.exec()
        return box.clickedButton() is ok

    # --- session --------------------------------------------------------------
    def poll(self):
        if not getattr(self, "polling", False):
            self.polling = True
            self.run("battlenet-session.sh", ["status"], self.on_status)

    def load_games(self):
        self.run("battlenet-session.sh", ["games"], self.on_games)

    def on_games(self, code, text):
        if code or text == self.games_text:
            return   # without a list the window works as before: it opens Battle.net
        try:
            games = json.loads(text)
        except ValueError:
            return
        first, self.games_text, self.games = self.games_text is None, text, games
        if not self.opening and self.state.get("state") == "client":
            self.trouble = ""   # what it asked for is done: played, updated or another account
        chosen = self.game and self.game["uid"]
        self.shelf.fill(games)
        for c in self.shelf.cards:
            c.clicked.connect(lambda _=False, g=c.game: self.choose(g))
            c.installEventFilter(self)   # double click and Enter
        self.game = next((g for g in games if g["uid"] == chosen), games[0] if games else None)
        for c in self.shelf.cards:
            c.setChecked(c.game is self.game)
        self.show_updates()
        if first and games:
            # Up to 2 rows of 4 without scrolling.
            room = self.shelf.room_for(min(4, max(3, len(games))), 2 if len(games) > 4 else 1)
            self.resize(max(self.width(), self.side.width() + room.width() + 60), max(self.height(), room.height() + 46))
        self.refresh()

    def load_updates(self):
        if not self.asking_updates:
            self.asking_updates = True
            self.run("battlenet-session.sh", ["updates"], self.on_updates)

    def on_updates(self, code, text):
        self.asking_updates = False
        try:
            new = json.loads(text) if code == 0 and self.state.get("state") in ("client", "game") else {}
        except ValueError:
            new = {}
        if new == self.updates:
            return
        ended, self.updates = set(self.updates) - set(new), new
        if self.game and new.get(self.game["uid"], {}).get("state", "available") != "available":
            self.trouble = ""   # "needs an update first": it is under way
        self.show_updates()
        if ended:
            self.load_games()   # it can be played now
        self.refresh()

    def show_updates(self):
        for c in self.shelf.cards:
            u = self.updates.get(c.game["uid"])
            if u != c.update_info:
                c.update_info = u
                c.update()

    def update_text(self, u):
        part = int(u["progress"] * 100)
        if part > 98:
            return "Its update is almost done."
        if u["state"] == "running":
            left = u["seconds"]
            return f"Updating: {part}%" + (f", about {max(1, round(left / 60))} min left." if left else ".")
        return ("Its update is paused" + (f" at {part}%." if part else ".") if u["state"] == "paused" else
                "Its update is waiting to start.")

    def choose(self, game):
        self.game, self.trouble = game, ""
        self.refresh()

    def eventFilter(self, w, e):
        if isinstance(w, GameCard) and (e.type() == QEvent.Type.MouseButtonDblClick or (
                e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter))):
            w.click()
            if self.play.isEnabled():
                self.on_play()
            return True
        return super().eventFilter(w, e)

    def running_name(self):
        """Name of the game that runs."""
        exe = self.state.get("game", "").replace("\\", "/").lower()
        here = [g for g in self.games if exe.startswith(g["dir"].lower() + "/")]
        return max(here, key=lambda g: len(g["dir"]))["name"] if here else game_name(self.state.get("game", ""))

    def hint(self, otherwise):
        """What the button does with the chosen game, or its update."""
        u = self.updates.get(self.game["uid"])
        if u and u["state"] != "available":
            return self.update_text(u) + (" You can already play; that pauses it." if self.game["ready"] and u["state"] == "running" else "")
        return ("Battle.net has to update it first." if not self.game["ready"] else
                otherwise if self.game["code"] else "The button selects it in Battle.net. Press Play there.")

    def pace(self):
        """Milliseconds between status checks."""
        return 500 if self.opening else 3000 if self.isActiveWindow() else 20000

    def on_status(self, code, text):
        self.polling = False
        self.state = fields(text) if code == 0 else {}
        st = self.state.get("state")
        if st == "starting" and not self.stopping:   # also when it was started from elsewhere
            if not self.opening or not self.opening["cold"]:   # the latter: an old session is replaced
                self.begin_opening(self.opening and self.opening["game"])
            self.opening["seen"], self.opening["gone"] = True, None
            self.steps.go(max(self.steps.now, int(self.state.get("step", 1)) - 1))
        elif self.opening:
            if st == "game" and self.state.get("loading") == "1" and self.opening["game"]:
                self.opening["gone"], self.opening["ran"] = None, True
                self.steps.go(len(self.steps.names) - 1)
            elif st == "game" or (st == "client" and not self.opening["game"]):
                self.end_opening()
            elif st == "client" and self.opening["ran"]:
                self.trouble = f"{self.opening['game']} closed while it was loading."
                self.opening = None
            elif st == "client":
                self.opening["gone"] = None
                start = len(self.steps.names) - len(GAME_STEPS)
                if self.steps.now < start:
                    self.steps.go(start)
                elif time.monotonic() - self.steps.entered > GAME_TIMEOUT:
                    self.trouble = f"{self.opening['game']} didn't start. Look in the Battle.net window: it may be asking something."
                    self.show_bnet()
                    self.opening = None
            else:
                # Nothing to see for a moment is normal, right after the click and where one
                # program hands over to the next; only longer than that is a failure.
                now = time.monotonic()
                self.opening["gone"] = self.opening["gone"] or now
                if now - self.opening["gone"] > 5:
                    self.opening, self.failed = None, True
        if st in ("client", "game"):
            self.load_updates()
        elif self.updates:
            self.updates = {}
            self.show_updates()
        if st != self.before:
            if "game" in (st, self.before):
                self.load_games()   # last played, WoW account
            self.before = st
        if st == "game":   # show the one that runs as chosen
            self.trouble = ""
            for c in self.shelf.cards:
                if c.game["name"] == self.running_name():
                    c.setChecked(True)
                    self.game = c.game
        self.timer.setInterval(self.pace())
        self.refresh()
        if st == "game":
            self.wanted = None
            if self.leave and not self.opening:
                self.close()
        elif self.wanted and st in ("stopped", "client", "dead"):
            self.play_now(self.wanted)

    def play_now(self, uid):
        """Press the button for this game, for a shortcut that starts it directly."""
        self.wanted = None
        card = next((c for c in self.shelf.cards if c.game["uid"] == uid), None)
        if not card:
            self.leave = False
            QMessageBox.warning(self, "Battle.net", "The game of this shortcut isn't installed.")
        elif not self.opening and not self.busy and not self.stopping:
            card.setChecked(True)
            self.choose(card.game)
            self.on_play()
            return
        self.refresh()

    def begin_opening(self, game=None, cold=True):
        """game: name of the one to wait for. cold: Battle.net isn't open yet."""
        try:
            known = [float(x) for x in json.loads(TIMES.read_text())]
        except (OSError, ValueError, TypeError):
            known = []
        expect = [t for _, t in START_STEPS + GAME_STEPS]
        expect[:len(known)] = known[:len(expect)]   # without the game's steps if only Battle.net was opened so far
        self.opening = {"seen": not cold, "gone": None, "game": game, "cold": cold, "then": "", "ran": False, "usual": expect,
                        "expect": expect[0 if cold else len(START_STEPS):None if game else len(START_STEPS)]}
        self.took, self.failed, self.trouble = None, False, ""
        self.gear.setChecked(False)
        self.steps.begin([n for n, _ in START_STEPS] * cold + [n.format(game) for n, _ in GAME_STEPS if game])
        self.clock.start()
        self.timer.setInterval(self.pace())

    def end_opening(self):
        complete, usual = self.opening["seen"] and self.opening["cold"], self.opening["usual"]
        self.steps.go(len(self.steps.names))
        self.trouble = self.opening["then"]
        self.took, self.opening = round(self.steps.elapsed()), None
        if complete and self.steps.times[0] and self.steps.times[1]:
            try:
                TIMES.parent.mkdir(parents=True, exist_ok=True)
                TIMES.write_text(json.dumps([round(t, 1) or u for t, u in zip(self.steps.times, usual)] + usual[len(self.steps.times):]))
            except OSError:
                pass   # only the estimate gets worse

    def start_progress(self):
        """(0..1, seconds left) from how long each step usually takes."""
        expect, now = self.opening["expect"], min(self.steps.now, len(self.opening["expect"]) - 1)
        inside = min(time.monotonic() - self.steps.entered, expect[now] * .95)
        left = sum(expect[now:]) - inside
        return 1 - left / max(sum(expect), 1), left

    def tick(self):
        if not self.opening and not self.busy:
            self.clock.stop()
            return
        self.show_progress()

    def show_progress(self):
        secs = f"{int(self.steps.elapsed())} s"
        if self.opening:
            part, left = self.start_progress()
            self.play.set(Orb.BUSY, part, secs)
            late = time.monotonic() - self.steps.entered > self.opening["expect"][min(self.steps.now, len(self.opening["expect"]) - 1)] * 1.5 + 5
            self.steps.title.setText("This is taking longer than usual" if late else
                                    "Almost there" if left < 3 else f"About {5 * math.ceil(left / 5)} seconds left")
        elif self.busy:
            if self.download is None:
                self.play.set(Orb.BUSY, None, secs)
            else:
                self.play.set(Orb.BUSY, self.download, f"{round(self.download * 100)}%")

    def refresh(self):
        st, stale = self.state.get("state"), self.state.get("stale") == "1"
        name, mode, bad = "Open Battle.net", Orb.BUSY, False
        if self.busy:
            title, detail = self.busy, "You can play again when this is done."
        elif self.stopping:
            title, detail = "Closing…", ""
        elif self.opening:
            title, detail = self.opening["game"] or "Opening Battle.net", "Starting" if self.opening["game"] else ""
        elif st in ("client", "game") and stale:
            title, mode, bad, name = "Connection lost", Orb.RESTART, True, "Restart Battle.net"
            detail = "Your network changed. Press the button to restart Battle.net."
        elif st == "game":
            title, detail, mode = self.running_name(), "Loading" if self.state.get("loading") == "1" else "Now playing", Orb.RUNNING
            if self.game and self.game["name"] == title and self.game.get("account"):
                detail += f"\nWoW account: {self.game['account']}"
            waits = [g["name"] for g in self.games if self.updates.get(g["uid"], {}).get("state") == "paused" and g["name"] != title]
            if waits:
                detail += f"\n\nUpdating {' and '.join(waits)} goes on when you stop playing."
        elif st == "client" and self.trouble:
            title, detail, mode = "Battle.net is open", self.trouble, Orb.IDLE if self.game else Orb.RUNNING
        elif st == "client" and self.game:
            title, mode, name = self.game["name"], Orb.IDLE, f"Play {self.game['name']}"
            detail = self.hint("Battle.net is open.")
        elif st == "client":
            title, detail, mode = "Battle.net is open", "Pick a game in its window to play.", Orb.RUNNING
            if self.took:
                detail = f"It opened in {self.took} seconds. " + detail
        elif st == "dead":
            title, mode, name = "Not responding", Orb.RESTART, "Restart Battle.net"
            detail = "An old session is stuck. Press the button to clean it up and start again."
        elif st == "missing":
            title, mode, bad = "Battle.net isn't installed", Orb.OFF, True
            detail = "Install it first: see \"Prefix setup\" in the README. If it is in another folder, set WINEPREFIX in the config file."
        elif st == "stopped" and self.failed:
            title, mode, bad = "Battle.net didn't open", Orb.RESTART, True
            detail = "Press the button to try again, or see the log for the reason."
        elif st == "stopped" and self.game:
            title, mode, name = self.game["name"], Orb.IDLE, f"Play {self.game['name']}"
            detail = self.hint("Opens Battle.net, then the game.")
        elif st == "stopped":
            title, detail, mode = "Ready to play", "Press the button to open Battle.net.", Orb.IDLE
        else:
            title, detail, mode, bad = "Status unknown", "The session check failed. See the log.", Orb.IDLE, True
        self.status.setText(title)
        want = negative(self.palette()) if bad else self.palette().color(Role.WindowText)
        if self.status.palette().color(Role.WindowText) != want:
            pal = QPalette()
            if bad:
                pal.setColor(Role.WindowText, want)
            self.status.setPalette(pal)
        self.detail.setText(detail)
        self.play.setAccessibleName(name)
        self.play.setToolTip(name if mode in (Orb.IDLE, Orb.RESTART) else "")
        page = 1 if self.opening or self.busy else 2 if self.games and not self.gear.isChecked() else 0
        if page != self.pages.currentIndex():
            if self.focusWidget() and self.pages.isAncestorOf(self.focusWidget()):
                self.focusWidget().clearFocus()   # else Qt moves it to some other button
            self.pages.setCurrentIndex(page)
        self.gear.setVisible(bool(self.games) and not self.opening and not self.busy)
        update = "newer" in self.proton and self.wait_days() <= 0
        self.gear.setText("Back to games" if self.gear.isChecked() else "Settings (1 update)" if update else "Settings")
        # Battle.net keeps the account for every game; it can only be changed in its window.
        self.account.setVisible(mode == Orb.IDLE and bool(self.game and self.game.get("account")) and
                                not self.opening and not self.busy and not self.stopping)
        if self.game:
            self.account.setText(f"Account: {self.game.get('account')} (change)")
        self.log.setVisible(bad or bool(self.trouble) or self.pages.currentIndex() != 2)
        self.only.setText("Show Battle.net" if st in ("client", "game") else "Only open Battle.net")
        self.only.setVisible((bool(self.games) and st == "stopped" or st in ("client", "game")) and
                             not self.opening and not self.busy and not self.stopping)
        if self.opening or self.busy:
            self.show_progress()
        else:
            self.play.set(mode)
        # Only what can be used is shown; greyed-out buttons explain nothing.
        self.stop.setText("Cancel" if self.opening else "Close Battle.net")
        self.stop.setVisible(not self.busy and not self.stopping and
                             (st in ("client", "game", "dead") or bool(self.opening)))
        closed = st in ("stopped", "missing")
        self.update_btn.setVisible("newer" in self.proton and closed)
        self.back_btn.setVisible("rollback" in self.proton and closed)
        self.close_first.setVisible("newer" in self.proton and not closed)
        QTimer.singleShot(0, self.fit)

    def on_play(self):
        st = self.state.get("state")
        broken = st == "dead" or st in ("client", "game") and self.state.get("stale") == "1"
        self.open(None if broken else self.game)

    def open(self, game):
        """Open Battle.net and, if given, the game."""
        # Without an update or a start code it can only be selected, so there is nothing to wait for.
        starts, warm = game and game["ready"] and game["code"], self.state.get("state") == "client"
        then = "" if starts or not game else (
            f"Press Play in the Battle.net window to start {game['name']}." if game["ready"] else
            f"{game['name']} needs an update first. Continue in the Battle.net window.")
        if starts or not warm:
            self.begin_opening(game["name"] if starts else None, not warm)
            self.opening["then"] = then
        else:
            self.trouble = then
        if game:
            # On its own, so that the game also comes up if this window is closed meanwhile.
            ok = QProcess.startDetached(str(BIN / "battlenet-session.sh"), ["play", game["uid"]])
            self.on_started(0 if ok else 1, "")
        else:
            self.run("battlenet-session.sh", ["start"], self.on_started)
        self.refresh()

    def on_account(self):
        then = f"Choose the account for {self.game['name']} above the Play button in the Battle.net window. It is kept for the next time."
        if self.state.get("state") == "client":
            self.trouble = then
        else:
            self.begin_opening()
            self.opening["then"] = then
        ok = QProcess.startDetached(str(BIN / "battlenet-session.sh"), ["account", self.game["uid"]])
        self.on_started(0 if ok else 1, "")
        self.refresh()

    def show_bnet(self):
        self.run("battlenet-session.sh", ["show"], lambda code, text: None)

    def on_started(self, code, text):
        if code:
            self.opening = None
            self.refresh()
            QMessageBox.warning(self, "Battle.net", f"Could not start Battle.net.\n\n{text.strip()}")

    def on_stop(self):
        if self.state.get("state") == "game" and not self.ask(
                "Close the game?", f"{self.running_name()} is open and will be closed too.\n\n"
                "Log out in the game first, or recent addon and settings changes are lost.", "Close both"):
            return
        self.stopping, self.opening, self.took, self.trouble = True, None, None, ""
        self.refresh()
        self.run("battlenet-session.sh", ["stop"], self.on_stopped)

    def on_stopped(self, code, text):
        self.stopping = False
        self.poll()

    def show_log(self, code, text):
        d = QDialog(self, windowTitle="Battle.net log")
        d.resize(900, 560)
        view = QPlainTextEdit(text or "Nothing logged yet.", readOnly=True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.finish_dialog(d, view)
        view.verticalScrollBar().setValue(view.verticalScrollBar().maximum())
        d.open()

    def finish_dialog(self, d, view):
        box = QVBoxLayout(d)
        box.addWidget(view)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(d.reject)
        box.addWidget(close)
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    # --- Proton -----------------------------------------------------------------
    def check_proton(self):
        self.check_btn.setEnabled(False)
        self.pinfo.setText("Checking for updates…")
        self.run("battlenet-proton.sh", ["status", "--porcelain"], self.on_proton)

    def on_proton(self, code, text):
        p = self.proton = fields(text)
        self.pver.setText(p.get("current", "Unknown version"))
        newer = "newer" in p
        if code:
            self.pinfo.setText("Couldn't check for updates. Are you online?")
        elif "auto" in p:
            self.pinfo.setText("The newest version is downloaded when Battle.net starts.")
        elif not newer:
            self.pinfo.setText("Up to date.")
        elif self.wait_days() > 0:
            self.pinfo.setText(f"{p['latest']} came out {self.days(int(p['age']))} ago. Recommended in "
                               f"{self.days(self.wait_days())}, once it has proven stable.")
        else:
            self.pinfo.setText(f"{p['latest']} is ready to install.")
        self.update_btn.setText(f"Update to {p.get('latest', '').removeprefix('GE-Proton')}")
        self.changes_btn.setVisible(newer and bool(p["change"]))
        self.back_btn.setText(f"Roll back to {p.get('rollback', '').removeprefix('GE-Proton')}")
        self.check_btn.setVisible(not newer and "auto" not in p)
        self.refresh()

    @staticmethod
    def days(n):
        return "1 day" if n == 1 else f"{n} days"

    def wait_days(self):
        return int(self.proton.get("min_age", 0)) - int(self.proton.get("age", 0))

    def show_changes(self):
        d = QDialog(self, windowTitle="What's new for Blizzard games")
        d.resize(680, 480)
        by = {}
        for c in self.proton["change"]:
            v, _, t = c.partition(": ")
            by.setdefault(v, []).append(t)
        view = QTextBrowser()
        view.setHtml("".join(f"<h3>{html.escape(v)}</h3><ul>" + "".join(f"<li>{html.escape(t)}</li>" for t in ts) + "</ul>"
                             for v, ts in by.items()))
        self.finish_dialog(d, view)
        d.open()

    def on_update(self):
        v, wait = self.proton["latest"], self.wait_days()
        text = "Downloads about 600 MB. Your games and saves aren't touched, and you can roll back."
        if wait > 0:
            text = (f"{v} is only {self.days(int(self.proton['age']))} old. Broken releases are usually replaced "
                    f"within days, so waiting {self.days(wait)} more is safer.\n\n" + text)
        if self.ask(f"Update to {v}?", text, "Update"):
            self.change_proton(["update", v], f"Updating to {v.removeprefix('GE-Proton')}", ["Download", "Verify the download",
                               "Unpack", "Save the current Windows files for a rollback", "Switch to the new version"])

    def on_rollback(self):
        if self.ask(f"Roll back to {self.proton['rollback']}?",
                    "Battle.net's Windows files go back to how they were before the update. "
                    "Your games and saves aren't touched.", "Roll back"):
            self.change_proton(["rollback"], f"Rolling back to {self.proton['rollback'].removeprefix('GE-Proton')}",
                               ["Save the current Windows files", "Put the old ones back"])

    def change_proton(self, args, title, steps):
        self.busy, self.download = title, None
        self.change = args[0]
        self.steps.begin(steps, "Your games and saves aren't touched")
        self.clock.start()
        self.refresh()
        self.run("battlenet-proton.sh", args, self.on_changed, self.on_progress)

    def on_progress(self, text):
        # The script's own messages say where it is.
        words = {"Verifying...": 1, "Unpacking...": 2, "Saving the current": 3, "now uses": 4} if self.change == "update" \
            else {"Saving the current": 0, "Restoring": 1}
        now = max([n for w, n in words.items() if w in text], default=self.steps.now)
        if now > self.steps.now:
            self.steps.go(now)
        pct = re.findall(r"(\d+(?:\.\d+)?)%", text)
        self.download = float(pct[-1]) / 100 if pct and self.steps.now == 0 else None if now else self.download
        self.show_progress()

    def on_changed(self, code, text):
        self.busy, self.download = "", None
        if code:
            err = re.findall(r"^battlenet-proton: (.*)$", text, re.M)
            QMessageBox.warning(self, "GE-Proton", err[-1] if err else text.strip()[-600:])
        self.check_proton()
        self.poll()

    # --- settings -----------------------------------------------------------------
    def save(self, name, value):
        try:
            write_setting(name, value)
        except OSError as e:
            QMessageBox.warning(self, "Settings", f"Could not save the setting.\n\n{e}")
            return
        running = self.state.get("state") in ("client", "game")
        self.saved.setText("Saved. Restart Battle.net to apply it." if running else "Saved. Applies when Battle.net starts.")

    def watch_state(self, code, text):
        self.watch.setChecked(text.strip() == "enabled")
        self.watch.setEnabled(text.strip() in ("enabled", "disabled"))

    def on_watch(self, on):
        self.watch.setEnabled(False)
        self.exec("systemctl", ["--user", "enable" if on else "disable", "--now", WATCHER],
                  lambda c, t: self.exec("systemctl", ["--user", "is-enabled", WATCHER], self.watch_state))


def main():
    app = QApplication(sys.argv)
    args = app.arguments()[1:]
    if args and (len(args) != 2 or args[0] != "--play"):
        sys.exit("usage: battlenet-launcher.py [--play ID]   (see: battlenet-session.sh games)")
    play = args[1] if args else ""
    app.setApplicationName("Battle.net Launcher")
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon(str(BIN.parent / "share/bnet-launcher.svg"))))
    # One window: a second start brings the first to the front.
    sock = QLocalSocket()
    sock.connectToServer(APP_ID)
    if sock.waitForConnected(300):
        sock.write(play.encode() + b"\n")
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return 0
    QLocalServer.removeServer(APP_ID)
    server = QLocalServer()
    server.listen(APP_ID)
    win = Launcher()
    win.wanted, win.leave = play or None, bool(play)

    def front():
        other = server.nextPendingConnection()
        if other.bytesAvailable() or other.waitForReadyRead(500):
            win.wanted = bytes(other.readAll()).decode("utf-8", "replace").strip() or None
            win.poll()
        other.deleteLater()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    server.newConnection.connect(front)
    app.aboutToQuit.connect(win.procs.clear)   # their results have no window to go to
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
