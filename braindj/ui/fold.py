"""Cards that fold to their header row, animated. When all the cards of a row fold, the window gets shorter by
what the row gave up (a maximized window gives it to another open row, else leaves it empty at the bottom);
when one opens again, the row takes that empty space first, then a taller window, then height from another row."""
from PySide6.QtCore import (QAbstractAnimation, QCoreApplication, QEasingCurve, QEvent, QObject, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtWidgets import QFrame, QSplitter, QToolButton, QVBoxLayout, QWidget

from braindj.i18n import tr
from braindj.ui import icons, theme

DURATION_MS = 220
OPEN_H = 320  # height of a row opened again when its old height is unknown
MAX_H = 16777215  # QWIDGETSIZE_MAX


def wrap_body(card: QFrame) -> QWidget:
    """Moves everything below the card's header (its first layout item) into one widget that can be hidden.
    A child hidden on purpose (e.g. a warning) stays hidden when the body shows again."""
    lay = card.layout()
    body = QWidget()
    inner = QVBoxLayout(body)
    inner.setContentsMargins(0, 0, 0, 0)
    inner.setSpacing(lay.spacing())
    while lay.count() > 1:
        stretch, item = lay.stretch(1), lay.takeAt(1)
        if item.widget():
            inner.addWidget(item.widget(), stretch)
        elif item.layout():
            inner.addLayout(item.layout(), stretch)
        else:
            inner.addItem(item)
    lay.addWidget(body, 1)
    return body


def holder(card: QFrame) -> QWidget:
    """What goes in the row splitter instead of the card. A QSplitter caps its height at the smallest maximum
    height of its children: a folded card must not cap its open neighbour, so it shrinks inside this box."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    lay.addWidget(card, 1)
    lay.addStretch(0)  # takes what a folded card leaves
    return box


class Folds(QObject):
    """`rows`: the vertical splitter; `cards`: name -> (card, index of its row in `rows`). Each card sits in the
    row splitter inside its holder(). `slack()`: the empty height below `rows` (when no row can take it)."""
    changed = Signal()

    def __init__(self, rows: QSplitter, cards: dict[str, tuple[QFrame, int]], slack=lambda: 0, parent=None):
        super().__init__(parent)
        self.rows, self._slack = rows, slack
        self.names = {card: name for name, (card, _) in cards.items()}
        self.row_of = {card: r for card, r in cards.values()}
        self.folded: set[QFrame] = set()
        self._body, self._button = {}, {}
        self._saved: dict[int, int] = {}  # row -> its height before all its cards folded
        self._step = self._end = None
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=DURATION_MS,
                                       easingCurve=QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(lambda t: self._step(float(t)))
        self._anim.finished.connect(lambda: self._end())
        for card in self.names:
            self._body[card] = wrap_body(card)
            b = QToolButton()
            b.setObjectName("icon")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=card: self.toggle(c))
            card.layout().itemAt(0).layout().addWidget(b)  # right end of the header
            self._button[card] = b
        self.update_icons()

    def even_headers(self) -> None:
        """Every header as tall as the tallest, so folded cards are all the same height (once styled)."""
        heads = [card.layout().itemAt(0).layout() for card in self.names]
        tallest = max(h.sizeHint().height() for h in heads)
        for h in heads:
            h.addStrut(tallest)

    def update_icons(self) -> None:
        for card, b in self._button.items():
            folded = card in self.folded
            b.setIcon(icons.icon("chevron_right" if folded else "chevron_down", theme.tok("muted"), 18))
            b.setToolTip(tr("Espandi") if folded else tr("Riduci"))

    def folded_names(self) -> list[str]:
        return sorted(self.names[c] for c in self.folded)

    def set_folded(self, names, animate: bool = False) -> None:
        for card, name in self.names.items():
            if (name in names) != (card in self.folded):
                self.toggle(card, animate)

    def _cards_in(self, r: int) -> list[QFrame]:
        return [c for c, row in self.row_of.items() if row == r]

    def _row_folded(self, r: int) -> bool:
        cards = self._cards_in(r)
        return bool(cards) and all(c in self.folded for c in cards)

    def toggle(self, card: QFrame, animate: bool = True) -> None:
        if self._anim.state() == QAbstractAnimation.Running:
            self._anim.setCurrentTime(DURATION_MS)  # finish the previous fold at once
        fold, r, body = card not in self.folded, self.row_of[card], self._body[card]
        cards, row, win = self._cards_in(r), self.rows.widget(r), self.rows.window()
        whole_row = all(c in self.folded or c is card for c in cards)  # the row folds (or opens) with this card
        open_rows = [i for i in self._cards_rows() if i != r and not self._row_folded(i)]
        donor = open_rows[0] if open_rows else None
        resizable = not win.windowState() & (Qt.WindowMaximized | Qt.WindowFullScreen)
        start, h0 = self.rows.sizes(), win.height()
        end, h1 = list(start), h0
        if fold:
            body.hide()
            low = card.minimumSizeHint().height()  # header only
            body.show()
            top, bottom = card.height(), low
            self.folded.add(card)
            if whole_row:
                if animate:
                    self._saved[r] = start[r]
                end[r] = bottom = max([low] + [c.maximumHeight() for c in cards if c is not card])
                freed = start[r] - end[r]
                if resizable:
                    h1 = h0 - freed
                elif donor is not None:
                    end[donor] += freed
        else:
            low = top = card.height()
            self.folded.discard(card)
            body.setMaximumHeight(0)
            body.show()
            bottom = row.height()
            if whole_row:
                want = self._saved.pop(r, max([OPEN_H] + [c.sizeHint().height() for c in cards]))  # none after a restart
                need = max(want - start[r], 0)
                slack = self._slack()  # all of it: the row is the only one that can grow into it
                grow = take = 0
                if resizable:
                    room = win.screen().availableGeometry().height() - win.frameGeometry().height()
                    grow = max(min(need - slack, room), 0)
                if donor is not None:
                    spare = start[donor] - self.rows.widget(donor).minimumSizeHint().height()
                    take = max(min(need - slack - grow, spare), 0)
                    end[donor] -= take
                end[r] = bottom = start[r] + slack + grow + take
                h1 = h0 + grow
        gap = card.layout().spacing()
        lerp = lambda a, b, t: round(a + (b - a) * t)

        def step(t: float) -> None:
            h = lerp(top, bottom, t)
            card.setMaximumHeight(h)
            body.setMaximumHeight(max(h - low - gap, 0))  # lets the card shrink below its content
            if whole_row:  # a QSplitter row is as tall as the smallest cap of its holders
                cap = lerp(start[r], end[r], t)
                for c in cards:
                    c.parentWidget().setMaximumHeight(cap)
                row.setMaximumHeight(cap)  # it would recompute it from the holders only later
                self.rows.updateGeometry()  # the window's layout too: it may keep the old total height
                if h1 != h0:
                    QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)  # else a stale minimum blocks it
                    win.resize(win.width(), lerp(h0, h1, t))
                self.rows.setSizes([lerp(a, b, t) for a, b in zip(start, end)])

        def done() -> None:
            body.setMaximumHeight(MAX_H)
            if fold:
                body.hide()
                card.setMaximumHeight(low)
            else:
                card.setMaximumHeight(MAX_H)
                if whole_row:
                    for c in cards:
                        c.parentWidget().setMaximumHeight(MAX_H)
                    row.setMaximumHeight(MAX_H)
            if whole_row:  # once the layouts settle: the exact heights, not the splitter's rescaling
                QTimer.singleShot(0, self, lambda: self._settle(win, h1 if h1 != h0 else None, end))
            self.changed.emit()

        self._step, self._end = step, done
        self.update_icons()  # the chevron turns at the click, the card follows
        if animate:
            self._anim.start()
        else:
            step(1.0)
            done()

    def _settle(self, win, height, sizes) -> None:
        if height is not None:
            win.resize(win.width(), height)
        self.rows.updateGeometry()
        QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        self.rows.setSizes(sizes)

    def _cards_rows(self) -> list[int]:
        return sorted(set(self.row_of.values()))
