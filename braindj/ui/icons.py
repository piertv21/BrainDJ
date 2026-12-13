"""Small vector icons and cover thumbnails, drawn with QPainter (no icon font, no image files)."""
import functools
import logging
import queue
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication

from braindj import library
from braindj.ui import theme

log = logging.getLogger("braindj.ui")


def _canvas(size: int) -> tuple[QPixmap, QPainter]:
    dpr = QApplication.primaryScreen().devicePixelRatio() if QApplication.primaryScreen() else 1.0
    pm = QPixmap(round(size * dpr), round(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    return pm, p


def _draw(name: str, p: QPainter, color: QColor) -> None:
    """Shapes on a 24x24 grid."""
    pen = QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    if name == "grip":  # the "three bars" handle: this row can be dragged
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for y in (6.5, 11, 15.5):
            p.drawRoundedRect(QRectF(5, y, 14, 2.2), 1.1, 1.1)
    elif name == "trash":
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(4.5, 6.5), QPointF(19.5, 6.5))
        p.drawPolyline(QPolygonF([QPointF(9, 6.5), QPointF(9, 3.8), QPointF(15, 3.8), QPointF(15, 6.5)]))
        p.drawPolyline(QPolygonF([QPointF(6.5, 6.5), QPointF(7.5, 20), QPointF(16.5, 20), QPointF(17.5, 6.5)]))
        p.drawLine(QPointF(10, 10.5), QPointF(10, 16.5))
        p.drawLine(QPointF(14, 10.5), QPointF(14, 16.5))
    elif name == "play":
        p.setPen(QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(8, 5), QPointF(19, 12), QPointF(8, 19)]))
    elif name == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(7, 5, 3.6, 14), 1.2, 1.2)
        p.drawRoundedRect(QRectF(13.4, 5, 3.6, 14), 1.2, 1.2)
    elif name == "dot":  # a cue's color in a list
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QRectF(4, 4, 16, 16))
    elif name in ("chevron_down", "chevron_right"):  # fold toggle of a card: open / folded
        p.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        pts = [(7, 9.5), (12, 14.5), (17, 9.5)] if name == "chevron_down" else [(9.5, 7), (14.5, 12), (9.5, 17)]
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in pts]))
    else:
        raise ValueError(name)


@functools.lru_cache(maxsize=128)  # repainted often (trash per row, play/pause): draw each variant once
def icon(name: str, color: str | None = None, size: int = 20, canvas: int | None = None) -> QIcon:
    """The shape is `size` px, centered in a `canvas` x `canvas` pixmap (a table column wants a bigger icon box)."""
    canvas = canvas or size
    pm, p = _canvas(canvas)
    p.translate((canvas - size) / 2, (canvas - size) / 2)
    p.scale(size / 24, size / 24)
    _draw(name, p, QColor(color or theme.tok("muted")))
    p.end()
    return QIcon(pm)


_covers: dict[tuple, QPixmap] = {}  # (path, size, radius, theme) -> thumbnail, or the placeholder while it loads
_COVER_CACHE_MAX = 1500


def _clip(p: QPainter, size: int, radius: int) -> None:
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(clip)


def _render(track, size: int, radius: int, dpr: float) -> QImage | None:
    """The cover cropped to a rounded square (worker thread: QImage only, no QPixmap). None = no cover."""
    src = library.cover(track)
    img = QImage.fromData(src) if isinstance(src, bytes) else QImage(str(src)) if src else QImage()
    if img.isNull():
        return None
    out = QImage(round(size * dpr), round(size * dpr), QImage.Format_ARGB32_Premultiplied)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    _clip(p, size, radius)
    side = min(img.width(), img.height())  # centered square crop
    p.drawImage(QRectF(0, 0, size, size), img, QRectF((img.width() - side) / 2, (img.height() - side) / 2, side, side))
    p.end()
    return out


class _CoverLoader(QObject):
    """Reads and scales covers on one worker thread (files and tags inside the songs are slow to read)."""
    ready = Signal(str)  # track path whose thumbnail is now in the cache
    _done = Signal(object, object)  # (cache key, QImage | None), emitted on the worker thread, delivered queued

    def __init__(self):
        super().__init__()
        self._queue: queue.Queue = queue.Queue()
        self._done.connect(self._store)
        threading.Thread(target=self._run, name="covers", daemon=True).start()

    def request(self, key: tuple, track, dpr: float) -> None:
        self._queue.put((key, track, dpr))

    def _run(self) -> None:
        while True:
            key, track, dpr = self._queue.get()
            try:
                img = _render(track, key[1], key[2], dpr)
            except Exception:  # a broken file keeps its placeholder; the worker must survive
                log.exception("Copertina illeggibile: %s", track.path)
                img = None
            try:
                self._done.emit(key, img)
            except RuntimeError:  # the app is closing and the loader is gone
                return

    def _store(self, key: tuple, img) -> None:
        if img is not None and key in _covers:  # not in the cache: dropped meanwhile (theme change, cache full)
            _covers[key] = QPixmap.fromImage(img)
            self.ready.emit(key[0])


_loader: _CoverLoader | None = None


def covers() -> _CoverLoader:
    """The cover loader: connect to `ready` to refresh a thumbnail that was shown as a placeholder."""
    global _loader
    if _loader is None:
        _loader = _CoverLoader()
    return _loader


def _placeholder(size: int, radius: int) -> QPixmap:
    key = (None, size, radius, theme.current())
    if key not in _covers:
        pm, p = _canvas(size)
        _clip(p, size, radius)
        p.fillRect(QRectF(0, 0, size, size), QColor(theme.tok("border")))
        f = p.font()
        f.setPixelSize(round(size * 0.5))
        p.setFont(f)
        p.setPen(QColor(theme.tok("muted")))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, "♪")
        p.end()
        _covers[key] = pm
    return _covers[key]


def cover(track, size: int, radius: int = 8) -> QPixmap:
    """Square thumbnail of the track's cover (VirtualDJ's cache or the file's own). Never blocks: until the worker
    has read it, this returns a placeholder with a note and `covers().ready` fires later with the track's path."""
    if track is None:
        return _placeholder(size, radius)
    key = (track.path, size, radius, theme.current())
    if key in _covers:
        return _covers[key]
    if len(_covers) > _COVER_CACHE_MAX:
        _covers.clear()
    pm = _covers[key] = _placeholder(size, radius)
    screen = QApplication.primaryScreen()
    covers().request(key, track, screen.devicePixelRatio() if screen else 1.0)
    return pm
