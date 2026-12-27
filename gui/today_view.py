"""gui/today_view.py — Minimal date-wise desktop time breakdown view.

Shows only recorded foreground app time by date (Today, Yesterday, or any
calendar date), with KPI totals, Time by App bars, and a circular
Time by Category donut chart tailored for a creative director workflow.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from PyQt6.QtCore import QDate, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QBoxLayout,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gui.style import hud_font, mono_font, px_font, scroll_css
from gui.theme import C


_STACK_BREAKPOINT = 820
_AUTO_REFRESH_MS = 15_000


def _bar_palette() -> tuple[str, ...]:
    """Read colors from C dynamically so live re-theming stays accurate."""
    return (C.PRI, C.GREEN, C.AMB, C.ACC2, C.MUTED_C, C.ACC, C.PRI_DIM)


def _category_color(name: str, fallback_idx: int) -> str:
    """Distinct, high-contrast color per universal + creative category."""
    fixed = {
        "Design": "#9b59ff",         # Vivid violet
        "Video Editing": "#ff7b29",  # Tangerine orange
        "Audio & Voice": "#a3e635",  # Electric lime
        "Productivity": "#ffd43b",   # Bright yellow
        "Communication": "#00e676",  # Emerald green
        "Coding & Dev": "#ff3b3b",   # Vivid red
        "Research": "#00d4ff",       # Bright cyan
        "Social Media": "#ff57b9",   # Hot pink
        "Entertainment": "#c98a4b",  # Warm bronze
        "System": "#7c8ea6",         # Cool slate gray
        "Other": "#4f7dff",          # Royal blue
    }
    return fixed.get(name) or _bar_palette()[fallback_idx % len(_bar_palette())]


class CategoryDonut(QWidget):
    """Anti-aliased circular donut chart with interactive slice hover."""

    hovered_changed = pyqtSignal(int)  # index into items, or -1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(180, 185)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(205)
        self._items: list[dict] = []
        self._colors: list[str] = []
        self._angles: list[tuple[float, float]] = []  # (start_deg, span_deg)
        self._total_label = "0s"
        self._hover_idx = -1
        self._empty_text = "No data"

    def set_data(
        self,
        items: list[dict],
        colors: list[str],
        total_label: str,
        empty_text: str = "No data",
    ) -> None:
        self._items = list(items)
        self._colors = list(colors)
        self._total_label = total_label
        self._empty_text = empty_text
        if self._hover_idx >= len(self._items):
            self._hover_idx = -1
        self._compute_angles()
        self.update()

    def set_hovered(self, idx: int) -> None:
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()

    def _compute_angles(self) -> None:
        self._angles = []
        if not self._items:
            return
        values = [max(0.0, float(it.get("seconds") or it.get("pct") or 0.0)) for it in self._items]
        total = sum(values)
        if total <= 0:
            return
        non_zero = sum(1 for v in values if v > 0)
        gap = 2.6 if non_zero > 1 else 0.0
        # Start at 12 o'clock (90° in Qt angle coords) and go clockwise (negative span)
        cursor = 90.0
        for v in values:
            if v <= 0:
                self._angles.append((cursor, 0.0))
                continue
            raw_span = (v / total) * 360.0
            span = max(1.4, raw_span - gap) if non_zero > 1 else raw_span
            self._angles.append((cursor - gap / 2.0, -span))
            cursor -= raw_span

    def _hit_test(self, pos: QPointF) -> int:
        if not self._angles:
            return -1
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        dx, dy = pos.x() - cx, pos.y() - cy
        dist = math.hypot(dx, dy)
        radius = min(w, h) / 2.0 - 16.0
        thickness = max(16.0, min(26.0, radius * 0.27))
        if not (radius - thickness * 0.9 <= dist <= radius + thickness * 0.9):
            return -1
        # Angle in Qt degrees: 0° = 3 o'clock, counter-clockwise positive
        ang = math.degrees(math.atan2(-dy, dx))
        # Convert to clockwise distance from 12 o'clock [0, 360)
        cw = (90.0 - ang) % 360.0
        for idx, (start, span) in enumerate(self._angles):
            if span == 0:
                continue
            s_cw = (90.0 - start) % 360.0
            length = abs(span)
            rel = (cw - s_cw) % 360.0
            if rel <= length + 1.5:
                return idx
        return -1

    def mouseMoveEvent(self, event):
        idx = self._hit_test(event.position())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.hovered_changed.emit(idx)
            self.update()
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor
        )
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.hovered_changed.emit(-1)
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        size = min(w, h) - 32.0
        if size <= 40:
            return
        rect = QRectF((w - size) / 2.0, (h - size) / 2.0, size, size)
        thickness = max(16.0, min(24.0, size * 0.145))

        # Subtle background track ring
        track_pen = QPen(QColor(C.PANEL2), thickness)
        track_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(track_pen)
        p.drawEllipse(rect)

        ring_border = QPen(QColor(C.BORDER), 1.0)
        p.setPen(ring_border)
        outer_r = size / 2.0 + thickness / 2.0
        inner_r = size / 2.0 - thickness / 2.0
        cx, cy = w / 2.0, h / 2.0
        p.drawEllipse(QPointF(cx, cy), outer_r, outer_r)
        p.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

        # Draw slices
        if self._angles:
            for idx, (start_deg, span_deg) in enumerate(self._angles):
                if span_deg == 0:
                    continue
                col = QColor(self._colors[idx])
                is_hot = idx == self._hover_idx
                if self._hover_idx >= 0 and not is_hot:
                    col.setAlphaF(0.32)
                pen_w = thickness + (5.0 if is_hot else 0.0)
                if is_hot:
                    glow = QColor(self._colors[idx])
                    glow.setAlphaF(0.24)
                    gpen = QPen(glow, pen_w + 8.0)
                    gpen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    p.setPen(gpen)
                    p.drawArc(rect, int(round(start_deg * 16)), int(round(span_deg * 16)))

                pen = QPen(col, pen_w)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawArc(rect, int(round(start_deg * 16)), int(round(span_deg * 16)))

        # Center readout
        inner_box_w = max(70.0, inner_r * 1.72)
        if 0 <= self._hover_idx < len(self._items):
            it = self._items[self._hover_idx]
            top_txt = str(it.get("app") or "").upper()
            mid_txt = str(it.get("duration") or "0s")
            bot_txt = f"{it.get('pct', 0)}%"
            top_col = QColor(self._colors[self._hover_idx])
        elif self._items:
            top_txt = "TOTAL"
            mid_txt = self._total_label
            n = len(self._items)
            bot_txt = "1 category" if n == 1 else f"{n} categories"
            top_col = QColor(C.TEXT_DIM)
        else:
            top_txt = ""
            mid_txt = "—"
            bot_txt = self._empty_text
            top_col = QColor(C.TEXT_DIM)

        p.setPen(top_col)
        p.setFont(px_font(9, QFont.Weight.Bold, spacing=1.3))
        p.drawText(
            QRectF(cx - inner_box_w / 2.0, cy - 30, inner_box_w, 16),
            Qt.AlignmentFlag.AlignCenter,
            top_txt,
        )

        p.setPen(QColor(C.WHITE if self._items else C.TEXT_DIM))
        p.setFont(mono_font(15, QFont.Weight.Bold))
        p.drawText(
            QRectF(cx - inner_box_w / 2.0, cy - 13, inner_box_w, 28),
            Qt.AlignmentFlag.AlignCenter,
            mid_txt,
        )

        p.setPen(QColor(C.TEXT_MED))
        p.setFont(hud_font(8))
        p.drawText(
            QRectF(cx - inner_box_w / 2.0, cy + 15, inner_box_w, 18),
            Qt.AlignmentFlag.AlignCenter,
            bot_txt,
        )


class _LegendRow(QFrame):
    """Clickable/hoverable row inside the category donut legend."""

    hovered = pyqtSignal(int)

    def __init__(self, idx: int, name: str, color: str, duration: str, pct, parent=None):
        super().__init__(parent)
        self._idx = idx
        self._active = False
        self.setObjectName("LegendRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_style(False)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(8)

        dot = QFrame()
        dot.setFixedSize(9, 9)
        dot.setStyleSheet(
            f"background: {color}; border: none; border-radius: 4px;"
        )
        lay.addWidget(dot, 0)

        name_lbl = QLabel(name)
        name_lbl.setFont(hud_font(9, QFont.Weight.DemiBold))
        name_lbl.setStyleSheet(f"color: {C.TEXT}; border: none; background: transparent;")
        lay.addWidget(name_lbl, 1)

        dur_lbl = QLabel(duration)
        dur_lbl.setFont(mono_font(8, QFont.Weight.Bold))
        dur_lbl.setStyleSheet(f"color: {C.WHITE}; border: none; background: transparent;")
        dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(dur_lbl, 0)

        pct_lbl = QLabel(f"{pct}%")
        pct_lbl.setFixedWidth(48)
        pct_lbl.setFont(mono_font(8))
        pct_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; border: none; background: transparent;")
        pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(pct_lbl, 0)

    def set_highlighted(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self._apply_style(active)

    def _apply_style(self, active: bool) -> None:
        if active:
            self.setStyleSheet(
                f"QFrame#LegendRow {{ background: {C.PRI_GHO}; border: 1px solid {C.BORDER_B}; border-radius: 4px; }}"
            )
        else:
            self.setStyleSheet(
                "QFrame#LegendRow { background: transparent; border: 1px solid transparent; border-radius: 4px; }"
            )

    def enterEvent(self, event):
        self.hovered.emit(self._idx)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered.emit(-1)
        super().leaveEvent(event)


class TodayView(QWidget):
    """Date-wise screen time dashboard embedded directly in the main window."""

    def __init__(self, parent=None, day: str = ""):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")

        from memory.daily_log import resolve_date
        self._date_str: str = resolve_date(day)
        self._legend_rows: list[_LegendRow] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(10)

        # ── Top date navigation bar ──────────────────────────────────────────
        nav = QHBoxLayout()
        nav.setSpacing(6)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        self._title_lbl = QLabel("TODAY")
        self._title_lbl.setFont(px_font(18, QFont.Weight.DemiBold, spacing=2.4))
        self._title_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        title_col.addWidget(self._title_lbl)

        self._date_sub_lbl = QLabel("")
        self._date_sub_lbl.setFont(px_font(10, QFont.Weight.Normal, spacing=1.0))
        self._date_sub_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        title_col.addWidget(self._date_sub_lbl)
        nav.addLayout(title_col)
        nav.addStretch(1)

        self._btn_today = self._make_nav_btn("Today")
        self._btn_today.clicked.connect(lambda: self.set_date("today"))
        nav.addWidget(self._btn_today)

        self._btn_yesterday = self._make_nav_btn("Yesterday")
        self._btn_yesterday.clicked.connect(lambda: self.set_date("yesterday"))
        nav.addWidget(self._btn_yesterday)

        nav.addSpacing(4)

        self._btn_prev = self._make_nav_btn("‹", fixed_w=30)
        self._btn_prev.setToolTip("Previous day")
        self._btn_prev.clicked.connect(lambda: self._shift_day(-1))
        nav.addWidget(self._btn_prev)

        self._date_edit = QDateEdit()
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setDisplayFormat("dd MMM yyyy")
        self._date_edit.setFixedHeight(30)
        self._date_edit.setMinimumWidth(124)
        self._date_edit.setFont(mono_font(9))
        self._date_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self._date_edit.setMaximumDate(QDate.currentDate())
        self._date_edit.setStyleSheet(f"""
            QDateEdit {{
                background: {C.PANEL2};
                color: {C.WHITE};
                border: 1px solid {C.BORDER_B};
                border-radius: 3px;
                padding: 2px 8px;
            }}
            QDateEdit:hover {{
                border-color: {C.PRI};
            }}
            QDateEdit::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 20px;
                border-left: 1px solid {C.BORDER};
            }}
            QCalendarWidget QWidget {{
                background: {C.PANEL};
                color: {C.WHITE};
            }}
            QCalendarWidget QToolButton {{
                color: {C.PRI};
                background: transparent;
                font-weight: bold;
                padding: 4px;
            }}
            QCalendarWidget QAbstractItemView:enabled {{
                background: {C.BG};
                color: {C.TEXT};
                selection-background-color: {C.PRI_GHO};
                selection-color: {C.PRI};
            }}
            QCalendarWidget QAbstractItemView:disabled {{
                color: {C.TEXT_DIM};
            }}
        """)
        self._date_edit.dateChanged.connect(self._on_date_picked)
        nav.addWidget(self._date_edit)

        self._btn_next = self._make_nav_btn("›", fixed_w=30)
        self._btn_next.setToolTip("Next day")
        self._btn_next.clicked.connect(lambda: self._shift_day(1))
        nav.addWidget(self._btn_next)

        nav.addSpacing(4)

        self._btn_refresh = self._make_nav_btn("Refresh")
        self._btn_refresh.setToolTip("Refresh recorded time")
        self._btn_refresh.clicked.connect(self.refresh)
        nav.addWidget(self._btn_refresh)

        root.addLayout(nav)

        # ── KPI cards row ────────────────────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_total_val, self._kpi_total_sub = self._add_kpi_card(
            kpi_row, "TOTAL TIME", "0s", "recorded foreground time", C.PRI
        )
        self._kpi_top_val, self._kpi_top_sub = self._add_kpi_card(
            kpi_row, "TOP APP", "—", "no data yet", C.WHITE
        )
        self._kpi_count_val, self._kpi_count_sub = self._add_kpi_card(
            kpi_row, "APPS & SITES", "0", "0 categories", C.GREEN
        )
        root.addLayout(kpi_row)

        # ── Usage cards (Time by App + circular Time by Category) ────────────
        self._cards_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._cards_lay.setSpacing(10)

        app_card, self._app_list_lay, self._app_meta_lbl = self._make_breakdown_card(
            "TIME BY APP"
        )
        cat_card, self._cat_meta_lbl = self._make_donut_card("TIME BY CATEGORY")
        self._cards_lay.addWidget(app_card, stretch=6)
        self._cards_lay.addWidget(cat_card, stretch=5)
        root.addLayout(self._cards_lay, stretch=1)

        # ── Footnote strip ───────────────────────────────────────────────────
        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 2, 0)
        note = QLabel(
            "Foreground app time recorded while running (includes idle time). "
            "Categories are estimated."
        )
        note.setFont(hud_font(8))
        note.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        foot.addWidget(note, 1)

        self._live_lbl = QLabel("")
        self._live_lbl.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.0))
        self._live_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        foot.addWidget(self._live_lbl)
        root.addLayout(foot)

        # Auto-refresh while viewing today
        self._refresh_tmr = QTimer(self)
        self._refresh_tmr.setInterval(_AUTO_REFRESH_MS)
        self._refresh_tmr.timeout.connect(self._auto_tick)
        self._refresh_tmr.start()

        self.refresh()

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _make_nav_btn(self, text: str, fixed_w: int = 0) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(30)
        if fixed_w:
            b.setFixedWidth(fixed_w)
        b.setFont(hud_font(9, QFont.Weight.Bold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_nav_btn(b, active=False)
        return b

    @staticmethod
    def _style_nav_btn(btn: QPushButton, active: bool) -> None:
        if active:
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PRI_GHO};
                    color: {C.WHITE};
                    border: 1px solid {C.PRI};
                    border-radius: 3px;
                    padding: 0 11px;
                }}
                QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.PRI}; }}
            """)
        else:
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent;
                    color: {C.PRI};
                    border: 1px solid {C.BORDER_B};
                    border-radius: 3px;
                    padding: 0 10px;
                }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
                QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
            """)

    def _add_kpi_card(
        self, parent_lay: QHBoxLayout, title: str, value: str, sub: str, color: str
    ) -> tuple[QLabel, QLabel]:
        box = QFrame()
        box.setObjectName("KpiCard")
        box.setStyleSheet(f"""
            QFrame#KpiCard {{
                background: {C.PANEL2};
                border: 1px solid {C.BORDER};
                border-radius: 4px;
            }}
            QFrame#KpiCard QLabel {{
                border: none;
                background: transparent;
            }}
        """)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)

        t_lbl = QLabel(title)
        t_lbl.setFont(px_font(9, QFont.Weight.Bold, spacing=1.4))
        t_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; border: none; background: transparent;")

        v_lbl = QLabel(value)
        v_lbl.setFont(mono_font(16, QFont.Weight.Bold))
        v_lbl.setStyleSheet(f"color: {color}; border: none; background: transparent;")

        s_lbl = QLabel(sub)
        s_lbl.setFont(hud_font(8))
        s_lbl.setStyleSheet(f"color: {C.TEXT_MED}; border: none; background: transparent;")

        lay.addWidget(t_lbl)
        lay.addWidget(v_lbl)
        lay.addWidget(s_lbl)
        parent_lay.addWidget(box, 1)
        return v_lbl, s_lbl

    def _make_card_shell(self, title: str) -> tuple[QFrame, QVBoxLayout, QLabel]:
        card = QFrame()
        card.setObjectName("TodayCard")
        card.setStyleSheet(f"""
            QFrame#TodayCard {{
                background: {C.PANEL};
                border: 1px solid {C.BORDER};
                border-radius: 4px;
            }}
            QFrame#TodayCard QLabel {{
                border: none;
                background: transparent;
            }}
        """)
        outer = QVBoxLayout(card)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        hdr = QHBoxLayout()
        t_lbl = QLabel(title)
        t_lbl.setFont(px_font(10, QFont.Weight.Bold, spacing=1.5))
        t_lbl.setStyleSheet(f"color: {C.PRI}; border: none; background: transparent;")
        hdr.addWidget(t_lbl)
        hdr.addStretch(1)

        meta_lbl = QLabel("")
        meta_lbl.setFont(mono_font(8))
        meta_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; border: none; background: transparent;")
        hdr.addWidget(meta_lbl)
        outer.addLayout(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.BORDER}; border: none;")
        outer.addWidget(sep)
        return card, outer, meta_lbl

    def _make_breakdown_card(self, title: str) -> tuple[QFrame, QVBoxLayout, QLabel]:
        card, outer, meta_lbl = self._make_card_shell(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(
            "QScrollArea { border: none; background: transparent; }" + scroll_css()
        )
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        list_lay = QVBoxLayout(inner)
        list_lay.setContentsMargins(0, 2, 4, 2)
        list_lay.setSpacing(7)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        return card, list_lay, meta_lbl

    def _make_donut_card(self, title: str) -> tuple[QFrame, QLabel]:
        card, outer, meta_lbl = self._make_card_shell(title)

        self._cat_donut = CategoryDonut()
        self._cat_donut.hovered_changed.connect(self._on_donut_hover)
        outer.addWidget(self._cat_donut, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(
            "QScrollArea { border: none; background: transparent; }" + scroll_css()
        )
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        self._cat_legend_lay = QVBoxLayout(inner)
        self._cat_legend_lay.setContentsMargins(0, 2, 2, 2)
        self._cat_legend_lay.setSpacing(2)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        return card, meta_lbl

    def _on_donut_hover(self, idx: int) -> None:
        for i, row in enumerate(self._legend_rows):
            row.set_highlighted(i == idx)

    def _on_legend_hover(self, idx: int) -> None:
        self._cat_donut.set_hovered(idx)
        for i, row in enumerate(self._legend_rows):
            row.set_highlighted(i == idx)

    @staticmethod
    def _clear_layout(lay: QVBoxLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide()
                        sw.setParent(None)
                        sw.deleteLater()
                sub.deleteLater()

    # ── Navigation & Events ──────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        direction = (
            QBoxLayout.Direction.TopToBottom
            if self.width() < _STACK_BREAKPOINT
            else QBoxLayout.Direction.LeftToRight
        )
        if self._cards_lay.direction() != direction:
            self._cards_lay.setDirection(direction)

    def _auto_tick(self) -> None:
        if not self.isVisible():
            return
        from memory.daily_log import resolve_date
        today = resolve_date()
        self._date_edit.setMaximumDate(QDate.fromString(today, "yyyy-MM-dd"))
        if self._date_str == today:
            self.refresh()

    def set_date(self, day: str = "") -> None:
        from memory.daily_log import resolve_date
        target = resolve_date(day)
        today = resolve_date()
        if target > today:
            target = today
        self._date_str = target
        self.refresh()

    def _shift_day(self, delta: int) -> None:
        from memory.daily_log import resolve_date
        today = resolve_date()
        try:
            cur = datetime.strptime(self._date_str, "%Y-%m-%d")
            nxt = (cur + timedelta(days=delta)).strftime("%Y-%m-%d")
        except ValueError:
            nxt = today
        if nxt > today:
            nxt = today
        if nxt != self._date_str:
            self._date_str = nxt
            self.refresh()

    def _on_date_picked(self, qdate: QDate) -> None:
        picked = qdate.toString("yyyy-MM-dd")
        if picked and picked != self._date_str:
            self.set_date(picked)

    # ── Data Rendering ───────────────────────────────────────────────────────

    def _populate_bars(
        self, lay: QVBoxLayout, items: list[dict], empty_text: str
    ) -> None:
        self._clear_layout(lay)
        if not items:
            lbl = QLabel(empty_text)
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFont(hud_font(9))
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding: 28px 10px;")
            lay.addWidget(lbl)
            lay.addStretch(1)
            return

        for idx, item in enumerate(items):
            row = QWidget()
            row.setStyleSheet("background: transparent;")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 1, 0, 1)
            rl.setSpacing(10)

            label_text = str(item.get("app") or "Unknown")
            cat = str(item.get("category") or "")
            tip = f"{label_text}  ·  {cat}" if cat else label_text

            name_lbl = QLabel(label_text)
            name_lbl.setTextFormat(Qt.TextFormat.PlainText)
            name_lbl.setToolTip(tip)
            name_lbl.setFixedWidth(152)
            name_lbl.setWordWrap(True)
            name_lbl.setFont(hud_font(9))
            name_lbl.setStyleSheet(f"color: {C.TEXT}; border: none; background: transparent;")
            rl.addWidget(name_lbl, 0)

            track = QFrame()
            track.setObjectName("BarTrack")
            track.setFixedHeight(14)
            track.setStyleSheet(f"""
                QFrame#BarTrack {{
                    background: {C.PANEL2};
                    border: 1px solid {C.BORDER};
                    border-radius: 3px;
                }}
            """)
            tl = QHBoxLayout(track)
            tl.setContentsMargins(1, 1, 1, 1)
            tl.setSpacing(0)

            col = _category_color(cat, idx) if cat else _bar_palette()[idx % len(_bar_palette())]
            pct_val = max(1, min(100, round(float(item.get("pct") or 0))))
            fill = QFrame()
            fill.setObjectName("BarFill")
            fill.setStyleSheet(f"QFrame#BarFill {{ background: {col}; border: none; border-radius: 2px; }}")
            tl.addWidget(fill, pct_val)
            if pct_val < 100:
                spacer = QWidget()
                spacer.setStyleSheet("background: transparent;")
                tl.addWidget(spacer, 100 - pct_val)
            rl.addWidget(track, 1)

            dur_lbl = QLabel(f"{item.get('duration', '0s')}  ({item.get('pct', 0)}%)")
            dur_lbl.setFixedWidth(110)
            dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            dur_lbl.setFont(mono_font(8))
            dur_lbl.setStyleSheet(f"color: {C.TEXT_MED}; border: none; background: transparent;")
            rl.addWidget(dur_lbl, 0)

            lay.addWidget(row)

        lay.addStretch(1)

    def _populate_categories(
        self, items: list[dict], total_label: str, empty_text: str
    ) -> None:
        self._clear_layout(self._cat_legend_lay)
        self._legend_rows = []
        colors = [_category_color(str(it.get("app") or ""), i) for i, it in enumerate(items)]
        self._cat_donut.set_data(items, colors, total_label, empty_text=empty_text)

        if not items:
            lbl = QLabel(empty_text)
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFont(hud_font(9))
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding: 12px;")
            self._cat_legend_lay.addWidget(lbl)
            self._cat_legend_lay.addStretch(1)
            return

        for idx, item in enumerate(items):
            row = _LegendRow(
                idx=idx,
                name=str(item.get("app") or "Other"),
                color=colors[idx],
                duration=str(item.get("duration") or "0s"),
                pct=item.get("pct", 0),
            )
            row.hovered.connect(self._on_legend_hover)
            self._legend_rows.append(row)
            self._cat_legend_lay.addWidget(row)

        self._cat_legend_lay.addStretch(1)

    def refresh(self) -> None:
        from memory.daily_log import get_today_summary, resolve_date

        today = resolve_date()
        yesterday = resolve_date("yesterday")
        if self._date_str > today:
            self._date_str = today

        is_today = self._date_str == today
        is_yesterday = self._date_str == yesterday

        summary = get_today_summary(self._date_str)
        st = summary.get("stats") or {}
        app_usage = summary.get("app_usage") or []
        category_usage = summary.get("category_usage") or []

        # Friendly heading
        try:
            dt = datetime.strptime(self._date_str, "%Y-%m-%d")
            nice_date = dt.strftime("%a, %d %b %Y")
            day_name = dt.strftime("%A").upper()
        except ValueError:
            nice_date = self._date_str
            day_name = "ACTIVITY"

        if is_today:
            self._title_lbl.setText("TODAY")
            self._date_sub_lbl.setText(f"{nice_date}  ·  {self._date_str}")
        elif is_yesterday:
            self._title_lbl.setText("YESTERDAY")
            self._date_sub_lbl.setText(f"{nice_date}  ·  {self._date_str}")
        else:
            self._title_lbl.setText(day_name)
            self._date_sub_lbl.setText(f"{nice_date}  ·  {self._date_str}")

        # Sync date picker without re-emitting dateChanged
        self._date_edit.blockSignals(True)
        self._date_edit.setMaximumDate(QDate.fromString(today, "yyyy-MM-dd"))
        self._date_edit.setDate(QDate.fromString(self._date_str, "yyyy-MM-dd"))
        self._date_edit.blockSignals(False)

        self._style_nav_btn(self._btn_today, active=is_today)
        self._style_nav_btn(self._btn_yesterday, active=is_yesterday)
        self._btn_next.setEnabled(not is_today)

        # KPI cards
        total_time = str(st.get("laptop_time") or "0s")
        self._kpi_total_val.setText(total_time)
        self._kpi_total_sub.setText("today so far" if is_today else f"on {self._date_str}")

        if app_usage:
            top = app_usage[0]
            top_name = str(top.get("app") or "—")
            if len(top_name) > 22:
                top_name = top_name[:21].rstrip() + "…"
            self._kpi_top_val.setText(top_name)
            self._kpi_top_val.setToolTip(str(top.get("app") or ""))
            self._kpi_top_sub.setText(f"{top.get('duration', '0s')}  ·  {top.get('pct', 0)}% of total")
        else:
            self._kpi_top_val.setText("—")
            self._kpi_top_val.setToolTip("")
            self._kpi_top_sub.setText("no activity recorded")

        n_apps = len(app_usage)
        n_cats = len(category_usage)
        self._kpi_count_val.setText(str(n_apps))
        self._kpi_count_sub.setText("1 category" if n_cats == 1 else f"{n_cats} categories")

        # Breakdown meta counts
        self._app_meta_lbl.setText(f"{n_apps} tracked" if n_apps else "")
        self._cat_meta_lbl.setText(f"{n_cats} groups" if n_cats else "")

        empty_msg = (
            "Waiting for app activity.\nUse any app for a few seconds and it will appear here."
            if is_today
            else f"No app time was recorded on {self._date_str}."
        )
        self._populate_bars(self._app_list_lay, app_usage, empty_msg)
        self._populate_categories(
            category_usage,
            total_time,
            "Waiting for activity…" if is_today else "No data",
        )

        # Footnote live indicator
        if is_today:
            self._live_lbl.setText("●  LIVE TRACKING")
            self._live_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        else:
            self._live_lbl.setText("ARCHIVE")
            self._live_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
