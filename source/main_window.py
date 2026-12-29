"""Main window: account list and live codes."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPoint, QPointF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction, QColor, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPainterPath,
    QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMenu, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

import settings
import theme
import totp as totp_core
import vault
from dialogs import (
    AboutDialog, AddAccountDialog, EditAccountDialog, HotkeyDialog,
    RecoveryDialog, SettingsDialog,
)
from lan_sync import SyncWorker
from qrdecode import decode_qr
from snipper import GlobalHotkey, Snipper, canonical_hotkey, grab_virtual_desktop, parse_hotkey
from widgets import AccountCard, Toast


def decode_screenshot(image: QImage) -> str:
    """Decode a QR code from a cropped screenshot."""
    if image.isNull() or image.width() < 4 or image.height() < 4:
        return ""
    return decode_qr(image)


def _theme_icon(dark: bool, size: int = 18) -> QIcon:
    """Sun icon in dark mode, moon icon in light mode."""
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    color = QColor(theme.TEXT_MUTED)
    center = QPointF(size / 2, size / 2)
    if dark:
        pen = QPen(color)
        pen.setWidthF(1.5)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(color)
        painter.drawEllipse(center, 2.4, 2.4)
        for i in range(8):
            ang = i * math.pi / 4
            painter.drawLine(
                QPointF(center.x() + math.cos(ang) * 5.2, center.y() + math.sin(ang) * 5.2),
                QPointF(center.x() + math.cos(ang) * 7.2, center.y() + math.sin(ang) * 7.2),
            )
    else:
        path = QPainterPath()
        path.addEllipse(center, 6.2, 6.2)
        cut = QPainterPath()
        cut.addEllipse(QPointF(center.x() + 3.4, center.y() - 2.6), 5.4, 5.4)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPath(path.subtracted(cut))
    painter.end()
    return QIcon(pixmap)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("2FA Authority")
        self.resize(448, 700)
        self.setMinimumSize(400, 520)

        self.settings = settings.load_settings()
        theme.set_mode(self.settings.get("theme", "dark"))
        self.snip_sequence = canonical_hotkey(self.settings.get("hotkey", "")) or settings.DEFAULT_HOTKEY

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(theme.QSS)
        self.setStyleSheet(theme.QSS)

        self.accounts: list[dict] = vault.load()
        self.cards: list[AccountCard] = []
        self._query = ""
        self._snip_active = False
        self.snipper: Snipper | None = None
        self._hotkey_ok = False
        self.hotkey: GlobalHotkey | None = None
        self._sync_status = "同步未启用"
        self.sync: SyncWorker | None = None

        self._build_ui()
        self._rebuild_cards()

        self.toast = Toast(self)
        self._start_sync()

        self.ticker = QTimer(self)
        self.ticker.setInterval(120)
        self.ticker.timeout.connect(self._tick)
        self.ticker.start()

        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._add_account)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Escape"), self, activated=self._clear_search)
        # Global hotkey may be taken; the same combo still works inside the window
        self.snip_shortcut = QShortcut(QKeySequence(self.snip_sequence), self, activated=self._on_hotkey)

        self._register_hotkey()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown)

    def _register_hotkey(self, on_failure=None) -> None:
        parsed = parse_hotkey(self.snip_sequence) or parse_hotkey(settings.DEFAULT_HOTKEY)
        hk = GlobalHotkey(vk=parsed[1], mods=parsed[0], parent=self)
        hk.activated.connect(self._on_hotkey)
        hk.failed.connect(on_failure if on_failure is not None else self._on_hotkey_failed)
        self.hotkey = hk
        hk.start()

    def _stop_hotkey(self) -> None:
        """Stop the hotkey thread and wait until it unregisters the key."""
        old = self.hotkey
        self.hotkey = None
        if old is None:
            return
        old.stop()
        if not old.wait(3000):
            old.terminate()
            old.wait(500)
        old.deleteLater()

    # -- UI --
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.title_label = QLabel("验证器")
        self.title_label.setObjectName("title")
        self.subtitle_label = QLabel("")
        self.subtitle_label.setObjectName("hint")
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.subtitle_label)
        header.addLayout(title_col, 1)

        self.theme_button = QPushButton()
        self.theme_button.setObjectName("icon")
        self.theme_button.setFixedSize(34, 34)
        self.theme_button.setIconSize(QSize(18, 18))
        self.theme_button.setCursor(Qt.PointingHandCursor)
        self.theme_button.clicked.connect(self._toggle_theme)
        header.addWidget(self.theme_button, 0, Qt.AlignTop)

        self.add_button = QPushButton("+")
        self.add_button.setObjectName("add")
        self.add_button.setFixedSize(34, 34)
        self.add_button.setToolTip("添加账号")
        self.add_button.setCursor(Qt.PointingHandCursor)
        self.add_button.clicked.connect(self._add_account)
        header.addWidget(self.add_button, 0, Qt.AlignTop)

        self.more_button = QPushButton("⋯")
        self.more_button.setObjectName("icon")
        self.more_button.setFixedSize(34, 34)
        self.more_button.setStyleSheet("font-size: 21px; padding-bottom: 6px;")
        self.more_button.setToolTip("更多")
        self.more_button.setCursor(Qt.PointingHandCursor)
        self.more_button.clicked.connect(self._show_app_menu)
        header.addWidget(self.more_button, 0, Qt.AlignTop)
        root.addLayout(header)
        self._update_theme_button()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search)
        root.addWidget(self.search_edit)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self.list_layout = QVBoxLayout(holder)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(8)

        self.empty_state = QFrame()
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(20, 48, 20, 48)
        empty_layout.setSpacing(6)
        empty_title = QLabel("还没有账号")
        empty_title.setAlignment(Qt.AlignCenter)
        empty_title.setStyleSheet("font-size: 15px; font-weight: 600; background: transparent;")
        empty_hint = QLabel("点右上角 + 添加")
        empty_hint.setAlignment(Qt.AlignCenter)
        empty_hint.setObjectName("hint")
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(empty_hint)

        self.list_layout.addWidget(self.empty_state)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(holder)
        root.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        self.sync_label = QLabel("")
        self.sync_label.setObjectName("hint")
        footer.addWidget(self.sync_label)
        footer.addStretch(1)
        self.hotkey_button = QPushButton()
        self.hotkey_button.setObjectName("flat")
        self.hotkey_button.setCursor(Qt.PointingHandCursor)
        self.hotkey_button.setToolTip("点击修改快捷键")
        self.hotkey_button.clicked.connect(self._edit_hotkey)
        footer.addWidget(self.hotkey_button)
        root.addLayout(footer)
        self._update_hotkey_label()

    def _update_theme_button(self) -> None:
        dark = theme.current_mode() == "dark"
        self.theme_button.setIcon(_theme_icon(dark))
        self.theme_button.setToolTip("切换到亮色" if dark else "切换到暗色")

    def _update_hotkey_label(self) -> None:
        self.hotkey_button.setText(f"截图识别  {self.snip_sequence}")

    # -- sync --
    def _start_sync(self) -> None:
        worker = SyncWorker(self)
        worker.status_changed.connect(self._on_sync_status)
        worker.synced.connect(self._on_sync_synced)
        worker.peers_changed.connect(self._on_sync_peers)
        self.sync = worker
        worker.start()

    def _reload_sync(self) -> None:
        old = self.sync
        self.sync = None
        if old is not None:
            old.stop()
            old.deleteLater()
        self._start_sync()

    def _sync_now(self) -> None:
        if self.sync and self.sync.isRunning():
            self.sync.mark_dirty()
        else:
            self.toast.show_message("请先在设置中开启同步")

    def _on_sync_status(self, text: str) -> None:
        self._sync_status = text
        self.sync_label.setText(text if text != "同步未启用" else "")

    def _on_sync_peers(self, count: int) -> None:
        if count and "设备" not in self._sync_status:
            self._on_sync_status(f"局域网同步 · 发现 {count} 台设备")

    def _on_sync_synced(self, _count: int) -> None:
        self.accounts = vault.load()
        self._rebuild_cards()

    def _apply_import(self, accounts: list[dict], tombstones: list[dict], replace: bool) -> None:
        if replace:
            clean = [e for e in (vault.sanitize(a) for a in accounts) if e]
            doc = vault.load_doc()
            doc["accounts"] = clean
            doc["tombstones"] = tombstones
            vault.save_doc(doc)
            self.accounts = clean
        else:
            self.accounts = vault.merge_backup(accounts, tombstones)
        self._rebuild_cards()
        if self.sync:
            self.sync.mark_dirty()
        self.toast.show_message(f"已载入 {len(accounts)} 个账号")

    def _open_settings(self) -> None:
        dialog = SettingsDialog(
            self.accounts,
            self,
            status_text=self._sync_status,
            on_sync_changed=self._reload_sync,
            on_sync_now=self._sync_now,
            on_import=self._apply_import,
            hotkey_text=self.snip_sequence,
            on_hotkey_change=self._apply_hotkey,
        )
        dialog.exec()

    # -- list --
    def _visible_accounts(self) -> list[dict]:
        if not self._query:
            return self.accounts
        q = self._query.lower()
        return [
            a for a in self.accounts
            if q in (a.get("issuer") or "").lower()
            or q in (a.get("account") or "").lower()
            or q in (a.get("note") or "").lower()
        ]

    def _rebuild_cards(self) -> None:
        for card in self.cards:
            self.list_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self.cards.clear()

        visible = self._visible_accounts()
        insert_at = self.list_layout.indexOf(self.empty_state)
        for entry in visible:
            card = AccountCard(entry)
            card.copy_requested.connect(self._copy_code)
            card.keys_requested.connect(self._manage_keys)
            card.menu_requested.connect(self._show_menu)
            self.list_layout.insertWidget(insert_at, card)
            insert_at += 1
            self.cards.append(card)

        if self.accounts:
            self.empty_state.hide()
        else:
            self.empty_state.show()

        total = len(self.accounts)
        if self._query and total:
            self.subtitle_label.setText(f"{len(visible)} / {total} 个账号")
        else:
            self.subtitle_label.setText(f"{total} 个账号" if total else "")

        self._tick()

    def _tick(self) -> None:
        now = time.time()
        for card in self.cards:
            card.update_time(now)

    # -- actions --
    def _on_search(self, text: str) -> None:
        self._query = text.strip()
        self._rebuild_cards()

    def _focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _clear_search(self) -> None:
        if self.search_edit.text():
            self.search_edit.clear()

    def _copy_code(self, entry_id: str) -> None:
        for card in self.cards:
            if card.entry.get("id") == entry_id:
                code = card.current_code()
                if not code:
                    self.toast.show_message("验证码生成失败，请检查密钥")
                    return
                QGuiApplication.clipboard().setText(code)
                self.toast.show_message(f"已复制 {totp_core.format_code(code)}")
                return

    def _show_menu(self, entry_id: str, pos: QPoint) -> None:
        entry = next((a for a in self.accounts if a.get("id") == entry_id), None)
        if entry is None:
            return
        menu = QMenu(self)
        act_keys = QAction("密钥管理…", menu)
        act_keys.triggered.connect(lambda: self._manage_keys(entry_id))
        act_edit = QAction("编辑…", menu)
        act_edit.triggered.connect(lambda: self._edit_account(entry_id))
        menu.addAction(act_keys)
        menu.addAction(act_edit)
        menu.addSeparator()
        act_delete = QAction("删除", menu)
        act_delete.triggered.connect(lambda: self._delete_account(entry_id))
        menu.addAction(act_delete)
        menu.exec(pos)

    def _show_app_menu(self) -> None:
        menu = QMenu(self)
        act_snip = QAction(f"截图识别（{self.snip_sequence}）", menu)
        act_snip.triggered.connect(self._on_hotkey)
        act_add = QAction("添加账号", menu)
        act_add.triggered.connect(self._add_account)
        act_hotkey = QAction("修改快捷键…", menu)
        act_hotkey.triggered.connect(self._edit_hotkey)
        act_settings = QAction("设置…", menu)
        act_settings.triggered.connect(self._open_settings)
        act_open = QAction("打开数据目录", menu)
        act_open.triggered.connect(self._open_data_dir)
        act_about = QAction("关于", menu)
        act_about.triggered.connect(self._show_about)
        menu.addAction(act_snip)
        menu.addAction(act_add)
        menu.addAction(act_hotkey)
        menu.addAction(act_settings)
        menu.addSeparator()
        menu.addAction(act_open)
        menu.addAction(act_about)
        menu.exec(self.more_button.mapToGlobal(QPoint(0, self.more_button.height() + 4)))

    def _toggle_theme(self) -> None:
        mode = "light" if theme.current_mode() == "dark" else "dark"
        theme.set_mode(mode)
        self.settings["theme"] = mode
        settings.save_settings(self.settings)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(theme.QSS)
        self.setStyleSheet(theme.QSS)
        self._update_theme_button()
        self._rebuild_cards()
        if self.snipper is not None:  # Repaint the overlay too when the theme changes
            self.snipper.refresh_theme()

    def _edit_hotkey(self) -> None:
        dialog = HotkeyDialog(self.snip_sequence, self)
        if dialog.exec() != QDialog.Accepted or not dialog.hotkey:
            return
        self._apply_hotkey(dialog.hotkey)

    def _apply_hotkey(self, text: str) -> None:
        canonical = canonical_hotkey(text)
        if not canonical or canonical == self.snip_sequence:
            return
        previous = self.snip_sequence
        self._stop_hotkey()
        self.snip_sequence = canonical
        self.settings["hotkey"] = canonical
        settings.save_settings(self.settings)
        self._update_hotkey_label()
        self.snip_shortcut.setKey(QKeySequence(canonical))

        self._register_hotkey(
            on_failure=lambda message: self._rollback_hotkey(previous, message)
        )
        self.toast.show_message(f"快捷键已改为 {canonical}")

    def _open_data_dir(self) -> None:
        import os
        import subprocess

        vault.DATA_DIR.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(vault.DATA_DIR))  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", str(vault.DATA_DIR)])  # noqa: S603

    def _show_about(self) -> None:
        AboutDialog(len(self.accounts), self).exec()

    def _add_account(self) -> None:
        dialog = AddAccountDialog(self)
        if dialog.exec() != AddAccountDialog.Accepted or not dialog.entry:
            return
        self._store_entry(dialog.entry)

    def _store_entry(self, entry: dict) -> bool:
        for existing in self.accounts:
            if existing.get("secret") == entry.get("secret"):
                self.toast.show_message(f"该密钥已存在：{existing.get('issuer', '')}")
                return False
        self.accounts.append(entry)
        self._persist()
        self.search_edit.clear()
        self._rebuild_cards()
        self.toast.show_message(f"已添加 {entry.get('issuer', '')}")
        return True

    # -- screenshot recognition --
    def _on_hotkey(self) -> None:
        if self._snip_active:
            return
        if QApplication.activeModalWidget() is not None:
            return
        self._start_snip()

    def _on_hotkey_failed(self, message: str) -> None:
        self._hotkey_ok = False
        QTimer.singleShot(
            700,
            lambda: self.toast.show_message(
                f"{message}，窗口内仍可按 {self.snip_sequence}", 2600
            ),
        )

    def _rollback_hotkey(self, previous: str, message: str) -> None:
        """Restore the previous hotkey when registration fails."""
        self._stop_hotkey()
        self.snip_sequence = previous
        self.settings["hotkey"] = previous
        settings.save_settings(self.settings)
        self._update_hotkey_label()
        self.snip_shortcut.setKey(QKeySequence(previous))
        self._register_hotkey()
        self.toast.show_message(f"{message}，已恢复为 {previous}", 3200)

    def _start_snip(self) -> None:
        """Hide the window before grabbing the screen."""
        if self._snip_active:
            return
        self._snip_active = True
        self._snip_was_maximized = self.isMaximized()
        self._close_snipper()
        self.hide()
        QTimer.singleShot(260, self._open_snipper)

    def _open_snipper(self) -> None:
        if not self._snip_active or not self.isHidden():
            return
        image, geometry = grab_virtual_desktop()
        snipper = Snipper(image, geometry)
        snipper.captured.connect(self._on_snipped)
        snipper.cancelled.connect(self._on_snip_cancelled)
        snipper.destroyed.connect(
            lambda obj=None, s=snipper: self._on_snipper_destroyed(s)
        )
        self.snipper = snipper
        snipper.show()

    def _on_snipper_destroyed(self, snipper=None) -> None:
        """Clear the overlay ref, but only if it is still the current one."""
        if snipper is None or snipper is self.snipper:
            self.snipper = None

    def _on_snip_cancelled(self) -> None:
        self._close_snipper()
        self._finish_snip()

    def _on_snipped(self, image: QImage) -> None:
        # Hide the overlay before restoring the window; it is topmost and covers dialogs
        self._close_snipper()
        self._finish_snip()
        self._handle_snipped_image(image)

    def _close_snipper(self) -> None:
        """Hide and close the fullscreen overlay if present."""
        snipper = self.snipper
        if snipper is None:
            return
        self.snipper = None
        try:
            snipper.setVisible(False)
            snipper.close()
        except RuntimeError:
            pass  # C++ object already deleted

    def _finish_snip(self) -> None:
        self._snip_active = False
        if getattr(self, "_snip_was_maximized", False):
            self.showMaximized()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _handle_snipped_image(self, image: QImage) -> None:
        value = decode_screenshot(image)
        if not value:
            self._snip_failed(image, "没有识别到二维码。")
            return
        try:
            parsed = totp_core.parse_uri(value)
        except totp_core.TotpError as exc:
            self._snip_failed(image, f"二维码不是可导入的 TOTP 账号：\n{exc}")
            return
        entry = vault.new_entry(
            parsed["issuer"], parsed["account"], parsed["secret"],
            parsed["period"], parsed["digits"], parsed["algorithm"],
        )
        self._store_entry(entry)

    def _snip_failed(self, image: QImage, message: str) -> None:
        # Clear any leftover overlay before showing a dialog
        self._close_snipper()
        box = QMessageBox(self)
        box.setWindowModality(Qt.WindowModal)
        box.setWindowTitle("截图识别")
        box.setText(message)
        preview = image.scaled(360, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        box.setIconPixmap(QPixmap.fromImage(preview))
        retry = box.addButton("重新截图", QMessageBox.AcceptRole)
        manual = box.addButton("手动输入", QMessageBox.ActionRole)
        box.addButton("关闭", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is retry:
            QTimer.singleShot(0, self._start_snip)
        elif clicked is manual:
            QTimer.singleShot(0, self._add_account)

    def _shutdown(self) -> None:
        self._snip_active = False
        sync = getattr(self, "sync", None)
        if sync is not None:
            sync.stop()
            self.sync = None
        self._close_snipper()
        hotkey = getattr(self, "hotkey", None)
        if hotkey is not None:
            self._stop_hotkey()

    def _edit_account(self, entry_id: str) -> None:
        entry = next((a for a in self.accounts if a.get("id") == entry_id), None)
        if entry is None:
            return
        dialog = EditAccountDialog(entry, self)
        if dialog.exec() != EditAccountDialog.Accepted:
            return
        entry.update({k: dialog.entry[k] for k in ("issuer", "account", "note")})
        vault.touch(entry)
        self._persist()
        self._rebuild_cards()

    def _delete_account(self, entry_id: str) -> None:
        entry = next((a for a in self.accounts if a.get("id") == entry_id), None)
        if entry is None:
            return
        answer = QMessageBox.question(
            self,
            "删除账号",
            f"确定删除「{entry.get('issuer', '')}」？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        vault.mark_deleted(entry_id)
        self.accounts = [a for a in self.accounts if a.get("id") != entry_id]
        self._rebuild_cards()
        if self.sync:
            self.sync.mark_dirty()
        self.toast.show_message("已删除")

    def _manage_keys(self, entry_id: str) -> None:
        entry = next((a for a in self.accounts if a.get("id") == entry_id), None)
        if entry is None:
            return
        dialog = RecoveryDialog(entry, self)
        if dialog.exec() != RecoveryDialog.Accepted or dialog.text is None:
            return
        entry["recovery_codes"] = dialog.text
        vault.touch(entry)
        self._persist()
        self._rebuild_cards()
        self.toast.show_message("已保存救急码")

    def _persist(self) -> None:
        try:
            vault.save(self.accounts)
            if self.sync:
                self.sync.mark_dirty()
        except Exception as exc:  # Surface write failures to the user
            QMessageBox.critical(self, "保存失败", f"无法写入保险库：\n{exc}")

    # -- window events --
    def closeEvent(self, event):  # noqa: N802
        self._shutdown()
        super().closeEvent(event)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if self.toast.isVisible():
            self.toast.reposition()

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not self.search_edit.hasFocus():
            self._add_account()
            return
        super().keyPressEvent(event)


def run() -> int:
    QApplication.setApplicationName("2FA Authority")
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(theme.QSS)
    window = MainWindow()
    window.show()
    return app.exec()
