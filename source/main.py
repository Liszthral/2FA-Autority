"""2FA Authority entry point."""

from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication

import theme
from main_window import MainWindow


def build_icon(size: int = 128) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)

    rect = QRectF(2, 2, size - 4, size - 4)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor("#5C99FF"))
    gradient.setColorAt(1.0, QColor("#3B5BDB"))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawRoundedRect(rect, size * 0.24, size * 0.24)

    # single-instance lock
    pen = QPen(QColor(255, 255, 255, 235))
    pen.setWidthF(size * 0.075)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    arc = QRectF(size * 0.30, size * 0.20, size * 0.40, size * 0.40)
    painter.drawArc(arc, 0, 180 * 16)
    painter.setBrush(QColor(255, 255, 255, 235))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(QRectF(size * 0.28, size * 0.40, size * 0.44, size * 0.34),
                            size * 0.08, size * 0.08)
    painter.setBrush(QColor("#3B5BDB"))
    painter.drawEllipse(QPointF(size * 0.5, size * 0.56), size * 0.055, size * 0.055)
    painter.end()
    return QIcon(pixmap)


def main() -> int:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("local.2fa.authority")
        except Exception:
            pass

    QApplication.setApplicationName("2FA Authority")
    QApplication.setOrganizationName("2FA Authority")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setStyleSheet(theme.QSS)
    app.setWindowIcon(build_icon())

    window = MainWindow()
    window.setWindowIcon(app.windowIcon())
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
