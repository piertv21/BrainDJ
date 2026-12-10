"""Dark/light themes as QSS built from color tokens."""
TOKENS = {
    "dark": dict(bg="#14161b", panel="#1c1f26", card="#232731", border="#2f3440", text="#e6e8ee",
                 muted="#8b93a5", accent="#4f8cff", ok="#2fbf71", warn="#f59e0b", bad="#ef4444", input="#171a20"),
    "light": dict(bg="#f2f4f8", panel="#ffffff", card="#ffffff", border="#d5d9e2", text="#1b1f29",
                  muted="#667085", accent="#2563eb", ok="#16a34a", warn="#d97706", bad="#dc2626", input="#f8fafc"),
}
CATEGORY = {"mix": "#3b82f6", "eq": "#a855f7", "fx": "#10b981"}  # block colors, same in both themes
MONO = "Cascadia Mono, Consolas, monospace"
_current = "dark"


def tok(name: str) -> str:
    return TOKENS[_current][name]


def stylesheet(theme: str) -> str:
    global _current
    _current = theme
    t = TOKENS[theme]
    return f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; color: {t['text']}; }}
QMainWindow, QDialog, QMenu {{ background: {t['bg']}; }}
QWidget#root {{ background: {t['bg']}; }}
QFrame#card {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QFrame#card QLabel {{ background: transparent; }}
QLabel[muted="true"] {{ color: {t['muted']}; }}
QLabel[mono="true"] {{ font-family: {MONO}; }}
QLabel#disc {{ background: {t['accent']}; color: white; border-radius: 28px; font-size: 22pt; font-weight: 700; }}
QLabel[badge], QFrame#card QLabel[badge] {{ border-radius: 9px; padding: 2px 10px; font-weight: 600; color: white; }}
QLabel[badge="ok"], QFrame#card QLabel[badge="ok"] {{ background: {t['ok']}; }}
QLabel[badge="warn"], QFrame#card QLabel[badge="warn"] {{ background: {t['warn']}; }}
QLabel[badge="bad"], QFrame#card QLabel[badge="bad"] {{ background: {t['bad']}; }}
QLabel[badge="off"], QFrame#card QLabel[badge="off"] {{ background: {t['border']}; color: {t['muted']}; }}
QLabel#alarm {{ background: {t['bad']}; color: white; padding: 6px 12px; font-weight: 600; border-radius: 6px; }}
QPushButton, QToolButton {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t['accent']}; }}
QPushButton[seg="true"] {{ font-weight: 800; font-size: 10pt; letter-spacing: 1px; min-width: 120px; padding: 9px 18px;
    background: {t['panel']}; color: {t['muted']}; border: 1px solid {t['border']}; }}
QPushButton#segManual {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton#segAuto {{ border-top-left-radius: 0; border-bottom-left-radius: 0; border-left: none; }}
QPushButton#segManual:checked {{ background: {t['warn']}; border-color: {t['warn']}; color: #1b1f29; }}
QPushButton#segAuto:checked {{ background: {t['ok']}; border-color: {t['ok']}; color: white; }}
QPushButton#play {{ background: {t['accent']}; border-color: {t['accent']}; color: white; font-weight: 700; padding: 6px 16px; }}
QPushButton#play:hover {{ background: {t['ok']}; border-color: {t['ok']}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['input']}; border: 1px solid {t['border']};
    border-radius: 5px; padding: 3px 6px; }}
QComboBox QAbstractItemView {{ background: {t['panel']}; selection-background-color: {t['accent']}; }}
QTableView, QListWidget, QPlainTextEdit {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 6px;
    alternate-background-color: {t['card']}; selection-background-color: {t['accent']}; selection-color: white; }}
QPlainTextEdit {{ font-family: {MONO}; font-size: 9pt; }}
QHeaderView::section {{ background: {t['card']}; color: {t['muted']}; border: none; padding: 4px 6px; }}
QListWidget::item {{ border: none; }}
QWidget[blockrow="true"] {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 6px; }}
QWidget[blockrow="true"] QLabel {{ background: transparent; }}
QMenu::item:selected {{ background: {t['accent']}; color: white; }}
QSplitter::handle {{ background: {t['bg']}; }}
QScrollBar:vertical {{ background: {t['bg']}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 5px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
"""


def set_badge(label, text: str, kind: str) -> None:
    """kind: ok | warn | bad | off."""
    label.setText(text)
    if label.property("badge") != kind:
        label.setProperty("badge", kind)
        label.style().unpolish(label)
        label.style().polish(label)
