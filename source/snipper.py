"""Global hotkey, fullscreen capture, region selection and explicit confirm."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys

from PySide6.QtCore import QPoint, QRect, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import theme

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_A = 0x41


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """Parse "Ctrl+Alt+A" into (modifiers, vk); requires a modifier key."""
    if not text:
        return None
    mods = 0
    vk = 0
    for raw in text.replace(" ", "").split("+"):
        token = raw.strip().upper()
        if not token:
            continue
        if token in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif token == "ALT":
            mods |= MOD_ALT
        elif token == "SHIFT":
            mods |= MOD_SHIFT
        elif token in ("WIN", "META", "WINDOWS"):
            mods |= MOD_WIN
        elif len(token) == 1 and ("A" <= token <= "Z" or "0" <= token <= "9"):
            vk = ord(token)
        elif token.startswith("F") and token[1:].isdigit() and 1 <= int(token[1:]) <= 12:
            vk = 0x70 + int(token[1:]) - 1
        else:
            return None
    if not vk or not mods:
        return None
    return mods, vk


def format_hotkey(mods: int, vk: int) -> str:
    parts = []
    if mods & MOD_CONTROL:
        parts.append("Ctrl")
    if mods & MOD_ALT:
        parts.append("Alt")
    if mods & MOD_SHIFT:
        parts.append("Shift")
    if mods & MOD_WIN:
        parts.append("Win")
    if 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
        parts.append(chr(vk))
    elif 0x70 <= vk <= 0x7B:
        parts.append(f"F{vk - 0x70 + 1}")
    else:
        raise ValueError("unsupported key")
    return "+".join(parts)


def canonical_hotkey(text: str) -> str | None:
    parsed = parse_hotkey(text)
    return format_hotkey(*parsed) if parsed else None


class GlobalHotkey(QThread):
    """RegisterHotKey in a dedicated thread with a message loop."""

    activated = Signal()
    failed = Signal(str)

    def __init__(self, vk: int = VK_A, mods: int = MOD_CONTROL | MOD_ALT, hotkey_id: int = 1, parent=None):
        super().__init__(parent)
        self._vk = vk
        self._mods = mods
        self._id = hotkey_id
        self._thread_id = 0
        self.ok = False
        self._user32 = None
        self._kernel32 = None

    def run(self) -> None:
        if sys.platform != "win32":
            self.failed.emit("全局快捷键目前仅支持 Windows")
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
        user32.RegisterHotKey.restype = wt.BOOL
        user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.PostThreadMessageW.restype = wt.BOOL
        self._user32 = user32
        self._kernel32 = kernel32

        self._thread_id = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, self._id, self._mods | MOD_NOREPEAT, self._vk):
            self._thread_id = 0
            code = ctypes.get_last_error()
            reason = "已被其他程序占用" if code == 1409 else f"注册失败（错误码 {code}）"
            self.failed.emit(f"全局快捷键注册失败：{reason}")
            return

        self.ok = True
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == self._id:
                self.activated.emit()
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnregisterHotKey(None, self._id)

    def stop(self) -> None:
        """Post WM_QUIT so the thread exits and unregisters the hotkey."""
        if self._thread_id and self._user32 is not None:
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread_id = 0


def overlay_palette() -> dict[str, QColor]:
    """Overlay colors for the current theme."""
    dark = theme.current_mode() == "dark"
    chip = QColor(theme.SURFACE_ACTIVE)
    chip.setAlpha(244)
    border = QColor(theme.BORDER)
    border.setAlpha(200)
    # Fixed high-contrast fill for ✓ / ✕; theme accents lose contrast over arbitrary screenshots
    ok_fill = QColor("#15803D")
    danger_fill = QColor("#DC2626")
    return {
        "scrim": QColor(5, 7, 11, 150) if dark else QColor(12, 16, 24, 120),
        "chip": chip,
        "chip_border": border,
        "text": QColor(theme.TEXT),
        "muted": QColor(theme.TEXT_MUTED),
        "accent": QColor(theme.ACCENT),
        "ok_fill": ok_fill,
        "danger_fill": danger_fill,
    }


def grab_virtual_desktop() -> tuple[QImage, QRect]:
    """Combine all screens into one image and return (image, logical rect)."""
    screens = QGuiApplication.screens()
    union = QRect()
    for screen in screens:
        union = union.united(screen.geometry())
    ratio = QGuiApplication.primaryScreen().devicePixelRatio() or 1.0

    canvas = QImage(int(round(union.width() * ratio)), int(round(union.height() * ratio)), QImage.Format_RGB32)
    canvas.fill(QColor("#0B0C10"))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.scale(ratio, ratio)
    for screen in screens:
        pixmap = screen.grabWindow(0)
        if pixmap.isNull():
            continue
        offset = screen.geometry().topLeft() - union.topLeft()
        painter.drawPixmap(offset, pixmap)
    painter.end()
    return canvas, union


class Snipper(QWidget):
    """Fullscreen overlay: drag to select, then click ✓ or ✕ to finish."""

    captured = Signal(QImage)
    cancelled = Signal()

    MIN_SIZE = 6
    BTN_SIZE = 32          # confirm/cancel button diameter (logical px)
    BTN_GAP = 8            # gap between buttons
    BTN_OFFSET = 8         # offset from selection edge

    def __init__(self, image: QImage, geometry: QRect, parent=None):
        super().__init__(parent)
        self._image = image
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        self._dragging = False
        self._selected: QRect | None = None
        self._hover_button: str | None = None
        self._pressed_button: str | None = None
        self._done = False

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setGeometry(geometry)

    # -- coordinate mapping --
    @property
    def _scale_x(self) -> float:
        return self._image.width() / max(1, self.width())

    @property
    def _scale_y(self) -> float:
        return self._image.height() / max(1, self.height())

    def _rect_between(self, a: QPoint, b: QPoint) -> QRect | None:
        left = min(a.x(), b.x())
        top = min(a.y(), b.y())
        width = abs(b.x() - a.x())
        height = abs(b.y() - a.y())
        rect = QRect(left, top, width, height).intersected(self.rect())
        if rect.width() < 1 or rect.height() < 1:
            return None
        return rect

    def _selection_rect(self) -> QRect | None:
        """Current selection rect, live while dragging."""
        if self._dragging:
            return self._rect_between(self._origin, self._current) if self._origin is not None else None
        return self._selected

    def _source_rect(self, rect: QRect) -> QRect:
        left = int(round(rect.left() * self._scale_x))
        top = int(round(rect.top() * self._scale_y))
        right = int(round((rect.left() + rect.width()) * self._scale_x))
        bottom = int(round((rect.top() + rect.height()) * self._scale_y))
        return QRect(left, top, max(1, right - left), max(1, bottom - top)).intersected(self._image.rect())

    # -- button layout --
    def _button_layout(self) -> dict[str, QRect]:
        """Positions for ✓ / ✕ near the selection, flipped near screen edges."""
        sel = self._selected
        if sel is None:
            return {}
        d = self.BTN_SIZE
        total_w = d * 2 + self.BTN_GAP

        # Prefer below the selection, then above, then inside the bottom-right corner
        x = sel.right() + 1 - total_w
        y = sel.bottom() + 1 + self.BTN_OFFSET
        if y + d > self.height():
            y = sel.top() - self.BTN_OFFSET - d
        if y < 0:
            # Selection fills the screen: place buttons inside the bottom-right corner
            y = sel.bottom() - d - 4
        x = max(0, min(x, self.width() - total_w))
        y = max(0, min(y, self.height() - d))

        return {
            "cancel": QRect(x, y, d, d),
            "ok": QRect(x + d + self.BTN_GAP, y, d, d),
        }

    def _hit_button(self, pos: QPoint) -> str | None:
        for name, rect in self._button_layout().items():
            if rect.contains(pos):
                return name
        return None

    # -- interaction --
    def _begin(self, pos: QPoint) -> None:
        self._origin = QPoint(pos)
        self._current = QPoint(pos)
        self._dragging = True
        self._selected = None
        self.update()

    def _extend(self, pos: QPoint) -> None:
        if not self._dragging:
            return
        self._current = QPoint(pos)
        # Commit during drag so a lost mouseRelease still leaves a usable selection
        rect = self._rect_between(self._origin, self._current) if self._origin is not None else None
        if rect is not None and rect.width() >= self.MIN_SIZE and rect.height() >= self.MIN_SIZE:
            self._selected = rect
        self.update()

    def _finish(self, pos: QPoint | None = None) -> None:
        """Commit the selection; wait for ✓ or ✕ to capture."""
        if not self._dragging:
            return
        if pos is not None:
            self._current = QPoint(pos)
        rect = self._rect_between(self._origin, self._current) if self._origin is not None else None
        if rect is not None and rect.width() >= self.MIN_SIZE and rect.height() >= self.MIN_SIZE:
            self._selected = rect
        self._dragging = False
        self._origin = self._current = None
        self.update()

    def _confirm(self) -> None:
        """Crop and emit captured. Hide the overlay first: the slot may open a modal dialog."""
        if self._done:
            return
        rect = self._selected
        if rect is None:
            return
        source = self._source_rect(rect)
        if source.width() < 2 or source.height() < 2:
            return
        cropped = self._image.copy(source)
        self._dismiss()
        self.captured.emit(cropped)
        self._safe_close()

    def _cancel(self) -> None:
        if self._done:
            return
        self._dismiss()
        self.cancelled.emit()
        self._safe_close()

    def _dismiss(self) -> None:
        """Hide the overlay and mark it done, leaving the object alive for synchronous slots."""
        self._done = True
        self._dragging = False
        self._selected = None
        self._pressed_button = None
        self._hover_button = None
        self.setVisible(False)

    def _safe_close(self) -> None:
        """Close the overlay; ignore it if the main window already did."""
        try:
            self.close()
        except RuntimeError:
            pass

    @staticmethod
    def _left_button_down() -> bool:
        """Whether the physical left button is still held."""
        if sys.platform != "win32":
            return True
        try:
            return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        except Exception:
            return True

    # -- events --
    def mousePressEvent(self, event):  # noqa: N802
        if self._done:
            return
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            if self._dragging and not self._left_button_down():
                # Lost release: commit selection so the confirm button is reachable
                self._finish(self._current)
            hit = self._hit_button(pos)
            if hit is not None:
                self._pressed_button = hit
                self.update()
                return
            # Click outside: drop the selection and start over
            self._hover_button = None
            self._begin(pos)
        elif event.button() == Qt.RightButton:
            self._cancel()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._done:
            return
        pos = event.position().toPoint()
        if self._dragging:
            if not self._left_button_down():
                # Physical button is up even though mouseRelease never arrived
                self._finish(self._current)
                return
            self._extend(pos)
            return
        hit = self._hit_button(pos)
        if hit != self._hover_button:
            self._hover_button = hit
            self.setCursor(Qt.PointingHandCursor if hit else Qt.CrossCursor)
            self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802
        if self._done:
            return
        if event.button() != Qt.LeftButton:
            return
        pos = event.position().toPoint()
        if self._pressed_button is not None:
            pressed = self._pressed_button
            self._pressed_button = None
            if self._hit_button(pos) == pressed:
                if pressed == "ok":
                    self._confirm()
                else:
                    self._cancel()
                return
            self.update()
            return
        if self._dragging:
            self._finish(pos)

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if self._done:
            return
        if event.button() == Qt.LeftButton and self._selected is not None:
            self._confirm()

    def keyPressEvent(self, event):  # noqa: N802
        if self._done:
            return
        key = event.key()
        if key == Qt.Key_Escape:
            self._cancel()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and self._selected is not None:
            self._confirm()
            return
        super().keyPressEvent(event)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)

    # -- painting --
    def refresh_theme(self) -> None:
        """Repaint the overlay after a theme change."""
        self.update()

    def size_tag(self) -> tuple[str, QRect] | None:
        """Text and position of the selection size label, or None."""
        rect = self._selection_rect()
        if rect is None:
            return None
        source = self._source_rect(rect)
        text = f"{source.width()} × {source.height()} px"
        metrics = QFontMetrics(self.font())
        box = metrics.boundingRect(text).adjusted(-10, -4, 10, 4)
        anchor_x = min(max(rect.left(), 6), max(6, self.width() - box.width() - 6))
        anchor_y = rect.top() - box.height() - 6
        if anchor_y < 6:
            anchor_y = min(rect.top() + 6, self.height() - box.height() - 6)
        box.moveTopLeft(QPoint(anchor_x, anchor_y))
        # Keep clear of the top hint bar
        hint = self.hint_bar()[1]
        if box.intersects(hint):
            box.moveTopLeft(QPoint(anchor_x, min(hint.bottom() + 6, self.height() - box.height() - 6)))
        return text, box

    def hint_bar(self) -> tuple[str, QRect]:
        """Text and position of the top hint bar."""
        if self._selected is not None:
            text = "点击 ✓ 确认截图 · ✕ 取消（Enter 确认 / Esc 取消）"
        else:
            text = "拖动框选二维码区域 · 松手后点右下角 ✓ 确认 · Esc / 右键取消"
        metrics = QFontMetrics(self.font())
        box = metrics.boundingRect(text).adjusted(-18, -9, 18, 9)
        box.moveCenter(QPoint(self.width() // 2, 54))
        return text, box

    def _draw_chip(self, painter: QPainter, box, text: str, colors: dict) -> None:
        """Draw a themed label background."""
        painter.setPen(QPen(colors["chip_border"], 1))
        painter.setBrush(colors["chip"])
        painter.drawRoundedRect(box, 8, 8)
        painter.setPen(colors["text"])
        painter.drawText(box, Qt.AlignCenter, text)

    def _draw_action_buttons(self, painter: QPainter, colors: dict) -> None:
        """Draw the ✓ / ✕ buttons with a fixed high-contrast fill."""
        layout = self._button_layout()
        if not layout:
            return
        for name, rect in layout.items():
            fill = colors["danger_fill"] if name == "cancel" else colors["ok_fill"]
            if self._pressed_button == name:
                fill = fill.darker(118)
            elif self._hover_button == name:
                fill = fill.lighter(112)

            # Drop shadow so buttons show up on any background
            painter.setPen(Qt.NoPen)
            shadow = QColor(0, 0, 0, 90)
            painter.setBrush(shadow)
            painter.drawEllipse(rect.adjusted(1, 2, 1, 2))

            painter.setPen(QPen(QColor(255, 255, 255, 210), 2))
            painter.setBrush(fill)
            painter.drawEllipse(rect)

            # Hand-drawn paths; ✓ / ✕ may be missing from some fonts
            painter.setPen(QPen(QColor(255, 255, 255), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            cx, cy = rect.center().x() + 0.5, rect.center().y() + 0.5
            r = rect.width() / 2
            if name == "ok":
                path = QPainterPath()
                path.moveTo(cx - r * 0.46, cy + r * 0.04)
                path.lineTo(cx - r * 0.14, cy + r * 0.34)
                path.lineTo(cx + r * 0.48, cy - r * 0.32)
                painter.drawPath(path)
            else:
                painter.drawLine(
                    QPoint(int(cx - r * 0.34), int(cy - r * 0.34)),
                    QPoint(int(cx + r * 0.34), int(cy + r * 0.34)),
                )
                painter.drawLine(
                    QPoint(int(cx + r * 0.34), int(cy - r * 0.34)),
                    QPoint(int(cx - r * 0.34), int(cy + r * 0.34)),
                )

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawImage(self.rect(), self._image)

        colors = overlay_palette()

        # Dim the whole screen
        painter.fillRect(self.rect(), colors["scrim"])

        rect = self._selection_rect()
        if rect is not None:
            # Restore original brightness inside the selection
            source = self._source_rect(rect)
            painter.drawImage(rect, self._image, source)
            pen = QPen(colors["accent"])
            pen.setWidth(2)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(rect.adjusted(0, 0, -1, -1))

            # Show the cropped image's pixel size
            tag = self.size_tag()
            if tag is not None:
                self._draw_chip(painter, tag[1], tag[0], colors)

        # Hint bar is always visible
        hint = self.hint_bar()
        self._draw_chip(painter, hint[1], hint[0], colors)

        # Show ✓ / ✕ only after the selection is committed
        if self._selected is not None and not self._dragging:
            self._draw_action_buttons(painter, colors)
        painter.end()
