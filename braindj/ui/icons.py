"""Small vector icons and cover thumbnails, drawn with QPainter (no icon font, no image files)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication

from braindj import library
from braindj.ui import theme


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
    else:
        raise ValueError(name)


def icon(name: str, color: str | None = None, size: int = 20, canvas: int | None = None) -> QIcon:
    """The shape is `size` px, centered in a `canvas` x `canvas` pixmap (a table column wants a bigger icon box)."""
    canvas = canvas or size
    pm, p = _canvas(canvas)
    p.translate((canvas - size) / 2, (canvas - size) / 2)
    p.scale(size / 24, size / 24)
    _draw(name, p, QColor(color or theme.tok("muted")))
    p.end()
    return QIcon(pm)


_covers: dict[tuple, QPixmap] = {}


def cover(track, size: int, radius: int = 8) -> QPixmap:
    """Square thumbnail of the track's cover (VirtualDJ's cache or the file's own), or a placeholder with a note."""
    key = (track.path if track else None, size, radius, theme.current())
    if key in _covers:
        return _covers[key]
    src = library.cover(track) if track else None
    pm, p = _canvas(size)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(clip)
    img = QPixmap()
    if isinstance(src, bytes):
        img.loadFromData(src)
    elif src:
        img.load(str(src))
    if not img.isNull():
        side = min(img.width(), img.height())  # centered square crop
        p.drawPixmap(QRectF(0, 0, size, size), img, QRectF((img.width() - side) / 2, (img.height() - side) / 2, side, side))
    else:
        p.fillRect(QRectF(0, 0, size, size), QColor(theme.tok("border")))
        f = p.font()
        f.setPixelSize(round(size * 0.5))
        p.setFont(f)
        p.setPen(QColor(theme.tok("muted")))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, "♪")
    p.end()
    if len(_covers) > 400:
        _covers.clear()
    _covers[key] = pm
    return pm
