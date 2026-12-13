"""Sends catalog commands to VirtualDJ through a persistent AutoHotkey process (ahk/vdj_bridge.ahk)."""
import argparse
import logging
import queue
import subprocess
import threading
import time

from braindj import config
from braindj.vdj.shortcuts import SHORTCUTS

log = logging.getLogger("braindj.vdj")


class AhkBridge:
    """Non-blocking: send() queues the command, a worker thread types it."""

    def __init__(self, target: str = config.VDJ_WINDOW):
        self._target = target
        self.key_delays = (config.AHK_KEY_DELAY_MS, config.AHK_PRESS_MS)  # a change respawns AutoHotkey at the next command
        self._proc_delays: tuple[int, int] | None = None
        self._queue: queue.Queue[tuple[str, str, float, float] | None] = queue.Queue()  # (label, AHK keys, pause after, queued at)
        self._proc: subprocess.Popen | None = None
        self._thread = threading.Thread(target=self._run, name="ahk-bridge", daemon=True)
        self._thread.start()

    def send(self, name: str) -> None:
        if name not in SHORTCUTS:
            raise KeyError(f"unknown VirtualDJ command: {name}")
        self._put(name, SHORTCUTS[name].ahk, config.KEY_INTERVAL_S)

    def load_track(self, deck: int, search_text: str) -> None:
        """Types `search_text` in VirtualDJ's search box, then loads the first result on `deck`.

        VirtualDJ has no keyboard-reachable "load this path" (browser_gotofolder ignores .m3u files), so the
        caller must check the loaded song (telemetry length) against the library.
        """
        self._put("search", "{Escape}", config.KEY_INTERVAL_S)  # unmapped keys go to the search box
        keys = search_text.replace("!", "{!}").replace("+", "{+}")  # the only Send modifiers search_text may hold
        self._put("search", keys, config.SEARCH_SETTLE_S)
        self.send(f"d{deck}.load")

    def _put(self, name: str, keys: str, pause: float) -> None:
        self._queue.put((name, keys, pause, time.monotonic()))

    def wait_idle(self) -> None:
        self._queue.join()

    def clear(self) -> None:
        """Drop the commands not typed yet (Manual mode: nothing more may reach VirtualDJ)."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return
            self._queue.task_done()

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=2)
        if self._proc:
            self._proc.kill()

    def _spawn(self) -> subprocess.Popen:
        self._proc_delays = delays = self.key_delays
        return subprocess.Popen(
            [str(config.AHK_EXE), "/ErrorStdOut", str(config.AHK_BRIDGE_SCRIPT), self._target, *map(str, delays)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )

    def _type(self, keys: str) -> str:
        if self._proc is not None and self._proc_delays != self.key_delays:
            self._proc.stdin.close()  # the bridge exits on stdin EOF
            self._proc = None
        if self._proc is None or self._proc.poll() is not None:
            self._proc = self._spawn()
        self._proc.stdin.write(keys + "\n")
        self._proc.stdin.flush()
        return self._proc.stdout.readline().strip()

    def _run(self) -> None:
        while (item := self._queue.get()) is not None:
            name, keys, pause, queued = item
            try:
                try:
                    reply = self._type(keys)
                except OSError:
                    reply = ""
                if not reply:  # AutoHotkey died (e.g. replaced by a newer bridge): respawn once; commands are idempotent
                    self._proc = None
                    reply = self._type(keys)
                if reply == "ok":
                    took = time.monotonic() - queued
                    (log.warning if took > config.SLOW_COMMAND_S and name != "search" else log.debug)(
                        "sent %s (%s) in %d ms", name, keys, took * 1000)
                else:
                    log.error("VirtualDJ command %s failed: %s", name, reply or "AutoHotkey exited")
                    if not reply:
                        self._proc = None
            except OSError as e:
                log.error("VirtualDJ command %s failed: %s", name, e)
                self._proc = None
            finally:
                self._queue.task_done()
            if pause > 0:
                time.sleep(pause)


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
        from braindj.library import load_library

        deck, path = args.load
        track = load_library(config.VDJ_DATABASE).get(path)
        if track is None:
            parser.error(f"brano non presente nel database di VirtualDJ: {path}")
        print(f"cerco: {track.search_text}")
        bridge.load_track(int(deck), track.search_text)
    for name in args.commands:
        bridge.send(name)
    bridge.wait_idle()
    bridge.close()


if __name__ == "__main__":
    main()
