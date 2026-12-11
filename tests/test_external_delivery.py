from hashlib import sha256
import json
from pathlib import Path
import struct

import numpy as np

from code_composer.app.delivery_cli import main as delivery_main
from code_composer.export.delivery import (
    DEFAULT_STEM_FORMAT,
    DELIVERY_FORMAT,
    DeliveryExportError,
    export_external_delivery,
    export_per_track_midi,
    export_track_stems,
)
from code_composer.pipeline.service import render_to_files


ROOT = Path(__file__).resolve().parents[1]


def _load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _float_wav(path: Path):
    data = path.read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    pos = 12
    fmt = None
    raw = None
    frames = None
    while pos + 8 <= len(data):
        kind = data[pos:pos+4]
        size = struct.unpack_from("<I", data, pos+4)[0]
        payload = data[pos+8:pos+8+size]
        if kind == b"fmt ":
            fmt = struct.unpack("<HHIIHH", payload)
        elif kind == b"fact":
            frames = struct.unpack("<I", payload)[0]
        elif kind == b"data":
            raw = payload
        pos += 8 + size + (size & 1)
    assert fmt is not None and raw is not None
    tag, channels, sr, _, block_align, bits = fmt
    audio = np.frombuffer(raw, dtype="<f4").reshape(-1, channels)
    assert frames == len(audio)
    return {"tag": tag, "channels": channels, "sr": sr, "bits": bits, "block_align": block_align, "audio": audio}


def test_track_stems_are_aligned_float32_and_one_per_track(tmp_path):
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    result = export_track_stems(ir, tmp_path / "stems")
    assert result["sample_format"] == DEFAULT_STEM_FORMAT == "float32"
    assert len(result["tracks"]) == len(ir["tracks"])
    frames = {item["frames"] for item in result["tracks"]}
    assert frames == {result["timeline_frames"]}
    for item in result["tracks"]:
        parsed = _float_wav(tmp_path / "stems" / item["file"])
        assert parsed["tag"] == 3
        assert parsed["channels"] == 2
        assert parsed["bits"] == 32
        assert parsed["sr"] == ir["meta"]["sample_rate"]
        assert len(parsed["audio"]) == result["timeline_frames"]
        assert item["sha256"] == sha256((tmp_path / "stems" / item["file"]).read_bytes()).hexdigest()


def test_graph_mode_stems_include_track_route_gain_but_exclude_shared_bus_claim(tmp_path):
    ir = _load("examples/v1.16/final_closure/A_lyrical_piano/resolved_after.json")
    result = export_track_stems(ir, tmp_path / "stems")
    assert {item["processing_policy"] for item in result["tracks"]} == {"post_track_route_pre_bus_pre_master"}
    # Track route gains are materially below unity in this fixture. Exported
    # stems should remain finite even when shared bus/master processing is absent.
    for item in result["tracks"]:
        assert np.isfinite(item["peak_float"])
        assert np.isfinite(item["rms_float"])
        assert item["peak_float"] > 0


def test_per_track_midi_is_type1_conductor_plus_one_track(tmp_path):
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    result = export_per_track_midi(ir, tmp_path / "midi")
    assert len(result["tracks"]) == len(ir["tracks"])
    for item in result["tracks"]:
        payload = (tmp_path / "midi" / item["file"]).read_bytes()
        assert payload[:4] == b"MThd"
        fmt, ntrks, ppq = struct.unpack(">HHH", payload[8:14])
        assert fmt == 1
        assert ntrks == 2
        assert ppq == 960
        source = next(t for t in ir["tracks"] if t["id"] == item["track_id"])
        assert item["note_events"] == len(source.get("events", []))


def test_per_track_drum_midi_keeps_channel_10(tmp_path):
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    result = export_per_track_midi(ir, tmp_path / "midi")
    drums = next(item for item in result["tracks"] if item["track_id"] == "drums")
    assert drums["percussion_channel"] is True
    assert drums["midi_channel"] == 10


def test_external_delivery_surface_and_manifest_hashes(tmp_path):
    ir = _load("examples/basic/demo_ir.json")
    render = render_to_files(ir, tmp_path / "source.wav", tmp_path / "source_resolved.json", None)
    out = tmp_path / "delivery"
    result = export_external_delivery(render["resolved"], out, reference_wav=tmp_path / "source.wav", stem="demo")
    manifest = result["manifest"]
    assert manifest["format"] == DELIVERY_FORMAT
    assert manifest["authority"]["sound_mix"] == "reference_mix.wav"
    assert manifest["files"]["full_midi"] == "demo.mid"
    assert (out / "demo.mid").is_file()
    assert (out / "reference_mix.wav").is_file()
    assert (out / "resolved_ir.json").is_file()
    assert (out / "DELIVERY_NOTES.txt").is_file()
    assert (out / "manifest.json").is_file()
    assert len(list((out / "midi").glob("*.mid"))) == len(render["resolved"]["tracks"])
    assert len(list((out / "stems").glob("*.wav"))) == len(render["resolved"]["tracks"])
    assert manifest["hashes"]["reference_mix_sha256"] == sha256((out / "reference_mix.wav").read_bytes()).hexdigest()
    assert manifest["hashes"]["full_midi_sha256"] == sha256((out / "demo.mid").read_bytes()).hexdigest()
    assert Path(result["manifest_path"]) == out / "manifest.json"


def test_delivery_does_not_invent_unsupported_controller_or_tempo_map_data(tmp_path):
    ir = _load("examples/basic/demo_ir.json")
    render = render_to_files(ir, tmp_path / "source.wav", None, None)
    manifest = export_external_delivery(render["resolved"], tmp_path / "delivery", reference_wav=tmp_path / "source.wav")["manifest"]
    policy = manifest["interchange_policy"]
    assert "single_global_bpm" in policy["tempo_map"]
    assert "no_canonical_cc_lane" in policy["continuous_cc"]
    assert "no_canonical_pitch_bend_lane" in policy["pitch_bend"]
    assert manifest["midi"]["time_signature_source"] == "beats_per_bar_plus_quarter_note_engine_beat"


def test_delivery_notes_explain_reference_and_stem_non_additivity(tmp_path):
    ir = _load("examples/basic/demo_ir.json")
    render = render_to_files(ir, tmp_path / "source.wav", None, None)
    export_external_delivery(render["resolved"], tmp_path / "delivery", reference_wav=tmp_path / "source.wav")
    notes = (tmp_path / "delivery" / "DELIVERY_NOTES.txt").read_text(encoding="utf-8")
    assert "authoritative sound/mix reference" in notes
    assert "not claimed to sum exactly" in notes
    assert "32-bit float" in notes


def test_delivery_is_byte_deterministic_for_same_resolved_state(tmp_path):
    ir = _load("examples/basic/demo_ir.json")
    render = render_to_files(ir, tmp_path / "source.wav", None, None)
    a = tmp_path / "a"
    b = tmp_path / "b"
    export_external_delivery(render["resolved"], a, reference_wav=tmp_path / "source.wav", stem="same")
    export_external_delivery(render["resolved"], b, reference_wav=tmp_path / "source.wav", stem="same")
    rels = [
        "same.mid", "resolved_ir.json", "DELIVERY_NOTES.txt", "manifest.json",
        *[str(p.relative_to(a)) for p in sorted((a / "midi").glob("*.mid"))],
        *[str(p.relative_to(a)) for p in sorted((a / "stems").glob("*.wav"))],
    ]
    for rel in rels:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_delivery_cli_renders_and_exports_complete_package(tmp_path, capsys):
    source = ROOT / "examples/basic/demo_ir.json"
    out = tmp_path / "delivery"
    assert delivery_main([str(source), str(out), "--stem", "handoff", "--ppq", "480"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["full_midi"] == "handoff.mid"
    assert printed["ppq"] == 480
    assert printed["per_track_midi"] == printed["stems"]
    assert printed["stem_sample_format"] == "float32"
    assert (out / "reference_mix.wav").exists()
    assert (out / "handoff.mid").exists()


def test_external_delivery_rejects_missing_reference_wav(tmp_path):
    import pytest
    ir = _load("examples/basic/demo_ir.json")
    with pytest.raises(DeliveryExportError, match="does not exist"):
        export_external_delivery(ir, tmp_path / "delivery", reference_wav=tmp_path / "missing.wav")


def test_failed_delivery_does_not_leave_partial_outputs_or_change_prior_files(tmp_path, monkeypatch):
    import pytest
    from code_composer.export.midi import MidiExportError

    source = ROOT / "skills/code-composer/kit/fixtures/synthetic-minimal-ir.json"
    out = tmp_path / "delivery"
    with pytest.raises(MidiExportError, match="ppq"):
        delivery_main([str(source), str(out), "--ppq", "12"])
    assert not out.exists()
    with pytest.raises(DeliveryExportError, match="filename"):
        delivery_main([str(source), str(out), "--stem", "../unexpected"])
    assert not (tmp_path / "unexpected.mid").exists()

    assert delivery_main([str(source), str(out)]) == 0
    (out / "notes.txt").write_bytes(b"unrelated")
    snapshot = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    replace = Path.replace
    def fail_manifest(self, target):
        if self.name == "manifest.json" and self.parent.name == "bundle":
            raise OSError("simulated publication failure")
        return replace(self, target)
    monkeypatch.setattr(Path, "replace", fail_manifest)
    with pytest.raises(OSError, match="publication failure"):
        delivery_main([str(source), str(out), "--stem", "changed"])
    assert {p: p.read_bytes() for p in out.rglob("*") if p.is_file()} == snapshot


def test_automated_pan_stem_is_absolute_and_overrides_route(tmp_path):
    ir = _load("skills/code-composer/kit/fixtures/synthetic-minimal-ir.json")
    ir["mix"]["graph"] = {"tracks": {"probe": {"pan": -1.0}}}
    ir["automation"] = [{"id": "pan", "target": "track.probe.pan", "mode": "absolute",
                         "points": [{"beat": 0, "value": 1.0}]}]
    result = export_track_stems(ir, tmp_path)
    audio = _float_wav(tmp_path / result["tracks"][0]["file"])["audio"]
    assert np.max(np.abs(audio[:, 0])) < 1e-12
    assert np.max(np.abs(audio[:, 1])) > 0


def test_refresh_prunes_only_unchanged_generated_tracks_and_restores_them_on_error(tmp_path, monkeypatch):
    import pytest

    ir = _load("skills/code-composer/kit/fixtures/synthetic-minimal-ir.json")
    ir["tracks"] += [dict(ir["tracks"][0], id=name) for name in ("answer", "bridge")]
    wav = tmp_path / "mix.wav"
    out = tmp_path / "delivery"
    render_to_files(ir, wav)
    export_external_delivery(ir, out, reference_wav=wav, stem="old")
    own_paths = [out / "midi/03_bridge.mid", out / "stems/03_bridge.wav",
                 out / "midi/04_personal.mid", out / "stems/04_personal.wav"]
    for path in own_paths:
        path.write_bytes(b"producer edit")
    previous = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    ir["tracks"] = ir["tracks"][:1]
    render_to_files(ir, wav)
    replace = Path.replace

    def error_at_end(self, target):
        if self.name == "manifest.json" and self.parent.name == "bundle":
            assert not (out / "midi/02_answer.mid").exists()
            assert not (out / "stems/02_answer.wav").exists()
            raise OSError("failed at final step")
        return replace(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", error_at_end)
        with pytest.raises(OSError, match="final step"):
            export_external_delivery(ir, out, reference_wav=wav, stem="new")
    assert {p: p.read_bytes() for p in out.rglob("*") if p.is_file()} == previous
    export_external_delivery(ir, out, reference_wav=wav, stem="new")
    assert (out / "new.mid").is_file() and not (out / "old.mid").exists()
    assert not (out / "midi/02_answer.mid").exists()
    assert not (out / "stems/02_answer.wav").exists()
    assert all(path.read_bytes() == b"producer edit" for path in own_paths)


def test_corrupt_staged_files_and_misaligned_reference_fail_before_publication(tmp_path, monkeypatch):
    import pytest
    import wave
    from code_composer.export import delivery

    ir = _load("skills/code-composer/kit/fixtures/synthetic-minimal-ir.json")
    wav, out = tmp_path / "ref.wav", tmp_path / "out"
    with wave.open(str(wav), "wb") as short:
        short.setparams((2, 2, 8000, 1, "NONE", ""))
        short.writeframes(bytes(4))
    with pytest.raises(DeliveryExportError, match="timeline"):
        export_external_delivery(ir, out, reference_wav=wav)
    assert not out.exists()
    render_to_files(ir, wav)
    original = delivery._build_delivery

    def damage(*args):
        manifest = original(*args)
        stage = args[1]
        if failure == "missing":
            (stage / "midi/01_probe.mid").unlink()
        elif failure == "hash":
            (stage / "resolved_ir.json").write_bytes(b"{}")
        elif failure == "length":
            stem = stage / "stems/01_probe.wav"
            stem.write_bytes(stem.read_bytes()[:-8])
            manifest["tracks"][0]["stem"]["sha256"] = sha256(stem.read_bytes()).hexdigest()
            (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest

    monkeypatch.setattr(delivery, "_build_delivery", damage)
    for failure, message in (("missing", "file set"), ("hash", "hash mismatch"), ("length", "misaligned")):
        with pytest.raises(DeliveryExportError, match=message):
            export_external_delivery(ir, out, reference_wav=wav)
        assert not out.exists()
