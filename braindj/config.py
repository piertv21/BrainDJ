"""Paths and tuning constants shared by all modules."""
import os
import sys
from pathlib import Path

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))

VDJ_DIR = LOCALAPPDATA / "VirtualDJ"
VDJ_DATABASE = VDJ_DIR / "database.xml"
VDJ_SETTINGS = VDJ_DIR / "settings.xml"  # read-only
VDJ_COVERS = VDJ_DIR / "Cache" / "Covers"  # read-only: VirtualDJ's cover cache, "IT-<artist> - <title>.jpg"
VDJ_MAPPERS = VDJ_DIR / "Mappers"
VDJ_WINDOW = "ahk_exe virtualdj.exe"

FROZEN = getattr(sys, "frozen", False)  # running as the portable BrainDJ.exe (PyInstaller)
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))  # repo root, or the exe's unpacked files
AHK_EXE = ROOT / "ahk" / "AutoHotkey64.exe"  # bundled in the exe
if not AHK_EXE.exists():
    AHK_EXE = Path(r"C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe")
AHK_BRIDGE_SCRIPT = ROOT / "ahk" / "vdj_bridge.ahk"
LOGO = ROOT / "assets" / "logo.png"  # icon of every window
FONTS_DIR = ROOT / "assets" / "fonts"  # Montserrat, the app's font, so it looks the same on every PC

DATA_DIR = LOCALAPPDATA / "BrainDJ"
SESSION_PATH = DATA_DIR / "session.json"
PROFILES_PATH = DATA_DIR / "profiles.json"
LOG_PATH = DATA_DIR / "braindj.log"
BACKUP_DIR = DATA_DIR / "backups"  # a copy of session.json and profiles.json per day (storage.daily_backup)

OS2L_PORT = 7700
KEY_INTERVAL_S = 0.0  # gap between two commands sent to VirtualDJ (the key delays are enough)
AHK_KEY_DELAY_MS, AHK_PRESS_MS = 10, 10  # default SetKeyDelay for ControlSend (-1 = none), safe on any PC; Impostazioni
# -> Taratura finds faster ones (vdj/calibrate.py). Each Sleep rounds up to ~15.6 ms on Windows.
SLOW_COMMAND_S = 0.5  # a command that takes longer than this (queue wait + keystrokes) is logged as a warning
SEEK_THRESHOLD_S = 0.75  # a position sample this far from the extrapolated one is a seek
LATENCY_LEAD_S = 0.05  # fire the transition this much early to cover keystroke latency
LOAD_TIMEOUT_S = 10.0  # wait for the loaded song's length in telemetry, then retry once, then alarm
TELEMETRY_STALE_S = 2.0  # no position sample for this long: ask VirtualDJ to restart the telemetry loops
SEARCH_SETTLE_S = 1.2 # VirtualDJ needs time to refresh the browser after typing a search
