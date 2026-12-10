"""Log view fed by a logging.Handler; the same log goes to a file."""
import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QPlainTextEdit

from braindj import config


class _Emitter(QObject):
    line = Signal(str)


class QtLogHandler(logging.Handler):
    """Safe from any thread: the signal is queued to the GUI thread."""

    def __init__(self):
        super().__init__()
        self.emitter = _Emitter()
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record):
        self.emitter.line.emit(self.format(record))


class LogPanel(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setMaximumBlockCount(2000)
        self.handler = QtLogHandler()
        self.handler.emitter.line.connect(self.appendPlainText)

    def install(self) -> None:
        """Route the `braindj` loggers to this panel and to braindj.log."""
        root = logging.getLogger("braindj")
        root.setLevel(logging.INFO)
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(config.LOG_PATH, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root.addHandler(fh)
        root.addHandler(self.handler)
