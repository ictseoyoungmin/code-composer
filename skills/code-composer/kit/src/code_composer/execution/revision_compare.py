"""CR04 matched before/after revision rendering."""
from __future__ import annotations

import hashlib
import json
import math
import wave
from pathlib import Path

import numpy as np

from ..mix.automation import evaluate_lane
from .artistic_render import render_song_score_to_files
from .performance_revision import apply_revision_plan


REVISION_COMPARISON_FORMAT = "code-composer-revision-comparison/v1"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _first_route_change(score, revised, ids, samples_per_beat, frames):
    """Respect the ramp leading up to each automation point."""
    if not ids:
        return None
    routes = [{t["track"]: t for t in state["render"]["mix"]["tracks"]}
              for state in (score, revised)]
    for start in range(0, frames, 65536):
        end = min(start + 65536, frames)
        beats = np.arange(start, end, dtype=np.float64) / samples_per_beat
        changed = np.zeros(len(beats), dtype=bool)
        for tid in ids:
            for name in ("gain", "pan", "reverb_send"):
                values = []
                for mapping in routes:
                    route = mapping[tid]
                    points = route.get("automation", {}).get(name)
                    value = route[name]
                    if points:
                        lane = evaluate_lane({"points": points}, beats)
                        value = lane * value if name == "gain" else lane
                    values.append(value)
                changed |= values[0] != values[1]
        if np.any(changed):
            return start + int(np.argmax(changed))
    return None


def _write_excerpt(out, impact, render):
    """Copy aligned PCM directly from the matched renders with a bar of context."""
    first = impact["first_edited_event_sample"]
    if first is None:
        first = impact["first_mix_change_sample"]
    if first is None:
        return None
    transport = render["plan"]["transport"]
    bar = render["sr"] * 60 / transport["bpm"] * transport["meter"]["beats_per_bar"]
    start = max(0, math.floor(first / bar) - 1)
    last = impact["edited_events_end_sample"] or first + 1
    stop = math.ceil(last / bar) + 1
    begin = round(start * bar)
    end = min(round(stop * bar), *impact["timeline_frames"])
    if end <= begin:
        return None
    result = {"start_sample": begin, "end_sample_exclusive": end}
    for name in ("before", "after"):
        dest = out / f"{name}_excerpt.wav"
        with wave.open(str(out / f"{name}.wav"), "rb") as source, wave.open(str(dest), "wb") as target:
            target.setparams(source.getparams())
            source.setpos(begin)
            target.writeframes(source.readframes(end - begin))
        result[name] = {"wav": dest.name, "wav_sha256": _sha256(dest)}
    return result


def _change_window(score, revised, record, before, after):
    """Compute audible deltas independently of the symbolic revision record."""
    sr = int(before["sr"])
    samples_per_beat = sr * 60 / before["plan"]["transport"]["bpm"]
    changed = set(record["changed_event_ids"])
    touched = {t["id"] for state in (score, revised) for t in state["tracks"]
               if any(e["id"] in changed for e in t["events"])}
    starts = [max(0, int(float(e["start_beat"]) * samples_per_beat
                         + min(0, float(e.get("piano_attack_offset_ms", 0))) * sr / 1000))
              for state in (score, revised) for t in state["tracks"] for e in t["events"]
              if e["id"] in changed]
    a, b = before["audio"], after["audio"]
    ends = [math.ceil((e["start_beat"] + e.get("duration_beats", 0)) * samples_per_beat)
            for state in (score, revised) for t in state["tracks"] for e in t["events"]
            if e["id"] in changed]
    route_change = _first_route_change(score, revised, record["changed_mix_tracks"],
                                       samples_per_beat, min(len(a), len(b)))
    prefix = min(starts + [min(len(a), len(b))])
    if route_change is not None:
        prefix = min(prefix, route_change)
    first = last = first_pcm = None
    prefix_sq = prefix_abs = 0.0
    for offset in range(0, max(len(a), len(b)), 65536):
        x, y = a[offset:offset+65536], b[offset:offset+65536]
        if len(x) != len(y):
            n = max(len(x), len(y))
            x = np.pad(x, ((0, n-len(x)), (0, 0)))
            y = np.pad(y, ((0, n-len(y)), (0, 0)))
        delta = y - x
        indices = np.flatnonzero(np.any(delta != 0, axis=1))
        if len(indices):
            if first is None:
                first = offset + int(indices[0])
            last = offset + int(indices[-1])
        if first_pcm is None and len(indices):
            x_pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
            y_pcm = (np.clip(y, -1, 1) * 32767).astype(np.int16)
            changes = np.flatnonzero(np.any(x_pcm != y_pcm, axis=1))
            if len(changes):
                first_pcm = offset + int(changes[0])
        if offset < prefix:
            pre = delta[:prefix-offset]
            prefix_sq += float(np.sum(pre * pre))
            prefix_abs = max(prefix_abs, float(np.max(np.abs(pre))))
    left = before["resolved"].get("render_diagnostics", {})
    right = after["resolved"].get("render_diagnostics", {})
    tracks = {}
    for tid in sorted(left.keys() & right.keys()):
        x, y = left[tid], right[tid]
        tracks[tid] = {
            "score_events_changed": tid in touched,
            "dry_equal": x["dry_sha256"] == y["dry_sha256"],
            "renderer_changed": x["renderer"] != y["renderer"],
            "before": x, "after": y,
        }
    return {
        "first_changed_sample": first, "last_changed_sample": last,
        "first_changed_seconds": None if first is None else first / sr,
        "first_edited_event_sample": min(starts, default=None),
        "first_changed_pcm_sample": first_pcm,
        "edited_events_end_sample": max(ends, default=None),
        "change_after_event_end": None if not ends else last is not None and last >= max(ends),
        "first_mix_change_sample": route_change,
        "track_mix_changed": bool(record["changed_mix_tracks"]), "prefix_samples": prefix,
        "prefix_equal": (prefix_abs == 0) if prefix else None,
        "prefix_max_abs_error": prefix_abs,
        "prefix_rms_error": (prefix_sq / max(1, 2 * prefix)) ** .5,
        "timeline_frames": [len(a), len(b)],
        "tracks": tracks,
    }


def render_revision_comparison_to_dir(song: dict, score: dict, plan: dict, output_dir):
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    after_score, record = apply_revision_plan(score, plan)

    before_score_path = out / "before_score.json"
    after_score_path = out / "after_score.json"
    plan_path = out / "revision_plan.json"
    record_path = out / "revision_record.json"

    before_score_path.write_text(json.dumps(score, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    after_score_path.write_text(json.dumps(after_score, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    before = render_song_score_to_files(
        song, score, out / "before.wav",
        resolved_path=out / "before_resolved.json",
        analysis_path=out / "before_analysis.json",
    )
    after = render_song_score_to_files(
        song, after_score, out / "after.wav",
        resolved_path=out / "after_resolved.json",
        analysis_path=out / "after_analysis.json",
    )

    if int(before["sr"]) != int(after["sr"]):
        raise ValueError("matched A/B render sample rates differ")

    comparison = {
        "format": REVISION_COMPARISON_FORMAT,
        "source_song_fingerprint": record["source_song_fingerprint"],
        "source_score_fingerprint": record["source_score_fingerprint"],
        "revision_plan_fingerprint": record["revision_plan_fingerprint"],
        "after_score_fingerprint": record["after_score_fingerprint"],
        "same_sample_rate": int(before["sr"]) == int(after["sr"]),
        "impact": _change_window(score, after_score, record, before, after),
        "before": {
            "wav": "before.wav",
            "wav_sha256": _sha256(out / "before.wav"),
            "metrics": before["metrics"],
        },
        "after": {
            "wav": "after.wav",
            "wav_sha256": _sha256(out / "after.wav"),
            "metrics": after["metrics"],
        },
        "metric_deltas": {
            key: float(after["metrics"][key]) - float(before["metrics"][key])
            for key in sorted(set(before["metrics"]) & set(after["metrics"]))
            if isinstance(before["metrics"][key], (int, float))
            and isinstance(after["metrics"][key], (int, float))
        },
        "closure_policy": {
            "metrics_are_evidence_not_aesthetic_scores": True,
            "perceptual_listening_required": True,
        },
    }
    comparison["excerpt"] = _write_excerpt(out, comparison["impact"], before)
    (out / "revision_comparison.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "after_score": after_score,
        "revision_record": record,
        "comparison": comparison,
        "before_render": before,
        "after_render": after,
    }


__all__ = ["REVISION_COMPARISON_FORMAT", "render_revision_comparison_to_dir"]
