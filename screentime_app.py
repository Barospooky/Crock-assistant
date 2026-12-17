"""screentime_app.py — Standalone cross-platform Screen Time desktop app (Windows & macOS).

Runs ONLY:
  - Foreground app tracking (Windows via user32, macOS via osascript)
  - Minimal date-wise Today / Yesterday / Category Donut dashboard
  - In-app Cloud Settings dialog (Cloudflare Worker URL, Secret, Start at Login)
  - Connect Phone QR popup (opens the Cloudflare HTTPS link from any network)
  - Silent background system tray / menu bar icon (supports `--background`)

Does NOT import voice AI, Gemini Live, camera, audio, plugins, or Playwright,
keeping packaged installers small and fast on both Windows and macOS.
"""
from __future__ import annotations

import atexit
import os
import sys
import time
from io import BytesIO
from pathlib import Path

# Apply writable OS-standard user data paths BEFORE importing config/log modules
from core import appdata

DATA_DIR = appdata.apply_standalone_paths()

from PyQt6.QtCore import QTimer, QUrl, Qt
from PyQt6.QtGui import QDesktopServices, QFont, QIcon, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from cloud_sync import sync_client
from gui.cloud_settings import CloudSettingsDialog
from gui.style import hud_font, px_font
from gui.theme import C
from gui.today_view import TodayView
from memory import config_manager, daily_log


APP_TITLE = "Screen Time"
_DEFAULT_W, _DEFAULT_H = 980, 680
_MIN_W, _MIN_H = 720, 540


def _cloud_url() -> str:
    try:
        cfg = config_manager.load_api_keys() or {}
        url = str(cfg.get("cloud_sync_url") or "").strip().rstrip("/")
        return url if url.startswith(("https://", "http://")) else ""
    except Exception:
        return ""


def _load_app_icon(widget: QWidget) -> QIcon:
    ico = appdata.project_root() / "config" / "jarvis.ico"
    if ico.exists():
        icon = QIcon(str(ico))
        if not icon.isNull():
            return icon
    return widget.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)


class _CloudQrDialog(QDialog):
    """Lightweight QR popup pointing directly to the configured Cloudflare URL."""

    def __init__(self, cloud_url: str, parent=None, on_open_settings=None):
        super().__init__(parent)
        self.setWindowTitle("Connect Phone")
        self.setModal(True)
        self.setFixedWidth(400)
        self._url = cloud_url
        self._on_open_settings = on_open_settings

        self.setStyleSheet(f"""
            QDialog {{
                background: {C.BG};
                color: {C.TEXT};
            }}
            QLabel {{ background: transparent; border: none; }}
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(10)

        title = QLabel("CONNECT PHONE")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(px_font(14, QFont.Weight.Bold, spacing=2.0))
        title.setStyleSheet(f"color: {C.PRI};")
        lay.addWidget(title)

        if not self._url:
            msg = QLabel(
                "Cloud sync is not configured yet.\n\n"
                "Open Cloud Settings and enter your Cloudflare Worker URL and "
                "Sync Secret to get a QR code that works from any network."
            )
            msg.setWordWrap(True)
            msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg.setFont(hud_font(9))
            msg.setStyleSheet(f"color: {C.TEXT_MED}; padding: 14px 4px;")
            lay.addWidget(msg)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            if callable(self._on_open_settings):
                setup_btn = QPushButton("Open Cloud Settings")
                setup_btn.setFixedHeight(34)
                setup_btn.setFont(hud_font(9, QFont.Weight.Bold))
                setup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                setup_btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {C.PRI_GHO}; color: {C.WHITE};
                        border: 1px solid {C.PRI}; border-radius: 5px; padding: 0 12px;
                    }}
                    QPushButton:hover {{ color: {C.PRI}; }}
                """)
                setup_btn.clicked.connect(self._open_settings)
                btn_row.addWidget(setup_btn, 1)

            close_btn = QPushButton("Close")
            close_btn.setFixedHeight(34)
            close_btn.setFont(hud_font(9))
            close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            close_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PANEL}; color: {C.TEXT_MED};
                    border: 1px solid {C.BORDER_B}; border-radius: 5px; padding: 0 14px;
                }}
            """)
            close_btn.clicked.connect(self.reject)
            btn_row.addWidget(close_btn)
            lay.addLayout(btn_row)
            return

        qr_lbl = QLabel()
        qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_lbl.setFixedSize(196, 196)
        qr_lbl.setStyleSheet("background: white; border-radius: 10px; padding: 6px;")
        self._render_qr(qr_lbl, self._url)

        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(qr_lbl)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        hint = QLabel("Scan with your phone camera from any Wi-Fi or 4G/5G network.")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setFont(hud_font(8.5))
        hint.setStyleSheet(f"color: {C.TEXT_DIM};")
        lay.addWidget(hint)

        url_lbl = QLabel(self._url)
        url_lbl.setWordWrap(True)
        url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        url_lbl.setFont(hud_font(8.5))
        url_lbl.setStyleSheet(f"color: {C.PRI};")
        url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(url_lbl)

        note = QLabel("Works even when this laptop is off. Enter your VIEW_PASSWORD once.")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setFont(hud_font(8))
        note.setStyleSheet(f"color: {C.GREEN};")
        lay.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        open_btn = QPushButton("Open in Browser")
        open_btn.setFixedHeight(34)
        open_btn.setFont(hud_font(9, QFont.Weight.Bold))
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PRI_GHO}; color: {C.PRI};
                border: 1px solid {C.PRI}; border-radius: 5px;
            }}
            QPushButton:hover {{ color: {C.WHITE}; }}
        """)
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._url)))
        btn_row.addWidget(open_btn, 1)

        close_btn = QPushButton("Close")
        close_btn.setFixedHeight(34)
        close_btn.setFont(hud_font(9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER_B}; border-radius: 5px; padding: 0 14px;
            }}
        """)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

    def _open_settings(self) -> None:
        self.reject()
        if callable(self._on_open_settings):
            self._on_open_settings()

    @staticmethod
    def _render_qr(label: QLabel, url: str) -> None:
        try:
            import qrcode
            qr = qrcode.QRCode(
                box_size=6,
                border=2,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
            )
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            label.setPixmap(
                px.scaled(
                    182,
                    182,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        except Exception:
            label.setText(url)


class ScreenTimeWindow(QMainWindow):
    """Minimal cross-platform window hosting TodayView + Cloud Settings + Phone QR."""

    def __init__(self):
        super().__init__()
        self._quitting = False
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)
        self.setWindowIcon(_load_app_icon(self))

        central = QWidget()
        central.setStyleSheet(f"background: {C.BG};")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QFrame()
        header.setFixedHeight(58)
        header.setStyleSheet(
            f"QFrame {{ background: {C.PANEL}; border-bottom: 1px solid {C.BORDER}; }}"
        )
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 6, 16, 6)
        hl.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        t_lbl = QLabel("SCREEN TIME")
        t_lbl.setFont(px_font(17, QFont.Weight.Bold, spacing=2.6))
        t_lbl.setStyleSheet(f"color: {C.WHITE}; border: none; background: transparent;")
        s_lbl = QLabel("DAILY ACTIVITY  ·  CLOUD PHONE VIEW")
        s_lbl.setFont(px_font(8.5, QFont.Weight.DemiBold, spacing=1.8))
        s_lbl.setStyleSheet(f"color: {C.PRI_DIM}; border: none; background: transparent;")
        title_col.addWidget(t_lbl)
        title_col.addWidget(s_lbl)
        hl.addLayout(title_col)
        hl.addStretch(1)

        self._settings_btn = QPushButton("CLOUD SETTINGS")
        self._settings_btn.setFixedHeight(32)
        self._settings_btn.setFont(px_font(9.5, QFont.Weight.Bold, spacing=1.2))
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER_B}; border-radius: 4px; padding: 0 12px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.PRI}; }}
        """)
        self._settings_btn.clicked.connect(self._open_cloud_settings)
        hl.addWidget(self._settings_btn)

        self._phone_btn = QPushButton("CONNECT PHONE")
        self._phone_btn.setFixedHeight(32)
        self._phone_btn.setFont(px_font(9.5, QFont.Weight.Bold, spacing=1.2))
        self._phone_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._phone_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PRI_GHO}; color: {C.PRI};
                border: 1px solid {C.PRI}; border-radius: 4px; padding: 0 14px;
            }}
            QPushButton:hover {{ color: {C.WHITE}; border-color: {C.WHITE}; }}
        """)
        self._phone_btn.clicked.connect(self._open_connect_phone)
        hl.addWidget(self._phone_btn)
        hl.addSpacing(8)

        clock_col = QVBoxLayout()
        clock_col.setSpacing(0)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(px_font(19, QFont.Weight.Light, mono=True, spacing=1.0))
        self._clock_lbl.setStyleSheet(f"color: {C.WHITE}; border: none; background: transparent;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(px_font(8.5, QFont.Weight.DemiBold, spacing=1.4))
        self._date_lbl.setStyleSheet(f"color: {C.PRI_DIM}; border: none; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._clock_lbl)
        clock_col.addWidget(self._date_lbl)
        hl.addLayout(clock_col)
        root.addWidget(header)

        # Body
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(10, 10, 10, 10)
        self._today_view = TodayView(body)
        bl.addWidget(self._today_view)
        root.addWidget(body, 1)

        # Footer
        footer = QFrame()
        footer.setFixedHeight(28)
        footer.setStyleSheet(
            f"QFrame {{ background: {C.PANEL}; border-top: 1px solid {C.BORDER}; }}"
        )
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(16, 0, 16, 0)
        self._status_lbl = QLabel("")
        self._status_lbl.setFont(px_font(8.5, QFont.Weight.DemiBold, spacing=1.2))
        self._status_lbl.setStyleSheet(f"color: {C.GREEN}; border: none; background: transparent;")
        fl.addWidget(self._status_lbl)
        fl.addStretch(1)
        hint = QLabel("F11 FULLSCREEN")
        hint.setFont(px_font(8.5, QFont.Weight.DemiBold, spacing=1.2))
        hint.setStyleSheet(f"color: {C.TEXT_DIM}; border: none; background: transparent;")
        fl.addWidget(hint)
        root.addWidget(footer)

        # Timers & shortcuts
        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()
        self._refresh_status()

        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)

        # System tray / macOS menu bar icon
        self._tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = QSystemTrayIcon(_load_app_icon(self), self)
            self._tray.setToolTip(APP_TITLE)
            menu = QMenu(self)
            menu.addAction("Open Screen Time", self._show_window)
            menu.addAction("Cloud Settings…", self._open_cloud_settings)
            menu.addAction("Connect Phone…", self._open_connect_phone)
            menu.addSeparator()
            menu.addAction("Quit Screen Time", self._quit)
            self._tray.setContextMenu(menu)
            self._tray.activated.connect(self._on_tray_activated)
            self._tray.show()

    def _tick_clock(self) -> None:
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a %d %b %Y"))

    def _refresh_status(self) -> None:
        url = _cloud_url()
        if url:
            self._status_lbl.setText("●  TRACKING LIVE   ·   CLOUD SYNC ON")
            self._status_lbl.setStyleSheet(f"color: {C.GREEN}; border: none; background: transparent;")
        else:
            self._status_lbl.setText("●  TRACKING LIVE   ·   LOCAL ONLY (CONFIGURE CLOUD SETTINGS)")
            self._status_lbl.setStyleSheet(f"color: {C.PRI}; border: none; background: transparent;")

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _open_cloud_settings(self) -> None:
        dlg = CloudSettingsDialog(self)
        dlg.settings_saved.connect(self._refresh_status)
        dlg.exec()

    def _open_connect_phone(self) -> None:
        dlg = _CloudQrDialog(_cloud_url(), self, on_open_settings=self._open_cloud_settings)
        dlg.exec()

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_window()

    def closeEvent(self, event) -> None:
        if not self._quitting and self._tray is not None and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            return
        daily_log.flush_app_usage()
        super().closeEvent(event)

    def _quit(self) -> None:
        self._quitting = True
        daily_log.flush_app_usage()
        if self._tray is not None:
            self._tray.hide()
        QApplication.instance().quit()


def main() -> int:
    os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_TITLE)
    app.setQuitOnLastWindowClosed(False)

    daily_log.start_app_tracker()
    atexit.register(daily_log.flush_app_usage)
    sync_client.start_cloud_sync()

    win = ScreenTimeWindow()
    if "--background" not in sys.argv:
        win.show()
    elif win._tray is None:
        win.showMinimized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
