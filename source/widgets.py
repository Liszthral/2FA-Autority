"""Account card, countdown ring and toast widgets."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import theme
import totp


class RingTimer(QWidget):
    """Circular countdown for the remaining period seconds."""

    def __init__(self, diameter: int = 28, parent=None):
        super().__init__(parent)
        self._fraction = 1.0
        self._text = ""
        self._color = theme.ACCENT
        self.setFixedSize(diameter, diameter)

    def set_state(self, fraction: float, seconds: int) -> None:
        fraction = max(0.0, min(1.0, fraction))
        color = theme.DANGER if seconds <= 5 else (theme.WARN if seconds <= 10 else theme.ACCENT)
        text = str(max(0, seconds))
        if (round(fraction, 3), text, color) == (round(self._fraction, 3), self._text, self._color):
            return
        self._fraction = fraction
        self._text = text
        self._color = color
        self.update()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)

        track = QPen(QColor(theme.RING_TRACK))
        track.setWidthF(2.6)
        painter.setPen(track)
        painter.drawEllipse(rect)

        if self._fraction > 0.001:
            arc = QPen(QColor(self._color))
            arc.setWidthF(2.6)
            arc.setCapStyle(Qt.RoundCap)
            painter.setPen(arc)
            painter.drawArc(rect, 90 * 16, int(-360 * 16 * self._fraction))

        font = QFont(self.font())
        font.setPointSizeF(7.2)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(self._color if self._fraction < 0.34 else theme.TEXT_MUTED))
        painter.drawText(self.rect(), Qt.AlignCenter, self._text)


class Avatar(QLabel):
    """Circular initial-letter avatar."""

    def __init__(self, text: str, color: str, size: int = 36, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        font = QFont(self.font())
        font.setPointSizeF(size * 0.4)
        font.setBold(True)
        self.setFont(font)
        self.setText((text or "?").strip()[:1].upper())
        self.setStyleSheet(
            f"background: {color}; color: #FFFFFF; border: none; border-radius: {size // 2}px;"
        )


class AccountCard(QFrame):
    """One account: name, code, copy button and countdown."""

    copy_requested = Signal(str)
    keys_requested = Signal(str)
    menu_requested = Signal(str, QPoint)

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self.entry = entry
        self._last_code = ""
        self._counter: int | None = None
        self._warn_state = False
        self._error_state = False
        self.setObjectName("card")

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(9)

        self.avatar = Avatar(entry.get("issuer") or entry.get("account"), theme.avatar_color(entry.get("issuer", "")))
        row.addWidget(self.avatar, 0, Qt.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        self.name_label = QLabel(entry.get("issuer") or "未命名")
        self.name_label.setObjectName("cardName")
        self.account_label = QLabel(self._display_account())
        self.account_label.setObjectName("cardAccount")
        text_col.addWidget(self.name_label)
        text_col.addWidget(self.account_label)
        row.addLayout(text_col, 1)

        self.code_label = QLabel("— — —")
        self.code_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.code_label.setObjectName("cardCode")
        row.addWidget(self.code_label, 0, Qt.AlignVCenter)

        self.copy_button = QPushButton("复制")
        self.copy_button.setObjectName("copy")
        self.copy_button.setFixedHeight(26)
        self.copy_button.setCursor(Qt.PointingHandCursor)
        self.copy_button.setToolTip("复制验证码")
        self.copy_button.clicked.connect(self._emit_copy)
        row.addWidget(self.copy_button, 0, Qt.AlignVCenter)

        self.keys_button = QPushButton("密钥")
        self.keys_button.setObjectName("keys")
        self.keys_button.setFixedHeight(26)
        self.keys_button.setCursor(Qt.PointingHandCursor)
        self.keys_button.setToolTip("救急码 / 恢复密钥")
        self.keys_button.clicked.connect(self._emit_keys)
        row.addWidget(self.keys_button, 0, Qt.AlignVCenter)

        self.ring = RingTimer(28)
        row.addWidget(self.ring, 0, Qt.AlignVCenter)

        self._apply_code_style(warn=False)
        self._update_keys_style()

    def _update_keys_style(self) -> None:
        has_codes = bool((self.entry.get("recovery_codes") or "").strip())
        self.keys_button.setProperty("hasCodes", "true" if has_codes else "false")
        style = self.keys_button.style()
        style.unpolish(self.keys_button)
        style.polish(self.keys_button)

    # -- data --
    def _display_account(self) -> str:
        account = (self.entry.get("account") or "").strip()
        issuer = (self.entry.get("issuer") or "").strip()
        if account and account.lower() != issuer.lower():
            return account
        return f"每 {self.entry.get('period', 30)} 秒"

    def current_code(self) -> str:
        try:
            return totp.totp(
                self.entry["secret"],
                period=self.entry.get("period", 30),
                digits=self.entry.get("digits", 6),
                algorithm=self.entry.get("algorithm", "SHA1"),
            )
        except Exception:
            return ""

    def _apply_code_style(self, *, warn: bool, error: bool = False) -> None:
        if error:
            self.code_label.setStyleSheet(
                f"font-size: 13px; background: transparent; color: {theme.DANGER};"
            )
            return
        color = theme.WARN if warn else theme.TEXT
        self.code_label.setStyleSheet(
            f"font-family: {theme.CODE_FONT}; font-size: 20px; font-weight: 600;"
            f"letter-spacing: 1px; background: transparent; color: {color};"
        )

    def update_time(self, now: float) -> None:
        period = max(1, int(self.entry.get("period", 30)))
        remaining = period - (now % period)
        counter = int(now // period)

        # Cache the code within a time step
        if counter != self._counter:
            self._counter = counter
            self._last_code = self.current_code()
            if self._last_code:
                self.code_label.setText(totp.format_code(self._last_code))

        if not self._last_code:
            if not self._error_state:
                self._error_state = True
                self.code_label.setText("密钥无效")
                self._apply_code_style(warn=False, error=True)
                self.ring.set_state(0.0, 0)
            return

        warn = remaining <= 5
        if warn != self._warn_state or self._error_state:
            self._warn_state = warn
            self._error_state = False
            self._apply_code_style(warn=warn)

        self.ring.set_state(remaining / period, math.ceil(remaining - 0.001))

    # -- events --
    def _emit_copy(self) -> None:
        self.copy_requested.emit(self.entry.get("id", ""))

    def _emit_keys(self) -> None:
        self.keys_requested.emit(self.entry.get("id", ""))

    def contextMenuEvent(self, event):  # noqa: N802
        self.menu_requested.emit(self.entry.get("id", ""), event.globalPos())


class Toast(QLabel):
    """Bottom toast notification."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.finished.connect(self.hide)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 62
        self.move(max(8, x), max(8, y))

    def show_message(self, text: str, msec: int = 1600):
        self.setText(text)
        self.adjustSize()
        self.reposition()
        self.setWindowOpacity(1.0)
        self.show()
        self.raise_()
        self._timer.start(msec)

    def _fade_out(self):
        self._anim.stop()
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.start()
