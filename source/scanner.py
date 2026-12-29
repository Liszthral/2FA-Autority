"""Camera capture via Qt Multimedia and QR decoding via zbar."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtMultimedia import (
    QCamera,
    QMediaCaptureSession,
    QMediaDevices,
    QVideoFrame,
    QVideoSink,
)
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

import theme
from qrdecode import decode_qr

_DETECT_MAX_WIDTH = 640


class CameraSession(QObject):
    """Throttle preview to 30fps and decode every second frame."""

    frame_ready = Signal(QImage)
    code_found = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._camera: QCamera | None = None
        self._session: QMediaCaptureSession | None = None
        self._sink: QVideoSink | None = None
        self._active = False
        self._frame_index = 0
        self._last_emit = 0.0

    # -- lifecycle --
    def start(self) -> None:
        if self._active:
            return
        try:
            camera_info = QMediaDevices.defaultVideoInput()
        except Exception:
            camera_info = None
        if camera_info is None or camera_info.isNull():
            self.failed.emit("未检测到摄像头")
            return
        try:
            camera = QCamera(camera_info, self)
            session = QMediaCaptureSession(self)
            sink = QVideoSink(self)
            session.setCamera(camera)
            session.setVideoSink(sink)
            sink.videoFrameChanged.connect(self._on_frame)
            camera.errorOccurred.connect(self._on_error)
            self._camera, self._session, self._sink = camera, session, sink
            self._active = True
            self._frame_index = 0
            self._last_emit = 0.0
            camera.start()
        except Exception as exc:  # noqa: BLE001 - camera driver exceptions vary
            self._cleanup()
            self.failed.emit(f"无法打开摄像头：{exc}")

    def stop(self) -> None:
        self._active = False
        self._cleanup()

    def _cleanup(self) -> None:
        sink = self._sink
        camera = self._camera
        session = self._session
        self._sink = None
        self._camera = None
        self._session = None
        if sink is not None:
            try:
                sink.videoFrameChanged.disconnect(self._on_frame)
            except Exception:
                pass
            sink.deleteLater()
        if camera is not None:
            try:
                camera.stop()
                camera.errorOccurred.disconnect(self._on_error)
            except Exception:
                pass
            camera.deleteLater()
        if session is not None:
            session.deleteLater()

    # -- slots ------------------------------------------------------
    def _on_error(self, error, message: str = "") -> None:
        if not self._active:
            return
        self._active = False
        self._cleanup()
        self.failed.emit(message or "摄像头打开失败")

    def _on_frame(self, frame: QVideoFrame) -> None:
        if not self._active or not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        self._frame_index += 1

        # Decode every other frame; keep the preview smooth
        if self._frame_index % 2 == 1:
            small = image
            if image.width() > _DETECT_MAX_WIDTH:
                scale = _DETECT_MAX_WIDTH / image.width()
                small = image.scaled(
                    _DETECT_MAX_WIDTH,
                    max(1, int(image.height() * scale)),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            value = decode_qr(small, deep=(self._frame_index % 8 == 1))
            if value:
                self.frame_ready.emit(image.mirrored(True, False))
                self.code_found.emit(value)
                if self._active:
                    self.stop()
                return

        now = time.time()
        if now - self._last_emit >= 1 / 30:
            self._last_emit = now
            # Mirror the preview
            self.frame_ready.emit(image.mirrored(True, False))


class ScanView(QWidget):
    """Embedded camera preview; starts only when the user enables it."""

    code_detected = Signal(str)
    status_changed = Signal(str)

    PLACEHOLDER = "摄像头未开启"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: CameraSession | None = None
        self._active = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.preview = QLabel(self.PLACEHOLDER)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(260)
        self.preview.setStyleSheet(
            f"background: {theme.PREVIEW_BG}; border: 1px solid {theme.BORDER};"
            f"border-radius: 12px; color: {theme.TEXT_MUTED}; font-size: 13px;"
        )
        layout.addWidget(self.preview, 1)

        self.toggle_button = QPushButton("开启摄像头")
        self.toggle_button.setObjectName("primary")
        self.toggle_button.setMinimumHeight(36)
        self.toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_button.clicked.connect(self._toggle)
        layout.addWidget(self.toggle_button)

        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    # -- lifecycle --
    def _toggle(self) -> None:
        if self._active:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self.status.setText("正在打开摄像头…")
        self.toggle_button.setText("关闭摄像头")
        worker = CameraSession(self)
        self._worker = worker
        worker.frame_ready.connect(self._on_frame)
        worker.code_found.connect(self._on_code)
        worker.failed.connect(self._on_failed)
        worker.start()

    def stop(self) -> None:
        self._active = False
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.stop()
            worker.deleteLater()
        self.preview.setPixmap(QPixmap())
        self.preview.setText(self.PLACEHOLDER)
        self.toggle_button.setText("开启摄像头")
        self.status.setText("")

    # -- slots --
    def _on_frame(self, image: QImage) -> None:
        if self.status.text().startswith("正在打开"):
            self.status.setText("")
        if self.preview.width() < 8:
            return
        pixmap = QPixmap.fromImage(image)
        self.preview.setPixmap(
            pixmap.scaled(
                self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _on_code(self, value: str) -> None:
        self.status.setText("")
        self.status_changed.emit(value)
        self.code_detected.emit(value)

    def _on_failed(self, message: str) -> None:
        self._active = False
        self._worker = None
        self.preview.setPixmap(QPixmap())
        self.preview.setText(self.PLACEHOLDER)
        self.toggle_button.setText("开启摄像头")
        self.status.setText(message)
