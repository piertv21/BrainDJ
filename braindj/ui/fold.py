"""Cards that fold to their header row, animated. A row of the main splitter whose cards are all folded gives its
height to another row, and gets it back when a card opens again."""
from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QObject, Qt, QVariantAnimation, Signal
from PySide6.QtWidgets import QFrame, QSplitter, QToolButton, QVBoxLayout, QWidget

from braindj.i18n import tr
from braindj.ui import icons, theme

DURATION_MS = 220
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
    row splitter inside its holder()."""
    changed = Signal()

    def __init__(self, rows: QSplitter, cards: dict[str, tuple[QFrame, int]], parent=None):
        super().__init__(parent)
        self.rows = rows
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
            card.layout().itemAt(0).layout().insertWidget(0, b)
            self._button[card] = b
        self.update_icons()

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
        cards, row = self._cards_in(r), self.rows.widget(r)
        whole_row = all(c in self.folded or c is card for c in cards)  # the row folds (or opens) with this card
        others = [i for i in self._cards_rows() if i != r and not self._row_folded(i)]
        donor = others[0] if others else 0  # where a folded row's height goes: another open row, else the decks
        start = self.rows.sizes()
        end = list(start)
        if fold:
            body.hide()
            low = card.minimumSizeHint().height()  # header only
            body.show()
            top, bottom = card.height(), low
            self.folded.add(card)
            if whole_row:
                if animate:
                    self._saved[r] = start[r]
                end[r] = max([low] + [c.maximumHeight() for c in cards if c is not card])
                end[donor] += start[r] - end[r]
                bottom = end[r]
        else:
            low = top = card.height()
            self.folded.discard(card)
            body.setMaximumHeight(0)
            body.show()
            bottom = row.height()
            if whole_row:
                for c in cards:
                    c.parentWidget().setMaximumHeight(MAX_H)
                row.setMaximumHeight(MAX_H)  # the splitter would recompute it from the holders only later
                want = self._saved.pop(r, max(c.sizeHint().height() for c in cards))
                spare = start[donor] - self.rows.widget(donor).minimumSizeHint().height()
                give = max(min(want - start[r], spare), 0)
                end[r], end[donor] = start[r] + give, start[donor] - give
                bottom = end[r]
        gap = card.layout().spacing()

        def step(t: float) -> None:
            h = round(top + (bottom - top) * t)
            card.setMaximumHeight(h)
            body.setMaximumHeight(max(h - low - gap, 0))  # lets the card shrink below its content
            if whole_row:
                self.rows.setSizes([round(a + (b - a) * t) for a, b in zip(start, end)])

        def done() -> None:
            body.setMaximumHeight(MAX_H)
            if fold:
                body.hide()
                card.setMaximumHeight(low)
                if whole_row:  # the row splitter takes the smallest cap of its holders: dragging cannot open it
                    for c in cards:
                        c.parentWidget().setMaximumHeight(end[r])
            else:
                card.setMaximumHeight(MAX_H)
            self.changed.emit()

        self._step, self._end = step, done
        self.update_icons()  # the chevron turns at the click, the card follows
        if animate:
            self._anim.start()
        else:
            step(1.0)
            done()

    def _cards_rows(self) -> list[int]:
        return sorted(set(self.row_of.values()))
