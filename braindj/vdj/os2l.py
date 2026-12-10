"""OS2L server. VirtualDJ connects to it (option os2lDirectIp = 127.0.0.1:7700) and streams JSON events:
{"evt":"cmd","id":1,"param":42.0} for our telemetry, plus "beat" and "btn" events.
`python -m braindj.vdj.os2l` dumps the traffic (diagnostics)."""
import argparse
import codecs
import json
import logging
import signal
import sys
import time

from braindj import config
from braindj.vdj.shortcuts import TELEMETRY

log = logging.getLogger("braindj.os2l")

TELEMETRY_BY_ID = {i: (deck, field) for i, deck, field, _ in TELEMETRY}
_MAX_BUFFER = 64 * 1024


class Os2lParser:
    """Splits the TCP byte stream into JSON objects: OS2L puts no delimiter between messages."""

    def __init__(self):
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._json = json.JSONDecoder()
        self._buf = ""

    def feed(self, data: bytes) -> list[dict]:
        self._buf += self._decoder.decode(data)
        out = []
        while True:
            start = self._buf.find("{")
            if start < 0:
                self._buf = ""
                return out
            try:
                obj, end = self._json.raw_decode(self._buf, start)
            except json.JSONDecodeError:
                if len(self._buf) - start > _MAX_BUFFER:  # garbage, not an incomplete message
                    self._buf = self._buf[start + 1:]
                    continue
                self._buf = self._buf[start:]
                return out
            self._buf = self._buf[end:]
            if isinstance(obj, dict):
                out.append(obj)


def _make_server():
    # Qt imported here so the parser stays usable (and testable) without Qt.
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtNetwork import QHostAddress, QTcpServer

    class Os2lServer(QObject):
        message = Signal(dict)
        connected = Signal()
        disconnected = Signal()

        def __init__(self, port: int = config.OS2L_PORT, parent=None):
            super().__init__(parent)
            self._server = QTcpServer(self)
            self._server.newConnection.connect(self._accept)
            if not self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), port):
                raise OSError(f"OS2L: porta {port} non disponibile: {self._server.errorString()}")

        def _accept(self):
            while self._server.hasPendingConnections():
                sock = self._server.nextPendingConnection()
                parser = Os2lParser()
                sock.readyRead.connect(lambda s=sock, p=parser: self._read(s, p))
                sock.disconnected.connect(self.disconnected)
                sock.disconnected.connect(sock.deleteLater)
                log.info("VirtualDJ connesso via OS2L da %s", sock.peerAddress().toString())
                self.connected.emit()

        def _read(self, sock, parser):
            for msg in parser.feed(bytes(sock.readAll())):
                self.message.emit(msg)

    return Os2lServer


def main() -> None:
    ap = argparse.ArgumentParser(description="Mostra il traffico OS2L in arrivo da VirtualDJ.")
    ap.add_argument("--raw", action="store_true", help="stampa ogni messaggio")
    ap.add_argument("--no-start", action="store_true", help="non inviare la shortcut telemetry.start")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    from PySide6.QtCore import QCoreApplication, QTimer

    from braindj.vdj.bridge import AhkBridge

    app = QCoreApplication(sys.argv)
    server = _make_server()()
    bridge = None if args.no_start else AhkBridge()
    stats: dict[int, list] = {}  # id -> [count, last value]

    def on_message(msg: dict):
        if args.raw or msg.get("evt") != "cmd":
            print(json.dumps(msg), flush=True)
        if msg.get("evt") == "cmd":
            entry = stats.setdefault(msg.get("id"), [0, None])
            entry[0] += 1
            entry[1] = msg.get("param")

    def summary():
        if not stats:
            return
        parts = []
        for i in sorted(stats, key=lambda k: (k is None, k)):
            deck, field = TELEMETRY_BY_ID.get(i, (None, f"id{i}"))
            name = f"{field}{deck}" if deck else field
            parts.append(f"{name}={stats[i][1]!r} ({stats[i][0]}/s)")
            stats[i][0] = 0
        print(time.strftime("%H:%M:%S"), " ".join(parts), flush=True)

    last_msg = [0.0]
    server.message.connect(lambda _m: last_msg.__setitem__(0, time.monotonic()))
    server.message.connect(on_message)
    server.disconnected.connect(lambda: log.info("VirtualDJ disconnesso"))

    def kick():
        # VirtualDJ opens the OS2L connection only after an os2l_cmd runs, so start telemetry while silent.
        if bridge and time.monotonic() - last_msg[0] > 2:
            bridge.send("telemetry.start")

    kicker = QTimer()
    kicker.timeout.connect(kick)
    kicker.start(2000)
    kick()
    timer = QTimer()
    timer.timeout.connect(summary)
    timer.start(1000)
    log.info("In ascolto su 127.0.0.1:%d - imposta os2lDirectIp in VirtualDJ. Ctrl+C per uscire.", config.OS2L_PORT)
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()  # wakes Python up so the SIGINT handler can run while Qt waits
    tick.timeout.connect(lambda: None)
    tick.start(200)
    app.exec()
    if bridge:
        bridge.close()


if __name__ == "__main__":
    main()
