from __future__ import annotations

import math
import sys
import time
from typing import List, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from laptop_agent.hud.win_blur import enable_acrylic_blur


def _build_fibonacci_sphere(n: int = 86) -> Tuple[List[Tuple[float, float, float, float]], List[Tuple[int, int]]]:
    pts: List[Tuple[float, float, float, float]] = []
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n):
        y = 1.0 - (i / max(1, n - 1)) * 2.0
        r = math.sqrt(max(0.0, 1.0 - y * y))
        theta = golden * i
        pts.append((math.cos(theta) * r, y, math.sin(theta) * r, i * 0.43))

    edges: List[Tuple[int, int]] = []
    for i in range(n):
        for j in range(i + 1, n):
            dx = pts[i][0] - pts[j][0]
            dy = pts[i][1] - pts[j][1]
            dz = pts[i][2] - pts[j][2]
            if dx * dx + dy * dy + dz * dz < 0.22:
                edges.append((i, j))
    return pts, edges


def _project_3d(
    x: float,
    y: float,
    z: float,
    rx: float,
    ry: float,
    rz: float,
    radius: float,
    cx: float,
    cy: float,
) -> Tuple[float, float, float, float]:
    y1 = y * math.cos(rx) - z * math.sin(rx)
    z1 = y * math.sin(rx) + z * math.cos(rx)
    x2 = x * math.cos(ry) + z1 * math.sin(ry)
    z2 = -x * math.sin(ry) + z1 * math.cos(ry)
    x3 = x2 * math.cos(rz) - y1 * math.sin(rz)
    y3 = x2 * math.sin(rz) + y1 * math.cos(rz)
    fov = 3.2
    scale = fov / (fov + z2 * 0.85)
    return cx + x3 * radius * scale, cy + y3 * radius * scale, z2, scale


class StarkHudWindow(QWidget):
    """Floating realistic 3D Tony Stark / VISION Acrylic-blurred HUD overlay."""

    sig_set_state = Signal(str, str)
    sig_set_amplitude = Signal(float)
    sig_set_telemetry = Signal(str)
    sig_show_hud = Signal()
    sig_hide_hud = Signal()

    def __init__(self, width: int = 760, height: int = 440) -> None:
        super().__init__()
        self._width = width
        self._height = height
        self._state = "STANDBY"
        self._caption = "VISION Mark LXXXV spatial core standing by."
        self._telemetry = "VOICE LOCK: READY  |  NODE: LAPTOP  |  ACRYLIC HUD"
        self._t = 0.0
        self._amplitude = 0.08
        self._target_amp = 0.08
        self._blur_applied = False
        self._pts, self._edges = _build_fibonacci_sphere(86)

        self.setWindowTitle("VISION HUD")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.resize(self._width, self._height)
        self._center_on_screen()
        self.setWindowOpacity(0.0)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_anim.setDuration(260)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.finished.connect(self._on_fade_finished)
        self._hiding = False

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60 FPS
        self._timer.timeout.connect(self._tick)

        self.sig_set_state.connect(self.set_state)
        self.sig_set_amplitude.connect(self.set_amplitude)
        self.sig_set_telemetry.connect(self.set_telemetry)
        self.sig_show_hud.connect(self.show_hud)
        self.sig_hide_hud.connect(self.hide_hud)

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + int((geo.height() - self.height()) * 0.25)
        self.move(x, y)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape:
            self.hide_hud()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.RightButton:
            self.hide_hud()
        else:
            super().mousePressEvent(event)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if not self._blur_applied:
            try:
                self._blur_applied = enable_acrylic_blur(int(self.winId()), accent_color=0xC80C0805)
            except Exception:
                self._blur_applied = False
        if not self._timer.isActive():
            self._timer.start()

    def _on_fade_finished(self) -> None:
        if self._hiding and self.windowOpacity() <= 0.01:
            self._timer.stop()
            self.hide()

    @Slot()
    def show_hud(self) -> None:
        self._hiding = False
        self._center_on_screen()
        self.show()
        self.raise_()
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.98)
        self._fade_anim.start()
        if not self._timer.isActive():
            self._timer.start()

    @Slot()
    def hide_hud(self) -> None:
        self._hiding = True
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    @Slot(str, str)
    def set_state(self, state: str, caption: str = "") -> None:
        self._state = state.upper()
        if caption:
            self._caption = caption
        self.update()

    @Slot(float)
    def set_amplitude(self, amp: float) -> None:
        self._target_amp = max(0.0, min(1.0, float(amp)))

    @Slot(str)
    def set_telemetry(self, text: str) -> None:
        self._telemetry = text
        self.update()

    def _tick(self) -> None:
        self._t += 0.016
        if self._state == "LISTENING":
            target = max(self._target_amp, 0.34 + 0.14 * math.sin(self._t * 8.0))
        elif self._state == "THINKING":
            target = 0.28 + 0.11 * math.sin(self._t * 6.0)
        elif self._state == "SPEAKING":
            target = max(self._target_amp, 0.24 + 0.18 * abs(math.sin(self._t * 6.5)))
        elif self._state == "VERIFYING VOICE":
            target = 0.26 + 0.10 * math.sin(self._t * 7.5)
        else:
            target = 0.10 + 0.035 * math.sin(self._t * 2.0)

        self._amplitude += (target - self._amplitude) * 0.20
        self.update()

    def _draw_gimbal(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        rx: float,
        ry: float,
        rz: float,
        color: QColor,
        width: float,
        dashed: bool = False,
    ) -> None:
        pen = QPen(color, width)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pts = QPolygonF()
        steps = 72
        for i in range(steps + 1):
            a = (i / steps) * math.tau
            px, py, _, _ = _project_3d(math.cos(a), 0.0, math.sin(a), rx, ry, rz, radius, cx, cy)
            pts.append(QPointF(px, py))
        painter.drawPolyline(pts)

        # Orbiting light packet
        pa = self._t * (-1.3 if dashed else 1.7) + rx * 2.0
        kx, ky, _, ks = _project_3d(math.cos(pa), 0.0, math.sin(pa), rx, ry, rz, radius, cx, cy)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(kx, ky), 3.0 * ks, 3.0 * ks)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        amp = self._amplitude
        t = self._t
        is_speaking = self._state == "SPEAKING"
        is_thinking = self._state == "THINKING"

        # Obsidian VisionOS frosted glass container
        bg_rect = QRectF(8, 8, w - 16, h - 16)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor(11, 20, 38, 224))
        grad.setColorAt(0.55, QColor(5, 11, 23, 232))
        grad.setColorAt(1.0, QColor(8, 16, 30, 226))
        painter.setBrush(grad)
        painter.setPen(QPen(QColor(148, 210, 255, 65), 1.2))
        painter.drawRoundedRect(bg_rect, 26, 26)

        # Top specular glass highlight hairline
        spec = QLinearGradient(36, 9, w - 36, 9)
        spec.setColorAt(0.0, QColor(255, 255, 255, 0))
        spec.setColorAt(0.5, QColor(255, 255, 255, 85))
        spec.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(QPen(spec, 1.4))
        painter.drawLine(QPointF(40, 9.5), QPointF(w - 40, 9.5))

        # Precision Stark corner ticks
        painter.setPen(QPen(QColor(255, 203, 87, 190), 2.0))
        blen = 20.0
        for cx, cy, dx, dy in (
            (22, 22, 1, 1),
            (w - 22, 22, -1, 1),
            (22, h - 22, 1, -1),
            (w - 22, h - 22, -1, -1),
        ):
            painter.drawLine(QPointF(cx, cy), QPointF(cx + dx * blen, cy))
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * blen))

        # Header
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        painter.setPen(QColor(255, 232, 168, 240))
        painter.drawText(QRectF(36, 24, 300, 24), Qt.AlignmentFlag.AlignLeft, "V I S I O N   //   M A R K  L X X X V")

        state_col = QColor(255, 203, 87, 240) if is_speaking else (
            QColor(145, 165, 255, 240) if is_thinking else QColor(56, 226, 255, 240)
        )
        painter.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        painter.setPen(state_col)
        painter.drawText(QRectF(w - 300, 24, 264, 24), Qt.AlignmentFlag.AlignRight, self._state)

        # Center 3D Volumetric Neural Sphere
        core_cx = w / 2.0
        core_cy = h * 0.44
        base_r = 104.0
        pulse_r = base_r * (1.0 + amp * 0.16)

        # Ambient plasma halo
        halo = QRadialGradient(QPointF(core_cx, core_cy), base_r * 1.55)
        if is_speaking:
            halo.setColorAt(0.0, QColor(255, 220, 120, int(105 + amp * 65)))
            halo.setColorAt(0.45, QColor(255, 185, 55, int(45 + amp * 35)))
            halo.setColorAt(0.75, QColor(56, 226, 255, 22))
        elif is_thinking:
            halo.setColorAt(0.0, QColor(140, 160, 255, 105))
            halo.setColorAt(0.5, QColor(56, 226, 255, 45))
        else:
            halo.setColorAt(0.0, QColor(56, 226, 255, int(75 + amp * 45)))
            halo.setColorAt(0.5, QColor(255, 203, 87, 28))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(halo)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(core_cx, core_cy), base_r * 1.55, base_r * 1.55)

        # 3 tilted 3D gyroscopic gimbal rings
        self._draw_gimbal(painter, core_cx, core_cy, pulse_r * 1.24, 0.9 + t * 0.28, t * 0.45, 0.3, QColor(56, 226, 255, 95), 1.3, True)
        self._draw_gimbal(painter, core_cx, core_cy, pulse_r * 1.12, 0.36, -t * 0.58, 0.85, QColor(255, 203, 87, 125), 1.5, False)
        self._draw_gimbal(painter, core_cx, core_cy, pulse_r * 1.00, 1.35, t * 0.35, -0.45, QColor(56, 226, 255, 130), 1.1, False)

        # 64-bar radial equalizer ring
        ticks = 64
        for i in range(ticks):
            theta = (i / ticks) * math.tau + t * 0.32
            wave = abs(math.sin(i * 0.58 + t * 6.0)) * amp
            r1 = base_r * 0.98
            r2 = r1 + 4.0 + wave * 28.0
            col = QColor(255, 206, 92, int(110 + wave * 140)) if (is_speaking and i % 2 == 0) else QColor(56, 226, 255, int(85 + wave * 145))
            painter.setPen(QPen(col, 2.0 if i % 8 == 0 else 1.2))
            painter.drawLine(
                QPointF(core_cx + math.cos(theta) * r1, core_cy + math.sin(theta) * r1),
                QPointF(core_cx + math.cos(theta) * r2, core_cy + math.sin(theta) * r2),
            )

        # Project 3D Fibonacci sphere points
        speed_y = 0.85 if is_thinking else (0.58 if is_speaking else 0.35)
        ry = t * speed_y
        rx = 0.28 + math.sin(t * 0.65) * 0.08
        proj = []
        for x, y, z, ph in self._pts:
            breathe = 1.0 + 0.05 * math.sin(t * 3.0 + ph) + amp * 0.14
            proj.append(_project_3d(x * breathe, y * breathe, z * breathe, rx, ry, 0.12, pulse_r * 0.84, core_cx, core_cy))

        # Synaptic web edges
        painter.setPen(QPen(QColor(255, 206, 92, 52) if is_speaking else QColor(74, 226, 255, 46), 0.9))
        for i, j in self._edges:
            ax, ay, az, _ = proj[i]
            bx, by, bz, _ = proj[j]
            if (az + bz) * 0.5 < 0.35:
                painter.drawLine(QPointF(ax, ay), QPointF(bx, by))

        # Depth-sorted glowing neural nodes
        painter.setPen(Qt.PenStyle.NoPen)
        for px, py, pz, _ in sorted(proj, key=lambda p: p[2], reverse=True):
            front = max(0.18, min(1.0, 0.72 - pz * 0.5))
            nr = (1.3 + front * 2.0) * (1.0 + amp * 0.22)
            col = QColor(255, 232, 165, int(front * 235)) if pz < -0.15 else QColor(74, 226, 255, int(front * 190))
            painter.setBrush(col)
            painter.drawEllipse(QPointF(px, py), nr, nr)

        # Inner Mind-Stone plasma core
        inner_r = 24.0 + amp * 13.0
        core_grad = QRadialGradient(QPointF(core_cx - inner_r * 0.18, core_cy - inner_r * 0.18), inner_r)
        core_grad.setColorAt(0.0, QColor(255, 253, 235, 255))
        core_grad.setColorAt(0.4, QColor(170, 185, 255, 240) if is_thinking else QColor(255, 203, 87, 240))
        core_grad.setColorAt(0.78, QColor(56, 226, 255, 130))
        core_grad.setColorAt(1.0, QColor(56, 226, 255, 0))
        painter.setBrush(core_grad)
        painter.drawEllipse(QPointF(core_cx, core_cy), inner_r, inner_r)

        # Frosted glass live caption dock
        cap_rect = QRectF(40, h - 108, w - 80, 62)
        painter.setBrush(QColor(4, 10, 22, 165))
        painter.setPen(QPen(QColor(148, 210, 255, 58), 1.0))
        painter.drawRoundedRect(cap_rect, 15, 15)

        painter.setFont(QFont("Segoe UI", 10))
        painter.setPen(QColor(238, 246, 255, 245))
        painter.drawText(
            cap_rect.adjusted(18, 6, -18, -6),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            self._caption[:240],
        )

        # Footer telemetry
        painter.setFont(QFont("Consolas", 8))
        painter.setPen(QColor(156, 205, 232, 185))
        painter.drawText(
            QRectF(40, h - 34, w - 80, 18),
            Qt.AlignmentFlag.AlignCenter,
            self._telemetry,
        )


def run_demo() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    hud = StarkHudWindow()
    hud.set_state("SPEAKING", "Good evening. Mark LXXXV volumetric core online and locked to your voiceprint.")
    hud.show_hud()

    t0 = time.monotonic()

    def pulse() -> None:
        elapsed = time.monotonic() - t0
        amp = 0.28 + 0.55 * abs(math.sin(elapsed * 5.2))
        hud.set_amplitude(amp)
        if 2.8 < elapsed < 4.5:
            hud.set_state("THINKING", "Cross-referencing project knowledge and 5TB Google Drive vault...")
        elif 4.5 <= elapsed < 6.2:
            hud.set_state("SPEAKING", "Ready whenever you need me, Sir.")
        elif elapsed >= 6.2:
            hud.hide_hud()
            QTimer.singleShot(350, app.quit)

    demo_timer = QTimer()
    demo_timer.setInterval(40)
    demo_timer.timeout.connect(pulse)
    demo_timer.start()
    app.exec()


if __name__ == "__main__":
    run_demo()
