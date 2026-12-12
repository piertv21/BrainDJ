import xml.etree.ElementTree as ET

import pytest

from braindj.config import VDJ_USER_MAPPER
from braindj.vdj.shortcuts import DOC_PATH, MAPPER_PATH, SHORTCUTS, Shortcut, render_doc, render_mapper


def test_combos_are_unique():
    combos = [s.combo for s in SHORTCUTS.values()]
    assert len(combos) == len(set(combos))


def test_ahk_conversion():
    assert Shortcut("a", "CTRL+SHIFT+P", "", "").ahk == "^+p"
    assert Shortcut("a", "CTRL+ALT+SHIFT+F12", "", "").ahk == "^!+{F12}"
    assert Shortcut("a", "ALT+LEFT", "", "").ahk == "!{Left}"
    assert Shortcut("a", "ALT++", "", "").ahk == "!{+}"
    assert Shortcut("a", "CTRL+SHIFT+0", "", "").ahk == "^+0"
    assert Shortcut("a", "CTRL+SHIFT+F13", "", "").ahk == "^+{F13}"
    assert Shortcut("a", "CTRL+ALT+SHIFT+UP", "", "").ahk == "^!+{Up}"


def test_every_deck_command_exists_for_both_decks():
    d1 = {n[3:] for n in SHORTCUTS if n.startswith("d1.")}
    d2 = {n[3:] for n in SHORTCUTS if n.startswith("d2.")}
    assert d1 == d2


@pytest.mark.skipif(not VDJ_USER_MAPPER.exists(), reason="VirtualDJ mapper not found")
def test_consistent_with_user_mapper():
    mapped = {m.get("value"): m.get("action") for m in ET.parse(VDJ_USER_MAPPER).getroot().iter("map")}
    for s in SHORTCUTS.values():
        # Either not added yet, or added from our doc with the same action.
        assert mapped.get(s.combo) in (None, s.action), s.name


@pytest.mark.skipif(not VDJ_USER_MAPPER.exists(), reason="VirtualDJ mapper not found")
def test_alt_key_does_not_open_keyboard_overlay():
    # Deck B combos press ALT; if ALT alone opens VirtualDJ's keyboard_shortcuts overlay, the following keys
    # become ALT actions (play, stop, pitch).
    maps = ET.parse(VDJ_USER_MAPPER).getroot().iter("map")
    assert not [m.get("value") for m in maps if m.get("action") == "keyboard_shortcuts"]


def test_no_plain_alt_combos():
    # Two ALT+key presses in a row lock VirtualDJ's CTRL shortcuts; CTRL+ALT+SHIFT is fine.
    assert not [s.name for s in SHORTCUTS.values() if s.combo.startswith("ALT+")]


@pytest.mark.skipif(not DOC_PATH.exists(), reason="the shortcut doc is not in this checkout")
def test_doc_is_up_to_date():
    assert DOC_PATH.read_text(encoding="utf-8") == render_doc(), "run: python -m braindj.vdj.shortcuts"


def test_mapper_file_is_up_to_date_and_valid():
    assert MAPPER_PATH.read_bytes() == render_mapper().encode("utf-8"), "run: python -m braindj.vdj.shortcuts"
    maps = {m.get("value"): m.get("action") for m in ET.parse(MAPPER_PATH).getroot().iter("map")}
    assert maps.pop("UNMAPPED") == "search"
    assert maps == {s.combo: s.action for s in SHORTCUTS.values()}
