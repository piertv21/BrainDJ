"""Single source of truth for the VirtualDJ keyboard shortcuts BrainDJ uses.

Each command has a name (used by the engine), a VirtualDJ mapper combo, the VDJScript action bound to it
and an Italian description. `python -m braindj.vdj.shortcuts` regenerates docs/virtualdj-shortcuts.md,
the list the user copies into VirtualDJ by hand.
"""
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape


@dataclass(frozen=True)
class Shortcut:
    name: str
    combo: str  # VirtualDJ mapper notation, e.g. "CTRL+SHIFT+P"
    action: str  # VDJScript
    label: str  # Italian, for the doc
    existing: bool = False  # already in an existing mapper, nothing to add

    @property
    def ahk(self) -> str:
        """AutoHotkey Send syntax for the combo, e.g. "^+p", "!{Left}", "!{+}"."""
        mods, key = "", self.combo
        for prefix, sym in (("CTRL+", "^"), ("ALT+", "!"), ("SHIFT+", "+")):
            if key.startswith(prefix) and len(key) > len(prefix):
                mods, key = mods + sym, key[len(prefix):]
        if len(key) == 1:
            return mods + ("{+}" if key == "+" else key.lower())
        return mods + "{" + key.capitalize() + "}"


STEMS = ("Vocal", "Instru", "Bass", "Kick", "HiHat")
EFFECTS = (  # (command suffix, VirtualDJ effect name)
    ("echo_out", "Echo Out"),
    ("echo", "Echo"),
    ("reverb", "Reverb"),
    ("brakestart", "BrakeStart"),
    ("backspin", "Backspin"),
    ("flanger", "Flanger"),
    ("cut", "Cut"),
)

# os2l_cmd id -> (deck or 0 for global, field, VDJScript query). VirtualDJ sends param = value x 100 with about
# 6 significant digits, and drains only ~20 messages/s (the excess queues up and lags), so the fast loop carries
# just the positions; play state is derived from the position moving.
TELEMETRY_SCALE = 100
TELEMETRY_FAST_MS = 200
TELEMETRY_SLOW_MS = 1500
TELEMETRY_FAST = (
    (1, 1, "elapsed_ms", "deck 1 get_time 'elapsed' 'absolute'"),
    (2, 2, "elapsed_ms", "deck 2 get_time 'elapsed' 'absolute'"),
)
TELEMETRY_SLOW = (
    (3, 1, "position", "deck 1 get_position"),
    (4, 2, "position", "deck 2 get_position"),
    (5, 1, "length", "deck 1 get_songlength"),
    (6, 2, "length", "deck 2 get_songlength"),
    (7, 1, "bpm", "deck 1 get_bpm"),
    (8, 2, "bpm", "deck 2 get_bpm"),
    (9, 0, "crossfader", "crossfader"),
)
TELEMETRY = TELEMETRY_FAST + TELEMETRY_SLOW


def _stems(n: int, levels: dict[str, int]) -> str:
    return " & ".join(f"deck {n} stem '{s}' {levels.get(s, 100)}%" for s in STEMS)


def _deck_commands(n: int) -> list[tuple[str, str, str, str]]:
    """(name suffix, key, action, label) for deck n."""
    d = f"deck {n}"
    cmds = [
        ("play", "P", f"{d} play", "Play"),
        ("pause", "O", f"{d} pause", "Pausa"),
        ("play_sync", "I", f"{d} play_sync", "Play sincronizzato all'altro deck"),
        ("load", "L", f"browser_scroll 'top' & {d} load", "Carica il primo risultato della ricerca"),
        ("goto_start", "0", f"{d} goto_start", "Vai all'inizio del brano"),
    ]
    cmds += [(f"goto_cue{k}", str(k), f"{d} goto_cue {k}", f"Vai alla cue {k}") for k in range(1, 9)]
    cmds.append(("reset", "9",
                 f"{d} eq_low 50% & {d} eq_mid 50% & {d} eq_high 50% & {d} filter 50% & "
                 f"{d} effect_disable_all & {d} loop_exit & {d} key 0 & " + _stems(n, {}),
                 "Reset completo del deck (EQ, filtro, effetti, loop, key, stem)"))
    for band, keys, name in (("low", "ZXCV", "bassi"), ("mid", "ASDF", "medi"), ("high", "QWER", "alti")):
        for (suffix, value, what), key in zip(
            (("0", "0%", "kill"), ("50", "50%", "neutro"), ("up", "+5%", "+5%"), ("down", "-5%", "-5%")), keys
        ):
            cmds.append((f"eq_{band}_{suffix}", key, f"{d} eq_{band} {value}", f"EQ {name}: {what}"))
    cmds += [
        ("filter_50", "T", f"{d} filter 50%", "Filtro off (50%)"),
        ("filter_up", "Y", f"{d} filter +5%", "Filtro +5% (verso passa-alto)"),
        ("filter_down", "U", f"{d} filter -5%", "Filtro -5% (verso passa-basso)"),
        ("key_up", "G", f"{d} key_move +1", "Key +1 semitono"),
        ("key_down", "H", f"{d} key_move -1", "Key -1 semitono"),
        ("key_reset", "J", f"{d} key 0", "Key originale"),
        ("stems_vocal", "B", _stems(n, {s: 0 for s in STEMS if s != "Vocal"}), "Stem: solo voce"),
        ("stems_instru", "N", _stems(n, {"Vocal": 0}), "Stem: strumentale (senza voce)"),
        ("stems_nobass", "M", _stems(n, {"Bass": 0}), "Stem: senza bassi"),
        ("stems_reset", "K", _stems(n, {}), "Stem: tutti ripristinati"),
        ("loop4", "F1", f"{d} loop 4", "Loop 4 battiti"),
        ("loop8", "F2", f"{d} loop 8", "Loop 8 battiti"),
        ("loop16", "F3", f"{d} loop 16", "Loop 16 battiti"),
        ("loop_exit", "F4", f"{d} loop_exit", "Esci dal loop"),
    ]
    cmds += [(f"fx_{suffix}", f"F{5 + i}", f"{d} effect_active 1 '{fx}' on", f"Effetto {fx} on (slot 1)")
             for i, (suffix, fx) in enumerate(EFFECTS)]
    cmds.append(("fx_off", "F12", f"{d} effect_disable_all", "Spegne tutti gli effetti"))
    return cmds


def _build() -> dict[str, Shortcut]:
    items: list[Shortcut] = []
    for n, prefix in ((1, "CTRL+SHIFT+"), (2, "CTRL+ALT+SHIFT+")):
        items += [Shortcut(f"d{n}.{s}", prefix + key, action, f"Deck {'AB'[n - 1]} · {label}")
                  for s, key, action, label in _deck_commands(n)]
    def telemetry(name: str, ms: int, fields) -> str:
        return f"repeat_stop '{name}' & repeat_start '{name}' {ms}ms & " + " & ".join(
            f"os2l_cmd {i} `{query}`" for i, _, _, query in fields)

    items += [
        Shortcut("xf.center", "CTRL+F1", "crossfader 50%", "Crossfader al centro"),
        Shortcut("xf.up", "CTRL+F2", "crossfader +5%", "Crossfader +5% (verso destra)"),
        Shortcut("xf.down", "CTRL+F3", "crossfader -5%", "Crossfader -5% (verso sinistra)"),
        Shortcut("telemetry.fast", "CTRL+F5", telemetry("bdj_fast", TELEMETRY_FAST_MS, TELEMETRY_FAST),
                 "Telemetria OS2L veloce (posizioni)"),
        Shortcut("telemetry.slow", "CTRL+F6", telemetry("bdj_slow", TELEMETRY_SLOW_MS, TELEMETRY_SLOW),
                 "Telemetria OS2L lenta (durata, BPM, crossfader)"),
        # Already in an existing mapper (KEYBOARD - La mia mappatura).
        Shortcut("xf.left", "ALT+LEFT", "crossfader -100%", "Crossfader tutto a sinistra", True),
        Shortcut("xf.right", "ALT+RIGHT", "crossfader +100%", "Crossfader tutto a destra", True),
        Shortcut("d1.sync", "ALT+Q", "deck left sync", "Deck A · Sync", True),
        Shortcut("d2.sync", "ALT+W", "deck right sync", "Deck B · Sync", True),
        Shortcut("d1.pitch_down", "ALT+R", "deck left pitch -0.2%", "Deck A · Pitch -0,2%", True),
        Shortcut("d1.pitch_up", "ALT+T", "deck left pitch +0.2%", "Deck A · Pitch +0,2%", True),
        Shortcut("d2.pitch_down", "ALT+P", "deck right pitch -0.2%", "Deck B · Pitch -0,2%", True),
        Shortcut("d2.pitch_up", "ALT+è", "deck right pitch +0.2%", "Deck B · Pitch +0,2%", True),
        Shortcut("d1.pitch_reset", "ALT+Y", "deck left pitch_reset", "Deck A · Pitch reset", True),
        Shortcut("d2.pitch_reset", "ALT++", "deck right pitch_reset", "Deck B · Pitch reset", True),
    ]
    return {s.name: s for s in items}


SHORTCUTS = _build()

DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "virtualdj-shortcuts.md"


def render_doc() -> str:
    new = [s for s in SHORTCUTS.values() if not s.existing]
    old = [s for s in SHORTCUTS.values() if s.existing]
    lines = [
        "# Shortcut di VirtualDJ per BrainDJ",
        "",
        "<!-- Generato da `python -m braindj.vdj.shortcuts`: non modificare a mano. -->",
        "",
        f"BrainDJ comanda VirtualDJ premendo queste shortcut tramite AutoHotkey. "
        f"Vanno aggiunte **{len(new)}** shortcut nuove; altre **{len(old)}** sono già nel tuo mapper.",
        "",
        "## Come aggiungerle",
        "",
        "1. Chiudi VirtualDJ.",
        "2. Fai una copia di `%LOCALAPPDATA%\\VirtualDJ\\Mappers\\KEYBOARD - La mia mappatura.xml`.",
        "3. Apri il file, cancella le righe con `name=\"BDJ ` di una versione precedente e incolla il blocco "
        "XML in fondo a questa pagina subito prima di `</mapper>`.",
        "4. Riapri VirtualDJ e controlla in Impostazioni → Controller → KEYBOARD che compaiano.",
        "",
        "In alternativa puoi crearle a mano dalla stessa schermata, premendo la combinazione e incollando "
        "l'azione.",
        "",
        "Per la telemetria imposta anche, in Impostazioni → Opzioni, `os2lDirectIp` = "
        "`127.0.0.1:7700`.",
        "",
        "## Shortcut da aggiungere",
        "",
        "| Shortcut | Azione VDJScript | Uso |",
        "|---|---|---|",
    ]
    lines += [f"| `{s.combo}` | `` {s.action} `` | {s.label} |" for s in new]
    lines += [
        "",
        "## Già presenti nel tuo mapper (non aggiungere)",
        "",
        "| Shortcut | Azione VDJScript | Uso |",
        "|---|---|---|",
    ]
    lines += [f"| `{s.combo}` | `` {s.action} `` | {s.label} |" for s in old]
    lines += ["", "## Blocco XML da incollare", "", "```xml"]
    lines += [
        f'\t<map value="{escape(s.combo)}" action="{escape(s.action, {chr(39): "&apos;", chr(34): "&quot;"})}" '
        f'name="BDJ {escape(s.name)}" />'
        for s in new
    ]
    lines += ["```", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    DOC_PATH.write_text(render_doc(), encoding="utf-8", newline="\n")
    print(f"Scritto {DOC_PATH} ({sum(not s.existing for s in SHORTCUTS.values())} shortcut nuove)")
