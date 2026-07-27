"""Small shared UI helpers."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

TITLE_ROLE = Qt.ItemDataRole.UserRole + 101
DETAIL_ROLE = Qt.ItemDataRole.UserRole + 102


def themed_icon(name: str, fallback: QStyle.StandardPixmap | None = None) -> QIcon:
    """Icon from the system theme, with a Qt standard icon as fallback."""
    icon = QIcon.fromTheme(name)
    if icon.isNull() and fallback is not None:
        icon = QApplication.style().standardIcon(fallback)
    return icon


class TwoLineDelegate(QStyledItemDelegate):
    """Uniform two-line list rows: elided title plus a muted detail line.

    Reads TITLE_ROLE / DETAIL_ROLE; the item's DisplayRole should carry the
    title too so keyboard search keeps working (it is not painted).
    """

    _PAD_X = 4
    _PAD_Y = 5
    _GAP = 1

    def paint(self, painter, option, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        rect = rect.adjusted(self._PAD_X, self._PAD_Y, -self._PAD_X, -self._PAD_Y)
        group = (
            QPalette.ColorGroup.Normal
            if opt.state & QStyle.StateFlag.State_Enabled
            else QPalette.ColorGroup.Disabled
        )
        role = (
            QPalette.ColorRole.HighlightedText
            if opt.state & QStyle.StateFlag.State_Selected
            else QPalette.ColorRole.Text
        )
        title_color = opt.palette.color(group, role)
        detail_color = QColor(title_color)
        detail_color.setAlphaF(0.65)

        title = index.data(TITLE_ROLE) or ""
        detail = index.data(DETAIL_ROLE) or ""
        title_fm = QFontMetrics(opt.font)
        detail_font = QFont(opt.font)
        detail_font.setPointSizeF(max(opt.font.pointSizeF() * 0.9, 7.0))
        detail_fm = QFontMetrics(detail_font)

        painter.save()
        painter.setFont(opt.font)
        painter.setPen(title_color)
        painter.drawText(
            QRect(rect.x(), rect.y(), rect.width(), title_fm.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_fm.elidedText(title, Qt.TextElideMode.ElideRight, rect.width()),
        )
        painter.setFont(detail_font)
        painter.setPen(detail_color)
        painter.drawText(
            QRect(
                rect.x(),
                rect.y() + title_fm.height() + self._GAP,
                rect.width(),
                detail_fm.height(),
            ),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            detail_fm.elidedText(detail, Qt.TextElideMode.ElideMiddle, rect.width()),
        )
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        fm = QFontMetrics(opt.font)
        height = 2 * self._PAD_Y + fm.height() + self._GAP + round(fm.height() * 0.9) + 2
        return QSize(160, height)
