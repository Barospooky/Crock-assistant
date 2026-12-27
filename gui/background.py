"""Qt-thread tray controls. Closing can hide the window; Quit still shuts down."""
from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMenu, QPushButton, QStyle, QSystemTrayIcon, QVBoxLayout

from core import focus
from core.paths import resource
from memory.config_manager import get_run_in_background, save_run_in_background


class BackgroundController(QObject):
    def __init__(self, window, set_focus, log):
        super().__init__(window)
        self.window, self.log = window, log
        self.keep_running = get_run_in_background()
        self.quitting = False
        self.notifications = []
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            icon = QIcon(str(resource("config", "jarvis.ico")))
            if icon.isNull():
                icon = window.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            self.tray = QSystemTrayIcon(icon, self)
            self.menu = QMenu(window)
            self.menu.addAction("Open CROCKS", self.show_window)
            self.focus_action = QAction("Focus Mode (silent)", self.menu)
            self.focus_action.setCheckable(True)
            self.focus_action.setChecked(focus.enabled())
            self.focus_action.triggered.connect(set_focus)
            self.menu.addAction(self.focus_action)
            self.menu.addSeparator()
            self.menu.addAction("Quit CROCKS", self.quit)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self._activated)
            self.tray.show()
            self.sync_focus()
        window.installEventFilter(self)

    def sync_focus(self):
        if self.tray:
            self.focus_action.setChecked(focus.enabled())
            self.tray.setToolTip("CROCKS - " + ("Focus Mode: silent" if focus.enabled() else "Voice enabled"))

    def notify(self, title, text):
        # A plain non-modal dialog avoids notification sounds controlled by
        # Windows' balloon/toast preferences. It does not steal keyboard focus.
        box = QDialog(self.window)
        box.setWindowTitle(title)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        box.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        box.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(box)
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        close = QPushButton("Dismiss")
        close.clicked.connect(box.accept)
        layout.addWidget(close)
        box.resize(380, 150)
        self.notifications.append(box)
        box.finished.connect(lambda _: self.notifications.remove(box))
        box.show()

    def set_background(self, value):
        save_run_in_background(value)
        self.keep_running = bool(value)

    def show_window(self):
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def eventFilter(self, obj, event):
        if (obj is self.window and event.type() == QEvent.Type.Close
                and self.keep_running and not self.quitting and self.tray
                and QSystemTrayIcon.isSystemTrayAvailable()):
            event.ignore()
            self.window.hide()
            self.log("SYS: CROCKS is running in the tray. Desktop tracking continues. Use Quit CROCKS to stop.")
            return True
        return super().eventFilter(obj, event)

    def quit(self):
        self.quitting = True
        if self.tray:
            self.tray.hide()
        self.window.close()
        QApplication.instance().quit()
