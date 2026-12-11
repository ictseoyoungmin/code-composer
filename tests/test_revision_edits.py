"""Score revision coverage for event, performance, phrase and mix edits."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from code_composer.execution import (
    PerformanceRevisionError, apply_revision_plan, performance_score_fingerprint,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "skills/code-composer/kit/schemas"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _score():
    return _read(ROOT / "examples/cr03/lantern_current/performance_score.json")


def _plan(score, ops):
    return {
        "format": "code-composer-revision-plan/v1",
        "source_score": {"format": score["format"], "fingerprint": performance_score_fingerprint(score)},
        "meta": {"id": "test-edit", "summary": "Exercise targeted edits"},
        "critique": {
            "observations": ["Edit a selection"],
            "preserve": ["All other events"],
            "acceptance": ["Exact edit scope"],
        },
        "ops": ops,
    }


def _op(op, event_id=None, *, track="piano-foundation", **kw):
    if event_id is not None:
        kw["event_id"] = event_id
    return dict(op=op, track=track, **kw)


def _revise(*ops, score=None):
    score = score or _score()
    plan = _plan(score, list(ops))
    frozen = deepcopy((score, plan))
    Draft202012Validator(_read(SCHEMAS / "revision_plan.schema.json")).validate(plan)
    out, record = apply_revision_plan(score, plan)
    assert (score, plan) == frozen
    Draft202012Validator(_read(SCHEMAS / "revision_record.schema.json")).validate(record)
    assert record["after_score_fingerprint"] == performance_score_fingerprint(out)
    assert (out, record) == apply_revision_plan(score, plan)
    return out, record


def _events(score):
    return {e["id"]: e for t in score["tracks"] for e in t["events"]}


def test_id_edits_move_by_absolute_time_and_sort_without_touching_other_events():
    note = "p-b1-u1"
    out, record = _revise(
        _op("move_event", note, start_beat=2.1),
        _op("set_duration", note, duration_beats=0.3),
        _op("set_pitch", note, midi=65),
        _op("set_velocity", note, velocity=0.5),
        _op("set_articulation", "v01", track="violin-line", articulation="staccato"),
        _op("set_expression", "v01", track="violin-line", expression={"vibrato_depth_cents": 8}),
    )
    events = _events(out)
    assert list(events).index(note) > list(events).index("p-b1-u2")
    assert events[note] == {"id": note, "type": "note", "midi": 65, "velocity": 0.5,
                            "duration_beats": 0.3, "start_beat": 2.1}
    assert events["v01"]["articulation"] == "staccato"
    assert events["v01"]["expression"] == {"vibrato_depth_cents": 8}
    assert record["changed_event_ids"] == [note, "v01"]
    assert record["changed_mix_tracks"] == []
    for eid, original in _events(_score()).items():
        if eid not in record["changed_event_ids"]:
            assert events[eid] == original


def test_no_op_and_cancelling_edits_leave_metadata_and_fingerprints_unchanged():
    score = _score()
    out, record = _revise(
        _op("scale_velocity", factor=1, start_beat=0, end_beat=3),
        _op("set_track_mix_gain", gain=0.5),
        _op("set_pitch", "p-b1-u1", midi=65),
        _op("set_pitch", "p-b1-u1", midi=64),
        score=score,
    )
    assert out == score
    assert record["no_op"] and record["no_op_indices"] == [0, 1]
    assert record["changed_event_ids"] == record["changed_mix_tracks"] == []
    assert record["source_score_fingerprint"] == record["after_score_fingerprint"]
    assert record["operations"][0]["changes"] == []
    assert record["operations"][2]["changes"][0]["after"] == 65


def test_mixed_ops_report_only_net_changes_and_preserve_intermediate_values():
    new = dict(_events(_score())["p-b1-u1"], id="added")
    out, record = _revise(
        _op("insert_event", event=new),
        _op("set_pitch", "added", midi=67),
        _op("remove_event", "p-b1-u2"),
        _op("replace_phrase", event_ids=["p-b2-u2", "p-b2-u3"], events=[dict(new, id="reply")]),
        _op("set_track_mix_pan", pan=0.4),
        _op("set_track_mix_pan", pan=-0.1),
        _op("set_pitch", "added", midi=67),
    )
    assert not record["no_op"] and record["no_op_indices"] == [6]
    assert record["changed_mix_tracks"] == []
    assert record["changed_event_ids"] == ["added", "p-b1-u2", "p-b2-u2", "p-b2-u3", "reply"]
    assert record["operations"][0]["changes"][0]["after"] == new
    assert _events(out)["added"]["midi"] == 67


def test_copy_phrase_transforms_notes_and_pedal_at_one_anchor():
    points = [{"offset_beats": 0, "position": 0.4}, {"offset_beats": 3, "position": 0}]
    ids = {"pedal-b1": "pedal-copy", "p-b1-u1": "upper", "p-b1-u2": "middle"}
    out, record = _revise(
        _op("set_pedal_curve", "pedal-b1", points=points),
        _op("remove_event", "pedal-b3"),
        _op("copy_phrase", event_ids=list(ids), id_map=ids, offset_beats=6,
            time_scale=0.5, velocity_factor=0.5, transpose_semitones=2),
    )
    events = _events(out)
    assert events["upper"]["start_beat"] == 6.25
    assert events["middle"]["start_beat"] == 6.75
    assert events["upper"]["midi"] == 66
    assert events["upper"]["velocity"] == pytest.approx(0.155)
    assert events["pedal-copy"]["points"][-1]["offset_beats"] == 1.5
    assert events["pedal-copy"]["duration_beats"] == 1.5
    assert events["pedal-b1"]["points"] == points
    assert record["changed_event_ids"] == sorted([*ids.values(), "pedal-b1", "pedal-b3"])


def test_copy_to_another_track_and_mix_edits_are_independent():
    out, record = _revise(
        _op("copy_phrase", event_ids=["p-b1-u1"], id_map={"p-b1-u1": "answer"},
            offset_beats=1, target_track="violin-line"),
        _op("set_track_mix_pan", pan=-0.6),
        _op("set_track_mix_reverb_send", reverb_send=0.4),
        _op("set_mix_automation", parameter="gain", points=[{"beat": 1, "value": 1}]),
        _op("set_mix_automation", parameter="pan", points=[{"beat": 1, "value": -1},
                                                           {"beat": 2, "value": 1, "curve": "smooth"}]),
        _op("set_mix_automation", parameter="gain", points=[]),
    )
    assert out["tracks"][1]["events"][0]["id"] == "answer"
    assert record["changed_event_ids"] == ["answer"]
    assert record["changed_mix_tracks"] == ["piano-foundation"]
    route = out["render"]["mix"]["tracks"][0]
    assert (route["pan"], route["reverb_send"]) == (-0.6, 0.4)
    assert list(route["automation"]) == ["pan"]
    cleared, _ = _revise(_op("set_mix_automation", parameter="pan", points=[]), score=out)
    assert "automation" not in cleared["render"]["mix"]["tracks"][0]


def test_strum_edit_and_gesture_copy_survive_real_instrument_realization():
    from test_ag06_guitar_strum import _chord, _realized, _score as guitar_score, _stroke
    notes = _chord("C", muted_strings=(5,))
    ids = {e["id"]: "repeat-" + e["id"] for e in notes}
    _, score = guitar_score(notes)
    gesture = dict(stroke_id="up", direction="up", from_string=1, to_string=5, traversal_ms=60)
    out, _ = _revise(
        _op("set_strum_gesture", track="g", event_ids=list(ids), strum=gesture),
        _op("copy_phrase", track="g", event_ids=list(ids), id_map=ids, offset_beats=2,
            gesture_id_map={"up": "again"}),
        score=score,
    )
    realized = _realized(out["tracks"][0]["events"])
    for stroke in ("up", "again"):
        assert _stroke(realized, stroke)["direction"] == "up"
        assert _stroke(realized, stroke)["muted_strings"] == [5]


def test_related_pitch_and_fingering_can_be_edited_in_either_order():
    from test_ag06_guitar_strum import _chord, _score as guitar_score
    _, score = guitar_score(_chord("C"))
    finger = _op("set_fingering", "s1_0", track="g", string=5, fret=4)
    pitch = _op("set_pitch", "s1_0", track="g", midi=49)
    first, _ = _revise(finger, pitch, score=score)
    second, _ = _revise(pitch, finger, score=score)
    assert first == second
    assert _events(first)["s1_0"]["instrument_performance"]["right_hand"]["method"] == "pick"
    with pytest.raises(PerformanceRevisionError, match="conflicts"):
        apply_revision_plan(score, _plan(score, [finger]))


@pytest.mark.parametrize("op", [
    _op("set_pitch", "pedal-b1", midi=60),
    _op("move_event", "missing", start_beat=4),
    _op("set_duration", "pedal-b1", duration_beats=1),
    _op("set_velocity", "p-b1-u1", velocity=1.1),
    _op("insert_event", event=_events(_score())["v01"]),
    _op("copy_phrase", event_ids=["p-b1-u1"], id_map={"wrong": "new"}, offset_beats=2),
    _op("copy_phrase", event_ids=["p-b1-u1"], id_map={"p-b1-u1": "new"}, offset_beats=-2),
    _op("set_mix_automation", parameter="pan", points=[{"beat": 1, "value": 2}]),
    _op("set_mix_automation", parameter="gain", points=[{"beat": 1, "value": 1}]*2),
    _op("set_track_mix_reverb_send", reverb_send=0.2, extra=True),
])
def test_invalid_edits_never_change_input(op):
    score = _score()
    plan = _plan(score, [_op("set_track_mix_pan", pan=0.1), op])
    with pytest.raises(PerformanceRevisionError):
        apply_revision_plan(score, plan)
    assert score == _score()


def test_embedded_event_types_match_performance_schema():
    plan = _read(SCHEMAS / "revision_plan.schema.json")["$defs"]
    score = _read(SCHEMAS / "performance_score.schema.json")["$defs"]
    for key in plan.keys() & score.keys():
        assert plan[key] == score[key]


def test_edits_cannot_split_shared_guitar_gestures_or_reuse_their_ids():
    from test_ag06_guitar_strum import _chord, _score as guitar_score
    notes = _chord("C")
    _, score = guitar_score(notes)
    ids = [e["id"] for e in notes]
    for selection, new_id in ((ids[:2], "again"), (ids, "s1")):
        op = _op("copy_phrase", track="g", event_ids=selection, offset_beats=2,
                 id_map={eid: "new-" + eid for eid in selection}, gesture_id_map={"s1": new_id})
        with pytest.raises(PerformanceRevisionError, match="gesture"):
            apply_revision_plan(score, _plan(score, [op]))
    op = _op("set_strum_gesture", track="g", event_ids=ids[:2],
             strum=dict(stroke_id="up", direction="up", from_string=1, to_string=5))
    with pytest.raises(PerformanceRevisionError, match="select all notes"):
        apply_revision_plan(score, _plan(score, [op]))


def test_mutating_revised_expression_does_not_rewrite_history():
    out, record = _revise(_op("set_expression", "v01", track="violin-line",
                              expression={"vibrato_depth_cents": 8}))
    _events(out)["v01"]["expression"]["vibrato_depth_cents"] = 16
    assert record["operations"][0]["changes"][0]["after"] == {"vibrato_depth_cents": 8}
