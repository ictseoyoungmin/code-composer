"""Fast score, mechanics and MIDI checks for the full-length chamber performance."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from code_composer.execution import (
    compile_performance_score_to_render_ir, lower_song_to_execution_plan,
    realize_instrument_mechanics,
)
from code_composer.export.midi import midi_bytes
from code_composer.render import _timeline_size

SOURCE = Path(__file__).resolve().parents[1] / "tools/render_v120_chamber.py"
SPEC = spec_from_file_location("v120_chamber", SOURCE)
assert SPEC is not None and SPEC.loader is not None
piece = module_from_spec(SPEC)
SPEC.loader.exec_module(piece)


def test_chamber_score_preserves_two_independent_violin_parts_meter_and_pedal():
    song = piece.build_song()
    score = piece.build_score(song)
    plan = lower_song_to_execution_plan(song)
    ir = realize_instrument_mechanics(compile_performance_score_to_render_ir(plan, score), plan)
    reports = ir["violin_performance_reports"]
    assert set(reports) == {"first", "second"}
    for track in score["tracks"]:
        tid = track["id"]
        if tid in reports:
            assert reports[tid]["playability"]["classification"] == "comfortable"
            assert reports[tid]["event_count"] == len(track["events"])
    assert reports["first"]["events"] != reports["second"]["events"]
    assert piece.SUBSTITUTE in song["intent"]["notes"]
    sr = score["render"]["sample_rate"]
    assert _timeline_size(ir, sr, 60 / song["transport"]["bpm"]) == 98 * sr
    _, midi, _ = midi_bytes(ir)
    assert midi["time_signature"] == [6, 8]
    assert midi["quarter_note_bpm"] == 60
    assert midi["cc64_events"] >= 64 and midi["omitted_events"] == 0
    counts = {t["track_id"]: t["note_events"] for t in midi["tracks"]}
    assert counts == {t["id"]: sum(e["type"] == "note" for e in t["events"]) for t in score["tracks"]}
