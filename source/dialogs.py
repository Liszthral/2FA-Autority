"""Dialogs for adding, editing, settings, hotkeys and recovery codes."""

from __future__ import annotations

import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QKeySequenceEdit, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

import crypto
import theme
import totp
import vault
from scanner import ScanView
from snipper import MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, format_hotkey
from vault import new_entry


def _label(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("fieldLabel")
    return lb


class AddAccountDialog(QDialog):
    """Add an account from a QR code or manual input; sets self.entry on accept."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entry: dict | None = None
        self.setWindowTitle("添加账号")
        self.setMinimumWidth(460)
        self.setStyleSheet(theme.QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel("添加账号")
        title.setObjectName("title")
        root.addWidget(title)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_scan_tab(), "扫码")
        self.tabs.addTab(self._build_manual_tab(), "手动输入")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QPushButton("添加")
        self.ok_button.setObjectName("primary")
        self.ok_button.setDefault(True)
        self.ok_button.setEnabled(False)
        self.ok_button.clicked.connect(self._submit_manual)
        bottom.addWidget(self.cancel_button)
        bottom.addWidget(self.ok_button)
        root.addLayout(bottom)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(500)
        self._preview_timer.timeout.connect(self._refresh_preview)
        self._preview_timer.start()

        self.tabs.setCurrentIndex(0)
        self._on_tab_changed(0)

    # -- build --
    def _build_scan_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(10)

        self.scan_view = ScanView()
        self.scan_view.code_detected.connect(self._on_scanned)
        layout.addWidget(self.scan_view, 1)

        paste = QPushButton("从剪贴板粘贴链接")
        paste.clicked.connect(self._paste_from_clipboard)
        layout.addWidget(paste)

        self.scan_error = QLabel("")
        self.scan_error.setWordWrap(True)
        self.scan_error.setStyleSheet(f"color: {theme.DANGER}; font-size: 12px; background: transparent;")
        self.scan_error.hide()
        layout.addWidget(self.scan_error)
        return page

    def _build_manual_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        self.issuer_edit = QLineEdit()
        self.issuer_edit.setPlaceholderText("如 GitHub")
        form.addRow(_label("名称"), self.issuer_edit)

        self.account_edit = QLineEdit()
        self.account_edit.setPlaceholderText("如 you@example.com")
        form.addRow(_label("账号"), self.account_edit)

        self.secret_edit = QLineEdit()
        self.secret_edit.setPlaceholderText("Base32 密钥")
        form.addRow(_label("密钥"), self.secret_edit)

        self.uri_edit = QLineEdit()
        self.uri_edit.setPlaceholderText("粘贴 otpauth:// 链接")
        form.addRow(_label("链接"), self.uri_edit)
        layout.addLayout(form)

        advanced = QHBoxLayout()
        advanced.setSpacing(8)
        self.period_spin = QSpinBox()
        self.period_spin.setRange(1, 300)
        self.period_spin.setValue(30)
        self.period_spin.setSuffix(" 秒")
        self.digits_spin = QSpinBox()
        self.digits_spin.setRange(6, 10)
        self.digits_spin.setValue(6)
        self.digits_spin.setSuffix(" 位")
        self.algo_box = QComboBox()
        self.algo_box.addItems(["SHA1", "SHA256", "SHA512"])
        for widget, name in ((self.period_spin, "周期"), (self.digits_spin, "位数"), (self.algo_box, "算法")):
            advanced.addWidget(_label(name))
            advanced.addWidget(widget)
            advanced.addSpacing(6)
        advanced.addStretch(1)
        layout.addLayout(advanced)

        self.preview = QLabel("输入密钥后显示验证码")
        self.preview.setObjectName("hint")
        self.preview.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 12px; background: {theme.SURFACE};"
            f"border: 1px solid {theme.BORDER}; border-radius: 9px; padding: 9px 11px;"
        )
        layout.addWidget(self.preview)
        layout.addStretch(1)

        self.issuer_edit.textChanged.connect(self._validate_manual)
        self.account_edit.textChanged.connect(self._validate_manual)
        self.secret_edit.textChanged.connect(self._validate_manual)
        self.uri_edit.textChanged.connect(self._on_uri_typed)
        return page

    # -- events --
    def _on_tab_changed(self, index: int) -> None:
        scanning = index == 0
        self.ok_button.setEnabled(not scanning)
        if scanning:
            self.scan_error.hide()
        else:
            self.scan_view.stop()
            self._validate_manual()

    def _paste_from_clipboard(self) -> None:
        text = QGuiApplication.clipboard().text().strip()
        if not text:
            self._show_scan_error("剪贴板为空")
            return
        self._accept_from_uri(text)

    def _on_uri_typed(self, text: str) -> None:
        text = text.strip()
        if text.lower().startswith("otpauth://"):
            self._accept_from_uri(text)

    def _show_scan_error(self, message: str) -> None:
        self.scan_error.setText(message)
        self.scan_error.show()

    def _accept_from_uri(self, uri: str) -> None:
        try:
            parsed = totp.parse_uri(uri)
        except totp.TotpError as exc:
            self._show_scan_error(str(exc))
            return
        self.entry = new_entry(
            parsed["issuer"], parsed["account"], parsed["secret"],
            parsed["period"], parsed["digits"], parsed["algorithm"],
        )
        self._fill_manual_from_entry(self.entry)
        self.accept()

    def _on_scanned(self, value: str) -> None:
        self.scan_error.hide()
        self._accept_from_uri(value)

    def _fill_manual_from_entry(self, entry: dict) -> None:
        for widget in (self.issuer_edit, self.account_edit, self.secret_edit):
            widget.blockSignals(True)
        self.issuer_edit.setText(entry.get("issuer", ""))
        self.account_edit.setText(entry.get("account", ""))
        self.secret_edit.setText(entry.get("secret", ""))
        self.period_spin.setValue(int(entry.get("period", 30)))
        self.digits_spin.setValue(int(entry.get("digits", 6)))
        self.algo_box.setCurrentText(entry.get("algorithm", "SHA1"))
        for widget in (self.issuer_edit, self.account_edit, self.secret_edit):
            widget.blockSignals(False)

    def _validate_manual(self) -> None:
        valid = False
        secret = self.secret_edit.text().strip()
        if secret:
            try:
                totp.decode_secret(secret)
                valid = True
            except totp.TotpError:
                valid = False
        if self.tabs.currentIndex() == 1:
            self.ok_button.setEnabled(valid)

    def _refresh_preview(self) -> None:
        secret = self.secret_edit.text().strip()
        if not secret:
            self.preview.setText("输入密钥后显示验证码")
            return
        try:
            code = totp.totp(
                secret,
                period=self.period_spin.value(),
                digits=self.digits_spin.value(),
                algorithm=self.algo_box.currentText(),
            )
        except totp.TotpError:
            self.preview.setText("密钥格式无效")
            return
        left = totp.seconds_left(self.period_spin.value())
        self.preview.setText(f"当前验证码  {totp.format_code(code)}    剩余 {int(left + 0.999)} 秒")

    def _submit_manual(self) -> None:
        secret = self.secret_edit.text().strip()
        try:
            totp.decode_secret(secret)
        except totp.TotpError as exc:
            self.preview.setText(str(exc))
            return
        issuer = self.issuer_edit.text().strip()
        account = self.account_edit.text().strip()
        if not issuer and not account:
            self.preview.setText("至少填写名称或账号")
            return
        self.entry = new_entry(
            issuer or account, account or issuer, secret,
            self.period_spin.value(), self.digits_spin.value(), self.algo_box.currentText(),
        )
        self.accept()

    # -- lifecycle --
    def closeEvent(self, event):  # noqa: N802
        self.scan_view.stop()
        self._preview_timer.stop()
        super().closeEvent(event)

    def done(self, result):  # noqa: D401
        self.scan_view.stop()
        self._preview_timer.stop()
        super().done(result)


class EditAccountDialog(QDialog):
    """Edit the name, account and note of an entry."""

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self.entry = dict(entry)
        self.setWindowTitle("编辑账号")
        self.setMinimumWidth(420)
        self.setStyleSheet(theme.QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel("编辑账号")
        title.setObjectName("title")
        root.addWidget(title)

        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.issuer_edit = QLineEdit(entry.get("issuer", ""))
        self.account_edit = QLineEdit(entry.get("account", ""))
        self.note_edit = QLineEdit(entry.get("note", ""))
        self.note_edit.setPlaceholderText("可留空")
        form.addRow(_label("名称"), self.issuer_edit)
        form.addRow(_label("账号"), self.account_edit)
        form.addRow(_label("备注"), self.note_edit)
        root.addLayout(form)

        meta = QLabel(
            f"{self._mask(entry.get('secret', ''))} · "
            f"{entry.get('period', 30)} 秒 · {entry.get('digits', 6)} 位 · {entry.get('algorithm', 'SHA1')}"
        )
        meta.setObjectName("hint")
        root.addWidget(meta)

        bottom = QHBoxLayout()
        copy_uri = QPushButton("复制链接")
        copy_uri.clicked.connect(self._copy_uri)
        bottom.addWidget(copy_uri)
        bottom.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        root.addLayout(bottom)

    @staticmethod
    def _mask(secret: str) -> str:
        if len(secret) <= 8:
            return "•" * len(secret)
        return f"{secret[:4]}{'•' * (len(secret) - 8)}{secret[-4:]}"

    def _copy_uri(self) -> None:
        QGuiApplication.clipboard().setText(totp.build_uri(self.entry))

    def _save(self) -> None:
        self.entry["issuer"] = self.issuer_edit.text().strip() or self.entry.get("issuer", "未命名")
        self.entry["account"] = self.account_edit.text().strip()
        self.entry["note"] = self.note_edit.text().strip()
        self.accept()


class HotkeyDialog(QDialog):
    """Record a new screenshot hotkey."""

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.hotkey: str | None = None
        self.setWindowTitle("截图快捷键")
        self.setMinimumWidth(360)
        self.setStyleSheet(theme.QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel("截图快捷键")
        title.setObjectName("title")
        root.addWidget(title)

        self.recorder = QKeySequenceEdit()
        self.recorder.setObjectName("keyEdit")
        self.recorder.setMaximumSequenceLength(1)
        self.recorder.setKeySequence(QKeySequence(current))
        root.addWidget(self.recorder)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {theme.DANGER}; font-size: 12px; background: transparent;")
        self.error.hide()
        root.addWidget(self.error)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        root.addLayout(bottom)

    def _save(self) -> None:
        sequence = self.recorder.keySequence()
        if sequence.count() != 1:
            self.error.setText("请按下一个组合键")
            self.error.show()
            return
        combo = sequence[0]
        key = combo.key()
        flags = combo.keyboardModifiers()
        mods = 0
        if flags & Qt.ControlModifier:
            mods |= MOD_CONTROL
        if flags & Qt.AltModifier:
            mods |= MOD_ALT
        if flags & Qt.ShiftModifier:
            mods |= MOD_SHIFT
        if flags & Qt.MetaModifier:
            mods |= MOD_WIN

        vk = 0
        if Qt.Key_A <= key <= Qt.Key_Z:
            vk = 0x41 + int(key) - int(Qt.Key_A)
        elif Qt.Key_0 <= key <= Qt.Key_9:
            vk = 0x30 + int(key) - int(Qt.Key_0)
        elif Qt.Key_F1 <= key <= Qt.Key_F12:
            vk = 0x70 + int(key) - int(Qt.Key_F1)

        if not mods or not vk:
            self.error.setText("需包含 Ctrl / Alt / Shift，搭配字母、数字或 F1–F12")
            self.error.show()
            return
        self.hotkey = format_hotkey(mods, vk)
        self.accept()


class AboutDialog(QDialog):
    def __init__(self, account_count: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于")
        self.setMinimumWidth(380)
        self.setStyleSheet(theme.QSS)

        from vault import VAULT_PATH, encryption_label

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(8)

        title = QLabel("2FA Authority")
        title.setObjectName("title")
        root.addWidget(title)

        body = QLabel(
            f"{account_count} 个账号\n"
            f"{VAULT_PATH}\n"
            f"{encryption_label()}"
        )
        body.setWordWrap(True)
        body.setObjectName("hint")
        root.addWidget(body)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("关闭")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        root.addLayout(bottom)


class RecoveryDialog(QDialog):
    """View and edit recovery codes for one account."""

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.text: str | None = None
        self.setWindowTitle("密钥管理")
        self.setMinimumWidth(440)
        self.setStyleSheet(theme.QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        title = QLabel(f"{entry.get('issuer') or '未命名'} · 救急码")
        title.setObjectName("title")
        root.addWidget(title)

        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        root.addWidget(self.count_label)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("粘贴网站提供的救急码 / 恢复密钥，每行一条")
        font = QFont(theme.CODE_FONT.split(",")[0])
        font.setPointSize(11)
        self.editor.setFont(font)
        self.editor.setMinimumHeight(190)
        self.editor.setPlainText(entry.get("recovery_codes") or "")
        self.editor.textChanged.connect(self._update_count)
        root.addWidget(self.editor, 1)
        self._update_count()

        bottom = QHBoxLayout()
        copy = QPushButton("复制全部")
        copy.clicked.connect(self._copy_all)
        clear = QPushButton("清空")
        clear.clicked.connect(self.editor.clear)
        bottom.addWidget(copy)
        bottom.addWidget(clear)
        bottom.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        root.addLayout(bottom)

    def _update_count(self) -> None:
        lines = [x.strip() for x in self.editor.toPlainText().splitlines() if x.strip()]
        self.count_label.setText(f"共 {len(lines)} 条" if lines else "未保存")

    def _copy_all(self) -> None:
        text = self.editor.toPlainText().strip()
        if text:
            QGuiApplication.clipboard().setText(text)

    def _save(self) -> None:
        self.text = self.editor.toPlainText().strip()
        self.accept()


class SettingsDialog(QDialog):
    """Backup import/export and LAN sync settings."""

    def __init__(
        self,
        accounts: list[dict],
        parent=None,
        *,
        status_text: str = "",
        on_sync_changed=None,
        on_sync_now=None,
        on_import=None,
        hotkey_text: str = "",
        on_hotkey_change=None,
    ):
        super().__init__(parent)
        self.accounts = accounts
        self._on_sync_changed = on_sync_changed
        self._on_sync_now = on_sync_now
        self._on_import = on_import
        self._hotkey_text = hotkey_text
        self._on_hotkey_change = on_hotkey_change
        self.setWindowTitle("设置")
        self.setMinimumWidth(460)
        self.setStyleSheet(theme.QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel("设置")
        title.setObjectName("title")
        root.addWidget(title)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_backup_tab(), "备份")
        self.tabs.addTab(self._build_sync_tab(status_text), "同步")
        self.tabs.addTab(self._build_shortcut_tab(hotkey_text), "快捷键")
        root.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("关闭")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        root.addLayout(bottom)

    # -- backup --
    def _build_backup_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(_label("导出备份"))
        form = QFormLayout()
        form.setVerticalSpacing(8)
        self.export_pw = QLineEdit()
        self.export_pw.setEchoMode(QLineEdit.Password)
        self.export_pw.setPlaceholderText("设置备份密码")
        self.export_pw2 = QLineEdit()
        self.export_pw2.setEchoMode(QLineEdit.Password)
        self.export_pw2.setPlaceholderText("再次输入")
        form.addRow(_label("密码"), self.export_pw)
        form.addRow(_label("确认"), self.export_pw2)
        layout.addLayout(form)

        export = QPushButton("导出到文件…")
        export.setObjectName("primary")
        export.clicked.connect(self._export_backup)
        layout.addWidget(export)

        layout.addSpacing(8)
        layout.addWidget(_label("载入备份"))
        self.import_pw = QLineEdit()
        self.import_pw.setEchoMode(QLineEdit.Password)
        self.import_pw.setPlaceholderText("输入备份密码")
        layout.addWidget(self.import_pw)

        imp = QPushButton("选择备份文件…")
        imp.clicked.connect(self._import_backup)
        layout.addWidget(imp)

        row = QHBoxLayout()
        check = QPushButton("运行自检")
        check.setToolTip("把当前数据导出再读回，逐字段比对")
        check.clicked.connect(self._run_self_test)
        row.addWidget(check)
        row.addStretch(1)
        layout.addLayout(row)

        hint = QLabel("密码遗忘后无法恢复备份内容。")
        hint.setObjectName("hint")
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _export_backup(self) -> None:
        pw = self.export_pw.text()
        if not pw:
            self._warn("请先设置备份密码")
            return
        if pw != self.export_pw2.text():
            self._warn("两次输入的密码不一致")
            return
        stamp = datetime.date.today().strftime("%Y%m%d")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出备份", f"2FAAuthority-backup-{stamp}.2fab", "备份文件 (*.2fab)"
        )
        if not path:
            return
        try:
            blob = crypto.export_backup(self.accounts, pw, tombstones=vault.tombstones())
            Path(path).write_bytes(blob)
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        self.export_pw.clear()
        self.export_pw2.clear()
        QMessageBox.information(self, "导出完成", f"已保存：{path}")

    def _import_backup(self) -> None:
        pw = self.import_pw.text()
        path, _ = QFileDialog.getOpenFileName(self, "载入备份", "", "备份文件 (*.2fab)")
        if not path:
            return
        try:
            accounts, tombstones = crypto.import_backup(Path(path).read_bytes(), pw)
        except ValueError as exc:
            QMessageBox.warning(self, "无法载入", str(exc))
            return
        except OSError as exc:
            QMessageBox.critical(self, "读取失败", str(exc))
            return
        box = QMessageBox(self)
        box.setWindowTitle("载入备份")
        box.setText(f"读到 {len(accounts)} 个账号。如何处理本地数据？")
        merge_btn = box.addButton("合并", QMessageBox.AcceptRole)
        replace_btn = box.addButton("覆盖本地", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked in (merge_btn, replace_btn) and self._on_import:
            self._on_import(accounts, tombstones, clicked is replace_btn)
            self.import_pw.clear()
            self.accept()

    def _run_self_test(self) -> None:
        """Export and re-read the current vault to check the backup path."""
        ok, message = crypto.self_test(self.accounts)
        if ok:
            QMessageBox.information(self, "自检通过", message)
        else:
            QMessageBox.warning(self, "自检未通过", message)

    # -- hotkey --
    def _build_shortcut_tab(self, hotkey_text: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(_label("截图识别"))
        row = QHBoxLayout()
        self.hotkey_value = QLabel(hotkey_text or "—")
        self.hotkey_value.setObjectName("fieldLabel")
        row.addWidget(self.hotkey_value)
        row.addStretch(1)
        change = QPushButton("修改…")
        change.clicked.connect(self._change_hotkey)
        row.addWidget(change)
        layout.addLayout(row)

        hint = QLabel("全局生效，程序在后台也能唤起截图框选。若组合键被其他软件占用，会自动恢复原来的设置。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _change_hotkey(self) -> None:
        dialog = HotkeyDialog(self._hotkey_text, self)
        if dialog.exec() != QDialog.Accepted or not dialog.hotkey:
            return
        self._hotkey_text = dialog.hotkey
        self.hotkey_value.setText(dialog.hotkey)
        if self._on_hotkey_change:
            self._on_hotkey_change(dialog.hotkey)

    # -- sync --
    def _build_sync_tab(self, status_text: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(10)

        cfg = vault.sync_settings()
        form = QFormLayout()
        form.setVerticalSpacing(8)
        self.username_edit = QLineEdit(cfg.get("username") or "")
        self.username_edit.setPlaceholderText("两端保持一致")
        self.password_edit = QLineEdit(cfg.get("password") or "")
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText("两端保持一致")
        form.addRow(_label("用户名"), self.username_edit)
        form.addRow(_label("同步密码"), self.password_edit)
        layout.addLayout(form)

        self.enabled_check = QCheckBox("开启局域网自动同步")
        self.enabled_check.setChecked(bool(cfg.get("enabled")))
        layout.addWidget(self.enabled_check)

        self.status_label = QLabel(status_text or "未启用")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        row = QHBoxLayout()
        sync_now = QPushButton("立即同步")
        sync_now.clicked.connect(self._sync_now)
        save = QPushButton("保存同步设置")
        save.setObjectName("primary")
        save.clicked.connect(self._save_sync)
        row.addWidget(sync_now)
        row.addStretch(1)
        row.addWidget(save)
        layout.addLayout(row)

        hint = QLabel("同一局域网内，用户名和同步密码一致的设备自动同步。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _save_sync(self) -> None:
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        enabled = self.enabled_check.isChecked()
        if enabled and (not username or not password):
            self._warn("开启同步需要填写用户名和密码")
            return
        vault.save_sync_settings(username=username, password=password, enabled=enabled)
        if self._on_sync_changed:
            self._on_sync_changed()
        self.accept()

    def _sync_now(self) -> None:
        if self._on_sync_now:
            self._on_sync_now()

    def _warn(self, message: str) -> None:
        QMessageBox.warning(self, "设置", message)
