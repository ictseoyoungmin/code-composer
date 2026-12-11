"""Verify the complete ballad score and its delivery timeline without audio DSP."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from code_composer.execution import (
    compile_performance_score_to_render_ir, lower_song_to_execution_plan, realize_instrument_mechanics,
)
from code_composer.export.midi import midi_bytes
from code_composer.render import _timeline_size


SPEC = spec_from_file_location("v120_ballad", Path(__file__).resolve().parents[1] / "tools/render_v120_ballad.py")
assert SPEC is not None and SPEC.loader is not None
piece = module_from_spec(SPEC)
SPEC.loader.exec_module(piece)


def test_ballad_spans_32_bars_with_editable_guitar_cadence_and_bound_pedals():
    song = piece.build_song()
    score = piece.build_score(song)
    assert score == piece.build_score(song)
    plan = lower_song_to_execution_plan(song)
    ir = realize_instrument_mechanics(compile_performance_score_to_render_ir(plan, score), plan)
    events = {t["id"]: t["events"] for t in score["tracks"]}
    assert set(events) == {"violin", "piano", "guitar", "bass", "drums"}
    assert score["render"]["piano_headroom_db"] == 12
    pedals = [e for e in events["piano"] if e["type"] == "sustain_pedal"]
    assert [e["start_beat"] for e in pedals] == list(range(0, 128, 4))
    assert all(e["points"][-1]["position"] == 0 for e in pedals)
    assert ir["violin_performance_reports"]["violin"]["playability"]["classification"] == "comfortable"
    guitar = ir["guitar_performance_report"]["tracks"]["guitar"]
    assert guitar["event_count"] == len(events["guitar"])
    assert [e["resolved"]["technique"] for e in guitar["left_hand_events"]] == ["pull_off"] * 3
    for start in (120, 124):
        positions = [e["instrument_performance"]["string"] for e in events["guitar"]
                     if start <= e["start_beat"] < start + 4]
        assert len(set(positions)) >= 4
    assert _timeline_size(ir, 24000, 60 / piece.BPM) == round(98.2 * 24000)
    _, midi, _ = midi_bytes(ir)
    assert midi["time_signature"] == [4, 4] and midi["quarter_note_bpm"] == 80
    assert midi["cc64_events"] >= 64 and midi["omitted_events"] == 0
    assert {t["track_id"]: t["note_events"] for t in midi["tracks"]} == {
        tid: sum(e["type"] in ("note", "drum") for e in part) for tid, part in events.items()
    }
