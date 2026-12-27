"""Simple reminder editor; scheduler and Google operations run in workers."""
import math
import threading
import time
from datetime import datetime

from PyQt6.QtCore import QDateTime, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDateTimeEdit, QDialog, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QSpinBox, QVBoxLayout, QWidget)
from gui.style import px_font
from gui.theme import C


def time_label(timestamp, now=None):
    now = time.time() if now is None else now
    due, today = datetime.fromtimestamp(timestamp), datetime.fromtimestamp(now).date()
    day = "Today" if due.date() == today else "Tomorrow" if (due.date() - today).days == 1 else due.strftime("%d %b %Y")
    seconds = timestamp - now
    countdown = ("due now" if -60 < seconds <= 0 else "overdue" if seconds <= -60 else
                 f"in {math.ceil(seconds)} seconds" if seconds < 60 else
                 f"in {math.ceil(seconds / 60)} minutes" if seconds < 3600 else
                 f"in {math.ceil(seconds / 3600)} hours")
    return f"{day}, {due.strftime('%I:%M:%S %p').lstrip('0')} · {countdown}"


def delivery_label(row):
    parts = []
    if row["destination"] != "calendar":
        parts.append("Desktop ready" if row["desktop_status"] == "scheduled" else
                     "Desktop off" if row["desktop_status"] == "removed" else "Desktop needs attention")
    if row["destination"] != "desktop":
        parts.append("Google synced" if row["calendar_status"] == "synced" else
                     "Google removed" if row["calendar_status"] == "removed" else "Google not synced")
    return " · ".join(parts)


def reminder_matches_category(row, category):
    """Match the reminder lifecycle state selected in the list."""
    category = str(category or "all").strip().casefold()
    if category == "all":
        return True
    state = str(row.get("state", "")).casefold()
    if category == "completed":
        return state == "completed"
    if category == "cancelled":
        return state == "cancelled"
    if category == "due":
        return row.get("display_state") == "due"
    # Keep Upcoming as an internal/compatibility alias; Pending is the
    # user-facing name for an active reminder whose time has not arrived.
    if category in ("pending", "upcoming"):
        return state == "upcoming" and row.get("display_state") != "due"
    return False


class ReminderDialog(QDialog):
    finished_work = pyqtSignal(object, str, bool)

    def __init__(self, parent=None, open_settings=None):
        super().__init__(parent)
        self.setWindowTitle("Reminders")
        self.resize(640, 620)
        self.setMinimumSize(540, 540)
        self.setFont(px_font(14))
        self.setStyleSheet(f"""
            QDialog {{ background: {C.BG}; color: {C.WHITE}; }}
            QLabel {{ color: {C.WHITE}; }} QLabel#muted {{ color: {C.TEXT_MED}; }}
            QFrame#editor {{ background: {C.PANEL}; border: 1px solid {C.BORDER}; border-radius: 12px; }}
            QLineEdit, QComboBox, QDateTimeEdit, QSpinBox {{ color: {C.WHITE}; background: {C.PANEL2};
                border: 1px solid {C.BORDER_B}; border-radius: 6px; padding: 7px; min-height: 22px; }}
            QComboBox QAbstractItemView {{ background: {C.PANEL2}; color: {C.WHITE}; selection-background-color: {C.PRI_DIM}; }}
            QPushButton {{ color: {C.TEXT}; background: {C.PANEL}; border: 1px solid {C.BORDER};
                border-radius: 6px; padding: 8px 12px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; }}
            QPushButton#primary {{ background: {C.PRI}; color: {C.BG}; font-weight: 600; }}
            QListWidget {{ background: {C.BG}; color: {C.WHITE}; border: none; outline: none; }}
            QListWidget::item {{ background: {C.PANEL}; border: 1px solid {C.BORDER}; border-radius: 8px; padding: 10px; margin-bottom: 6px; }}
            QListWidget::item:selected {{ border-color: {C.PRI}; background: {C.PRI_GHO}; }}
            QMenu {{ background: {C.PANEL}; color: {C.WHITE}; padding: 6px; }}
            QMenu::item:selected {{ background: {C.PRI_GHO}; }}
        """)
        self._busy, self._clear_after = False, False
        self._rows, self._buttons = [], []
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        heading = QHBoxLayout()
        title = QLabel("Reminders")
        title.setFont(px_font(24))
        heading.addWidget(title)
        heading.addStretch()
        more = self._button(heading, "Settings", lambda: None)
        menu = QMenu(more)
        if open_settings:
            def settings():
                self.hide()
                open_settings()
            menu.addAction("Connect Google Calendar", settings)
        menu.addAction("Check Google connection", self._check_google)
        menu.addAction("Refresh reminders", lambda: self._run(lambda: None, quiet=True))
        more.setMenu(menu)
        root.addLayout(heading)
        panel = QFrame()
        panel.setObjectName("editor")
        form = QVBoxLayout(panel)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)
        form_heading = QHBoxLayout()
        self.form_title = QLabel("New reminder")
        form_heading.addWidget(self.form_title)
        form_heading.addStretch()
        self.new_button = self._button(form_heading, "New reminder", self._new)
        self.new_button.hide()
        form.addLayout(form_heading)
        self.message = QLineEdit()
        self.message.setMaxLength(2000)
        self.message.setPlaceholderText("e.g. Call mom, or Remind me in 2 minutes to call mom")
        self.message.setAccessibleName("What to remember")
        self.message.textChanged.connect(self._preview)
        form.addWidget(self.message)
        timing = QHBoxLayout()
        self.timing = QComboBox()
        self.timing.addItem("In…", "relative")
        self.timing.addItem("Date & time", "absolute")
        self.timing.setAccessibleName("When to remind")
        timing.addWidget(self.timing)
        self.delay = QSpinBox()
        self.delay.setRange(1, 525600)
        self.delay.setValue(2)
        self.delay.setSuffix(" minutes")
        self.delay.setAccessibleName("Minutes from now")
        timing.addWidget(self.delay, 1)
        self.when = QDateTimeEdit(QDateTime.currentDateTime().addSecs(120))
        self.when.setDisplayFormat("dd MMM yyyy  hh:mm AP")
        self.when.setCalendarPopup(True)
        self.when.setAccessibleName("Exact reminder date and time")
        timing.addWidget(self.when, 1)
        form.addLayout(timing)
        self.preview = QLabel()
        self.preview.setObjectName("muted")
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        form.addWidget(self.preview)
        save = QHBoxLayout()
        self.destination = QComboBox()
        for label, value in (("Notify on desktop", "desktop"), ("Notify in Google Calendar", "calendar"), ("Notify in both", "both")):
            self.destination.addItem(label, value)
        from core.reminders import _default_destination
        self.destination.setCurrentIndex(self.destination.findData(_default_destination()))
        self.destination.setAccessibleName("Where to notify")
        save.addWidget(self.destination, 1)
        self.primary = self._button(save, "Add reminder", self._submit)
        self.primary.setObjectName("primary")
        form.addLayout(save)
        root.addWidget(panel)
        filters = QHBoxLayout()
        filters.addWidget(QLabel("Your reminders"))
        filters.addStretch()
        self.filter = QComboBox()
        self.filter.addItems(["All", "Pending", "Due", "Completed", "Cancelled"])
        self.filter.currentTextChanged.connect(self._render)
        filters.addWidget(self.filter)
        root.addLayout(filters)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.currentItemChanged.connect(self._selected)
        root.addWidget(self.list, 1)
        self.empty = QLabel("No reminders here yet.")
        self.empty.setObjectName("muted")
        root.addWidget(self.empty)
        self.selected_actions = QWidget()
        actions = QHBoxLayout(self.selected_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.snooze_button = self._button(actions, "Snooze 10 min", lambda: self._change("snooze"))
        self.complete_button = self._button(actions, "Done", lambda: self._change("complete"))
        self.cancel_button = self._button(actions, "Cancel reminder", lambda: self._change("cancel"))
        self.retry_button = self._button(actions, "Retry sync", lambda: self._change("retry"))
        root.addWidget(self.selected_actions)
        self.selected_actions.hide()
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        foot = QLabel("Times use this computer’s clock. Focus Mode keeps desktop alerts silent.")
        foot.setObjectName("muted")
        foot.setWordWrap(True)
        root.addWidget(foot)
        self.timing.currentIndexChanged.connect(self._preview)
        self.delay.valueChanged.connect(self._preview)
        self.when.dateTimeChanged.connect(self._preview)
        self.finished_work.connect(self._finished)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self._ticks = 0
        self._preview()
        self._run(lambda: None, quiet=True)

    def _button(self, layout, title, callback):
        button = QPushButton(title)
        button.setAutoDefault(False)
        button.clicked.connect(lambda checked=False: callback())
        layout.addWidget(button)
        self._buttons.append(button)
        return button

    def _timing_values(self):
        from core import reminders
        inferred = reminders.relative_text(self.message.text())
        if inferred:
            return None, inferred[0], inferred[1]
        return ((None, self.delay.value(), self.message.text()) if self.timing.currentData() == "relative"
                else (self.when.dateTime().toPyDateTime(), None, self.message.text()))

    def _preview(self, *_):
        if not hasattr(self, "preview"):
            return
        from core import reminders
        relative = self.timing.currentData() == "relative"
        self.delay.setVisible(relative)
        self.when.setVisible(not relative)
        try:
            when, delay, text = self._timing_values()
            inferred = reminders.relative_text(self.message.text())
            self.delay.setEnabled(not self._busy and not inferred)
            self.timing.setEnabled(not self._busy and not inferred)
            self.when.setEnabled(not self._busy and not inferred)
            if inferred:
                self.timing.blockSignals(True)
                self.timing.setCurrentIndex(0)
                self.timing.blockSignals(False)
                self.delay.blockSignals(True)
                self.delay.setValue(max(1, round(inferred[0])))
                self.delay.blockSignals(False)
                self.delay.setVisible(inferred[0].is_integer())
                self.when.hide()
            due = reminders.relative_target(delay) if delay is not None else when.astimezone()
            label = time_label(due.timestamp())
            if inferred:
                label = f"From your message: {label}"
            self.preview.setText(label + ("\nThe countdown starts when you save." if delay is not None else ""))
        except (ValueError, TypeError) as exc:
            self.preview.setText(str(exc))

    def _tick(self):
        if not self.isVisible():
            return
        self._preview()
        self._ticks += 1
        if self._ticks >= 15 and not self._busy:
            self._ticks = 0
            self._run(lambda: None, quiet=True)

    def _run(self, job, *, quiet=False, clear=False):
        if self._busy:
            return
        self._busy, self._clear_after = True, clear
        if not quiet:
            self.status.setText("Saving…")
            for widget in [*self._buttons, self.list, self.message, self.when, self.delay, self.timing, self.destination]:
                widget.setEnabled(False)

        def work():
            from core import reminders
            try:
                result = job()
                if isinstance(result, dict):
                    text = (f"{result['state'].capitalize()}: {result['message']} · "
                            f"{datetime.fromtimestamp(result['timestamp']).strftime('%I:%M:%S %p')}\n{delivery_label(result)}")
                else:
                    text = str(result or "")
                rows, ok = reminders.list_reminders(), True
            except Exception as exc:
                rows, text, ok = None, str(exc), False
            try:
                self.finished_work.emit(rows, text, ok)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="reminder-manager", daemon=True).start()

    def _finished(self, rows, text, ok):
        self._busy = False
        for widget in [*self._buttons, self.list, self.message, self.when, self.delay, self.timing, self.destination]:
            widget.setEnabled(True)
        if self._clear_after and ok:
            self._new()
        if rows is not None:
            self._rows = rows
            self._render()
        if text:
            self.status.setText(text)
        self._preview()
        self._update_actions()

    def _render(self, *_):
        if not hasattr(self, "list"):
            return
        old = self.list.currentItem()
        selected = old.data(Qt.ItemDataRole.UserRole)["id"] if old else None
        self.list.blockSignals(True)
        self.list.clear()
        category = self.filter.currentText()
        for row in self._rows:
            if not reminder_matches_category(row, category):
                continue
            timestamp = time_label(row["timestamp"]) if row["state"] == "upcoming" else datetime.fromtimestamp(row["timestamp"]).strftime("%d %b · %I:%M %p")
            title = row["message"].replace("\n", " ")
            if len(title) > 85:
                title = title[:82] + "…"
            item = QListWidgetItem(f"{title}\n{timestamp}\n{delivery_label(row)}")
            item.setData(Qt.ItemDataRole.UserRole, row)
            item.setToolTip("\n".join(str(row.get(k, "")) for k in ("message", "desktop_detail", "calendar_detail")))
            item.setSizeHint(QSize(0, 94))
            self.list.addItem(item)
            if row["id"] == selected:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.empty.setVisible(self.list.count() == 0)
        if selected and self.list.currentItem() is None:
            self._new()
        self._update_actions()

    def _update_actions(self):
        item = self.list.currentItem()
        self.selected_actions.setVisible(item is not None)
        if not item:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        active = row["state"] == "upcoming"
        for button in (self.primary, self.snooze_button, self.complete_button, self.cancel_button):
            button.setEnabled(active and not self._busy)
        self.retry_button.setVisible("pending" in (row["desktop_status"], row["calendar_status"]))
        self.destination.setEnabled(False)
        self.destination.setToolTip("To change destination, cancel this reminder and create a new one.")

    def _selected(self, item, previous=None):
        if not item:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        from core.reminders import relative_text
        try:
            parsed = relative_text(row["message"])
        except ValueError:
            parsed = None
        self.message.setText(parsed[1] if parsed else row["message"])
        self.when.setDateTime(QDateTime.fromSecsSinceEpoch(int(row["timestamp"])))
        self.timing.setCurrentIndex(1)
        self.destination.setCurrentIndex(self.destination.findData(row["destination"]))
        self.form_title.setText("Edit reminder")
        self.primary.setText("Save changes")
        self.new_button.show()
        self.status.setText(delivery_label(row))
        self._update_actions()

    def _id(self):
        item = self.list.currentItem()
        if not item:
            self.status.setText("Choose a reminder first.")
            return None
        return item.data(Qt.ItemDataRole.UserRole)["id"]

    def _new(self):
        self.list.setCurrentItem(None)
        self.message.clear()
        self.timing.setCurrentIndex(0)
        self.delay.setValue(2)
        self.when.setDateTime(QDateTime.currentDateTime().addSecs(120))
        self.form_title.setText("New reminder")
        self.primary.setText("Add reminder")
        self.primary.setEnabled(not self._busy)
        self.new_button.hide()
        self.selected_actions.hide()
        self.destination.setEnabled(not self._busy)
        self.destination.setToolTip("")
        self.status.clear()

    def _submit(self):
        self._edit() if self.list.currentItem() else self._create()

    def _create(self):
        from core import reminders
        try:
            when, delay, text = self._timing_values()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        destination = self.destination.currentData()
        self._run(lambda: reminders.create(text, when, destination, delay_minutes=delay), clear=True)

    def _edit(self):
        from core import reminders
        rid = self._id()
        if rid:
            try:
                when, delay, text = self._timing_values()
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self._run(lambda: reminders.change(rid, message=text, when=when, delay_minutes=delay))

    def _change(self, action):
        from core import reminders
        rid = self._id()
        if rid:
            funcs = {"cancel": lambda: reminders.finish(rid), "complete": lambda: reminders.finish(rid, "completed"),
                     "snooze": lambda: reminders.snooze(rid), "retry": lambda: reminders.retry(rid)}
            self._run(funcs[action])

    def _check_google(self):
        from core.calendar_reminders import connection_status
        self._run(lambda: connection_status()[1])
