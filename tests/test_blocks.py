import pytest

from braindj.blocks import Block, describe, duration, expand, upgrade
from braindj.profiles import STARTER
from braindj.vdj.shortcuts import SHORTCUTS


def test_crossfader_instant_uses_anchor_and_steps():
    levels = {}
    assert expand(Block("crossfader", {"to": 37}), 1, levels) == [(0, "xf.center")] + [(0, "xf.down")] * 3
    assert levels["xf"] == 37


def test_crossfader_ramp_spreads_steps_over_time():
    out = expand(Block("crossfader", {"to": "incoming"}, "over", 2), 1, {"xf": 50})
    assert [c for _, c in out] == ["xf.up"] * 10
    assert out[0][0] == pytest.approx(0.2) and out[-1][0] == pytest.approx(2)


def test_decks_are_relative():
    b = Block("crossfader", {"to": "outgoing"})
    assert expand(b, 1, {}) == [(0, "xf.left")]
    assert expand(b, 2, {}) == [(0, "xf.right")]
    assert expand(Block("play_incoming", {"sync": True}), 2, {}) == [(0, "d1.sync"), (0, "d1.play_sync")]


def test_removed_blocks_are_rewritten_when_loaded():
    swap = upgrade([{"type": "crossfader", "params": {"to": "center"}}, {"type": "bass_swap", "params": {}, "seconds": 3}])
    blocks = [Block(**d) for d in swap]
    levels = {}
    cmds = [c for b in blocks for _, c in expand(b, 2, levels)]
    assert cmds == ["xf.center", "d2.filter_75", "d1.filter_50"]  # what bass_swap set
    assert duration(blocks) == 3
    assert Block("eq", {"deck": "incoming", "band": "mid", "pct": 80}).params["band"] == "vocal"
    b = Block("stems", {"deck": "incoming", "mode": "no_bass"})
    assert (b.type, b.params) == ("filter", {"deck": "incoming", "pct": 75.0})


def test_after_delays_every_command():
    assert expand(Block("stems", {"deck": "incoming", "mode": "vocal_only"}, "after", 1.5), 1, {}) == [
        (1.5, "d2.stems_vocal")]


def test_ramp_tracks_levels_between_blocks():
    levels = {}
    expand(Block("filter", {"deck": "incoming", "pct": 20}), 1, levels)
    out = expand(Block("filter", {"deck": "incoming", "pct": 50}, "over", 3), 1, levels)
    assert [c for _, c in out] == ["d2.filter_up"] * 6


def test_only_rampable_blocks_ramp():
    with pytest.raises(ValueError):
        Block("play_incoming", {}, "over", 2)
    with pytest.raises(ValueError):
        Block("nope")


@pytest.mark.parametrize("profile", STARTER.values(), ids=lambda p: p.id)
@pytest.mark.parametrize("out_deck", [1, 2])
def test_profiles_expand_to_known_commands(profile, out_deck):
    levels = {}
    for b in profile.blocks:
        for off, cmd in expand(b, out_deck, levels):
            assert cmd in SHORTCUTS
            assert 0 <= off <= b.seconds
        describe(b, out_deck)


def test_descriptions_show_labels_not_internal_values():
    assert describe(Block("stems", {"deck": "incoming", "mode": "vocal_only"}), 1) == "Stem deck B: solo voce"
    assert describe(Block("loop", {"deck": "outgoing", "size": "exit"}), 1) == "Loop deck A: esci"
    assert describe(Block("key", {"deck": "outgoing", "action": "reset"}), 2) == "Key deck B: originale"
    assert describe(Block("key", {"deck": "outgoing", "action": "up"}), 2) == "Key deck B: +1"


def test_profile_durations():
    assert STARTER["classic_mix"].duration_s == 8
    assert STARTER["quick_mix"].duration_s == 2
    assert len(STARTER) == 7


def test_vox_and_mel_are_one_knob():
    levels = {}
    # Mel 100% = solo melody: one anchor, Vocal 0% and Instru 100% in one command
    assert expand(Block("eq", {"deck": "incoming", "band": "melody", "pct": 100}), 1, levels) == [(0, "d2.vox_0")]
    assert levels["d2.vox"] == 0
    # Vox 100% over 2 s from normal: 10 steps, each moving both stems
    out = expand(Block("eq", {"deck": "outgoing", "band": "vocal", "pct": 100}, "over", 2), 1, {})
    assert [c for _, c in out] == ["d1.vox_up"] * 10 and out[-1][0] == 2
    # back to normal from Vox 70%: the ramp starts from the level the previous block left
    out = expand(Block("eq", {"deck": "outgoing", "band": "melody", "pct": 50}, "over", 1), 1, {"d1.vox": 70})
    assert [c for _, c in out] == ["d1.vox_down"] * 4
    assert expand(Block("eq", {"deck": "outgoing", "band": "vocal", "pct": 65}), 2, {}) == [
        (0, "d2.vox_50"), (0, "d2.vox_up"), (0, "d2.vox_up"), (0, "d2.vox_up")]
    assert SHORTCUTS["d1.vox_100"].action == "deck 1 stem 'Vocal' 100% & deck 1 stem 'Instru' 0%"
    assert SHORTCUTS["d2.vox_up"].action == "deck 2 stem 'Vocal' +5% & deck 2 stem 'Instru' -5%"


def test_filter_jumps_from_the_nearest_anchor():
    assert expand(Block("filter", {"deck": "outgoing", "pct": 75}), 1, {}) == [(0, "d1.filter_75")]
    assert [c for _, c in expand(Block("filter", {"deck": "outgoing", "pct": 10}), 1, {})] == [
        "d1.filter_25"] + ["d1.filter_down"] * 3

def test_pitch_absolute_uses_coarse_and_fine_steps():
    levels = {}
    out = [c for _, c in expand(Block("pitch", {"deck": "incoming", "pct": -12.4}), 1, levels)]
    assert out == ["d2.pitch_reset"] + ["d2.pitch_down1"] * 12 + ["d2.pitch_down"] * 2
    assert levels["d2.pitch"] == -12.4
    assert expand(Block("pitch", {"deck": "outgoing", "reset": True, "pct": 5}), 1, levels) == [(0, "d1.pitch_reset")]
    assert all(c in SHORTCUTS for c in out)


def test_fx_fade_effects_have_shortcuts():
    for fx in ("hp8", "lp8", "loop_out"):
        assert all(c in SHORTCUTS for _, c in expand(Block("effect", {"deck": "outgoing", "effect": fx}), 2, {}))


def test_parallel_blocks_share_a_start_and_the_longest_sets_the_pace():
    from braindj.blocks import timeline
    bs = [Block("crossfader", {"to": "incoming"}, "over", 4), Block("filter", {"deck": "outgoing", "pct": 0}, "over", 2,
          with_prev=True), Block("pause_outgoing", seconds=1), Block("sync", {"deck": "incoming"}, with_prev=True)]
    assert timeline(bs) == ([0, 0, 4, 4], 5)
    assert duration(bs) == 5
    assert timeline([Block("sync", {"deck": "incoming"}, seconds=2, with_prev=True)]) == ([0], 2)  # the first never waits


def test_cassa_and_hihat_are_never_touched():
    from braindj.profiles import STARTER
    from braindj.vdj.shortcuts import SHORTCUTS
    assert not any("eq_low" in s.action or "eq_high" in s.action or "Kick" in s.action or "HiHat" in s.action
                   for s in SHORTCUTS.values())
    for p in STARTER.values():
        for b in p.blocks:
            assert all("eq_low" not in c and "eq_high" not in c for _, c in expand(b, 1, {}))


def test_old_cassa_hihat_blocks_become_filter():
    assert Block("eq", {"deck": "incoming", "band": "low", "pct": 0}).params == {"deck": "incoming", "pct": 75.0}
    b = Block("eq", {"deck": "outgoing", "band": "high", "pct": 0}, "over", 2)
    assert (b.type, b.params["pct"], b.timing) == ("filter", 25.0, "over")
