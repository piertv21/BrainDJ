<p align="center">
  <img src="assets/logo.png" alt="BrainDJ logo" width="250">
</p>

<p align="center">
  <em>A programmable auto-DJ for VirtualDJ: it plays your setlist and mixes every pair, so you can enjoy the party.</em>
</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12"></a>
  <a href="https://doc.qt.io/qtforpython-6/"><img src="https://img.shields.io/badge/PySide6-6.12-41CD52?logo=qt&logoColor=white" alt="PySide6 6.12"></a>
  <a href="https://www.autohotkey.com/"><img src="https://img.shields.io/badge/AutoHotkey-v2-334455?logo=autohotkey&logoColor=white" alt="AutoHotkey v2"></a>
  <a href="https://www.virtualdj.com/"><img src="https://img.shields.io/badge/VirtualDJ-2026%20(free)-E2231A" alt="VirtualDJ 2026 free"></a>
  <img src="https://img.shields.io/badge/Windows-11-0078D4?logo=windows&logoColor=white" alt="Windows 11">
</p>

<p align="center">
  <a href="#overview">Overview</a> &nbsp;|&nbsp;
  <a href="#main-features">Features</a> &nbsp;|&nbsp;
  <a href="#domain-rules">Domain Rules</a> &nbsp;|&nbsp;
  <a href="#getting-started">Getting Started</a> &nbsp;|&nbsp;
  <a href="#testing">Testing</a>
</p>

<p align="center">
  <img src="assets/screenshot.png" alt="BrainDJ main window" width="900">
</p>

## Overview

BrainDJ drives **VirtualDJ's free edition** (no Pro, so no remote scripting) from the outside. It sends
VirtualDJ keyboard shortcuts through AutoHotkey and reads the decks' state back over OS2L. The owner steps in
only when they want to: the **Automix** switch toggles Automatic (BrainDJ drives) and Manual (BrainDJ only
watches and sends nothing). The UI is in English and Italian.

| Folder | Content |
|---|---|
| `braindj/` | The app: transition engine, VirtualDJ bridge, OS2L server, Qt UI |
| `ahk/` | AutoHotkey script that types BrainDJ's keys into VirtualDJ |
| `virtualdj/` | Ready-made VirtualDJ keyboard mapper (generated) |
| `assets/` | Logo, screenshot and the Montserrat font |

## Main Features

- **Setlist autopilot**: loads the next song on the free deck, waits for its cue, mixes, moves on.
- **Block-built transitions**: crossfader, play/sync, filter, Mel/Vox knob, stems, effects, *Sweep FX* samples
  (with that pack installed in VirtualDJ's sampler), loops, key and pitch blocks,
  run in sequence or together, instant ("after X") or ramped ("over X"). Seven built-in profiles (Classic Mix,
  Bass Swap, Quick Mix, Filter Mix, Drop Mix, Vocal Mix, Echo Out), user profiles, a custom transition per song, and
  a **Preview** that loops a transition. Edits wait for *Save* (on a profile they apply to every song using it).
- **Record a mix**: mix two songs by hand in VirtualDJ and BrainDJ turns what you did into a transition's blocks.
- **Cue points from VirtualDJ**: start and exit points come from the cues saved in `database.xml`.
- **Reacts to the DJ**: a seek in VirtualDJ is detected within about 0.3 s and the countdown follows. Back in
  Automatic, BrainDJ recognises the song on air, and closes a mix left halfway.
- **Safe by design**: only idempotent commands, never loads onto a playing deck, verifies every loaded song
  against the library (retry, then alarm).
- **Saved automatically**: setlist, transitions and profiles in `%LOCALAPPDATA%\BrainDJ\`, written atomically.

## Architecture

```mermaid
flowchart LR
  UI[Qt UI] --> E[TransitionEngine<br/>pure logic, 25 ms tick]
  E -- command names --> B[AhkBridge thread]
  B -- keys on stdin --> AHK[AutoHotkey v2]
  AHK -- ControlSend --> V[VirtualDJ]
  V -- OS2L telemetry --> S[Os2lServer :7700]
  S -- queued signal --> E
  L[(database.xml<br/>read-only)] --> E
```

VirtualDJ has no keyboard command that takes a file path, so BrainDJ loads a song by typing its name into
VirtualDJ's search and loading the first result. It then checks the song length in telemetry against the
library. Arbitrary levels (crossfader 37%, filter) are an absolute anchor plus ±5% steps, and ramps are steps
spread over time. Telemetry is two `repeat_start` loops inside VirtualDJ: positions every 200 ms, and length,
BPM and crossfader every 1.5 s.

## Domain Rules

- **Cues** are sorted by position, not slot number. With two or more cues, the first is the start and the last
  is the end. A single cue is the start if it falls in the first half of the song, the end otherwise. Without
  an end cue, the mix starts at the automix end point (or the song length) minus the transition duration.
- **A transition belongs to the outgoing song**: it starts at one of its cues plus an offset, and the incoming
  song starts from the cue you pick.
- **Decks are relative** in blocks (`outgoing`/`incoming`), so a profile works in both directions; the UI shows
  the resolved letters (A = left, B = right).
- **Sync works best between close tempos**: BrainDJ always syncs when a block asks for it, but the editor warns when
  the two songs are more than 25% apart, because VirtualDJ may jump to a tempo multiple.
- **Kick and hi-hat are never touched**: bass and treble go through the filter.

## Getting Started

### Portable exe (recommended)

Download `BrainDJ.exe` from the [latest release](https://github.com/piertv21/BrainDJ/releases/latest) and
double-click it. AutoHotkey is bundled. Settings live in `%LOCALAPPDATA%\BrainDJ\`, so the exe can sit in any
folder. On first run, a **setup wizard** walks through VirtualDJ: library, keyboard mapper (installed with one
click), the six options below, and importing a `.txt` playlist (one `Artist - Title` per line). You can reopen it
from ⚙ *Settings*, which also holds:

- **Setlist**: import a `.txt` playlist or clear the setlist.
- **Backup**: *Export…* / *Import…* save and restore the setlist with every transition, your profiles and the
  settings in one `.braindj.json` file. The key-delay calibration stays per PC.
- **Version**: *Check for updates* checks the latest GitHub release. If there is a newer one, it downloads
  it, swaps the exe and restarts, keeping your data.
- **Language**: the system language (Italian on an Italian Windows, English otherwise), Italiano or
  English. The change applies after a restart.

Releases: bump `__version__` in `braindj/__init__.py`, commit, then push a matching tag (`v1.2.0`). The
`Release` workflow tests, builds the exe and publishes it with automatic notes.

### From source

**Prerequisites:** Windows, Python 3.12,
[VirtualDJ](https://www.virtualdj.com/) (open it once and add your music) and
[AutoHotkey v2](https://www.autohotkey.com/) in its default folder (`C:\Program Files\AutoHotkey\v2\`).
Other paths go in `braindj/config.py`.

**1. VirtualDJ, once, with VirtualDJ closed.** Copy `virtualdj/KEYBOARD - BrainDJ.xml` to
`%LOCALAPPDATA%\VirtualDJ\Mappers\`. Then open VirtualDJ, go to *Settings → Controllers → KEYBOARD* and pick
the **BrainDJ** mapping. It replaces the default keyboard shortcuts. To keep your own mapping instead, copy the
`UNMAPPED` and `BDJ ...` lines of that file into it, and remove any bare `ALT` → `keyboard_shortcuts` line.
Finally, set these in *Settings → Options*:

| Option | Value | Why |
|---|---|---|
| `os2l` | `yes` | telemetry to BrainDJ |
| `os2lDirectIp` | `127.0.0.1:7700` | BrainDJ's OS2L server |
| `searchInOnlineCatalogs` | `no` | the search must find local files, not streams |
| `OnlineCatalogsWhenEmpty` | `no` | keeps streaming results from taking the top of the search: local songs come first |
| `startVideoOnLoad` | `no` | a video file (`.mp4`) would open VirtualDJ's full-screen video window when loaded |
| `quantizeLoop` | `yes` | loop blocks start on the beat grid |

**2. BrainDJ.**

```bash
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m braindj
```

Start BrainDJ and VirtualDJ in any order: the **VirtualDJ connected** badge turns green within seconds. BrainDJ
always starts in Manual (Automix OFF). Add songs with *+ Add song*, shape each transition, then press
*Start playlist*.

**3. On a new PC, calibrate once.** Load a song on both decks, pause them, stay in Manual, then open
⚙ *Settings* → *Command speed* → *Calibrate…*. BrainDJ finds the fastest keystrokes this VirtualDJ still
reads (checked through telemetry) and saves them for this PC. Without it, BrainDJ uses slower, safe timings.

Diagnostics: `python -m braindj.vdj.bridge d1.play` sends one command, `python -m braindj.vdj.os2l` dumps the
telemetry (with BrainDJ closed). After changing `braindj/vdj/shortcuts.py`, run
`python -m braindj.vdj.shortcuts` to regenerate the mapper, then reinstall it.

## Testing

```bash
.venv\Scripts\python -m pytest
```

283 tests: library parsing and cue rules, block expansion, engine simulations with a fake clock and fake
telemetry (every profile, seeks, Manual mid-ramp, failed loads, resuming), the OS2L stream parser, atomic
storage and backups, the updater, the translations (every text has its English version), the shortcut catalog (no conflicts, generated files up to date) and
offscreen UI smoke tests (setup wizard included). The
engine was also run end to end against VirtualDJ with a 4-song setlist.

## Credits

- **AutoHotkey v2** (bundled in `BrainDJ.exe`): GNU GPL v2, by the AutoHotkey Foundation; its license ships
  inside the exe and the source is at [github.com/AutoHotkey/AutoHotkey](https://github.com/AutoHotkey/AutoHotkey).
- **Font:** Montserrat by The Montserrat Project Authors, SIL Open Font License 1.1, bundled in `assets/fonts/`
  with its license (`OFL.txt`).
