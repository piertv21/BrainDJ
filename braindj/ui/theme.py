"""Dark/light themes as QSS built from color tokens."""
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF
from PySide6.QtWidgets import QMessageBox

TOKENS = {
    "dark": dict(bg="#0f1115", panel="#171a21", card="#1b1f27", border="#2a2f3a", text="#e8eaf0",
                 muted="#8a92a6", accent="#4f8cff", accent2="#7c5cff", ok="#2fbf71", warn="#f59e0b", bad="#ef4444",
                 input="#13161c", hover="#262b36", soft="rgba(79, 140, 255, 0.22)"),
    "light": dict(bg="#eef1f6", panel="#f7f9fc", card="#ffffff", border="#dde1ea", text="#1b1f29",
                  muted="#667085", accent="#2563eb", accent2="#6d4aff", ok="#16a34a", warn="#d97706", bad="#dc2626",
                  input="#f4f6fa", hover="#e8edf8", soft="rgba(37, 99, 235, 0.14)"),
}
CATEGORY = {"mix": "#3b82f6", "eq": "#a855f7", "fx": "#10b981"}  # block colors, same in both themes
CUE_COLORS = ("#ff292e", "#de713b", "#008bf7", "#fad83b", "#00ff00", "#fb40aa", "#40f9fb", "#be78ff")  # VirtualDJ's, cue 1-8
CARD_MARGIN = 14  # inside every card, on all four sides
_current = "dark"


def tok(name: str) -> str:
    return TOKENS[_current][name]


def current() -> str:
    return _current


def _arrow(direction: str, color: str) -> str:
    """QSS cannot draw an arrow: write a small triangle PNG to the temp folder and return its path."""
    path = Path(tempfile.gettempdir()) / f"braindj-{direction}-{color.lstrip('#')}.png"
    if not path.exists():
        img = QImage(18, 12, QImage.Format_ARGB32)  # shown at 9x6: twice as sharp on a scaled display
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        tri = [(1, 10), (17, 10), (9, 2)] if direction == "up" else [(1, 2), (17, 2), (9, 10)]
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in tri]))
        p.end()
        img.save(str(path))
    return path.as_posix()


# Qt draws square corners when border-radius is more than half the widget's height: keep pills under that.
def stylesheet(theme: str) -> str:
    global _current
    _current = theme
    t = TOKENS[theme]
    return f"""
* {{ font-family: "Montserrat"; font-size: 10pt; color: {t['text']}; }}
QMainWindow, QDialog, QMenu {{ background: {t['bg']}; }}
QWidget#root {{ background: {t['bg']}; }}
QToolTip {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px 8px; }}
QFrame#card {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 14px; }}
QFrame#card QLabel {{ background: transparent; }}
QFrame#card[glow] {{ border: 2px solid {t['border']}; }}
QFrame#card[glow="ok"] {{ border-color: {t['ok']}; }}
QFrame#card[glow="warn"] {{ border-color: {t['warn']}; }}
QLabel[muted="true"] {{ color: {t['muted']}; }}
QLabel#countdown {{ color: {t['warn']}; }}
QLabel#logo {{ font-size: 23pt; font-weight: 800; }}
QLabel#section {{ font-size: 12pt; font-weight: 700; }}
QLabel#tag {{ background: {t['hover']}; color: {t['muted']}; border-radius: 6px; padding: 1px 8px; font-size: 8pt;
    font-weight: 800; letter-spacing: 1px; }}
QLabel[badge], QFrame#card QLabel[badge] {{ border-radius: 9px; padding: 2px 10px; font-weight: 600; color: white; }}
QLabel[badge="ok"], QFrame#card QLabel[badge="ok"] {{ background: {t['ok']}; }}
QLabel[badge="warn"], QFrame#card QLabel[badge="warn"] {{ background: {t['warn']}; }}
QLabel[badge="bad"], QFrame#card QLabel[badge="bad"] {{ background: {t['bad']}; }}
QLabel[badge="off"], QFrame#card QLabel[badge="off"] {{ background: {t['hover']}; color: {t['muted']}; }}
QLabel#pill {{ border-radius: 10px; padding: 0 10px; font-size: 9pt; }}
QLabel#warn, QFrame#card QLabel#warn {{ background: {t['warn']}; color: #1b1f29; padding: 6px 10px; border-radius: 8px; font-weight: 600; }}
QLabel#alarm {{ background: {t['bad']}; color: white; padding: 8px 14px; font-weight: 600; border-radius: 10px; }}
QPushButton, QToolButton {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover, QToolButton:hover {{ background: {t['hover']}; border-color: {t['accent']}; }}
QToolButton#ghost {{ background: transparent; border: none; padding: 6px 10px; font-size: 13pt; }}
QToolButton#ghost:hover {{ background: {t['hover']}; }}
QToolButton#round {{ background: {t['hover']}; border: none; border-radius: 22px; padding: 0; }}
QToolButton#round:hover {{ background: {t['border']}; }}
QToolButton#round[active="true"] {{ background: {t['accent']}; }}
QToolButton#together {{ padding: 3px 8px; font-size: 9pt; color: {t['muted']}; }}
QToolButton#together:checked {{ background: {t['accent']}; border-color: {t['accent']}; color: white; font-weight: 700; }}
QToolButton#icon {{ background: transparent; border: none; border-radius: 8px; padding: 4px; }}
QToolButton#icon:hover {{ background: {t['hover']}; }}
QToolButton#icon[trash="true"]:enabled:hover {{ background: {t['bad']}; }}
QPushButton#play {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t['accent']}, stop:1 {t['accent2']});
    border: none; color: white; font-weight: 700; padding: 8px 20px; border-radius: 15px; }}
QPushButton#play:hover {{ background: {t['accent2']}; }}
QPushButton#preview {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t['accent']}, stop:1 {t['accent2']});
    border: 2px solid transparent; color: white; font-weight: 700; font-size: 9pt; padding: 2px 12px; border-radius: 10px; }}
QPushButton#preview:hover {{ background: {t['accent2']}; }}
QPushButton#preview:checked {{ background: {t['accent2']}; border-color: white; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['input']}; border: 1px solid {t['border']};
    border-radius: 8px; padding: 4px 8px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {t['accent']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 18px; border: none;
    background: transparent; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
QAbstractSpinBox::up-arrow {{ image: url({_arrow('up', t['muted'])}); width: 9px; height: 6px; }}
QAbstractSpinBox::down-arrow {{ image: url({_arrow('down', t['muted'])}); width: 9px; height: 6px; }}
QComboBox QAbstractItemView {{ background: {t['panel']}; selection-background-color: {t['accent']}; border: 1px solid {t['border']}; }}
QTableView, QListWidget, QPlainTextEdit {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 10px;
    selection-background-color: {t['soft']}; selection-color: {t['text']}; outline: none; }}
QFrame#card QTableView, QFrame#card QListWidget#library {{ background: transparent; border: none; }}
QTableView::item {{ border: none; padding: 0 6px; }}
QTableView {{ qproperty-alternatingRowColors: false; }}
QHeaderView::section {{ background: transparent; color: {t['muted']}; border: none; border-bottom: 1px solid {t['border']};
    padding: 6px 6px; font-size: 8pt; font-weight: 700; }}
QListWidget#library::item {{ padding: 4px 6px; border-radius: 8px; }}
QListWidget#library::item:hover {{ background: {t['hover']}; }}
QListWidget#library::item:selected {{ background: {t['soft']}; }}
QListWidget::item {{ border: none; }}
QWidget[blockrow="true"] {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QWidget[blockrow="true"] QLabel {{ background: transparent; }}
QWidget[blockrow="true"][run="active"] {{ background: {t['soft']}; border: 1px solid {t['accent']}; }}
QWidget[blockrow="true"][run="done"] {{ border: 1px solid {t['ok']}; }}
{"".join(f'QWidget[blockrow="true"][cat="{k}"] {{ border-left: 4px solid {v}; }}' + chr(10) for k, v in CATEGORY.items())}QWidget[blockrow="true"] QComboBox, QWidget[blockrow="true"] QDoubleSpinBox {{ padding: 1px 6px; min-height: 22px; }}
QPushButton[chip] {{ border-radius: 9px; padding: 2px 11px; font-size: 9pt; background: {t['hover']}; border: 1px solid transparent; }}
QPushButton[chip]:hover {{ border-color: {t['accent']}; }}
QPushButton[chip="profile"]:checked {{ background: {t['accent']}; color: white; font-weight: 600; }}
QPushButton[chip="custom"] {{ color: {t['accent2']}; border-color: {t['accent2']}; font-weight: 600; }}
QPushButton[chip="custom"]:checked {{ background: {t['accent2']}; color: white; }}
QPushButton#save {{ background: {t['accent2']}; color: white; font-weight: 600; border-color: {t['accent2']}; }}
QPushButton#save_song {{ background: {t['ok']}; color: white; font-weight: 600; border-color: {t['ok']}; }}
QPushButton#discard {{ background: transparent; font-weight: 600; border-color: {t['muted']}; }}
QPushButton#discard:hover {{ background: {t['hover']}; border-color: {t['accent']}; }}
QPushButton[chip="add"] {{ background: transparent; border: 1px dashed {t['border']}; padding: 1px 9px; }}
QPushButton[chip="add"]:hover {{ background: {t['hover']}; }}
QPushButton[chip="ghost"] {{ background: transparent; color: {t['muted']}; border: 1px dashed {t['border']}; }}
QMenu {{ border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['accent']}; color: white; }}
QProgressBar {{ background: {t['border']}; border: none; border-radius: 4px; max-height: 8px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 4px; }}
QSplitter::handle {{ background: {t['bg']}; }}
QSplitter::handle:hover {{ background: {t['soft']}; border-radius: 4px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px; min-width: 28px; }}
QScrollBar::handle:horizontal:hover {{ background: {t['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def cue_color(num: int) -> str:
    return CUE_COLORS[num - 1] if 1 <= num <= len(CUE_COLORS) else tok("muted")


def confirm(parent, title: str, text: str, yes: str, no: str, icon=QMessageBox.Question) -> bool:
    """A question with named buttons (not Yes/No); `no` is the default. True = `yes` clicked."""
    box = QMessageBox(icon, title, text, parent=parent)
    ok = box.addButton(yes, QMessageBox.DestructiveRole)
    box.setDefaultButton(box.addButton(no, QMessageBox.RejectRole))
    box.exec()
    return box.clickedButton() is ok


def set_badge(label, text: str, kind: str) -> None:
    """kind: ok | warn | bad | off."""
    label.setText(text)
    if label.property("badge") != kind:
        label.setProperty("badge", kind)
        label.style().unpolish(label)
        label.style().polish(label)
