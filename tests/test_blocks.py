import pytest

from braindj.blocks import Block, describe, duration, expand, upgrade
from braindj.profiles import STARTER
from braindj.vdj.shortcuts import SHORTCUTS, SWEEPS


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
    assert upgrade([{"type": "eq", "params": {"band": "vocal", "pct": 0}}, {"type": "wait", "seconds": 1}]) == [
        {"type": "wait", "seconds": 1}]  # the old EQ blocks are gone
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
    assert describe(Block("loop", {"deck": "outgoing", "size": "exit"}), 1) == "Loop deck A: disattiva"
    assert describe(Block("key", {"deck": "outgoing", "action": "reset"}), 2) == "Key deck B: originale"
    assert describe(Block("key", {"deck": "outgoing", "action": "up"}), 2) == "Key deck B: +1"


def test_profile_durations():
    assert STARTER["classic_mix"].duration_s == 8
    assert STARTER["quick_mix"].duration_s == 2
    assert len(STARTER) == 7


def test_mel_vox_drives_the_knob_like_the_filter():
    levels = {}
    assert expand(Block("melvox", {"deck": "incoming", "pct": 100}), 1, levels) == [(0, "d2.eq_mid_100")]  # vocals
    assert levels["d2.eq_mid"] == 100
    assert [c for _, c in expand(Block("melvox", {"deck": "outgoing", "pct": 10}), 2, {})] == [
        "d2.eq_mid_0", "d2.eq_mid_up", "d2.eq_mid_up"]
    out = expand(Block("melvox", {"deck": "outgoing", "pct": 0}, "over", 2), 1, {})  # all the way to melody
    assert [c for _, c in out] == ["d1.eq_mid_down"] * 10 and out[-1][0] == 2
    assert SHORTCUTS["d1.eq_mid_0"].action == "deck 1 eq_mid 0%"
    assert SHORTCUTS["d2.eq_mid_up"].action == "deck 2 eq_mid +5%"
    assert describe(Block("melvox", {"deck": "incoming", "pct": 20}), 1) == "Mel/Vox deck B -30 (più melodia)"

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


def test_every_sweep_plays_its_own_sample():
    for fx in range(1, SWEEPS + 1):
        [(t1, group), (t2, play)] = expand(Block("sweep", {"fx": fx, "on": True}, seconds=1.5), 2, {})
        assert t1 == t2 == 1.5
        bank, chosen = SHORTCUTS[group].action.split(" & ")
        assert bank == "sampler_bank 'Sweep FX'"  # the bank first: the sample is then found by name
        branches = dict(x.split(" ? ") for x in SHORTCUTS[play].action.split(" : ")[:-1])
        assert branches[chosen.replace("set", "var_equal")] == f"sampler_play 'FX {fx:02}'"
    off = Block("sweep", {"fx": 7, "on": False})
    assert expand(off, 1, {}) == [(0, "sweep.stop")] and SHORTCUTS["sweep.stop"].action == "sampler_stop all"
    assert describe(off, 1) == "Sweep FX off" and describe(Block("sweep", {"fx": 7}), 1) == "Sweep FX 07 on"


def test_every_loop_size_has_a_shortcut_that_only_sets_it():
    from braindj.vdj.shortcuts import LOOPS
    assert list(LOOPS)[:8] == ["1/32", "1/16", "1/8", "1/4", "1/2", 1, 2, 4]  # VirtualDJ's LOOP pads
    for size, beats in LOOPS.items():
        [(at, cmd)] = expand(Block("loop", {"deck": "outgoing", "size": size}, seconds=1.5), 2, {})
        assert at == 1.5 and SHORTCUTS[cmd].action == f"deck 2 loop {beats} ? nothing : deck 2 loop {beats}"
    assert SHORTCUTS["d1.loop1/32"].action.endswith("deck 1 loop 0.03125")
    assert expand(Block("loop", {"deck": "incoming", "size": "exit"}), 1, {}) == [(0, "d2.loop_exit")]
    assert describe(Block("loop", {"deck": "incoming", "size": "1/8"}), 1) == "Loop deck B: 1/8"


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


def test_pitch_ramps_back_to_the_original_tempo():
    for params in ({"deck": "incoming", "reset": True}, {"deck": "incoming", "reset": False, "pct": 0.0}):
        levels = {"d2.pitch": 1.0}
        out = expand(Block("pitch", params, "over", 2), 1, levels)
        assert [c for _, c in out] == ["d2.pitch_down"] * 5 + ["d2.pitch_reset"]
        assert [round(t, 2) for t, _ in out] == [0.33, 0.67, 1.0, 1.33, 1.67, 2.0]
        assert levels["d2.pitch"] == 0


def test_a_steep_pitch_ramp_does_not_flood_virtualdj():
    out = expand(Block("pitch", {"deck": "incoming", "pct": 2.4}, "over", 1), 1, {"d2.pitch": -10.0})
    assert [c for _, c in out] == ["d2.pitch_up1"] * 12 + ["d2.pitch_up"] * 2
    out = expand(Block("pitch", {"deck": "incoming", "reset": True}, "over", 2), 1, {"d2.pitch": 44.0})
    times = [t for t, _ in out]
    assert out[-1][1] == "d2.pitch_reset" and min(b - a for a, b in zip(times, times[1:])) > 0.099  # longer, not faster


def test_a_sync_forgets_the_known_pitch():
    levels = {"d2.pitch": 0.0}
    expand(Block("play_incoming", {"sync": True}), 1, levels)
    assert "d2.pitch" not in levels
