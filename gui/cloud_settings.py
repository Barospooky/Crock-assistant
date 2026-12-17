"""gui/cloud_settings.py — Simple in-app Cloud Sync & Startup settings dialog.

Lets clients configure their Cloudflare Worker URL, Sync Secret, sync interval,
and silent Start-at-Login on both Windows and macOS without editing JSON files.
"""
from __future__ import annotations

import threading
import urllib.error
import urllib.request

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from core import appdata
from gui.style import hud_font, mono_font, px_font
from gui.theme import C


class CloudSettingsDialog(QDialog):
    """Modal dialog for configuring Cloudflare sync + start at login."""

    settings_saved = pyqtSignal()
    _test_done = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cloud Settings")
        self.setModal(True)
        self.setFixedWidth(490)
        self.setStyleSheet(f"""
            QDialog {{
                background: {C.BG};
                color: {C.TEXT};
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            QLineEdit, QSpinBox {{
                background: {C.PANEL2};
                color: {C.WHITE};
                border: 1px solid {C.BORDER_B};
                border-radius: 5px;
                padding: 8px 10px;
                selection-background-color: {C.PRI_GHO};
            }}
            QLineEdit:focus, QSpinBox:focus {{
                border-color: {C.PRI};
            }}
            QCheckBox {{
                color: {C.TEXT};
                spacing: 8px;
                background: transparent;
            }}
            QCheckBox::indicator {{
                width: 15px;
                height: 15px;
                border: 1px solid {C.BORDER_B};
                border-radius: 3px;
                background: {C.PANEL2};
            }}
            QCheckBox::indicator:hover {{
                border-color: {C.PRI};
            }}
            QCheckBox::indicator:checked {{
                background: {C.PRI};
                border-color: {C.PRI};
            }}
        """)

        self._test_done.connect(self._on_test_done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(10)

        title = QLabel("CLOUD SYNC SETTINGS")
        title.setFont(px_font(14, QFont.Weight.Bold, spacing=2.0))
        title.setStyleSheet(f"color: {C.PRI};")
        lay.addWidget(title)

        sub = QLabel(
            "Connect your Cloudflare Worker so your phone can view screen time "
            "from any network, even when this laptop is off."
        )
        sub.setWordWrap(True)
        sub.setFont(hud_font(8.5))
        sub.setStyleSheet(f"color: {C.TEXT_DIM};")
        lay.addWidget(sub)

        # URL
        lay.addWidget(self._caption("CLOUDFLARE WORKER URL"))
        self._url_inp = QLineEdit()
        self._url_inp.setFont(mono_font(9))
        self._url_inp.setPlaceholderText("https://your-worker.your-name.workers.dev")
        lay.addWidget(self._url_inp)

        # Secret
        lay.addWidget(self._caption("SYNC SECRET (matches SYNC_SECRET on Cloudflare)"))
        sec_row = QHBoxLayout()
        sec_row.setSpacing(6)
        self._secret_inp = QLineEdit()
        self._secret_inp.setFont(mono_font(9))
        self._secret_inp.setEchoMode(QLineEdit.EchoMode.Password)
        self._secret_inp.setPlaceholderText("Paste your SYNC_SECRET")
        sec_row.addWidget(self._secret_inp, 1)

        self._toggle_pw = QPushButton("Show")
        self._toggle_pw.setCheckable(True)
        self._toggle_pw.setFixedHeight(34)
        self._toggle_pw.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_pw.setStyleSheet(self._btn_css(primary=False))
        self._toggle_pw.toggled.connect(self._on_toggle_secret)
        sec_row.addWidget(self._toggle_pw)
        lay.addLayout(sec_row)

        # Sync interval
        int_row = QHBoxLayout()
        int_lbl = self._caption("SYNC EVERY (MINUTES)")
        int_row.addWidget(int_lbl, 1)
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(1, 60)
        self._interval_spin.setValue(5)
        self._interval_spin.setFixedWidth(78)
        self._interval_spin.setFont(mono_font(9))
        int_row.addWidget(self._interval_spin)
        lay.addLayout(int_row)

        # Start at login
        self._autostart_chk = QCheckBox("Start silently in background when I log in")
        self._autostart_chk.setFont(hud_font(9))
        self._autostart_chk.setChecked(appdata.is_autostart_enabled())
        lay.addWidget(self._autostart_chk)

        # Status line
        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setFont(hud_font(8.5))
        self._status_lbl.setMinimumHeight(20)
        self._status_lbl.setStyleSheet(f"color: {C.TEXT_MED};")
        lay.addWidget(self._status_lbl)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._test_btn = QPushButton("Test")
        self._test_btn.setFixedHeight(34)
        self._test_btn.setFont(hud_font(9, QFont.Weight.Bold))
        self._test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_btn.setStyleSheet(self._btn_css(primary=False))
        self._test_btn.clicked.connect(self._on_test)
        btn_row.addWidget(self._test_btn)

        save_btn = QPushButton("Save && Sync")
        save_btn.setFixedHeight(34)
        save_btn.setFont(hud_font(9, QFont.Weight.Bold))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(self._btn_css(primary=True))
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn, 1)

        close_btn = QPushButton("Close")
        close_btn.setFixedHeight(34)
        close_btn.setFont(hud_font(9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(self._btn_css(primary=False))
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)

        lay.addLayout(btn_row)
        self._load_existing()

    @staticmethod
    def _caption(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(px_font(9, QFont.Weight.Bold, spacing=1.2))
        lbl.setStyleSheet(f"color: {C.TEXT_DIM};")
        return lbl

    @staticmethod
    def _btn_css(primary: bool) -> str:
        if primary:
            return f"""
                QPushButton {{
                    background: {C.PRI_GHO}; color: {C.WHITE};
                    border: 1px solid {C.PRI}; border-radius: 5px; padding: 0 14px;
                }}
                QPushButton:hover {{ color: {C.PRI}; }}
                QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
            """
        return f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.PRI};
                border: 1px solid {C.BORDER_B}; border-radius: 5px; padding: 0 12px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
        """

    def _load_existing(self) -> None:
        try:
            from memory.config_manager import load_api_keys
            cfg = load_api_keys() or {}
        except Exception:
            cfg = {}
        self._url_inp.setText(str(cfg.get("cloud_sync_url") or "").strip())
        self._secret_inp.setText(str(cfg.get("cloud_sync_secret") or "").strip())
        try:
            mins = max(1, min(60, int(round(int(cfg.get("cloud_sync_interval_secs", 300)) / 60))))
        except (TypeError, ValueError):
            mins = 5
        self._interval_spin.setValue(mins)

    def _on_toggle_secret(self, shown: bool) -> None:
        self._secret_inp.setEchoMode(
            QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        )
        self._toggle_pw.setText("Hide" if shown else "Show")

    def _set_status(self, ok: bool | None, text: str) -> None:
        col = C.TEXT_MED if ok is None else (C.GREEN if ok else C.RED)
        self._status_lbl.setStyleSheet(f"color: {col};")
        self._status_lbl.setText(text)

    def _normalized_url(self) -> str:
        return self._url_inp.text().strip().rstrip("/")

    def _on_test(self) -> None:
        url = self._normalized_url()
        if not url.startswith(("https://", "http://")):
            self._set_status(False, "Enter a valid URL starting with https://")
            return
        self._test_btn.setEnabled(False)
        self._set_status(None, "Checking worker /health endpoint…")

        def _work():
            try:
                req = urllib.request.Request(
                    url + "/health",
                    method="GET",
                    headers={"User-Agent": "CROCKS-CloudSync/1.0"},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    if 200 <= getattr(resp, "status", 0) < 300:
                        self._test_done.emit(True, "Connected! Worker /health replied OK.")
                    else:
                        self._test_done.emit(False, f"Unexpected HTTP status {resp.status}.")
            except urllib.error.HTTPError as e:
                self._test_done.emit(False, f"Server returned HTTP {e.code}.")
            except Exception as e:
                self._test_done.emit(False, f"Could not reach worker: {e}")

        threading.Thread(target=_work, daemon=True, name="cloud-test").start()

    def _on_test_done(self, ok: bool, msg: str) -> None:
        self._test_btn.setEnabled(True)
        self._set_status(ok, msg)

    def _on_save(self) -> None:
        url = self._normalized_url()
        secret = self._secret_inp.text().strip()
        if url and not url.startswith(("https://", "http://")):
            self._set_status(False, "Worker URL must start with https:// (or leave both blank to disable).")
            return
        if (url and not secret) or (secret and not url):
            self._set_status(False, "Enter both Worker URL and Sync Secret (or leave both blank to disable).")
            return

        interval_secs = int(self._interval_spin.value()) * 60
        try:
            from memory.config_manager import update_config
            update_config(
                cloud_sync_url=url,
                cloud_sync_secret=secret,
                cloud_sync_interval_secs=interval_secs,
            )
        except Exception as exc:
            self._set_status(False, f"Could not save settings: {exc}")
            return

        # Apply start-at-login preference
        want_auto = self._autostart_chk.isChecked()
        ok_auto, msg_auto = appdata.set_autostart(want_auto)

        # Start or immediately trigger sync in background
        if url and secret:
            def _push():
                try:
                    from cloud_sync import sync_client
                    sync_client.start_cloud_sync()
                    sync_client.sync_now(timeout=8.0)
                except Exception as exc:
                    print(f"[CloudSettings] Immediate sync skipped: {exc}")

            threading.Thread(target=_push, daemon=True, name="cloud-save-sync").start()
            base_msg = "Saved! Syncing today's data to Cloudflare now."
        else:
            base_msg = "Cloud sync disabled. Local tracking continues."

        self._set_status(ok_auto, base_msg if ok_auto else f"{base_msg} ({msg_auto})")
        self.settings_saved.emit()
