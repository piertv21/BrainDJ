"""Layout helpers: a layout that wraps its widgets to the next row when the width runs out (Qt's flow example), and
a label that shortens its text with "…" instead of forcing its card wider."""
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QLayout, QSizePolicy


class ElidedLabel(QLabel):
    """One line; a long text ends with "…" (full text in the tooltip), so cards can be made narrow."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.contentsRect(), self.alignment() | Qt.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.contentsRect().width()))


class FlowLayout(QLayout):
    def __init__(self, parent=None, spacing: int = 6, last_right: bool = False, right: bool = False):
        """`last_right`: the last item sits at the right edge of its row. `right`: every row ends at the right edge,
        its items centered on one line (buttons of different heights)."""
        super().__init__(parent)
        self._items = []
        self._gap = spacing
        self._last_right = last_right
        self._right = right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        rows, used = [], 0
        for item in self._items:
            if item.isEmpty():  # a hidden widget leaves no gap
                continue
            w = item.sizeHint().width()
            if not rows or used + w > area.width():
                rows.append([])
                used = 0
            rows[-1].append(item)
            used += w + self._gap
        y = area.y()
        for row in rows:
            row_h = max(item.sizeHint().height() for item in row)
            x = area.x()
            if self._right:
                x = max(x, area.right() + 1 - sum(item.sizeHint().width() + self._gap for item in row) + self._gap)
            for item in row:
                size = item.sizeHint()
                if self._last_right and item is self._items[-1]:
                    x = max(x, area.right() + 1 - size.width())
                if apply:
                    item.setGeometry(QRect(QPoint(x, y + ((row_h - size.height()) // 2 if self._right else 0)), size))
                x += size.width() + self._gap
            y += row_h + self._gap
        return y - (self._gap if rows else 0) - rect.y() + m.bottom()
