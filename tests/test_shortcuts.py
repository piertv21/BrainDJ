import xml.etree.ElementTree as ET

import pytest

from braindj.config import VDJ_USER_MAPPER
from braindj.vdj.shortcuts import DOC_PATH, SHORTCUTS, Shortcut, render_doc


def test_combos_are_unique():
    combos = [s.combo for s in SHORTCUTS.values()]
    assert len(combos) == len(set(combos))


def test_ahk_conversion():
    assert Shortcut("a", "CTRL+SHIFT+P", "", "").ahk == "^+p"
    assert Shortcut("a", "CTRL+ALT+SHIFT+F12", "", "").ahk == "^!+{F12}"
    assert Shortcut("a", "ALT+LEFT", "", "").ahk == "!{Left}"
    assert Shortcut("a", "ALT++", "", "").ahk == "!{+}"
    assert Shortcut("a", "CTRL+SHIFT+0", "", "").ahk == "^+0"


def test_every_deck_command_exists_for_both_decks():
    d1 = {n[3:] for n in SHORTCUTS if n.startswith("d1.")}
    d2 = {n[3:] for n in SHORTCUTS if n.startswith("d2.")}
    assert d1 == d2


@pytest.mark.skipif(not VDJ_USER_MAPPER.exists(), reason="VirtualDJ mapper not found")
def test_consistent_with_user_mapper():
    mapped = {m.get("value"): m.get("action") for m in ET.parse(VDJ_USER_MAPPER).getroot().iter("map")}
    for s in SHORTCUTS.values():
        if s.existing:
            assert mapped.get(s.combo) == s.action, s.name
        else:
            # Either not added yet, or added from our doc with the same action.
            assert mapped.get(s.combo) in (None, s.action), s.name


def test_doc_is_up_to_date():
    assert DOC_PATH.read_text(encoding="utf-8") == render_doc(), "run: python -m braindj.vdj.shortcuts"
