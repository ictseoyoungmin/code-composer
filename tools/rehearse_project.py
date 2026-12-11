"""Reopen, audition, revise and redeliver an existing Song/Score directory."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter
import wave

from code_composer.exchange.package import export_exchange_package, import_exchange_package
from code_composer.execution import apply_revision_plan, performance_score_fingerprint
from code_composer.execution.authoring import check_score
from code_composer.execution.preview import render_song_score_preview
from code_composer.export.delivery import export_external_delivery


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def bind(score):
    return {"format": score["format"], "fingerprint": performance_score_fingerprint(score)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compare_audio(before, after, until):
    with wave.open(str(before)) as a, wave.open(str(after)) as b:
        require(a.getparams() == b.getparams(), "Different audio formats or lengths")
        boundary = round(until * a.getframerate())
        require(0 < boundary < a.getnframes(), "Empty comparison region")
        for offset in range(0, boundary, 65536):
            length = min(boundary - offset, 65536)
            require(a.readframes(length) == b.readframes(length), "Unexpected change before the edit")
        require(a.readframes(a.getnframes()) != b.readframes(b.getnframes()), "Inaudible edit")
        return boundary


def rehearse(source, output, track, bar, factor):
    output.mkdir(parents=True, exist_ok=False)
    base = output / "base.ccx"
    work = output / "editor"
    original = output / "original"
    child = output / "revised.ccx"
    listener = output / "listener"
    song_path = source / "song.json"
    score_path = source / "performance_score.json"
    start = perf_counter()
    export_exchange_package(song_path, base, author="Composer", score=score_path, qa=True)
    import_exchange_package(base, work)
    import_exchange_package(base, original)
    song = read(work / "composition/song.json")
    score = read(work / "composition/performance_score.json")
    require(song == read(song_path) and score == read(score_path), "Originals did not survive import")
    beats = song["transport"]["meter"]["beats_per_bar"]
    bar_count = sum(section["bars"] for section in song["sections"])
    bar = bar if bar is not None else bar_count - 1
    require(1 < bar < bar_count, "Choose two complete bars after the first bar")
    begin = (bar - 1) * beats
    end = begin + 2 * beats
    plan = {
        "format": "code-composer-revision-plan/v1", "source_score": bind(score),
        "meta": {"id": "two-bar-edit", "summary": f"Rebalance {track} in bars {bar} and {bar + 1}"},
        "critique": {
            "observations": [f"Check {track} dynamics against the ensemble"],
            "preserve": ["Every other track", "The approved lead-in"],
            "acceptance": ["Change only the target velocities", "Preserve the PCM prefix"],
        },
        "ops": [{"op": "scale_velocity", "track": track, "start_beat": begin,
                 "end_beat": end, "factor": factor}],
    }
    after, record = apply_revision_plan(score, plan)
    require(record["changed_event_ids"] and not record["changed_mix_tracks"], "No velocity edit")
    check_score(song, after)
    write(output / "revision_plan.json", plan)
    write(output / "revised_score.json", after)
    write(output / "record.json", record)
    timings = {}
    tracks = [t["id"] for t in score["tracks"]]
    print("Verified source and planned edit", flush=True)

    def preview(version, name):
        req = {"format": "code-composer-preview-request/v1", "source_score": bind(version),
               "range": {"start_bar": max(1, bar - 2), "end_bar": bar + 1},
               "tracks": tracks, "sample_rate": score["render"]["sample_rate"]}
        t = perf_counter()
        result = render_song_score_preview(song, version, req, output / f"{name}.wav",
                                           output / "cache", report_path=output / f"{name}.json")
        timings[name] = round(perf_counter() - t, 3)
        print(name, timings[name], "seconds", flush=True)
        return result["report"]

    cold = preview(score, "before")
    warm = preview(score, "warm")
    edited = preview(after, "after")
    require(cold["wav_sha256"] == warm["wav_sha256"], "Cold and warm previews differ")
    require(warm["cache"]["hits"] == len(tracks), "Partial warm cache")
    misses = [t["track"] for t in edited["cache"]["tracks"] if not t["cache_hit"]]
    require(misses == [track], f"Unexpected invalidations: {misses}")
    export_exchange_package(work, child, author="Editor", score=output / "revised_score.json",
                            revision_record=output / "record.json", status="review", qa=True)
    import_exchange_package(child, listener)
    require(read(listener / "composition/performance_score.json") == after, "Revised score mismatch")
    for directory in (original, listener):
        qa = read(directory / "analysis/qa.json")
        require(qa["integrity"]["status"] == "PASS", "Integrity check failed")
    seconds = begin * 60 / song["transport"]["bpm"]
    wav = Path("audio/reference_mix.wav")
    equal_frames = compare_audio(original / wav, listener / wav, seconds)
    ir_path = Path("composition/resolved_ir.json")
    left = read(original / ir_path)["render_diagnostics"]
    resolved = read(listener / ir_path)
    right = resolved["render_diagnostics"]
    changed = [t for t in tracks if left[t]["dry_sha256"] != right[t]["dry_sha256"]]
    require(changed == [track], f"Unexpected dry audio changes: {changed}")
    manifest = export_external_delivery(resolved, output / "delivery", reference_wav=listener / wav)["manifest"]
    report = dict(track=track, bars=[bar, bar + 1], changed_event_ids=record["changed_event_ids"],
                  preview_seconds=timings, cached_after_edit=edited["cache"]["hits"],
                  unchanged_frames=equal_frames, unchanged_seconds=seconds, changed_dry_tracks=changed,
                  delivered_tracks=len(manifest["tracks"]), total_seconds=round(perf_counter()-start, 3))
    write(output / "rehearsal.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory with song.json and performance_score.json")
    parser.add_argument("output", type=Path, help="New directory for both projects, previews and delivery")
    parser.add_argument("--track", required=True)
    parser.add_argument("--bar", type=int, help="First of two edited bars, defaults to the penultimate bar")
    parser.add_argument("--factor", type=float, default=.75)
    args = parser.parse_args()
    print(json.dumps(rehearse(args.source, args.output, args.track, args.bar, args.factor), indent=2))
