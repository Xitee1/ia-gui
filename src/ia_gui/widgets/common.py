"""Shared UI helpers: palette-derived styling and list delegates.

All colors here are derived from the active palette (or picked per light/dark
ground), so the app keeps following the system theme.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

TITLE_ROLE = Qt.ItemDataRole.UserRole + 101
DETAIL_ROLE = Qt.ItemDataRole.UserRole + 102
STATUS_KEY_ROLE = Qt.ItemDataRole.UserRole + 103  # "ok" | "err" | "warn" | "busy" | ""
PILL_TEXT_ROLE = Qt.ItemDataRole.UserRole + 104
DETAIL2_ROLE = Qt.ItemDataRole.UserRole + 105  # optional third row
DETAIL2_RIGHT_ROLE = Qt.ItemDataRole.UserRole + 106  # right-aligned part of that row
PROGRESS_ROLE = Qt.ItemDataRole.UserRole + 107  # upload progress in permille; None = no bar


def themed_icon(name: str, fallback: QStyle.StandardPixmap | None = None) -> QIcon:
    """Icon from the system theme, with a Qt standard icon as fallback."""
    icon = QIcon.fromTheme(name)
    if icon.isNull() and fallback is not None:
        icon = QApplication.style().standardIcon(fallback)
    return icon


def is_dark(widget: QWidget) -> bool:
    return widget.palette().color(QPalette.ColorRole.Window).lightness() < 128


def secondary_css(widget: QWidget, alpha: float = 0.72) -> str:
    """Stylesheet color for readable secondary text (NOT disabled-gray)."""
    c = widget.palette().color(QPalette.ColorRole.WindowText)
    return f"color: rgba({c.red()}, {c.green()}, {c.blue()}, {alpha});"


def make_secondary(label: QLabel, alpha: float = 0.72) -> QLabel:
    label.setStyleSheet(secondary_css(label, alpha))
    return label


def make_heading(label: QLabel, delta: float = 1.0) -> QLabel:
    font = label.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() + delta)
    label.setFont(font)
    return label


def semantic_color(key: str, widget: QWidget) -> QColor:
    """Status color (ok/err/warn/busy) legible on the current ground."""
    dark = is_dark(widget)
    colors = {
        "ok": "#6abf7b" if dark else "#1f7a3d",
        "err": "#e06c60" if dark else "#b3261e",
        "warn": "#e0a34e" if dark else "#8a5a00",
        "busy": "#6da8dc" if dark else "#1e5f96",
    }
    return QColor(colors.get(key, "#888888"))


def accent_button_css(widget: QWidget) -> str:
    """Filled primary-action button using the theme's highlight color."""
    p = widget.palette()
    hl = p.color(QPalette.ColorRole.Highlight)
    txt = p.color(QPalette.ColorRole.HighlightedText)
    hover = hl.lighter(112).name()
    pressed = hl.darker(112).name()
    return (
        "QPushButton {"
        f" background-color: {hl.name()}; color: {txt.name()};"
        " border: none; border-radius: 4px; padding: 8px 22px; font-weight: 600; }"
        f"QPushButton:hover {{ background-color: {hover}; }}"
        f"QPushButton:pressed {{ background-color: {pressed}; }}"
        "QPushButton:disabled {"
        f" background-color: rgba({hl.red()},{hl.green()},{hl.blue()},0.35);"
        f" color: rgba({txt.red()},{txt.green()},{txt.blue()},0.55); }}"
    )


def card(title: str, hint: str = "") -> tuple[QFrame, QVBoxLayout]:
    """A framed section with a bold header, replacing dense QGroupBoxes."""
    frame = QFrame()
    frame.setFrameShape(QFrame.Shape.StyledPanel)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 12, 16, 14)
    layout.setSpacing(10)
    head = QHBoxLayout()
    title_label = make_heading(QLabel(title), 0.5)
    head.addWidget(title_label)
    head.addStretch(1)
    if hint:
        head.addWidget(make_secondary(QLabel(hint)))
    layout.addLayout(head)
    return frame, layout


class TwoLineDelegate(QStyledItemDelegate):
    """List rows with a status stripe, elided title, colored pill and a
    secondary detail line. Reads TITLE/DETAIL/STATUS_KEY/PILL_TEXT roles;
    DisplayRole should carry the title for keyboard search (not painted).
    """

    _PAD_X = 10
    _PAD_Y = 8
    _GAP = 3
    _STRIPE = 3

    def paint(self, painter, option, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.icon = QIcon()
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        group = (
            QPalette.ColorGroup.Normal
            if opt.state & QStyle.StateFlag.State_Enabled
            else QPalette.ColorGroup.Disabled
        )
        title_color = opt.palette.color(
            group,
            QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text,
        )
        detail_color = QColor(title_color)
        detail_color.setAlphaF(0.68)

        status_key = index.data(STATUS_KEY_ROLE) or ""
        pill_text = index.data(PILL_TEXT_ROLE) or ""
        status_color = semantic_color(status_key, widget) if widget and status_key else None

        rect = opt.rect.adjusted(self._PAD_X, self._PAD_Y, -self._PAD_X, -self._PAD_Y)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if status_color is not None:
            stripe = QRectF(
                opt.rect.x() + 3, opt.rect.y() + 6, self._STRIPE, opt.rect.height() - 12
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(status_color)
            painter.drawRoundedRect(stripe, 1.5, 1.5)
            rect = rect.adjusted(self._STRIPE + 4, 0, 0, 0)

        title_font = QFont(opt.font)
        title_font.setWeight(QFont.Weight.DemiBold)
        title_fm = QFontMetrics(title_font)
        detail_font = QFont(opt.font)
        detail_font.setPointSizeF(max(opt.font.pointSizeF() * 0.92, 7.5))
        detail_fm = QFontMetrics(detail_font)

        # pill on the right of the title line
        pill_width = 0
        if pill_text and status_color is not None:
            pill_font = QFont(opt.font)
            pill_font.setPointSizeF(max(opt.font.pointSizeF() * 0.82, 7.0))
            pill_font.setWeight(QFont.Weight.DemiBold)
            pill_fm = QFontMetrics(pill_font)
            text_w = pill_fm.horizontalAdvance(pill_text)
            pill_h = pill_fm.height() + 4
            pill_rect = QRectF(
                rect.right() - text_w - 16, rect.y() + (title_fm.height() - pill_h) / 2,
                text_w + 16, pill_h,
            )
            pill_color = (
                opt.palette.color(QPalette.ColorRole.HighlightedText)
                if selected
                else status_color
            )
            bg = QColor(pill_color)
            bg.setAlphaF(0.16)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(pill_rect, pill_rect.height() / 2, pill_rect.height() / 2)
            painter.setPen(pill_color)
            painter.setFont(pill_font)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)
            pill_width = int(pill_rect.width()) + 8

        painter.setFont(title_font)
        painter.setPen(title_color)
        title = index.data(TITLE_ROLE) or ""
        painter.drawText(
            QRect(rect.x(), rect.y(), rect.width() - pill_width, title_fm.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_fm.elidedText(title, Qt.TextElideMode.ElideRight, rect.width() - pill_width),
        )
        painter.setFont(detail_font)
        painter.setPen(detail_color)
        y = rect.y() + title_fm.height() + self._GAP
        painter.drawText(
            QRect(rect.x(), y, rect.width(), detail_fm.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            detail_fm.elidedText(
                index.data(DETAIL_ROLE) or "", Qt.TextElideMode.ElideMiddle, rect.width()
            ),
        )
        detail2 = index.data(DETAIL2_ROLE) or ""
        detail2_right = index.data(DETAIL2_RIGHT_ROLE) or ""
        if detail2 or detail2_right:
            y += detail_fm.height() + self._GAP
            right_width = 0
            if detail2_right:
                right_width = detail_fm.horizontalAdvance(detail2_right) + 8
                painter.drawText(
                    QRect(rect.x(), y, rect.width(), detail_fm.height()),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    detail2_right,
                )
            if detail2:
                painter.drawText(
                    QRect(rect.x(), y, rect.width() - right_width, detail_fm.height()),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    detail_fm.elidedText(
                        detail2, Qt.TextElideMode.ElideRight, rect.width() - right_width
                    ),
                )

        # thin progress bar along the bottom edge (inside the bottom padding,
        # so it works with uniform row heights)
        progress = index.data(PROGRESS_ROLE)
        if progress is not None:
            track = QRectF(rect.x(), opt.rect.bottom() - 5.0, rect.width(), 3.0)
            base = QColor(title_color)
            base.setAlphaF(0.18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(base)
            painter.drawRoundedRect(track, 1.5, 1.5)
            fill = QRectF(track)
            fill.setWidth(track.width() * min(max(int(progress), 0), 1000) / 1000)
            painter.setBrush(
                opt.palette.color(QPalette.ColorRole.HighlightedText)
                if selected
                else opt.palette.color(QPalette.ColorRole.Highlight)
            )
            painter.drawRoundedRect(fill, 1.5, 1.5)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        fm = QFontMetrics(opt.font)
        detail_height = round(fm.height() * 0.92)
        height = 2 * self._PAD_Y + fm.height() + self._GAP + detail_height + 2
        if index.data(DETAIL2_ROLE) or index.data(DETAIL2_RIGHT_ROLE):
            height += self._GAP + detail_height
        return QSize(180, height)
