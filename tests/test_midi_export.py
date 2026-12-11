from hashlib import sha256
import json
from pathlib import Path
import struct

from code_composer.export.midi import (
    DEFAULT_PPQ,
    DRUM_NOTES,
    export_collaboration_bundle,
    export_midi,
    midi_bytes,
    resolve_for_midi,
)

ROOT = Path(__file__).resolve().parents[1]


def _vlq(data: bytes, pos: int):
    value = 0
    while True:
        b = data[pos]
        pos += 1
        value = (value << 7) | (b & 0x7F)
        if not b & 0x80:
            return value, pos


def _parse_smf(data: bytes):
    assert data[:4] == b"MThd"
    hlen = struct.unpack(">I", data[4:8])[0]
    fmt, ntrks, ppq = struct.unpack(">HHH", data[8:14])
    pos = 8 + hlen
    tracks = []
    for _ in range(ntrks):
        assert data[pos:pos+4] == b"MTrk"
        length = struct.unpack(">I", data[pos+4:pos+8])[0]
        payload = data[pos+8:pos+8+length]
        pos += 8 + length
        tick = 0
        i = 0
        events = []
        while i < len(payload):
            delta, i = _vlq(payload, i)
            tick += delta
            status = payload[i]
            i += 1
            if status == 0xFF:
                meta_type = payload[i]
                i += 1
                size, i = _vlq(payload, i)
                value = payload[i:i+size]
                i += size
                events.append((tick, "meta", meta_type, value))
                if meta_type == 0x2F:
                    break
            elif status & 0xF0 in (0x80, 0x90):
                note, velocity = payload[i], payload[i+1]
                i += 2
                events.append((tick, "midi", status, note, velocity))
            elif status & 0xF0 in (0xC0, 0xD0):
                value = payload[i]
                i += 1
                events.append((tick, "midi1", status, value))
            else:
                a, b = payload[i], payload[i+1]
                i += 2
                events.append((tick, "midi", status, a, b))
        tracks.append(events)
    assert pos == len(data)
    return {"format": fmt, "ntrks": ntrks, "ppq": ppq, "tracks": tracks}


def _load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _meta_texts(track, meta_type):
    return [ev[3].decode("utf-8") for ev in track if ev[1] == "meta" and ev[2] == meta_type]


def test_type1_header_conductor_and_track_count():
    ir = _load("examples/basic/demo_ir.json")
    payload, manifest, _ = midi_bytes(ir)
    parsed = _parse_smf(payload)
    assert parsed["format"] == 1
    assert parsed["ppq"] == DEFAULT_PPQ == 960
    assert parsed["ntrks"] == 1 + len(ir["tracks"])
    assert manifest["track_count"] == parsed["ntrks"]


def test_conductor_carries_tempo_time_signature_and_sections():
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    payload, manifest, _ = midi_bytes(ir, resolve=False)
    conductor = _parse_smf(payload)["tracks"][0]
    tempo = [ev for ev in conductor if ev[1] == "meta" and ev[2] == 0x51]
    sig = [ev for ev in conductor if ev[1] == "meta" and ev[2] == 0x58]
    markers = [(ev[0], ev[3].decode("utf-8")) for ev in conductor if ev[1] == "meta" and ev[2] == 0x06]
    assert int.from_bytes(tempo[0][3], "big") == round(60_000_000 / 112)
    assert sig[0][3][:2] == bytes((4, 2))
    assert markers == [(0, "pulse"), (8 * 960, "drive"), (16 * 960, "break"), (24 * 960, "final")]
    assert manifest["time_signature"] == [4, 4]


def test_realized_humanization_is_preserved_as_note_ticks_and_velocity():
    ir = _load("examples/v1.16/final_closure/A_lyrical_piano/resolved_after.json")
    payload, _, _ = midi_bytes(ir, resolve=False)
    lead = _parse_smf(payload)["tracks"][1]
    note_ons = [ev for ev in lead if ev[1] == "midi" and ev[2] & 0xF0 == 0x90]
    second = ir["tracks"][0]["events"][1]
    expected_tick = int(second["start_beat"] * 960 + 0.5)
    expected_velocity = int(second["velocity"] * 127 + 0.5)
    match = [ev for ev in note_ons if ev[0] == expected_tick and ev[3] == second["midi"]]
    assert match
    assert match[0][4] == expected_velocity


def test_note_off_precedes_retrigger_at_same_tick():
    ir = _load("examples/basic/demo_ir.json")
    # Create a deliberately adjacent repeated note in an existing valid track.
    track = ir["tracks"][0]
    track["events"] = [
        {"start_beat": 0.0, "duration_beats": 1.0, "midi": 60, "velocity": 0.5},
        {"start_beat": 1.0, "duration_beats": 1.0, "midi": 60, "velocity": 0.5},
    ]
    payload, _, _ = midi_bytes(ir, resolve=False)
    events = _parse_smf(payload)["tracks"][1]
    at_tick = [ev for ev in events if ev[0] == 960 and ev[1] == "midi" and ev[3] == 60]
    assert [ev[2] & 0xF0 for ev in at_tick] == [0x80, 0x90]


def test_percussion_uses_gm_channel_10_and_drum_notes():
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    payload, manifest, _ = midi_bytes(ir, resolve=False)
    parsed = _parse_smf(payload)
    drum_index = next(i for i, info in enumerate(manifest["tracks"]) if info["track_id"] == "drums")
    drum_track = parsed["tracks"][1 + drum_index]
    note_ons = [ev for ev in drum_track if ev[1] == "midi" and ev[2] & 0xF0 == 0x90]
    assert note_ons
    assert {ev[2] & 0x0F for ev in note_ons} == {9}
    assert {ev[3] for ev in note_ons} <= set(DRUM_NOTES.values())
    assert {k: DRUM_NOTES[k] for k in ("kick", "snare", "hat")} == {"kick": 36, "snare": 38, "hat": 42}
    assert DRUM_NOTES["crash"] == 49
    assert DRUM_NOTES["ride"] == 51


def test_track_names_and_no_misleading_program_changes():
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    payload, manifest, _ = midi_bytes(ir, resolve=False)
    parsed = _parse_smf(payload)
    names = [_meta_texts(track, 0x03)[0] for track in parsed["tracks"][1:]]
    assert names == [track["id"] for track in ir["tracks"]]
    statuses = [ev[2] for track in parsed["tracks"] for ev in track if ev[1].startswith("midi")]
    assert not any(status & 0xF0 == 0xC0 for status in statuses)
    assert all(info["program_change"] is None for info in manifest["tracks"])



def test_midi_meta_text_is_ascii_safe_for_cross_daw_interchange():
    ir = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    payload, _, _ = midi_bytes(ir, resolve=False)
    parsed = _parse_smf(payload)
    for track in parsed["tracks"]:
        for ev in track:
            if ev[1] == "meta" and ev[2] in (0x01, 0x03, 0x04, 0x06):
                ev[3].decode("ascii")
    assert _meta_texts(parsed["tracks"][0], 0x03) == ["Code Composer Conductor"]

def test_midi_export_is_byte_deterministic(tmp_path):
    ir = _load("examples/v1.16/final_closure/C_sparse_chamber_electronic/resolved_after.json")
    one = tmp_path / "one.mid"
    two = tmp_path / "two.mid"
    a = export_midi(ir, one, resolve=False)["manifest"]
    b = export_midi(ir, two, resolve=False)["manifest"]
    assert one.read_bytes() == two.read_bytes()
    assert a["midi_sha256"] == b["midi_sha256"] == sha256(one.read_bytes()).hexdigest()


def test_resolve_for_midi_can_accept_unresolved_high_level_ir():
    ir = _load("examples/basic/high_level_ir.json")
    resolved = resolve_for_midi(ir)
    assert resolved["tracks"]
    assert all(track["source"]["type"] == "resolved" for track in resolved["tracks"])
    assert all("events" in track for track in resolved["tracks"])


def test_collaboration_bundle_contains_delivery_surface(tmp_path):
    ir = _load("examples/basic/demo_ir.json")
    wav = tmp_path / "source.wav"
    wav.write_bytes(b"RIFF-test-reference")
    out = tmp_path / "bundle"
    result = export_collaboration_bundle(ir, out, reference_wav=wav, stem="demo")
    assert {p.name for p in out.iterdir()} == {"demo.mid", "reference_mix.wav", "resolved_ir.json", "manifest.json"}
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format"] == "code-composer-collaboration-bundle/v1"
    assert manifest["files"]["midi"] == "demo.mid"
    assert manifest["hashes"]["midi_sha256"] == sha256((out / "demo.mid").read_bytes()).hexdigest()
    assert manifest["hashes"]["reference_mix_sha256"] == sha256((out / "reference_mix.wav").read_bytes()).hexdigest()
    assert Path(result["manifest_path"]) == out / "manifest.json"


def test_midi_manifest_preserves_patch_identity_without_claiming_midi_timbre():
    ir = _load("examples/v1.16/final_closure/A_lyrical_piano/resolved_after.json")
    _, manifest, _ = midi_bytes(ir, resolve=False)
    lead = next(info for info in manifest["tracks"] if info["track_id"] == "lead")
    assert lead["instrument_id"] == "lead"
    assert lead["piano_design"]["family"] == "acoustic"
    assert lead["program_change_policy"] == "omitted_to_avoid_misrepresenting_code_composer_timbre"


def test_midi_cli_main_exports_file(tmp_path, capsys):
    from code_composer.app.midi_cli import main
    source = ROOT / "examples/basic/demo_ir.json"
    out = tmp_path / "cli.mid"
    assert main([str(source), str(out), "--ppq", "480"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert out.exists()
    assert printed["ppq"] == 480
    assert printed["midi_sha256"] == sha256(out.read_bytes()).hexdigest()


def test_collab_cli_main_uses_exact_render_state(tmp_path, capsys):
    from code_composer.app.collab_cli import main
    source = ROOT / "examples/basic/demo_ir.json"
    out = tmp_path / "collab"
    assert main([str(source), str(out), "--stem", "handoff"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["midi"] == "handoff.mid"
    assert (out / "handoff.mid").exists()
    assert (out / "reference_mix.wav").exists()
    assert (out / "resolved_ir.json").exists()
    assert (out / "manifest.json").exists()


def test_export_rejects_invalid_ppq_and_event_payloads(tmp_path):
    import pytest
    from code_composer.export.midi import MidiExportError, _velocity

    ir = _load("examples/basic/demo_ir.json")
    with pytest.raises(MidiExportError, match="ppq"):
        midi_bytes(ir, ppq=12, resolve=False)
    with pytest.raises(MidiExportError, match="invalid velocity"):
        _velocity("not-a-number")

    bad = _load("examples/basic/demo_ir.json")
    bad["tracks"][0]["events"] = [{"start_beat": 0, "duration_beats": 1, "velocity": .5}]
    with pytest.raises(MidiExportError, match="missing midi"):
        midi_bytes(bad, resolve=False)

    bad = _load("examples/basic/demo_ir.json")
    bad["tracks"][0]["events"] = [{"start_beat": 0, "duration_beats": 1, "velocity": .5, "midi": 200}]
    with pytest.raises(MidiExportError, match="out of range"):
        midi_bytes(bad, resolve=False)

    drums = _load("examples/v1.16/final_closure/B_rhythm_centered/resolved_after.json")
    drum_track = next(t for t in drums["tracks"] if t["id"] == "drums")
    drum_track["events"][0]["drum"] = "cowbell"
    with pytest.raises(MidiExportError, match="unsupported drum"):
        midi_bytes(drums, resolve=False)


def test_collaboration_bundle_default_stem_and_missing_reference_guard(tmp_path):
    import pytest
    from code_composer.export.midi import MidiExportError

    ir = _load("examples/basic/demo_ir.json")
    ir["meta"]["title"] = "  A / Strange — Title!  "
    out = tmp_path / "bundle"
    result = export_collaboration_bundle(ir, out)
    assert Path(result["midi_path"]).name == "a_strange_title.mid"
    assert "reference_mix" not in result["manifest"]["files"]

    with pytest.raises(MidiExportError, match="does not exist"):
        export_collaboration_bundle(ir, tmp_path / "bad", reference_wav=tmp_path / "missing.wav")


def test_resolve_for_midi_realizes_performance_when_present():
    ir = _load("examples/v1.16/final_closure/A_lyrical_piano/music_ir_after.json")
    assert ir.get("performance_ir")
    ir.pop("performance_resolved", None)
    resolved = resolve_for_midi(ir)
    assert resolved.get("performance_resolved") is True
    lead = next(t for t in resolved["tracks"] if t["id"] == "lead")
    assert any("performance" in event for event in lead["events"])


def test_composer_first_midi_and_standalone_tracks_cover_all_production_examples(tmp_path):
    import runpy

    from code_composer.execution import (
        compile_performance_score_to_render_ir, lower_song_to_execution_plan,
        realize_instrument_mechanics,
    )
    from code_composer.export.delivery import export_per_track_midi

    cases = [
        (_load(f"examples/{path}/song.json"), _load(f"examples/{path}/performance_score.json"))
        for path in (
            "cr03/quiet_thread", "cr03/lantern_current", "cr07/copper_lines",
            "cr07/blue_relay", "cr07/glass_courtyard", "cr08/silk_afterimage",
        )
    ]
    guitar = runpy.run_path(str(ROOT / "tools/render_ag09_integration_track.py"))
    song = guitar["build_song"]()
    cases.append((song, guitar["build_score"](song)))
    for index, (song, score) in enumerate(cases):
        plan = lower_song_to_execution_plan(song)
        ir = realize_instrument_mechanics(compile_performance_score_to_render_ir(plan, score), plan)
        data, manifest, _ = midi_bytes(ir)
        assert data == midi_bytes(ir, resolve=False)[0]
        full = _parse_smf(data)["tracks"]
        directory = tmp_path / str(index)
        parts = export_per_track_midi(ir, directory)["tracks"]
        assert len(parts) == len(ir["tracks"]) == len(full) - 1
        for track, part, events in zip(ir["tracks"], parts, full[1:]):
            expected = track["events"]
            assert part["note_events"] == sum("midi" in e or "drum" in e for e in expected)
            assert part["omitted_events"] == sum(e.get("event_type") == "instrument_action" for e in expected)
            assert bool(part["cc64_events"]) == any(e.get("event_type") == "piano_control" for e in expected)
            isolated = _parse_smf((directory / part["file"]).read_bytes())["tracks"][1]
            # Standalone SMFs can assign their own channel. Timing and messages must match.
            def messages(rows):
                return [(e[0], e[2] & 0xF0, *e[3:]) for e in rows if e[1] == "midi"]
            assert messages(isolated) == messages(events)
            assert sum(m[1] == 0x90 for m in messages(events)) == part["note_events"]
            assert sum(m[1:3] == (0xB0, 64) for m in messages(events)) == part["cc64_events"]
    assert manifest["omitted_events"] == 15
    assert {x["name"] for x in manifest["tracks"][0]["omissions"]} == {"body_tap", "string_slap", "top_slap"}


def test_cc64_preserves_half_pedal_curve_and_subtick_lift_order():
    from code_composer.presets import materialize_preset

    ir = _load("skills/code-composer/kit/fixtures/synthetic-minimal-ir.json")
    ir["instruments"]["probe"] = materialize_preset("piano.concert_grand_natural")
    ir["tracks"][0]["events"] = [
        {"midi": 60, "start_beat": 0, "duration_beats": 1},
        {"midi": 60, "start_beat": 1, "duration_beats": 1},
        {"event_type": "piano_control", "control": "sustain_pedal", "start_beat": 0,
         "duration_beats": 1, "points": [
             {"offset_beats": 0, "position": 0},
             {"offset_beats": 0.5, "position": 0.5},
             {"offset_beats": 0.9999, "position": 1},
             {"offset_beats": 1, "position": 0},
         ]},
    ]
    data, _, _ = midi_bytes(ir)
    rows = _parse_smf(data)["tracks"][1]
    assert (480, "midi", 0xB0, 64, 64) in rows
    assert [e[2:] for e in rows if e[0] == 960] == [
        (0x80, 60, 0), (0xB0, 64, 127), (0xB0, 64, 0), (0x90, 60, 102),
    ]


def test_six_eight_survives_song_lowering_and_preserves_audio_wall_time():
    from code_composer.core.song import song_fingerprint
    from code_composer.execution import compile_performance_score_to_render_ir, lower_song_to_execution_plan

    song = _load("examples/cr03/quiet_thread/song.json")
    score = _load("examples/cr03/quiet_thread/performance_score.json")
    song["transport"] = {"bpm": 96, "meter": {"beats_per_bar": 6, "beat_unit": 8}}
    song["locks"]["bpm"] = 96
    score["source_song"]["fingerprint"] = song_fingerprint(song)
    ir = compile_performance_score_to_render_ir(lower_song_to_execution_plan(song), score)
    assert ir["transport"]["beat_unit"] == 8
    data, manifest, _ = midi_bytes(ir)
    conductor, piano, _ = _parse_smf(data)["tracks"]
    assert manifest["time_signature"] == [6, 8]
    assert manifest["quarter_note_bpm"] == 48
    assert next(e[3][:2] for e in conductor if e[2] == 0x58) == bytes((6, 3))
    us = int.from_bytes(next(e[3] for e in conductor if e[2] == 0x51), "big")
    marker = next(e[0] for e in conductor if e[2] == 0x06 and e[3] == b"theme")
    assert marker == 2 * 6 * 480
    assert marker / manifest["ppq"] * us / 1_000_000 == 12 * 60 / ir["transport"]["bpm"]
    assert any(e[0] == 4 * 480 and e[2:] == (0xB0, 64, 0) for e in piano)


def test_midi_invalid_meter_or_unrepresentable_tempo_fails_instead_of_drifting():
    import pytest
    from code_composer.core.ir import IRValidationError
    from code_composer.export.midi import MidiExportError

    ir = _load("skills/code-composer/kit/fixtures/synthetic-minimal-ir.json")
    ir["transport"]["beat_unit"] = 3
    with pytest.raises(IRValidationError, match="beat_unit"):
        midi_bytes(ir)
    ir["transport"].update(bpm=20, beat_unit=32)
    with pytest.raises(MidiExportError, match="24-bit"):
        midi_bytes(ir)


def test_simple_and_compound_bar_markers_follow_denominator_beats():
    from code_composer.core.song import song_fingerprint
    from code_composer.execution import compile_performance_score_to_render_ir, lower_song_to_execution_plan

    for beats, unit in ((3, 4), (6, 8), (12, 8)):
        song = _load("examples/cr03/quiet_thread/song.json")
        score = _load("examples/cr03/quiet_thread/performance_score.json")
        song["transport"] = {"bpm": 120, "meter": {"beats_per_bar": beats, "beat_unit": unit}}
        song["locks"]["bpm"] = 120
        # Keep the same form with only its first attack in this timing probe.
        song["materials"] = [dict(id="unit", kind="motif", intervals=[0], rhythm=[1])]
        for part in song["parts"]:
            part.update(material="unit", repeats=1, start_beat=0)
        for track in score["tracks"]:
            track["events"] = [next(e for e in track["events"] if e["type"] == "note")]
        score["source_song"]["fingerprint"] = song_fingerprint(song)
        ir = compile_performance_score_to_render_ir(lower_song_to_execution_plan(song), score)
        data, manifest, _ = midi_bytes(ir)
        conductor = _parse_smf(data)["tracks"][0]
        assert manifest["time_signature"] == [beats, unit]
        tempo = next(int.from_bytes(e[3], "big") for e in conductor if e[2] == 0x51)
        ticks = [e[0] for e in conductor if e[2] == 0x06]
        assert ticks[1] == 2 * beats * manifest["ppq"] * 4 // unit
        seconds = [tick * tempo / (manifest["ppq"] * 1_000_000) for tick in ticks]
        assert seconds == [s["start_bar"] * beats * .5 for s in ir["form"]]


def test_final_held_cc64_resets_at_end_of_piece_without_changing_original_curve():
    from code_composer.presets import materialize_preset

    ir = _load("skills/code-composer/kit/fixtures/synthetic-minimal-ir.json")
    ir["instruments"]["probe"] = materialize_preset("piano.concert_grand_natural")
    events = ir["tracks"][0]["events"]
    events.append({"event_type": "piano_control", "control": "sustain_pedal", "start_beat": 0,
                   "duration_beats": 1, "points": [{"offset_beats": 0, "position": .5},
                                                    {"offset_beats": 1, "position": 1}]})
    data, report, _ = midi_bytes(ir)
    rows = _parse_smf(data)["tracks"][1]
    values = [e for e in rows if e[1:4] == ("midi", 0xB0, 64)]
    assert values[-2][4] == 127
    assert values[-1][4] == 0 and values[-1][0] >= rows[-1][0]
    assert report["tracks"][0]["cc64_release_at_end"]
    assert events[-1]["points"][-1]["position"] == 1
