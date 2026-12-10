"""Paths and tuning constants shared by all modules."""
import os
from pathlib import Path

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))

VDJ_DIR = LOCALAPPDATA / "VirtualDJ"
VDJ_DATABASE = VDJ_DIR / "database.xml"
VDJ_USER_MAPPER = VDJ_DIR / "Mappers" / "KEYBOARD - La mia mappatura.xml"
VDJ_WINDOW = "ahk_exe virtualdj.exe"

AHK_EXE = Path(r"C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe")
AHK_BRIDGE_SCRIPT = Path(__file__).resolve().parent.parent / "ahk" / "vdj_bridge.ahk"

DATA_DIR = LOCALAPPDATA / "BrainDJ"
SESSION_PATH = DATA_DIR / "session.json"
PROFILES_PATH = DATA_DIR / "profiles.json"
LOG_PATH = DATA_DIR / "braindj.log"

OS2L_PORT = 7700
KEY_INTERVAL_S = 0.03  # minimum gap between two keystrokes sent to VirtualDJ
SEARCH_SETTLE_S = 1.2  # VirtualDJ needs time to refresh the browser after typing a search
