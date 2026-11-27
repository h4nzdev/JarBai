import sys
import math
import time
import random
import datetime

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QFont, QFontMetricsF, QRadialGradient,
    QLinearGradient, QConicalGradient, QPixmap, QPainterPath,
)
from PySide6.QtWidgets import QApplication, QWidget
from worker import JarbaiWorker

try:
    import psutil
except ImportError:  # falls back to simulated readings
    psutil = None


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def with_alpha(color, alpha):
    c = QColor(color)
    c.setAlpha(int(max(0, min(255, alpha))))
    return c


def tint(color, amount):
    """Blend a colour toward white (amount 0..1)."""
    amount = max(0.0, min(1.0, amount))
    r, g, b, _ = color.getRgbF()
    return QColor.fromRgbF(r + (1 - r) * amount, g + (1 - g) * amount, b + (1 - b) * amount)


def make_font(families, size, bold=False, spacing=0.0):
    f = QFont()
    f.setFamilies(families)
    f.setPointSizeF(size)
    f.setBold(bold)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


DISPLAY_FONTS = ["Orbitron", "Bahnschrift", "Segoe UI", "Helvetica Neue", "Arial"]
MONO_FONTS = ["JetBrains Mono", "Consolas", "Menlo", "DejaVu Sans Mono", "Courier New"]

AMBER = QColor(255, 176, 32)
RED = QColor(255, 72, 96)
GREEN = QColor(57, 255, 156)

# Each state drives colour, motion speed and audio-bar energy.
STATES = {
    "STANDBY": dict(color="#00e5ff", sub="Awaiting wake word: Hey Jarvis", energy=0.12, speed=1.0),
    "LISTENING": dict(color="#39ff9c", sub="Capturing voice input...", energy=0.55, speed=1.7),
    "THINKING": dict(color="#c77dff", sub="Processing request...", energy=0.35, speed=3.2),
    "SPEAKING": dict(color="#4d9bff", sub="Delivering response...", energy=0.92, speed=1.3),
}
STATE_ORDER = list(STATES.keys())


class JarbaiUI(QWidget):
    BARS = 72

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Jarbai AI Interface")
        self.setMinimumSize(1000, 700)
        self.resize(1100, 760)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # --- state ---------------------------------------------------------
        self.state = "STANDBY"
        self.status_text = "STANDBY"
        self.sub_text = STATES["STANDBY"]["sub"]

        r, g, b, _ = QColor(STATES["STANDBY"]["color"]).getRgbF()
        self.cur = [r, g, b]            # smoothly blended accent colour
        self.target = [r, g, b]
        self.energy = STATES["STANDBY"]["energy"]
        self.speed = STATES["STANDBY"]["speed"]
        self.think = 0.0                # 0..1 blend for the radar sweep

        self.t = 0.0                    # wall clock animation time
        self.rot = 0.0                  # accumulated, speed-scaled rotation
        self.start = time.perf_counter()
        self._last = self.start
        self._a = QColor(STATES["STANDBY"]["color"])

        self.levels = [0.05] * self.BARS
        self.stats = dict(cpu=17.0, ram=84.0, disk=99.0, battery=100.0)
        self.disp = dict(self.stats)
        self.has_battery = False

        self.particles = [
            [random.random(), random.random(), random.uniform(0.2, 1.0),
             random.uniform(0.8, 2.2), random.uniform(0, 6.28)]
            for _ in range(70)
        ]

        # --- fonts ---------------------------------------------------------
        self.f_title = make_font(DISPLAY_FONTS, 28, True, 16)
        self.f_sub = make_font(MONO_FONTS, 9, False, 5)
        self.f_clock = make_font(MONO_FONTS, 15, True, 2)
        self.f_small = make_font(MONO_FONTS, 8.5, False, 1)
        self.f_panel = make_font(MONO_FONTS, 9.5, True, 3)
        self.f_label = make_font(MONO_FONTS, 9, False, 0.5)
        self.f_value = make_font(MONO_FONTS, 9.5, True, 0.5)
        self.f_status = make_font(DISPLAY_FONTS, 19, True, 9)
        self.f_info = make_font(MONO_FONTS, 9.5, False, 1)
        self.fm_value = QFontMetricsF(self.f_value)

        self.bg = None
        self.build_background()

        # --- timers --------------------------------------------------------
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self.poll_stats)
        self.stats_timer.start(1000)
        self.poll_stats()

        # Run the assistant outside the UI thread.
        self.mic_level = 0.0
        self.worker = JarbaiWorker()
        self.worker.audio_level.connect(self.set_audio_level)
        self.worker.state_changed.connect(self.set_state)
        self.worker.finished.connect(self.assistant_finished)
        self._closing = False
        self.worker.start()

    # ------------------------------------------------------------------
    # Public API - call these from your assistant logic
    # ------------------------------------------------------------------
    def set_audio_level(self, level):
        self.mic_level = max(0.0, min(1.0, level))

    def set_state(self, name, sub_text=None):
        """name: STANDBY | LISTENING | THINKING | SPEAKING"""
        if getattr(self, "_closing", False) and sub_text != "Stopping assistant...":
            return
        if name not in STATES:
            return
        self.state = name
        self.status_text = name
        self.sub_text = sub_text or STATES[name]["sub"]
        r, g, b, _ = QColor(STATES[name]["color"]).getRgbF()
        self.target = [r, g, b]

    # ------------------------------------------------------------------
    # Input (dev shortcuts)
    # ------------------------------------------------------------------
    def keyPressEvent(self, event):
        # Live assistant states are controlled by the worker.
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def assistant_finished(self):
        if self._closing:
            self.close()

    def closeEvent(self, event):
        if self.worker.isRunning():
            self._closing = True
            self.worker.requestInterruption()
            self.set_state("STANDBY", "Stopping assistant...")
            event.ignore()
        else:
            event.accept()

    def resizeEvent(self, event):
        self.build_background()
        super().resizeEvent(event)

    # ------------------------------------------------------------------
    # Data / animation
    # ------------------------------------------------------------------
    def poll_stats(self):
        if psutil:
            try:
                self.stats["cpu"] = psutil.cpu_percent(interval=None)
                self.stats["ram"] = psutil.virtual_memory().percent
                import os
                self.stats["disk"] = psutil.disk_usage(os.path.abspath(os.sep)).percent
                batt = psutil.sensors_battery()
                self.has_battery = batt is not None
                if batt is not None:
                    self.stats["battery"] = batt.percent
                return
            except Exception:
                pass
        # simulated random walk
        for key, lo, hi in (("cpu", 5, 60), ("ram", 60, 90)):
            self.stats[key] = max(lo, min(hi, self.stats[key] + random.uniform(-6, 6)))

    def tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self._last)
        self._last = now
        self.t = now - self.start

        cfg = STATES[self.state]
        k = 1 - math.exp(-dt * 5)
        self.speed += (cfg["speed"] - self.speed) * k
        target_energy = 0.03 + 0.97 * self.mic_level if self.state == "LISTENING" else cfg["energy"]
        self.energy += (target_energy - self.energy) * k
        self.think += ((1.0 if self.state == "THINKING" else 0.0) - self.think) * k
        for i in range(3):
            self.cur[i] += (self.target[i] - self.cur[i]) * k
        self.rot += dt * self.speed

        # spectrum
        for i in range(self.BARS):
            w1 = 0.5 + 0.5 * math.sin(self.t * 4.0 + i * 0.45)
            w2 = 0.5 + 0.5 * math.sin(self.t * 2.3 - i * 0.21)
            tgt = 0.04 + self.energy * (0.25 + 0.75 * w1 * w2) + random.random() * 0.12 * self.energy
            self.levels[i] += (tgt - self.levels[i]) * 0.35

        for key in self.disp:
            self.disp[key] += (self.stats[key] - self.disp[key]) * 0.08

        for p in self.particles:
            p[1] -= dt * 0.03 * p[2]
            if p[1] < -0.02:
                p[1] = 1.02
                p[0] = random.random()

        self.update()

    # ------------------------------------------------------------------
    # Static background (grid, scanlines, vignette) - cached
    # ------------------------------------------------------------------
    def build_background(self):
        w, h = self.width(), self.height()
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(w * dpr), int(h * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor("#03060f"))

        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        g = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.7)
        g.setColorAt(0, QColor(10, 30, 60))
        g.setColorAt(0.55, QColor(4, 10, 24))
        g.setColorAt(1, QColor(2, 4, 10))
        p.fillRect(QRectF(0, 0, w, h), g)

        step = 48
        p.setPen(QPen(QColor(0, 180, 255, 13), 1))
        for x in range(0, w, step):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, step):
            p.drawLine(0, y, w, y)
        p.setPen(QPen(QColor(0, 200, 255, 45), 1))
        for x in range(0, w, step):
            for y in range(0, h, step):
                p.drawLine(x - 3, y, x + 3, y)
                p.drawLine(x, y - 3, x, y + 3)

        p.setPen(QPen(QColor(0, 0, 0, 38), 1))
        for y in range(0, h, 3):
            p.drawLine(0, y, w, y)

        v = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.72)
        v.setColorAt(0.55, QColor(0, 0, 0, 0))
        v.setColorAt(1, QColor(0, 0, 0, 190))
        p.fillRect(QRectF(0, 0, w, h), v)
        p.end()
        self.bg = pm

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def geometry_info(self):
        w, h = self.width(), self.height()
        m = 36
        pw = max(230, min(290, int(w * 0.235)))
        top, bottom, gap = 128, h - 180, 18
        ph = (bottom - top - gap) / 2
        left = [QRectF(m, top, pw, ph), QRectF(m, top + ph + gap, pw, ph)]
        right = [QRectF(w - m - pw, top, pw, ph), QRectF(w - m - pw, top + ph + gap, pw, ph)]
        avail_w = w - 2 * (m + pw + m)
        avail_h = bottom - top
        s = max(0.5, min(avail_w, avail_h) / 480.0)
        return dict(m=m, left=left, right=right, cx=w / 2, cy=top + avail_h / 2, s=s)

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self._a = QColor.fromRgbF(*[max(0.0, min(1.0, c)) for c in self.cur])
        geo = self.geometry_info()

        p.drawPixmap(0, 0, self.bg)
        self.draw_particles(p)
        self.draw_frame(p)
        self.draw_header(p, geo)
        self.draw_reactor(p, geo["cx"], geo["cy"], geo["s"])
        self.draw_panels(p, geo)
        self.draw_footer(p, geo)
        self.draw_scanbeam(p)
        p.end()

    # --- ambient -----------------------------------------------------------
    def draw_particles(self, p):
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        for x, y, spd, size, ph in self.particles:
            alpha = 25 + 70 * (0.5 + 0.5 * math.sin(self.t * 1.8 + ph))
            p.setBrush(with_alpha(self._a, alpha))
            p.drawEllipse(QPointF(x * w, y * h), size, size)

    def draw_scanbeam(self, p):
        h, w = self.height(), self.width()
        y = (self.t * 110) % (h + 240) - 120
        g = QLinearGradient(QPointF(0, y - 60), QPointF(0, y + 60))
        g.setColorAt(0, with_alpha(self._a, 0))
        g.setColorAt(0.5, with_alpha(self._a, 14))
        g.setColorAt(1, with_alpha(self._a, 0))
        p.fillRect(QRectF(0, y - 60, w, 120), g)

    def brackets(self, p, rect, length, color, width):
        p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
        l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
        for (x, y, dx, dy) in ((l, t, 1, 1), (r, t, -1, 1), (l, b, 1, -1), (r, b, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * length, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * length))

    def draw_frame(self, p):
        rect = QRectF(10, 10, self.width() - 20, self.height() - 20)
        self.brackets(p, rect, 44, with_alpha(self._a, 150), 2)

    # --- header ------------------------------------------------------------
    def draw_header(self, p, geo):
        w, a, m = self.width(), self._a, geo["m"]

        # title with glow
        title = QRectF(0, 20, w, 58)
        p.setFont(self.f_title)
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-3, 3), (3, -3)):
            p.setPen(with_alpha(a, 38))
            p.drawText(title.translated(dx, dy), Qt.AlignmentFlag.AlignCenter, "JARBAI")
        p.setPen(tint(a, 0.88))
        p.drawText(title, Qt.AlignmentFlag.AlignCenter, "JARBAI")

        p.setFont(self.f_sub)
        p.setPen(with_alpha(tint(a, 0.2), 170))
        p.drawText(QRectF(0, 78, w, 22), Qt.AlignmentFlag.AlignCenter, "FUTURISTIC AI ASSISTANT INTERFACE")

        # clock (left) and uptime (right)
        now = datetime.datetime.now()
        p.setFont(self.f_clock)
        p.setPen(a)
        p.drawText(QRectF(m, 28, 260, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   now.strftime("%H:%M:%S"))
        p.setFont(self.f_small)
        p.setPen(QColor(120, 170, 210))
        p.drawText(QRectF(m, 54, 260, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   now.strftime("%a %d %b %Y").upper())

        up = int(self.t)
        p.setFont(self.f_clock)
        p.setPen(a)
        p.drawText(QRectF(w - m - 260, 28, 260, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{up // 3600:02d}:{(up % 3600) // 60:02d}:{up % 60:02d}")
        p.setFont(self.f_small)
        p.setPen(QColor(120, 170, 210))
        p.drawText(QRectF(w - m - 260, 54, 260, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   "UPTIME  /  LOCAL NODE")

        # divider with centre notch
        y = 112
        g = QLinearGradient(QPointF(m, y), QPointF(w - m, y))
        g.setColorAt(0, with_alpha(a, 0))
        g.setColorAt(0.15, with_alpha(a, 170))
        g.setColorAt(0.85, with_alpha(a, 170))
        g.setColorAt(1, with_alpha(a, 0))
        p.setPen(QPen(g, 1.5))
        p.drawLine(QPointF(m, y), QPointF(w - m, y))
        notch = QPainterPath()
        cx = w / 2
        notch.moveTo(cx - 90, y)
        notch.lineTo(cx - 70, y + 8)
        notch.lineTo(cx + 70, y + 8)
        notch.lineTo(cx + 90, y)
        p.setPen(QPen(with_alpha(a, 200), 1.5))
        p.setBrush(with_alpha(a, 30))
        p.drawPath(notch)
        p.setBrush(Qt.BrushStyle.NoBrush)

    # --- reactor -----------------------------------------------------------
    def glow_arc(self, p, r, start, span, width, alpha=255):
        a = self._a
        rect = QRectF(-r, -r, 2 * r, 2 * r)
        for wd, al in ((width * 3.4, alpha * 0.10), (width * 1.8, alpha * 0.22), (width, alpha)):
            pen = QPen(with_alpha(a, al), wd)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawArc(rect, int(start * 16), int(span * 16))

    def draw_reactor(self, p, cx, cy, s):
        a, t, rot, E = self._a, self.t, self.rot, self.energy
        p.save()
        p.translate(cx, cy)
        p.scale(s, s)
        centre = QPointF(0, 0)

        # ambient glow
        g = QRadialGradient(centre, 262)
        g.setColorAt(0, with_alpha(a, 95))
        g.setColorAt(0.45, with_alpha(a, 30))
        g.setColorAt(1, with_alpha(a, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(centre, 262, 262)

        # radar sweep
        sweep = QConicalGradient(centre, -rot * 110)
        sweep.setColorAt(0, with_alpha(a, 40 + 90 * self.think))
        sweep.setColorAt(0.2, with_alpha(a, 0))
        sweep.setColorAt(1, with_alpha(a, 0))
        p.setBrush(sweep)
        p.drawEllipse(centre, 112, 112)
        p.setBrush(Qt.BrushStyle.NoBrush)

        # outer ring + rotating tick scale
        p.setPen(QPen(with_alpha(a, 70), 1))
        p.drawEllipse(centre, 236, 236)
        off = rot * 3
        for i in range(120):
            ang = math.radians(i * 3 + off)
            if i % 10 == 0:
                r1, al, wd = 217, 210, 1.6
            elif i % 5 == 0:
                r1, al, wd = 223, 150, 1.2
            else:
                r1, al, wd = 228, 85, 1.0
            p.setPen(QPen(with_alpha(a, al), wd))
            ca, sa = math.cos(ang), math.sin(ang)
            p.drawLine(QPointF(ca * r1, sa * r1), QPointF(ca * 232, sa * 232))

        # dashed data ring (marching dashes)
        dash = QPen(with_alpha(a, 100), 1)
        dash.setStyle(Qt.PenStyle.CustomDashLine)
        dash.setDashPattern([2, 5])
        dash.setDashOffset(-rot * 12)
        p.setPen(dash)
        p.drawEllipse(centre, 212, 212)

        # radial spectrum
        n = self.BARS
        for i in range(n):
            ang = math.radians(i * 360.0 / n - 90)
            lv = self.levels[i]
            r1, r2 = 150, 153 + lv * 52
            col = tint(a, lv * 0.65)
            pen = QPen(with_alpha(col, 100 + 155 * lv), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            ca, sa = math.cos(ang), math.sin(ang)
            p.drawLine(QPointF(ca * r1, sa * r1), QPointF(ca * r2, sa * r2))

        # segmented arcs (counter-rotating)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(3):
            self.glow_arc(p, 140, i * 120 + rot * 38, 78, 3, 235)
        for i in range(4):
            self.glow_arc(p, 128, i * 90 - rot * 64, 34, 5, 200)
        thin = QPen(with_alpha(a, 90), 1)
        thin.setStyle(Qt.PenStyle.DashLine)
        p.setPen(thin)
        p.drawEllipse(centre, 116, 116)

        # orbiting nodes with comet trails
        p.setPen(Qt.PenStyle.NoPen)
        for j in range(3):
            direction = 1 if j % 2 == 0 else -1
            base = rot * 1.7 * direction + j * (2 * math.pi / 3)
            for k in range(16):
                ang = base - direction * k * 0.065
                size = 5.0 * (1 - k / 22)
                p.setBrush(with_alpha(tint(a, 0.5), 230 * (1 - k / 16)))
                p.drawEllipse(QPointF(math.cos(ang) * 104, math.sin(ang) * 104), size, size)

        # core
        breath = 1 + 0.05 * math.sin(t * 2.0) + 0.10 * E * math.sin(t * 9.0)
        rc = 56 * breath
        halo = QRadialGradient(centre, rc * 2.3)
        halo.setColorAt(0, with_alpha(a, 150))
        halo.setColorAt(0.5, with_alpha(a, 45))
        halo.setColorAt(1, with_alpha(a, 0))
        p.setBrush(halo)
        p.drawEllipse(centre, rc * 2.3, rc * 2.3)

        core = QRadialGradient(centre, rc)
        core.setColorAt(0, tint(a, 0.9))
        core.setColorAt(0.45, a)
        core.setColorAt(1, a.darker(260))
        p.setBrush(core)
        p.drawEllipse(centre, rc, rc)

        p.setBrush(Qt.BrushStyle.NoBrush)
        for radius, direction, al in ((36, 1.5, 210), (46, -1.1, 120)):
            hexa = QPainterPath()
            for i in range(7):
                ang = math.radians(i * 60) + rot * direction
                pt = QPointF(math.cos(ang) * radius, math.sin(ang) * radius)
                hexa.moveTo(pt) if i == 0 else hexa.lineTo(pt)
            p.setPen(QPen(QColor(255, 255, 255, al), 1.4))
            p.drawPath(hexa)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        pulse = 5 + 2 * math.sin(t * 4)
        p.drawEllipse(centre, pulse, pulse)

        p.restore()

    # --- panels ------------------------------------------------------------
    def load_color(self, v):
        if v >= 90:
            return RED
        if v >= 72:
            return AMBER
        return self._a

    def draw_panels(self, p, geo):
        d = self.disp
        batt_val = f"{d['battery']:.0f}%" if self.has_battery else "AC POWER"
        batt_frac = d["battery"] / 100 if self.has_battery else 1.0
        batt_col = RED if (self.has_battery and d["battery"] < 20) else \
            AMBER if (self.has_battery and d["battery"] < 40) else GREEN

        system = [
            dict(label="CPU", value=f"{d['cpu']:.0f}%", frac=d["cpu"] / 100, color=self.load_color(d["cpu"])),
            dict(label="RAM", value=f"{d['ram']:.0f}%", frac=d["ram"] / 100, color=self.load_color(d["ram"])),
            dict(label="DISK", value=f"{d['disk']:.0f}%", frac=d["disk"] / 100, color=self.load_color(d["disk"])),
            dict(label="BATTERY", value=batt_val, frac=batt_frac, color=batt_col),
        ]
        running = self.worker.isRunning() and not self._closing
        voice = [
            dict(label="WAKE WORD", value="ACTIVE" if running and self.state == "STANDBY" else "IDLE", dot=GREEN if running and self.state == "STANDBY" else AMBER),
            dict(label="MIC", value="RECORDING" if running and self.state == "LISTENING" else "IDLE", dot=GREEN if running and self.state == "LISTENING" else AMBER),
            dict(label="AI", value="WORKING" if running and self.state == "THINKING" else "IDLE", dot=GREEN if running and self.state == "THINKING" else AMBER),
            dict(label="SPEAKER", value="SPEAKING" if running and self.state == "SPEAKING" else "IDLE", dot=GREEN if running and self.state == "SPEAKING" else AMBER),
        ]
        session = [
            dict(label="MODE", value=self.state),
            dict(label="MODEL", value="GPT-OSS-20B"),
            dict(label="STT", value="WHISPER"),
            dict(label="TTS", value="EDGE TTS"),
        ]
        commands = [
            dict(cmd="OPEN NOTEPAD"),
            dict(cmd="OPEN CHROME"),
            dict(cmd="SYSTEM STATUS"),
            dict(cmd="SHUTDOWN JARBAI"),
        ]
        self.draw_panel(p, geo["left"][0], "SYSTEM", system, 0)
        self.draw_panel(p, geo["left"][1], "SESSION", session, 1)
        self.draw_panel(p, geo["right"][0], "VOICE STATUS", voice, 2)
        self.draw_panel(p, geo["right"][1], "COMMANDS", commands, 3)

    def draw_panel(self, p, rect, title, rows, idx):
        a, t = self._a, self.t
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        right = rect.right()

        # glass body
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        g.setColorAt(0, QColor(8, 30, 56, 195))
        g.setColorAt(1, QColor(3, 10, 22, 150))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawRect(rect)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(with_alpha(a, 45), 1))
        p.drawRect(rect)
        self.brackets(p, rect, 14, a, 2)

        # moving scan line inside the panel
        sy = y + ((t * 36 + idx * 47) % h)
        p.setPen(QPen(with_alpha(a, 26), 1))
        p.drawLine(QPointF(x + 2, sy), QPointF(right - 2, sy))

        # title
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(a)
        p.drawRect(QRectF(x + 14, y + 13, 6, 6))
        p.setFont(self.f_panel)
        p.setPen(tint(a, 0.45))
        p.drawText(QRectF(x + 28, y + 6, w - 60, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        blink = 0.5 + 0.5 * math.sin(t * 3 + idx)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(with_alpha(a, 70 + 185 * blink))
        p.drawEllipse(QPointF(right - 16, y + 16), 2.8, 2.8)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(with_alpha(a, 70), 1))
        p.drawLine(QPointF(x + 14, y + 33), QPointF(right - 14, y + 33))

        # rows
        ry = y + 42
        for row in rows:
            if "cmd" in row:
                tri = QPainterPath()
                tri.moveTo(x + 16, ry + 5)
                tri.lineTo(x + 16, ry + 15)
                tri.lineTo(x + 23, ry + 10)
                tri.closeSubpath()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(with_alpha(a, 220))
                p.drawPath(tri)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setFont(self.f_label)
                p.setPen(QColor(190, 228, 255))
                p.drawText(QRectF(x + 32, ry, w - 44, 20),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, row["cmd"])
                ry += 30
                continue

            p.setFont(self.f_label)
            p.setPen(QColor(120, 170, 210))
            p.drawText(QRectF(x + 16, ry, w - 32, 20),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, row["label"])

            col = row.get("color", tint(a, 0.55))
            p.setFont(self.f_value)
            p.setPen(col if "frac" in row else QColor(200, 238, 255))
            p.drawText(QRectF(x + 16, ry, w - 32, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, row["value"])

            if "dot" in row:
                tw = self.fm_value.horizontalAdvance(row["value"])
                pulse = 0.5 + 0.5 * math.sin(t * 3 + ry)
                dot_x = right - 16 - tw - 12
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(with_alpha(row["dot"], 50))
                p.drawEllipse(QPointF(dot_x, ry + 10), 3 + 3 * pulse, 3 + 3 * pulse)
                p.setBrush(row["dot"])
                p.drawEllipse(QPointF(dot_x, ry + 10), 3, 3)
                p.setBrush(Qt.BrushStyle.NoBrush)

            if "frac" in row:
                bw = w - 32
                seg, gap = 7, 2
                count = max(1, int(bw / (seg + gap)))
                filled = round(max(0.0, min(1.0, row["frac"])) * count)
                p.setPen(Qt.PenStyle.NoPen)
                for i in range(count):
                    p.setBrush(with_alpha(row["color"], 235) if i < filled else with_alpha(a, 28))
                    p.drawRect(QRectF(x + 16 + i * (seg + gap), ry + 22, seg, 5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                ry += 36
            else:
                ry += 30

    # --- footer ------------------------------------------------------------
    def draw_footer(self, p, geo):
        w, h, a, t, E = self.width(), self.height(), self._a, self.t, self.energy
        m = geo["m"]

        # chamfered status plate
        bw, bh, c = 440, 66, 14
        x, y = w / 2 - bw / 2, h - 170
        plate = QPainterPath()
        plate.moveTo(x + c, y)
        plate.lineTo(x + bw - c, y)
        plate.lineTo(x + bw, y + c)
        plate.lineTo(x + bw, y + bh - c)
        plate.lineTo(x + bw - c, y + bh)
        plate.lineTo(x + c, y + bh)
        plate.lineTo(x, y + bh - c)
        plate.lineTo(x, y + c)
        plate.closeSubpath()

        for wd, al in ((7, 22), (3.5, 50)):
            p.setPen(QPen(with_alpha(a, al), wd))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(plate)
        p.setPen(QPen(with_alpha(a, 230), 1.5))
        p.setBrush(QColor(0, 24, 48, 170))
        p.drawPath(plate)
        p.setBrush(Qt.BrushStyle.NoBrush)

        # status text
        p.setFont(self.f_status)
        p.setPen(tint(a, 0.55))
        p.drawText(QRectF(x, y + 6, bw, 34), Qt.AlignmentFlag.AlignCenter, self.status_text)
        p.setFont(self.f_info)
        p.setPen(QColor(170, 215, 245))
        p.drawText(QRectF(x, y + 38, bw, 22), Qt.AlignmentFlag.AlignCenter, self.sub_text)

        # state pips either side of the plate
        pip_y = y + bh / 2
        for side in (-1, 1):
            for i in range(4):
                active = STATE_ORDER[i] == self.state
                px = w / 2 + side * (bw / 2 + 28 + i * 16)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(with_alpha(a, 235) if active else with_alpha(a, 40))
                p.drawRect(QRectF(px - 4, pip_y - 4, 8, 8))

        # layered waveform
        y0 = h - 52
        x0, x1 = m, w - m
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(with_alpha(a, 35), 1))
        p.drawLine(QPointF(x0, y0), QPointF(x1, y0))
        layers = ((26, 3.0, 2.2, 255, 2.0), (20, 4.4, -3.1, 130, 1.4), (14, 6.5, 4.3, 70, 1.0))
        for amp, freq, spd, al, wd in layers:
            path = QPainterPath()
            first = True
            for px in range(int(x0), int(x1) + 1, 4):
                u = (px - x0) / (x1 - x0)
                env = math.sin(math.pi * u) ** 1.5
                yy = y0 + amp * env * (0.12 + E) * math.sin(u * freq * 2 * math.pi + t * spd)
                if first:
                    path.moveTo(px, yy)
                    first = False
                else:
                    path.lineTo(px, yy)
            if al == 255:
                p.setPen(QPen(with_alpha(a, 40), wd * 3))
                p.drawPath(path)
            p.setPen(QPen(with_alpha(a, al), wd))
            p.drawPath(path)

        # key hint
        p.setFont(self.f_small)
        p.setPen(QColor(90, 130, 165))
        p.drawText(QRectF(0, h - 30, w, 16), Qt.AlignmentFlag.AlignCenter,
                   "SAY HEY JARVIS  /  ESC TO EXIT")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = JarbaiUI()
    window.show()
    sys.exit(app.exec())