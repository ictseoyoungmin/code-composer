from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
from tempfile import TemporaryDirectory
from typing import Any
import wave

import numpy as np

from ..audio.dsp import apply_pan
from ..mix.automation import compile_automation
from ..render import _render_dry_track, _timeline_size
from .midi import DEFAULT_PPQ, export_midi


DELIVERY_FORMAT = "code-composer-external-delivery/v1"
DEFAULT_STEM_FORMAT = "float32"


class DeliveryExportError(ValueError):
    pass


def _safe_name(value: str, fallback: str) -> str:
    value = str(value).strip().lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    value = value.strip("_")
    return value or fallback


def _sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stem_header(frames: int, sr: int) -> bytes:
    # Stereo IEEE float with a FACT chunk for DAW compatibility.
    size = frames * 8
    return (
        b"RIFF" + struct.pack("<I", 48 + size) + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 3, 2, sr, sr * 8, 8, 32)
        + b"fact" + struct.pack("<II", 4, frames) + b"data" + struct.pack("<I", size)
    )


def _write_float32_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    """Write deterministic stereo IEEE-float WAV.

    32-bit float is deliberate for delivery stems: it preserves headroom and
    avoids silently clipping isolated sources that may exceed full-scale before
    the shared Code Composer bus/master chain is applied.
    """
    x = np.asarray(audio, dtype="<f4")
    if x.ndim != 2 or x.shape[1] != 2:
        raise DeliveryExportError("delivery stems must be stereo arrays")
    if sr <= 0:
        raise DeliveryExportError("sample rate must be positive")
    if not np.all(np.isfinite(x)):
        raise DeliveryExportError("delivery stem contains non-finite samples")

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        stream.write(_stem_header(len(x), sr))
        stream.write(np.ascontiguousarray(x))


def _automation_lane(automation: dict[str, dict[str, Any]], target: str):
    for lane in automation.values():
        if lane.get("target") == target:
            return lane.get("values")
    return None


def _track_delivery_buffer(
    resolved_ir: dict[str, Any],
    track: dict[str, Any],
    *,
    n: int,
    sr: int,
    beat_s: float,
    automation: dict[str, dict[str, Any]],
) -> tuple[np.ndarray, str]:
    graph = resolved_ir.get("mix", {}).get("graph")
    graph_mode = bool(graph)
    buf = _render_dry_track(resolved_ir, track, n, sr, beat_s, graph_mode=graph_mode)

    if not graph_mode:
        # _render_dry_track already includes legacy track gain/pan and legacy
        # track insert effects. Only the shared master limiter is omitted.
        return buf, "post_legacy_track_fx_pre_master"

    tid = str(track["id"])
    route = graph["tracks"][tid]
    sig = buf * float(route.get("gain", 1.0))
    auto = _automation_lane(automation, f"track.{tid}.gain")
    if auto is not None:
        sig = sig * np.asarray(auto, dtype=np.float64)[:, None]
    pan = _automation_lane(automation, f"track.{tid}.pan")
    sig = apply_pan(sig, route.get("pan", 0.0) if pan is None else pan)
    # Shared sends, bus processing, sidechains and master FX are intentionally
    # not printed into track stems. Those interactions are non-additive and
    # remain represented by reference_mix.wav + resolved_ir.json.
    return sig, "post_track_route_pre_bus_pre_master"


def export_track_stems(
    resolved_ir: dict[str, Any],
    out_dir: str | Path,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sr = int(resolved_ir.get("meta", {}).get("sample_rate", 44100))
    bpm = float(resolved_ir["transport"]["bpm"])
    if bpm <= 0:
        raise DeliveryExportError("transport.bpm must be > 0")
    beat_s = 60.0 / bpm
    n = _timeline_size(resolved_ir, sr, beat_s)
    graph = resolved_ir.get("mix", {}).get("graph")
    automation = compile_automation(resolved_ir, n, sr) if graph else {}

    tracks: list[dict[str, Any]] = []
    used_names: set[str] = set()
    for index, track in enumerate(resolved_ir.get("tracks", []), start=1):
        tid = str(track.get("id", f"track_{index}"))
        base = _safe_name(tid, f"track_{index}")
        name = f"{index:02d}_{base}"
        if name in used_names:
            name = f"{name}_{index}"
        used_names.add(name)
        path = out_dir / f"{name}.wav"
        sig, policy = _track_delivery_buffer(
            resolved_ir, track, n=n, sr=sr, beat_s=beat_s, automation=automation
        )
        _write_float32_wav(path, sig, sr)
        peak = float(np.max(np.abs(sig))) if len(sig) else 0.0
        rms = float(np.sqrt(np.mean(sig ** 2))) if len(sig) else 0.0
        tracks.append({
            "track_id": tid,
            "file": path.name,
            "sample_rate": sr,
            "channels": 2,
            "sample_format": DEFAULT_STEM_FORMAT,
            "frames": int(n),
            "duration_seconds": float(n / sr),
            "peak_float": peak,
            "rms_float": rms,
            "sha256": _sha256(path),
            "processing_policy": policy,
        })

    return {
        "directory": str(out_dir),
        "sample_rate": sr,
        "sample_format": DEFAULT_STEM_FORMAT,
        "timeline_frames": int(n),
        "timeline_seconds": float(n / sr),
        "tracks": tracks,
    }


def _single_track_ir(resolved_ir: dict[str, Any], track: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(resolved_ir)
    out["tracks"] = [deepcopy(track)]
    # MIDI export does not execute the mix graph. Remove it so this filtered IR
    # remains a truthful one-track delivery view rather than a partial graph.
    if isinstance(out.get("mix"), dict):
        out["mix"].pop("graph", None)
    return out


def export_per_track_midi(
    resolved_ir: dict[str, Any],
    out_dir: str | Path,
    *,
    ppq: int = DEFAULT_PPQ,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tracks: list[dict[str, Any]] = []
    for index, track in enumerate(resolved_ir.get("tracks", []), start=1):
        tid = str(track.get("id", f"track_{index}"))
        name = f"{index:02d}_{_safe_name(tid, f'track_{index}')}.mid"
        path = out_dir / name
        result = export_midi(_single_track_ir(resolved_ir, track), path, ppq=ppq, resolve=False)
        info = result["manifest"]["tracks"][0]
        tracks.append({
            "track_id": tid,
            "file": name,
            "sha256": result["manifest"]["midi_sha256"],
            "bytes": result["manifest"]["midi_bytes"],
            "midi_channel": info["channel"],
            "percussion_channel": info["percussion_channel"],
            "note_events": info["note_events"],
            "cc64_events": info["cc64_events"],
            "omitted_events": info["omitted_events"],
            "omissions": info["omissions"],
        })
    return {"directory": str(out_dir), "ppq": ppq, "tracks": tracks}


def _delivery_notes(manifest: dict[str, Any]) -> str:
    midi = manifest["midi"]
    lines = [
        "Code Composer External Delivery",
        "===============================",
        "",
        f"Title: {manifest['title']}",
        f"Tempo: {manifest['transport']['bpm']} denominator beats/minute ({midi['quarter_note_bpm']:g} MIDI quarter notes/minute)",
        f"Time signature: {manifest['midi']['time_signature'][0]}/{manifest['midi']['time_signature'][1]}",
        "",
        "Import guidance",
        "---------------",
        "1. Use reference_mix.wav as the authoritative sound/mix reference.",
        "2. Import the full-song MIDI for arrangement/structure or midi/*.mid for isolated tracks.",
        "3. stems/*.wav are time-aligned 32-bit float stereo sources from bar/beat zero.",
        "4. Graph-mode stems include track gain and pan automation. Shared sends, buses, sidechains and master FX remain in the reference.",
        "5. Recreate shared mix interactions using resolved_ir.json and the reference mix; stems are intentionally not claimed to sum exactly to the mastered reference.",
        "6. MIDI program changes are omitted because Code Composer timbre cannot be represented faithfully by General MIDI patches.",
        "",
        "Canonical limitations",
        "---------------------",
        "- Current canonical IR has one global BPM rather than a tempo map.",
        "- MIDI uses the authored meter. Legacy IR without beat_unit defaults to quarter notes.",
        f"- Explicit sustain curves map to 7-bit CC64 ({midi['cc64_events']} messages). Other CC lanes and pitch bends are omitted.",
        f"- {midi['omitted_events']} actions or controls have no faithful MIDI mapping. See the audio and resolved IR for these events.",
        "",
    ]
    for track in midi["tracks"]:
        for item in track["omissions"]:
            lines.append(f"  {track['track_id']}: {item['count']} x {item['name']} ({item['event_type']})")
    return "\n".join(lines)


def _variable_files(manifest: dict) -> dict[Path, str]:
    """Only recognize generated filenames, even when reading an old manifest."""
    full = manifest["files"]["full_midi"]
    if (not isinstance(full, str) or not full.endswith(".mid") or Path(full).name != full
            or "\\" in full or ":" in full or full != manifest["midi"]["midi_path"]):
        raise DeliveryExportError("invalid full MIDI filename")
    files = {Path(full): manifest["hashes"]["full_midi_sha256"]}
    for index, track in enumerate(manifest["tracks"], 1):
        name = f"{index:02d}_{_safe_name(track['track_id'], f'track_{index}')}"
        for key, directory, suffix in (("midi", "midi", ".mid"), ("stem", "stems", ".wav")):
            item = track[key]
            if item["file"] != name + suffix or item["track_id"] != track["track_id"]:
                raise DeliveryExportError("invalid per-track delivery filename or track assignment")
            files[Path(directory) / item["file"]] = item["sha256"]
    return files


def _verify_staged_delivery(stage: Path, manifest: dict) -> None:
    files = _variable_files(manifest)
    for field in ("reference_mix", "resolved_ir", "delivery_notes"):
        files[Path(manifest["files"][field])] = manifest["hashes"][field + "_sha256"]
    actual = {path.relative_to(stage) for path in stage.rglob("*") if path.is_file()}
    if actual != set(files) | {Path("manifest.json")}:
        raise DeliveryExportError("staged delivery file set does not match manifest")
    if (stage / "manifest.json").read_text(encoding="utf-8") != json.dumps(manifest, ensure_ascii=False, indent=2) + "\n":
        raise DeliveryExportError("staged delivery manifest mismatch")
    if manifest["midi"]["midi_sha256"] != manifest["hashes"]["full_midi_sha256"]:
        raise DeliveryExportError("full MIDI hash mismatch")
    for rel, expected in files.items():
        if _sha256(stage / rel) != expected:
            raise DeliveryExportError(f"staged delivery hash mismatch: {rel}")

    sr = manifest["stems"]["sample_rate"]
    frames = manifest["stems"]["timeline_frames"]
    try:
        with wave.open(str(stage / "reference_mix.wav"), "rb") as wav:
            if wav.getframerate() != sr or wav.getnchannels() != 2 or wav.getnframes() != frames:
                raise DeliveryExportError("reference WAV does not match the stereo stem timeline")
            wav.setpos(frames - 1)
            if len(wav.readframes(1)) != 2 * wav.getsampwidth():
                raise DeliveryExportError("truncated reference WAV")
    except (wave.Error, EOFError) as exc:
        raise DeliveryExportError("invalid reference WAV") from exc
    header = _stem_header(frames, sr)
    for track in manifest["tracks"]:
        stem = track["stem"]
        path = stage / "stems" / stem["file"]
        with path.open("rb") as stream:
            if (stem["frames"] != frames or stem["sample_rate"] != sr
                    or stream.read(len(header)) != header or path.stat().st_size != len(header) + frames * 8):
                raise DeliveryExportError(f"invalid or misaligned delivery stem: {path.name}")


def _obsolete_files(out_dir: Path, targets: set[Path]) -> set[Path]:
    old = out_dir / "manifest.json"
    if old.is_symlink() or not old.is_file():
        return set()
    try:
        manifest = json.loads(old.read_bytes())
        previous = _variable_files(manifest) if manifest["format"] == DELIVERY_FORMAT else {}
    except (KeyError, TypeError, ValueError):
        # No trustworthy inventory. Leave unlisted paths alone.
        return set()
    obsolete = set()
    for rel in previous.keys() - targets:
        path = out_dir / rel
        if (not path.parent.is_symlink() and not path.is_symlink()
                and path.is_file() and _sha256(path) == previous[rel]):
            obsolete.add(rel)
    return obsolete


def _publish_delivery(stage: Path, out_dir: Path) -> None:
    if not out_dir.exists():
        stage.replace(out_dir)
        return

    # Refresh only generated paths in a reused directory. Keep unrelated
    # files intact and roll back replacements if publishing fails.
    backup = stage.parent / "previous"
    targets = {p.relative_to(stage) for p in stage.rglob("*") if p.is_file()}
    obsolete = _obsolete_files(out_dir, targets)
    published = []
    saved = []
    created_dirs = []
    try:
        for rel in sorted(targets | obsolete, key=lambda p: (p.name == "manifest.json", p)):
            target = out_dir / rel
            if target.parent.is_symlink() or target.is_symlink() or (target.exists() and not target.is_file()):
                raise DeliveryExportError(f"invalid delivery target: {target}")
            if not target.parent.exists():
                target.parent.mkdir()
                created_dirs.append(target.parent)
            if target.exists():
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                target.replace(backup / rel)
                saved.append(rel)
            if rel in targets:
                (stage / rel).replace(target)
                published.append(rel)
    except BaseException:
        for rel in reversed(published):
            (out_dir / rel).unlink()
        for rel in saved:
            (backup / rel).replace(out_dir / rel)
        for directory in created_dirs:
            directory.rmdir()
        raise


def export_external_delivery(
    resolved_ir: dict[str, Any],
    out_dir: str | Path,
    *,
    reference_wav: str | Path,
    ppq: int = DEFAULT_PPQ,
    stem: str | None = None,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    if stem and (Path(stem).name != stem or "\\" in stem or ":" in stem):
        raise DeliveryExportError("stem must be a filename without a directory")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out_dir.parent, prefix=".delivery-") as tmp:
        stage = Path(tmp) / "bundle"
        manifest = _build_delivery(resolved_ir, stage, reference_wav, ppq, stem)
        _verify_staged_delivery(stage, manifest)
        _publish_delivery(stage, out_dir)
    return {
        "manifest": manifest,
        "manifest_path": str(out_dir / "manifest.json"),
        "full_midi_path": str(out_dir / manifest["files"]["full_midi"]),
        "reference_mix_path": str(out_dir / "reference_mix.wav"),
        "resolved_ir_path": str(out_dir / "resolved_ir.json"),
    }


def _build_delivery(resolved_ir, out_dir: Path, reference_wav, ppq, stem) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    title = str(resolved_ir.get("meta", {}).get("title", "Code Composer Song"))
    stem = stem or _safe_name(title, "code_composer_song")

    reference_src = Path(reference_wav)
    if not reference_src.is_file():
        raise DeliveryExportError(f"reference WAV does not exist: {reference_src}")
    reference_dst = out_dir / "reference_mix.wav"
    if reference_src.resolve() != reference_dst.resolve():
        shutil.copyfile(reference_src, reference_dst)

    resolved_path = out_dir / "resolved_ir.json"
    resolved_path.write_text(
        json.dumps(resolved_ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    full_midi_path = out_dir / f"{stem}.mid"
    full_midi = export_midi(resolved_ir, full_midi_path, ppq=ppq, resolve=False)
    per_track_midi = export_per_track_midi(resolved_ir, out_dir / "midi", ppq=ppq)
    stems = export_track_stems(resolved_ir, out_dir / "stems")

    stem_by_track = {item["track_id"]: item for item in stems["tracks"]}
    midi_by_track = {item["track_id"]: item for item in per_track_midi["tracks"]}
    track_delivery = []
    for track in resolved_ir.get("tracks", []):
        tid = str(track.get("id"))
        patch_id = str(track.get("instrument", "unknown"))
        patch = resolved_ir.get("instruments", {}).get(patch_id, {})
        track_delivery.append({
            "track_id": tid,
            "arrangement_role": track.get("arrangement_role", tid),
            "instrument_id": patch_id,
            "instrument_kind": patch.get("kind", "synth"),
            "midi": midi_by_track[tid],
            "stem": stem_by_track[tid],
        })

    midi_manifest = deepcopy(full_midi["manifest"])
    midi_manifest["midi_path"] = full_midi_path.name

    manifest = {
        "format": DELIVERY_FORMAT,
        "title": title,
        "authority": {
            "sound_mix": "reference_mix.wav",
            "editable_symbolic_state": "resolved_ir.json",
            "midi": "interchange_representation",
            "stems": "aligned_track_delivery_sources",
        },
        "source_meta": deepcopy(resolved_ir.get("meta", {})),
        "transport": deepcopy(resolved_ir.get("transport", {})),
        "tonal": deepcopy(resolved_ir.get("tonal", {})),
        "midi": midi_manifest,
        "stems": {
            "sample_rate": stems["sample_rate"],
            "sample_format": stems["sample_format"],
            "timeline_frames": stems["timeline_frames"],
            "timeline_seconds": stems["timeline_seconds"],
            "shared_processing_policy": "shared bus/send/sidechain/master processing is reference-only and is not baked independently into track stems",
        },
        "tracks": track_delivery,
        "files": {
            "reference_mix": "reference_mix.wav",
            "resolved_ir": "resolved_ir.json",
            "full_midi": full_midi_path.name,
            "per_track_midi_dir": "midi",
            "stems_dir": "stems",
            "delivery_notes": "DELIVERY_NOTES.txt",
        },
        "hashes": {
            "reference_mix_sha256": _sha256(reference_dst),
            "resolved_ir_sha256": _sha256(resolved_path),
            "full_midi_sha256": _sha256(full_midi_path),
        },
        "interchange_policy": {
            "midi_program_changes": "omitted_to_avoid_misrepresenting_code_composer_timbre",
            "tempo_map": "not_exported_current_canonical_ir_has_single_global_bpm",
            "time_signature": midi_manifest["time_signature_source"],
            "continuous_cc": "explicit_sustain_as_cc64_no_canonical_cc_lane",
            "pitch_bend": "not_exported_no_canonical_pitch_bend_lane",
        },
    }

    notes_path = out_dir / "DELIVERY_NOTES.txt"
    notes_path.write_text(_delivery_notes(manifest), encoding="utf-8")
    manifest["hashes"]["delivery_notes_sha256"] = _sha256(notes_path)

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
