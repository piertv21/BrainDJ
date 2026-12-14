"""OS2L server. VirtualDJ connects to it (option os2lDirectIp = 127.0.0.1:7700) and streams JSON events:
{"evt":"cmd","id":1,"param":42.0} for our telemetry, plus "beat" and "btn" events.
`python -m braindj.vdj.os2l` dumps the traffic (diagnostics).

VirtualDJ writes to the socket from its main thread: if we stop reading, VirtualDJ freezes.
So the server reads in its own thread, never on the Qt UI thread; callbacks run on that thread."""
import argparse
import codecs
import json
import logging
import socket
import threading
import time
from collections.abc import Callable

from braindj import config
from braindj.vdj.shortcuts import TELEMETRY, TELEMETRY_SCALE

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
                # OS2L messages are flat objects: a "{" after this one means it is broken (e.g. a NaN printed as
                # -nan(ind)), not incomplete; waiting for more data would hold every message behind it
                if self._buf.find("{", start + 1) >= 0 or len(self._buf) - start > _MAX_BUFFER:
                    self._buf = self._buf[start + 1:]
                    continue
                self._buf = self._buf[start:]
                return out
            self._buf = self._buf[end:]
            if isinstance(obj, dict):
                out.append(obj)


class Os2lServer:
    """Accepts VirtualDJ's OS2L connection on 127.0.0.1 and calls on_message(dict) for each event."""

    def __init__(self, on_message: Callable[[dict], None], port: int = config.OS2L_PORT,
                 on_connect: Callable[[], None] = lambda: None, on_disconnect: Callable[[], None] = lambda: None):
        self._on_message, self._on_connect, self._on_disconnect = on_message, on_connect, on_disconnect
        self._srv = socket.create_server(("127.0.0.1", port))  # raises OSError if the port is taken
        self._closed = False
        threading.Thread(target=self._serve, name="os2l", daemon=True).start()

    def close(self) -> None:
        self._closed = True
        self._srv.close()

    def _serve(self) -> None:
        while not self._closed:
            try:
                conn, addr = self._srv.accept()
            except OSError:
                return  # closed
            log.info("VirtualDJ connesso via OS2L da %s", addr[0])
            self._on_connect()
            parser = Os2lParser()
            with conn:
                while data := self._recv(conn):
                    for msg in parser.feed(data):
                        try:
                            self._on_message(msg)
                        except Exception:  # a bad handler must not stop the reading, or VirtualDJ freezes
                            log.exception("OS2L handler failed")
            log.info("VirtualDJ disconnesso")
            self._on_disconnect()

    @staticmethod
    def _recv(conn: socket.socket) -> bytes:
        try:
            return conn.recv(65536)
        except OSError:
            return b""


def main() -> None:
    ap = argparse.ArgumentParser(description="Mostra il traffico OS2L in arrivo da VirtualDJ.")
    ap.add_argument("--raw", action="store_true", help="stampa ogni messaggio")
    ap.add_argument("--no-start", action="store_true", help="non inviare le shortcut di telemetria")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    from braindj.vdj.bridge import AhkBridge

    bridge = None if args.no_start else AhkBridge()
    stats: dict[int, list] = {}  # id -> [count, last value]
    last_msg = [0.0]
    lock = threading.Lock()

    def on_message(msg: dict):
        last_msg[0] = time.monotonic()
        if args.raw or msg.get("evt") != "cmd":
            print(json.dumps(msg), flush=True)
        if msg.get("evt") == "cmd":
            with lock:
                entry = stats.setdefault(msg.get("id"), [0, None])
                entry[0] += 1
                entry[1] = msg.get("param")

    server = Os2lServer(on_message)
    log.info("In ascolto su 127.0.0.1:%d - imposta os2lDirectIp in VirtualDJ. Ctrl+C per uscire.", config.OS2L_PORT)
    try:
        while True:
            # VirtualDJ opens the OS2L connection only after an os2l_cmd runs, so start telemetry while silent.
            if bridge and time.monotonic() - last_msg[0] > 3:
                bridge.send("telemetry.fast")
                bridge.send("telemetry.slow")
            time.sleep(1)
            with lock:
                parts = []
                for i in sorted(stats, key=lambda k: (k is None, k)):
                    deck, field = TELEMETRY_BY_ID.get(i, (None, f"id{i}"))
                    value = stats[i][1] / TELEMETRY_SCALE if isinstance(stats[i][1], (int, float)) else stats[i][1]
                    parts.append(f"{field}{deck or ''}={value!r} ({stats[i][0]}/s)")
                    stats[i][0] = 0
            if parts:
                print(time.strftime("%H:%M:%S"), " ".join(parts), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
        if bridge:
            bridge.close()


if __name__ == "__main__":
    main()