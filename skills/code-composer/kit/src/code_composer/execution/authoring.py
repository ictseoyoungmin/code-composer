"""New project scaffolding. Existing projects keep the presets they resolved to."""
from copy import deepcopy
from .lowering import lower_song_to_execution_plan
from .performance_score import PERFORMANCE_SCORE_FORMAT, performance_score_fingerprint
from .render_bridge import compile_performance_score_to_render_ir, realize_instrument_mechanics
from ..song_validation import validate_song_for_runtime


def prepare_project(song):
    """Produce versioned preset locks and an intentionally empty score for authoring."""
    validate_song_for_runtime(song)
    pinned = deepcopy(song)
    for instrument in pinned["instruments"]:
        if (instrument["family"] == "acoustic_guitar"
                and instrument.get("variant") in (None, "steel-string")
                and not instrument.get("render_lock", {}).get("preset")):
            instrument.setdefault("render_lock", {})["preset"] = "acoustic_guitar.steel_stateful_performance"
    plan = lower_song_to_execution_plan(pinned)
    locks = {item["id"]: item["resolution"] for item in plan["instruments"]}
    for instrument in pinned["instruments"]:
        selected = locks[instrument["id"]]
        instrument.setdefault("render_lock", {}).update(
            preset=selected["preset_id"], preset_version=selected["preset_version"])
    plan = lower_song_to_execution_plan(pinned)
    ids = [t["id"] for t in pinned["tracks"]]
    score = {
        "format": PERFORMANCE_SCORE_FORMAT,
        "source_song": deepcopy(plan["source_song"]),
        "meta": {"title": pinned["meta"]["title"]},
        "tracks": [{"id": tid, "events": []} for tid in ids],
        "render": {
            "sample_rate": 24000, "tail_seconds": 2.0, "piano_headroom_db": 12.0,
            "mix": {
                "tracks": [{"track": tid, "gain": 0.5, "pan": 0.0, "reverb_send": 0.0} for tid in ids],
                "music_bus_gain": 1.0, "room_return_gain": 0.25, "master_gain": 0.8,
            },
        },
    }
    return pinned, score


def check_score(song, score):
    """Run bridge, fingering, bow and action checks before scheduling audio."""
    plan = lower_song_to_execution_plan(song)
    ir = realize_instrument_mechanics(compile_performance_score_to_render_ir(plan, score), plan)
    return {
        "source_song_fingerprint": plan["source_song"]["fingerprint"],
        "performance_score_fingerprint": performance_score_fingerprint(score),
        "presets": {item["id"]: item["resolution"] for item in plan["instruments"]},
        "event_counts": {track["id"]: len(track["events"]) for track in ir["tracks"]},
        "violin_tracks": sorted(ir.get("violin_performance_reports", {})),
        "guitar_tracks": sorted(ir.get("guitar_performance_report", {}).get("tracks", {})),
        "valid": True,
    }
