"""Sends catalog commands to VirtualDJ through a persistent AutoHotkey process (ahk/vdj_bridge.ahk)."""
import argparse
import logging
import queue
import subprocess
import threading
import time
from pathlib import Path

from braindj import config
from braindj.vdj.shortcuts import SHORTCUTS

log = logging.getLogger("braindj.vdj")


class AhkBridge:
    """Non-blocking: send() queues the command, a worker thread types it."""

    def __init__(self, target: str = config.VDJ_WINDOW):
        self._target = target
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._proc: subprocess.Popen | None = None
        self._thread = threading.Thread(target=self._run, name="ahk-bridge", daemon=True)
        self._thread.start()

    def send(self, name: str) -> None:
        if name not in SHORTCUTS:
            raise KeyError(f"unknown VirtualDJ command: {name}")
        self._queue.put(name)

    def load_track(self, deck: int, path: str) -> None:
        """Points next.m3u at `path`, then asks VirtualDJ to load it on `deck`."""
        config.NEXT_M3U.parent.mkdir(parents=True, exist_ok=True)
        # UTF-8 without BOM, one path per line: the same format as VirtualDJ's own history .m3u files.
        config.NEXT_M3U.write_text(path + "\n", encoding="utf-8")
        self.send(f"d{deck}.load")

    def wait_idle(self) -> None:
        self._queue.join()

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=2)
        if self._proc:
            self._proc.kill()

    def _spawn(self) -> subprocess.Popen:
        return subprocess.Popen(
            [str(config.AHK_EXE), "/ErrorStdOut", str(config.AHK_BRIDGE_SCRIPT), self._target],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )

    def _type(self, keys: str) -> str:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = self._spawn()
        self._proc.stdin.write(keys + "\n")
        self._proc.stdin.flush()
        return self._proc.stdout.readline().strip()

    def _run(self) -> None:
        while (name := self._queue.get()) is not None:
            keys = SHORTCUTS[name].ahk
            try:
                try:
                    reply = self._type(keys)
                except OSError:  # AutoHotkey died: respawn once
                    self._proc = None
                    reply = self._type(keys)
                if reply == "ok":
                    log.debug("sent %s (%s)", name, keys)
                else:
                    log.error("VirtualDJ command %s failed: %s", name, reply or "AutoHotkey exited")
                    if not reply:
                        self._proc = None
            except OSError as e:
                log.error("VirtualDJ command %s failed: %s", name, e)
                self._proc = None
            finally:
                self._queue.task_done()
            time.sleep(config.KEY_INTERVAL_S)


def main() -> None:
    parser = argparse.ArgumentParser(description="Invia comandi BrainDJ a VirtualDJ (diagnostica).")
    parser.add_argument("commands", nargs="*", help="nomi dei comandi, es. d1.play xf.center")
    parser.add_argument("--load", nargs=2, metavar=("DECK", "PATH"), help="carica un brano su un deck")
    parser.add_argument("--list", action="store_true", help="elenca i comandi disponibili")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s")
    if args.list:
        for s in SHORTCUTS.values():
            print(f"{s.name:20} {s.combo:22} {s.label}")
        return
    bridge = AhkBridge()
    if args.load:
        deck, path = args.load
        if not Path(path).exists():
            parser.error(f"file non trovato: {path}")
        bridge.load_track(int(deck), path)
    for name in args.commands:
        bridge.send(name)
    bridge.wait_idle()
    bridge.close()


if __name__ == "__main__":
    main()
