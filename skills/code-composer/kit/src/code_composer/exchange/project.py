"""Editable Song + Performance Score payloads for exchange v2.

An exchange checkpoint may be a manual edit or attach an exact score revision
record. The checkpoint history exists in either case. Verification never renders
audio or rewrites the received project.
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import wave

from .. import __version__
from ..core.song import song_fingerprint
from ..execution import (
    QA_REPORT_FORMAT, QA_REQUEST_FORMAT, REVISION_RECORD_FORMAT,
    STEM_CACHE_RENDERER_EPOCH, build_qa_report, compile_performance_score_to_render_ir,
    execution_plan_fingerprint, lower_song_to_execution_plan,
    performance_score_fingerprint, qa_request_fingerprint, qa_target_fingerprint,
    realize_instrument_mechanics, render_song_score_to_files,
)

PROJECT_FORMAT = "code-composer-exchange/v2"
PROJECT_FILES = {
    "song": "composition/song.json",
    "performance_score": "composition/performance_score.json",
    "execution_plan": "composition/execution_plan.json",
    "render_pins": "provenance/render_pins.json",
    "revision_records": "provenance/revision_records.json",
}
QA_FILE = "analysis/qa.json"
_RECORDS_FORMAT = "code-composer-score-revisions/v1"


def _hash(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()


def _pins(plan, version, epoch):
    return {
        "format": "code-composer-render-pins/v1",
        "code_composer_version": version,
        "renderer_epoch": epoch,
        "instruments": [{
            "id": instrument["id"],
            "engine": instrument["engine"],
            "preset_id": instrument["resolution"]["preset_id"],
            "preset_version": instrument["resolution"]["preset_version"],
            "patch_sha256": _hash(instrument["patch"]),
        } for instrument in plan["instruments"]],
    }


def _qa_request(score_fp, settings=None):
    request = {
        "format": QA_REQUEST_FORMAT,
        "source_score": {
            "format": "code-composer-performance-score/v1",
            "fingerprint": score_fp,
        },
        "hard_policy": {
            "max_clipped_sample_ratio": 0,
            "require_exact_note_authority": True,
            "require_provenance": True,
            "require_mechanical_realization": True,
        },
        "evidence": {
            "focus": ["dynamics", "spectrum", "register", "phrase_continuity",
                      "repetition", "voice_leading", "tension_release", "masking"],
            "parameters": {"rms_window_ms": 250, "spectrum_fft_size": 4096,
                           "high_register_midi": 76, "close_register_semitones": 12},
        },
    }
    if settings is not None:
        for key in ("hard_policy", "evidence"):
            request[key] = settings[key]
    return request


def _check_revision(row, previous):
    record = row["record"]
    if record is None:
        return
    if not isinstance(record, dict) or record.get("format") != REVISION_RECORD_FORMAT:
        raise ValueError("invalid score revision record")
    if (record.get("after_score_fingerprint") != row["performance_score_fingerprint"]
            or record.get("source_song_fingerprint") != row["song_fingerprint"]
            or (previous and record.get("source_score_fingerprint") != previous["performance_score_fingerprint"])):
        raise ValueError("score revision record fingerprint mismatch")
    for key in ("source_score_fingerprint", "revision_plan_fingerprint"):
        value = record.get(key, "")
        if not isinstance(value, str) or len(value) != 64 or set(value) - set("0123456789abcdef"):
            raise ValueError(f"invalid score revision record {key}")
    if record.get("no_op", False) != (record["source_score_fingerprint"] == record["after_score_fingerprint"]):
        raise ValueError("inconsistent no-op revision record")
    if not record.get("revision_id") or not isinstance(record.get("operations"), list):
        raise ValueError("incomplete score revision record")


def render_project(song, score, wav_path, *, parent, revision_record, qa, upgrade_renderer):
    song_fp = song_fingerprint(song)
    score_fp = performance_score_fingerprint(score)
    if song_fp != score["source_song"]["fingerprint"]:
        raise ValueError("Performance Score source Song fingerprint mismatch")
    rows = [] if parent is None else list(parent["revision_records"]["revisions"])
    row = {"song_fingerprint": song_fp, "performance_score_fingerprint": score_fp,
           "record": revision_record}
    _check_revision(row, rows[-1] if rows else None)
    if (revision_record is not None and not revision_record.get("no_op")
            and score["meta"].get("revision") != revision_record["revision_id"]):
        raise ValueError("score revision ID mismatch")
    if parent and not upgrade_renderer:
        previous_pins = parent["render_pins"]
        if (previous_pins["code_composer_version"] != __version__
                or previous_pins["renderer_epoch"] != STEM_CACHE_RENDERER_EPOCH):
            raise ValueError("renderer changed since checkpoint. Use --upgrade-renderer to re-render")
    result = render_song_score_to_files(song, score, wav_path)
    pins = _pins(result["plan"], __version__, STEM_CACHE_RENDERER_EPOCH)
    if (parent and not upgrade_renderer and rows[-1]["song_fingerprint"] == song_fp
            and pins != parent["render_pins"]):
        raise ValueError("preset pins changed. Use --upgrade-renderer to re-render")
    project = {
        "song": song,
        "performance_score": score,
        "execution_plan": result["plan"],
        "render_pins": pins,
        "revision_records": {"format": _RECORDS_FORMAT, "revisions": rows + [row]},
    }
    # A checked project carries its QA settings forward, never a stale report.
    if qa or (parent and "qa" in parent):
        settings = parent["qa"]["request"] if parent and "qa" in parent else None
        request = _qa_request(score_fp, settings)
        project["qa"] = build_qa_report(score, request, result, wav_path)
        if project["qa"]["integrity"]["status"] != "PASS":
            raise ValueError(f"project QA failed: {project['qa']['integrity']['failed_checks']}")
    return result, project


def validate_project(project, manifest, history, music_ir, resolved_ir, wav):
    song = project["song"]
    score = project["performance_score"]
    plan = project["execution_plan"]
    pins = project["render_pins"]
    provenance = {
        "song_fingerprint": song_fingerprint(song),
        "performance_score_fingerprint": performance_score_fingerprint(score),
        "execution_plan_fingerprint": execution_plan_fingerprint(plan),
    }
    if (score["source_song"]["fingerprint"] != provenance["song_fingerprint"]
            or plan["source_song"] != score["source_song"]
            or any(ir["meta"].get("composer_provenance") != provenance for ir in (music_ir, resolved_ir))
            or manifest.get("fingerprints") != provenance):
        raise ValueError("authored project fingerprint mismatch")
    version = manifest["code_composer_version"]
    epoch = pins["renderer_epoch"]
    if not isinstance(version, str) or not version or not isinstance(epoch, str) or not epoch:
        raise ValueError("missing renderer version or epoch")
    if pins != _pins(plan, version, epoch):
        raise ValueError("renderer or preset pin mismatch")
    # Compare to installed defaults only when the recorded renderer matches.
    # A later engine must still be able to open the original reference audio.
    if version == __version__ and epoch == STEM_CACHE_RENDERER_EPOCH:
        if execution_plan_fingerprint(lower_song_to_execution_plan(song)) != provenance["execution_plan_fingerprint"]:
            raise ValueError("pinned Execution Plan does not match Song")
        expected = realize_instrument_mechanics(compile_performance_score_to_render_ir(plan, score), plan)
        if _hash(expected) != _hash(music_ir):
            raise ValueError("Music IR does not match authored project")
    if any(resolved_ir.get(k) != v for k, v in music_ir.items()):
        raise ValueError("resolved IR does not match Music IR")
    try:
        with wave.open(BytesIO(wav), "rb") as stream:
            if (stream.getnchannels() != 2 or stream.getsampwidth() != 2 or stream.getnframes() < 1
                    or stream.getframerate() != score["render"]["sample_rate"]):
                raise ValueError("invalid project reference audio")
            stream.setpos(stream.getnframes() - 1)
            if len(stream.readframes(1)) != 4:
                raise ValueError("truncated project reference audio")
    except (wave.Error, EOFError) as exc:
        raise ValueError("invalid project reference WAV") from exc

    records = project["revision_records"]
    rows = records["revisions"]
    if records["format"] != _RECORDS_FORMAT or not isinstance(rows, list) or len(rows) != len(history):
        raise ValueError("invalid score revision history")
    previous = None
    for entry, row in zip(history, rows):
        if _hash(row) != entry["state_hashes"].get("score_revision_sha256"):
            raise ValueError("score revision history does not match checkpoint")
        _check_revision(row, previous)
        previous = row
    if any(rows[-1][k] != provenance[k] for k in ("song_fingerprint", "performance_score_fingerprint")):
        raise ValueError("score revision head fingerprint mismatch")
    last_record = rows[-1]["record"]
    if last_record and not last_record.get("no_op") and score["meta"].get("revision") != last_record["revision_id"]:
        raise ValueError("score revision ID mismatch")
    if "qa" in project:
        report = project["qa"]
        settings = report["request"]
        request = _qa_request(provenance["performance_score_fingerprint"], settings)
        if (report["format"] != QA_REPORT_FORMAT
                or report["source"] != {**provenance, "wav_sha256": sha256(wav).hexdigest()}
                or settings["fingerprint"] != qa_request_fingerprint(request)
                or settings["target_fingerprint"] != qa_target_fingerprint(request)
                or report["musical_evidence_fingerprint"] != _hash(report["musical_evidence"])
                or report["integrity"]["status"] != "PASS"):
            raise ValueError("invalid or stale project QA report")
