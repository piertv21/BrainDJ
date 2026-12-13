import ast
import string
from pathlib import Path

import pytest

from braindj import i18n
from braindj.blocks import BAND_LABEL, BLOCKS, STEMS_LABEL

ROOT = Path(__file__).parent.parent / "braindj"


def _tr_keys() -> set[str]:
    """Every literal passed to tr() / i18n.tr() in the app."""
    keys = set()
    for f in ROOT.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant)
                    and isinstance(n.args[0].value, str)
                    and getattr(n.func, "id", getattr(n.func, "attr", None)) == "tr"):
                keys.add(n.args[0].value)
    return keys


def _table_keys() -> set[str]:
    # Translated through a variable: tr(BLOCKS[t].label), tr(STATE_TEXT[state])...
    from braindj.ui.main_window import STATE_TEXT
    from braindj.ui.setlist import HEADERS
    return ({d.label for d in BLOCKS.values()} | set(BAND_LABEL.values()) | set(STEMS_LABEL.values())
            | {h for h in HEADERS if h} | set(STATE_TEXT.values()))


def _fields(s: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(s) if name}


def test_every_text_has_an_english_translation():
    keys = _tr_keys() | _table_keys()
    assert sorted(keys - i18n.EN.keys()) == []
    assert sorted(i18n.EN.keys() - keys) == []  # no stale translations


def test_translations_keep_the_placeholders():
    assert [k for k, v in i18n.EN.items() if _fields(k) != _fields(v)] == []


@pytest.mark.parametrize("choice, system, lang", [
    ("system", "it-IT", "it"), ("system", "it_CH", "it"), ("system", "en-US", "en"), ("system", "de-DE", "en"),
    ("system", "", "en"), ("it", "en-US", "it"), ("en", "it-IT", "en"), ("bogus", "it-IT", "it")])
def test_resolve(choice, system, lang):
    assert i18n.resolve(choice, system) == lang


def test_tr_formats_in_both_languages():
    try:
        i18n.set_language("en")
        assert i18n.tr("Aggiunte {n} canzoni alla scaletta.", n=3) == "Added 3 songs to the setlist."
        assert i18n.tr("non in the table") == "non in the table"
    finally:
        i18n.set_language("it")
    assert i18n.tr("Aggiunte {n} canzoni alla scaletta.", n=3) == "Aggiunte 3 canzoni alla scaletta."
