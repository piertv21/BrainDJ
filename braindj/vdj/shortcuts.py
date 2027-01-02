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


STEMS = ("Vocal", "Instru", "Bass")  # Kick and HiHat are never touched
EFFECTS = (  # (command suffix, VirtualDJ effect name)
    ("echo_out", "Echo Out"),
    ("echo", "Echo"),
    ("reverb", "Reverb"),
    ("brakestart", "BrakeStart"),
    ("backspin", "Backspin"),
    ("flanger", "Flanger"),
    ("cut", "Cut"),
)

# Loop block's size -> beats: VirtualDJ's LOOP pads (1/32 to 4), then 8 and 16.
LOOPS = {"1/32": 1 / 32, "1/16": 1 / 16, "1/8": 1 / 8, "1/4": 1 / 4, "1/2": 1 / 2, 1: 1, 2: 2, 4: 4, 8: 8, 16: 16}

# The "Sweep FX" sampler pack: one-shot samples "FX 01" to "FX 64". Two key presses pick one (its group of 8, then the
# sample in it): 17 shortcuts instead of 65. Played by name: the slot numbers depend on the bank's layout.
SWEEP_BANK = "Sweep FX"
SWEEPS = 64
SWEEP_GROUP = 8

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
# Knobs a transition ramps from where they really are (a Stem preset also turns the MEL/VOX knob): read in the fast
# loop but sent only when they change, so a still knob costs nothing on the wire.
TELEMETRY_KNOBS = (
    (12, 1, "eq_mid", "deck 1 eq_mid"),
    (13, 2, "eq_mid", "deck 2 eq_mid"),
)
TELEMETRY_SLOW = (  # ids 3 and 4 were the unused position fractions: every query delays the samples queued behind it
    # The song's own tempo, which pitch does not move: with the length, what identifies the song. Before the length:
    # one loop reads every value at once, and a new length (a new song) must find its tempo already there.
    (10, 1, "base_bpm", "deck 1 get_bpm 'absolute'"),
    (11, 2, "base_bpm", "deck 2 get_bpm 'absolute'"),
    # get_songlength gives whole seconds: too coarse to tell songs apart (224.57 s and 224.70 s both read 224)
    (5, 1, "length_ms", "deck 1 get_time 'total' 'absolute' 1000"),
    (6, 2, "length_ms", "deck 2 get_time 'total' 'absolute' 1000"),
    (7, 1, "bpm", "deck 1 get_bpm"),
    (8, 2, "bpm", "deck 2 get_bpm"),
    (9, 0, "crossfader", "crossfader"),
)
# Recording a hand-made mix: the knobs BrainDJ's blocks drive, read every TELEMETRY_REC_MS but sent only when they
# change (the slow loop pauses meanwhile), so a still mixer costs nothing on the wire.
TELEMETRY_REC_MS = 200
# (effect block's effect, query: on or off). The FX Fade pads HP 8 / LP 8 run the "filter hp" / "filter lp" effects.
REC_FX = tuple((suffix, f"effect_active '{fx}'") for suffix, fx in EFFECTS) + (
    ("hp8", "effect_active 'filter hp'"), ("lp8", "effect_active 'filter lp'"), ("loop_out", "padfx 'loop out'"))
TELEMETRY_REC = ((20, 0, "rec_xf", "crossfader"),) + tuple(
    (base + k, n, field, f"deck {n} {query}")
    for n, base in ((1, 21), (2, 41))
    for k, (field, query) in enumerate([
        ("rec_filter", "filter"), ("rec_eq_mid", "eq_mid"),
        *[(f"rec_stem_{s}", f"stem '{s}'") for s in STEMS],
        ("rec_pitch", "get_pitch"), ("rec_bpm", "get_bpm"), ("rec_loop", "get_active_loop"),
        ("rec_key", "get_key_modifier"),
        *[(f"rec_fx_{suffix}", query) for suffix, query in REC_FX],
    ])
)
TELEMETRY = TELEMETRY_FAST + TELEMETRY_KNOBS + TELEMETRY_SLOW + TELEMETRY_REC


def _stems(n: int, levels: dict[str, int]) -> str:
    # The stem verb works like an EQ knob: 50% is the normal level, 0% removes the stem, 100% boosts it.
    return " & ".join(f"deck {n} stem '{s}' {levels.get(s, 50)}%" for s in STEMS)


def _fx_fade_sweep(d: str, n: int, fx: str, tag: str) -> str:
    """The "HP 8"/"LP 8" pads of VirtualDJ's FX Fade pad page, made idempotent (they toggle): restart the filter
    effect at 0 and open it in 32 steps of a quarter beat (8 beats)."""
    rep, steps = f"'bdj{tag}{n}'", f"'bdjSteps{tag}'"
    return (f"{d} repeat_stop {rep} & {d} set {steps} 0 & {d} effect_slider '{fx}' 1 0 & {d} effect_active '{fx}' on & "
            f"{d} set 'bdjBeatMS' `{d} get_bpm & param_1_x & param_multiply 60000` & param_multiply 0.25 & "
            f"param_cast 'ms' & {d} repeat_start_instant {rep} & {d} effect_slider '{fx}' 1 +0.03125 & "
            f"{d} cycle {steps} 32 & {d} var {steps} 0 ? {d} repeat_stop {rep} : nothing")


def _fx_off(d: str, n: int) -> str:
    return f"{d} effect_disable_all & {d} repeat_stop 'bdjHP{n}' & {d} repeat_stop 'bdjLP{n}'"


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
                 f"{d} eq_mid 50% & {d} filter 50% & "
                 f"{_fx_off(d, n)} & {d} loop_exit & {d} key 0 & " + _stems(n, {}),
                 "Reset del deck (Mel/Vox, filtro, effetti, loop, key, stem; Cassa e HiHat non si toccano)"))
    # The MEL/VOX knob of the mixer (eq_mid with the EQ in Stems mode): 0% = melody, 50% = normal, 100% = vocals.
    # Anchors every 25% so a jump takes at most 5 steps. Keyboard-less F17-F23: no clash with manual use.
    for suffix, key, value, what in (
        ("0", "F17", "0%", "tutta melodia"), ("25", "F18", "25%", "-25 (più melodia)"), ("50", "F19", "50%", "normale"),
        ("75", "F20", "75%", "+25 (più voce)"), ("100", "F21", "100%", "tutta voce"),
        ("up", "F22", "+5%", "+5 verso la voce"), ("down", "F23", "-5%", "+5 verso la melodia"),
    ):
        cmds.append((f"eq_mid_{suffix}", key, f"{d} eq_mid {value}", f"Mel/Vox: {what}"))
    cmds += [
        ("filter_25", "A", f"{d} filter 25%", "Filtro 25% (più bassi)"),
        ("filter_50", "T", f"{d} filter 50%", "Filtro neutro (50%)"),
        ("filter_75", "S", f"{d} filter 75%", "Filtro 75% (taglia i bassi)"),
        ("filter_up", "Y", f"{d} filter +5%", "Filtro +5% (più alti, meno bassi)"),
        ("filter_down", "U", f"{d} filter -5%", "Filtro -5% (più bassi, meno alti)"),
        ("key_up", "G", f"{d} key_move +1", "Key +1 semitono"),
        ("key_down", "H", f"{d} key_move -1", "Key -1 semitono"),
        ("key_reset", "J", f"{d} key 0", "Key originale"),
        ("stems_vocal", "B", _stems(n, {s: 0 for s in STEMS if s != "Vocal"}), "Stem: solo voce"),
        ("stems_instru", "N", _stems(n, {"Vocal": 0}), "Stem: strumentale (senza voce)"),
        ("stems_reset", "K", _stems(n, {}), "Stem: tutti ripristinati"),
        ("loop_exit", "F4", f"{d} loop_exit", "Esci dal loop"),
    ]
    # VirtualDJ's "loop N" sets or removes a loop: asked first whether that loop is on, it only ever sets one.
    cmds += [(f"loop{size}", key, f"{d} loop {beats} ? nothing : {d} loop {beats}",
              f"Loop {size} {'battiti' if beats > 1 else 'battito'}")
             for (size, beats), key in zip(LOOPS.items(), ("Z", "X", "C", "V", "D", "F", "M", "F1", "F2", "F3"))]
    cmds += [(f"fx_{suffix}", f"F{5 + i}", f"{d} effect_active 1 '{fx}' on", f"Effetto {fx} on (slot 1)")
             for i, (suffix, fx) in enumerate(EFFECTS)]
    cmds.append(("fx_off", "F12", _fx_off(d, n), "Spegne tutti gli effetti"))
    # F13-F16 exist in VirtualDJ and AutoHotkey but not on the keyboard: no clash with manual use.
    cmds += [
        ("sync", "F13", f"{d} sync", "Sync BPM all'altro deck"),
        ("pitch_up", "F14", f"{d} pitch +0.2%", "Pitch +0,2%"),
        ("pitch_down", "F15", f"{d} pitch -0.2%", "Pitch -0,2%"),
        ("pitch_reset", "F16", f"{d} pitch_zero", "Pitch originale (subito)"),
    ]
    # Relative seeks for the transition preview: anchor on a cue or the start, then step (arrows: free in the mapper).
    cmds += [
        ("seek_back1", "LEFT", f"{d} goto -1000ms", "Indietro di 1 s"),
        ("seek_fwd1", "RIGHT", f"{d} goto +1000ms", "Avanti di 1 s"),
        ("seek_back10", "DOWN", f"{d} goto -10000ms", "Indietro di 10 s"),
        ("seek_fwd10", "UP", f"{d} goto +10000ms", "Avanti di 10 s"),
    ]
    # Letters, digits and SHIFT+F1-F24 are all taken: these use CTRL+F13-F22 (keyboard-less), 5 per deck.
    extra = [
        ("fx_hp8", _fx_fade_sweep(d, n, "filter hp", "HP"), "FX Fade HP 8 (filtro passa-alto in 8 battiti)"),
        ("fx_lp8", _fx_fade_sweep(d, n, "filter lp", "LP"), "FX Fade LP 8 (filtro passa-basso in 8 battiti)"),
        ("fx_loop_out", f"{d} padfx 'loop out' ? nothing : {d} padfx 'loop out' 0.3 0.7 0.55 0.5 'Slip:on' 'Stop:on'",
         "FX Fade Loop Out"),
        ("pitch_up1", f"{d} pitch +1%", "Pitch +1%"),
        ("pitch_down1", f"{d} pitch -1%", "Pitch -1%"),
    ]
    cmds += [(name, f"CTRL+F{13 + 5 * (n - 1) + k}", action, label) for k, (name, action, label) in enumerate(extra)]
    # The first search result may be another song with the same words: try the next ones.
    cmds.append(("load_next", f"CTRL+F{22 + n}", f"browser_scroll +1 & {d} load",
                 "Carica il risultato successivo della ricerca"))
    return cmds


def _build() -> dict[str, Shortcut]:
    items: list[Shortcut] = []
    for n, prefix in ((1, "CTRL+SHIFT+"), (2, "CTRL+ALT+SHIFT+")):
        items += [Shortcut(f"d{n}.{s}", key if key.startswith("CTRL+") else prefix + key, action,
                           f"Deck {'AB'[n - 1]} · {label}") for s, key, action, label in _deck_commands(n)]
    def telemetry(name: str, ms: int, fields) -> str:
        return f"repeat_stop '{name}' & repeat_start '{name}' {ms}ms & " + " & ".join(
            f"os2l_cmd {i} `{query}`" for i, _, _, query in fields)

    def on_change(i: int, query: str) -> str:
        # $bdjN = this reading, $bdjO = the last one sent. Whether "& set" binds to the else branch or to the whole
        # condition, $bdjO ends equal to $bdjN; the brackets keep one value's condition away from the next one's.
        return (f"(set '$bdjN{i}' `{query}` & var_equal '$bdjN{i}' '$bdjO{i}' ? nothing : "
                f"os2l_cmd {i} `get_var '$bdjN{i}'` & set '$bdjO{i}' '$bdjN{i}')")

    def unsent(fields) -> str:  # no real value: the first reading goes out
        return " & ".join(f"set '$bdjO{i}' -999" for i, *_ in fields)

    rec = ("repeat_stop 'bdj_slow' & repeat_stop 'bdj_rec' & " + unsent(TELEMETRY_REC)
           + f" & repeat_start 'bdj_rec' {TELEMETRY_REC_MS}ms & "
           + " & ".join(on_change(i, query) for i, _, _, query in TELEMETRY_REC))
    fast = (f"repeat_stop 'bdj_fast' & {unsent(TELEMETRY_KNOBS)} & repeat_start 'bdj_fast' {TELEMETRY_FAST_MS}ms & "
            + " & ".join([f"os2l_cmd {i} `{query}`" for i, _, _, query in TELEMETRY_FAST]
                         + [on_change(i, query) for i, _, _, query in TELEMETRY_KNOBS]))
    items += [
        Shortcut("telemetry.rec", "CTRL+F9", rec, "Registrazione del mix: invia mixer, stem, effetti, loop e key quando cambiano"),
        Shortcut("telemetry.rec_stop", "CTRL+F10", "repeat_stop 'bdj_rec' & " + telemetry("bdj_slow", TELEMETRY_SLOW_MS, TELEMETRY_SLOW),
                 "Fine registrazione del mix (riparte la telemetria lenta)"),
        Shortcut("xf.center", "CTRL+F1", "crossfader 50%", "Crossfader al centro"),
        Shortcut("xf.up", "CTRL+F2", "crossfader +5%", "Crossfader +5% (verso destra)"),
        Shortcut("xf.down", "CTRL+F3", "crossfader -5%", "Crossfader -5% (verso sinistra)"),
        Shortcut("telemetry.fast", "CTRL+F5", fast, "Telemetria OS2L veloce (posizioni; manopola Mel/Vox quando cambia)"),
        Shortcut("telemetry.slow", "CTRL+F6", telemetry("bdj_slow", TELEMETRY_SLOW_MS, TELEMETRY_SLOW),
                 "Telemetria OS2L lenta (durata, BPM, crossfader)"),
        Shortcut("xf.left", "CTRL+F7", "crossfader 0%", "Crossfader tutto a sinistra"),
        Shortcut("xf.right", "CTRL+F8", "crossfader 100%", "Crossfader tutto a destra"),
    ]
    # With CTRL like every other shortcut: while VirtualDJ's search box has the focus (each load leaves it there), keys
    # without CTRL go to the box. The bank goes first: a sample plays by name only if its bank is the open one.
    items += [Shortcut(f"sweep.group{g}", f"CTRL+ALT+F{13 + g}", f"sampler_bank '{SWEEP_BANK}' & set '$bdjSweep' {g}",
                       f"Sweep FX: gruppo {g * SWEEP_GROUP + 1}-{(g + 1) * SWEEP_GROUP}")
              for g in range(SWEEPS // SWEEP_GROUP)]
    items += [Shortcut(f"sweep.play{k}", f"CTRL+ALT+F{5 + k}",
                       " : ".join(f"var_equal '$bdjSweep' {g} ? sampler_play 'FX {g * SWEEP_GROUP + k + 1:02}'"
                                  for g in range(SWEEPS // SWEEP_GROUP)) + " : nothing",
                       f"Sweep FX: suona il n. {k + 1} del gruppo scelto") for k in range(SWEEP_GROUP)]
    items.append(Shortcut("sweep.stop", "CTRL+ALT+F21", "sampler_stop all", "Sweep FX: ferma il campionatore"))
    return {s.name: s for s in items}


SHORTCUTS = _build()

DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "virtualdj-shortcuts.md"
MAPPER_NAME = "KEYBOARD - BrainDJ.xml"
MAPPER_PATH = Path(__file__).resolve().parents[2] / "virtualdj" / MAPPER_NAME


def map_lines() -> list[str]:
    return [
        f'\t<map value="{escape(s.combo)}" action="{escape(s.action, {chr(39): "&apos;", chr(34): "&quot;"})}" '
        f'name="BDJ {escape(s.name)}" />'
        for s in SHORTCUTS.values()
    ]


def render_mapper() -> str:
    """A complete keyboard mapper for a fresh VirtualDJ: only BrainDJ's shortcuts, plus typing into the search."""
    return "\r\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<mapper device="KEYBOARD" author="BrainDJ" version="850" date="2026-12-12">',
        '\t<map value="UNMAPPED" action="search" />',  # BrainDJ loads tracks by typing their name in the search
        *map_lines(),
        "</mapper>",
        "",
    ])


def render_doc() -> str:
    new = list(SHORTCUTS.values())
    lines = [
        "# Shortcut di VirtualDJ per BrainDJ",
        "",
        "<!-- Generato da `python -m braindj.vdj.shortcuts`: non modificare a mano. -->",
        "",
        f"BrainDJ comanda VirtualDJ premendo queste shortcut tramite AutoHotkey. "
        f"Sono **{len(new)}**, tutte con il nome `BDJ ...`. Non usa le tue shortcut con ALT: due combinazioni "
        f"ALT inviate di seguito bloccano i comandi CTRL di VirtualDJ.",
        "",
        "## Mappatura pronta (VirtualDJ appena installato)",
        "",
        f"1. Chiudi VirtualDJ e copia `virtualdj/{MAPPER_NAME}` della repo in `%LOCALAPPDATA%\\VirtualDJ\\Mappers\\`.",
        "2. Riapri VirtualDJ: in Impostazioni → Controller → KEYBOARD scegli la mappatura **BrainDJ**.",
        "",
        "Questa mappatura contiene solo le shortcut di BrainDJ (e la ricerca digitando): sostituisce quelle "
        "da tastiera predefinite di VirtualDJ.",
        "",
        "## Aggiungerle a una tua mappatura",
        "",
        "1. Chiudi VirtualDJ.",
        "2. Fai una copia della tua mappatura in `%LOCALAPPDATA%\\VirtualDJ\\Mappers\\` "
        "(es. `KEYBOARD - La mia mappatura.xml`).",
        "3. Apri il file, cancella le righe con `name=\"BDJ ` di una versione precedente e incolla il blocco "
        "XML in fondo a questa pagina subito prima di `</mapper>`.",
        "4. Controlla che ci sia `<map value=\"UNMAPPED\" action=\"search\" />` (serve per cercare i brani) e cancella le righe `<map value=\"ALT\" action=\"keyboard_shortcuts\" .../>` e `RIGHT ALT`: "
        "quell'overlay si apre con l'ALT delle shortcut del deck B e trasforma i tasti successivi in azioni "
        "ALT (play, stop, pitch).",
        "5. Riapri VirtualDJ e controlla in Impostazioni → Controller → KEYBOARD che compaiano.",
        "",
        "In alternativa puoi crearle a mano dalla stessa schermata, premendo la combinazione e incollando "
        "l'azione.",
        "",
        "Per la telemetria imposta anche, in Impostazioni → Opzioni, `os2l` = `yes` e `os2lDirectIp` = "
        "`127.0.0.1:7700`; `searchInOnlineCatalogs` e `OnlineCatalogsWhenEmpty` = `no` (la ricerca trova i tuoi file); "
        "`startVideoOnLoad` = `no` (un file video non apre la finestra video a schermo intero); "
        "`quantizeLoop` = `yes` (i loop partono a tempo).",
        "",
        "## Shortcut",
        "",
        "| Shortcut | Azione VDJScript | Uso |",
        "|---|---|---|",
    ]
    lines += [f"| `{s.combo}` | `` {s.action} `` | {s.label} |" for s in new]

    lines += ["", "## Blocco XML da incollare", "", "```xml"]
    lines += map_lines()
    lines += ["```", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    DOC_PATH.write_text(render_doc(), encoding="utf-8", newline="\n")
    MAPPER_PATH.parent.mkdir(exist_ok=True)
    MAPPER_PATH.write_bytes(render_mapper().encode("utf-8"))  # CRLF like VirtualDJ's own mappers, no BOM
    print(f"Scritti {DOC_PATH} e {MAPPER_PATH} ({len(SHORTCUTS)} shortcut)")
