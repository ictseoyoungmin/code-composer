"""Fast symbolic coverage for the long render in tools/render_v120_band.py."""
from pathlib import Path
import runpy

from code_composer.execution import (
    compile_performance_score_to_render_ir, lower_song_to_execution_plan,
    realize_instrument_mechanics,
)
from code_composer.export.midi import midi_bytes


def test_band_has_a_solo_break_whole_ensemble_and_explicit_mix_curves():
    builders = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/render_v120_band.py"))
    song = builders["build_song"]()
    score = builders["build_score"](song)
    plan = lower_song_to_execution_plan(song)
    ir = realize_instrument_mechanics(compile_performance_score_to_render_ir(plan, score), plan)
    beats = sum(s["duration_beats"] for s in plan["sections"])
    assert 90 <= beats * 60 / ir["transport"]["bpm"] <= 100
    assert {lane["target"] for lane in ir["automation"]} == {
        "track.piano.gain", "track.piano.reverb_send", "track.steel.pan", "track.pad.gain",
    }
    active = {(event["section_id"], track["id"]) for track in ir["tracks"]
              for event in track["events"] if "midi" in event or "drum" in event}
    assert active == {(part["section"], part["track"]) for part in song["parts"]}
    assert {tid for sid, tid in active if sid == "break"} == {"piano"}
    for section in ("refrain", "return"):
        assert {tid for sid, tid in active if sid == section} == {"piano", "steel", "bass", "kit", "pad"}
    _, manifest, _ = midi_bytes(ir, resolve=False)
    assert manifest["cc64_events"] > 0
    assert manifest["omitted_events"] == 2
    assert sum(t["note_events"] + t["sustain_curves"] + t["omitted_events"] for t in manifest["tracks"]) == sum(
        len(t["events"]) for t in score["tracks"]
    )
