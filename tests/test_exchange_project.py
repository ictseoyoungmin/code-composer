"""Exchange v2 retains the editable source all the way through a checked revision."""
import json
from hashlib import sha256
from pathlib import Path
import zipfile

import pytest

from code_composer import __version__
from code_composer.app.exchange_cli import main
from code_composer.core.song import song_fingerprint
from code_composer.exchange import (
    DirtyWorkspaceError, ExchangePackageError, PROJECT_FORMAT, ScopeLockViolation,
    export_exchange_package, import_exchange_package, inspect_exchange_package,
)
from code_composer.execution import apply_revision_plan, performance_score_fingerprint

STAMP = "2026-11-25T00:00:00Z"


def _write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _load(path):
    return json.loads(path.read_bytes())


@pytest.fixture
def authored(tmp_path):
    song = {
        "format": "code-composer-song/v1",
        "meta": {"title": "여운", "global_seed": 42},
        "transport": {"bpm": 120, "meter": {"beats_per_bar": 4, "beat_unit": 4}},
        "tonal": {"root": "E", "scale": "major"},
        "sections": [{"id": "a", "bars": 1}],
        "instruments": [{"id": "p", "family": "piano"}],
        "tracks": [{"id": "keys", "function": "lead", "instrument": "p"}],
        "materials": [{"id": "m", "kind": "motif", "intervals": [0], "rhythm": [1]}],
        "parts": [{"id": "one", "section": "a", "track": "keys", "material": "m"}],
    }
    score = {
        "format": "code-composer-performance-score/v1",
        "source_song": {"format": song["format"], "fingerprint": song_fingerprint(song)},
        "meta": {"title": "여운"},
        "tracks": [{"id": "keys", "events": [
            {"id": "k1", "type": "note", "start_beat": 0, "duration_beats": 0.5, "midi": 64, "velocity": 0.45},
            {"id": "k2", "type": "note", "start_beat": 1, "duration_beats": 0.5, "midi": 67, "velocity": 0.52},
        ]}],
        "render": {"sample_rate": 24000, "tail_seconds": 0.1, "mix": {
            "tracks": [{"track": "keys", "gain": 0.42, "pan": 0.0, "reverb_send": 0.1}],
            "music_bus_gain": 1.0, "room_return_gain": 0.2, "master_gain": 0.8,
        }},
    }
    return _write(tmp_path / "song.json", song), _write(tmp_path / "score.json", score)


def _revise(score):
    plan = {
        "format": "code-composer-revision-plan/v1",
        "source_score": {"format": score["format"], "fingerprint": performance_score_fingerprint(score)},
        "meta": {"id": "r1", "summary": "Soften the second note"},
        "critique": {"observations": ["loud"], "preserve": ["pitch"], "acceptance": ["softer"]},
        "ops": [{"op": "scale_velocity", "track": "keys", "start_beat": 1, "end_beat": 2, "factor": 0.7}],
    }
    return apply_revision_plan(score, plan)


def test_checked_project_roundtrip_with_authored_revision(tmp_path, authored, capsys):
    song, score = authored
    root, child = tmp_path / "root.ccx", tmp_path / "child.ccx"
    a, b = tmp_path / "author", tmp_path / "editor"
    assert main(["export", str(song), str(root), "--score", str(score), "--qa", "--author", "A"]) == 0
    root_result = json.loads(capsys.readouterr().out)
    assert root_result["format"] == PROJECT_FORMAT
    assert main(["import", str(root), str(a)]) == 0
    assert json.loads(capsys.readouterr().out)["files"]["song"] == "composition/song.json"
    imported = import_exchange_package(root, b)
    assert (b / "composition/song.json").read_bytes() == song.read_bytes()
    assert (b / "composition/performance_score.json").read_bytes() == score.read_bytes()
    pins = _load(b / "provenance/render_pins.json")
    assert pins["code_composer_version"] == __version__
    assert pins["renderer_epoch"]
    assert pins["instruments"][0]["preset_id"] == "piano.concert_grand_natural"
    assert pins["instruments"][0]["preset_version"] == "1.0.0"
    assert pins["instruments"][0]["engine"] == "piano"
    assert len(pins["instruments"][0]["patch_sha256"]) == 64
    audio = "audio/reference_mix.wav"
    previous = (a / audio).read_bytes()
    assert (b / audio).read_bytes() == previous
    assert _load(a / "analysis/qa.json")["source"]["wav_sha256"] == sha256(previous).hexdigest()

    after, record = _revise(_load(score))
    revised = _write(b / "composition/performance_score.json", after)
    log = _write(tmp_path / "record.json", record)
    with pytest.raises(DirtyWorkspaceError, match="performance_score"):
        import_exchange_package(root, b)
    assert main(["export", str(b), str(child), "--author", "B", "--revision-record", str(log)]) == 0
    meta = inspect_exchange_package(child)
    assert meta["parent_revision_id"] == imported["revision_id"]
    assert meta["fingerprints"]["performance_score_fingerprint"] == record["after_score_fingerprint"]
    import_exchange_package(child, a)
    assert (a / "composition/performance_score.json").read_bytes() == revised.read_bytes()
    assert _load(a / "composition/performance_score.json") == after
    rows = _load(a / "provenance/revision_records.json")["revisions"]
    assert len(rows) == 2 and rows[-1]["record"] == record
    assert rows[0]["performance_score_fingerprint"] == record["source_score_fingerprint"]
    for name in ("composition/resolved_ir.json", "composition/music_ir.json"):
        assert _load(a / name)["meta"]["composer_provenance"] == meta["fingerprints"]
    updated = (a / audio).read_bytes()
    assert updated == (b / audio).read_bytes() and updated != previous
    assert _load(a / "analysis/qa.json")["source"] == {**meta["fingerprints"], "wav_sha256": sha256(updated).hexdigest()}


def test_rejects_mismatched_score_and_revision_without_overwrite(authored, tmp_path):
    song, score = authored
    root, child = tmp_path / "root.ccx", tmp_path / "child.ccx"
    export_exchange_package(song, root, score=score, author="A")
    before = root.read_bytes()
    wrong = _load(score)
    wrong["source_song"]["fingerprint"] = "a" * 64
    with pytest.raises(ExchangePackageError, match="Song fingerprint"):
        export_exchange_package(song, root, score=_write(tmp_path / "wrong.json", wrong), author="B")
    assert root.read_bytes() == before
    after, record = _revise(_load(score))
    record["source_score_fingerprint"] = "b" * 64
    with pytest.raises(ExchangePackageError, match="record fingerprint"):
        export_exchange_package(song, child, author="B", parent_package=root,
                                score=_write(tmp_path / "new.json", after),
                                revision_record=_write(tmp_path / "record.json", record))
    assert not child.exists()


def test_generated_music_ir_is_not_the_project_edit_surface(tmp_path, authored):
    song, score = authored
    root, child = tmp_path / "root.ccx", tmp_path / "child.ccx"
    workspace = tmp_path / "work"
    export_exchange_package(song, root, score=score, author="A", locked_scopes=["track:keys"])
    import_exchange_package(root, workspace)
    after, _ = _revise(_load(score))
    _write(workspace / "composition/performance_score.json", after)
    with pytest.raises(ScopeLockViolation, match="track:keys"):
        export_exchange_package(workspace, child, author="B")
    _write(workspace / "composition/music_ir.json", {})
    with pytest.raises(DirtyWorkspaceError, match="music_ir"):
        export_exchange_package(workspace, child, author="B")
    assert not child.exists()


def test_repeated_and_unchanged_project_render_are_exact(tmp_path, authored):
    song, score = authored
    root, other = tmp_path / "root.ccx", tmp_path / "other.ccx"
    for path in (root, other):
        export_exchange_package(song, path, score=score, author="A", created_at=STAMP)
    assert root.read_bytes() == other.read_bytes()
    workspace = tmp_path / "work"
    import_exchange_package(root, workspace)
    export_exchange_package(workspace, other, author="B")
    with zipfile.ZipFile(root) as before, zipfile.ZipFile(other) as after:
        for name in ("audio/reference_mix.wav", "composition/resolved_ir.json"):
            assert before.read(name) == after.read(name)


def _tamper(source, dest, path, update):
    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    obj = json.loads(files[path])
    update(obj)
    files[path] = json.dumps(obj).encode()
    manifest = json.loads(files["manifest.json"])
    manifest["hashes"][path] = sha256(files[path]).hexdigest()
    files["manifest.json"] = json.dumps(manifest).encode()
    with zipfile.ZipFile(dest, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def test_v2_authorship_and_pins_are_checked_beyond_manifest_hashes(authored, tmp_path):
    song, score = authored
    root, bad = tmp_path / "root.ccx", tmp_path / "bad.ccx"
    export_exchange_package(song, root, score=score, author="A")
    for member, update, match in (
        ("composition/song.json", lambda x: x["meta"].update(title="different"), "fingerprint"),
        ("composition/performance_score.json", lambda x: x["tracks"][0]["events"][0].update(midi=62), "fingerprint"),
        ("provenance/render_pins.json", lambda x: x["instruments"][0].update(preset_version="9"), "pin mismatch"),
        ("provenance/revision_records.json", lambda x: x["revisions"].clear(), "revision history"),
    ):
        _tamper(root, bad, member, update)
        with pytest.raises(ExchangePackageError, match=match):
            inspect_exchange_package(bad)


def test_v1_context_integrity_removal_and_fast_forward(tmp_path):
    ir = Path(__file__).resolve().parents[1] / "skills/code-composer/kit/fixtures/synthetic-minimal-ir.json"
    plan, brief = _write(tmp_path / "p.json", {"plan": 1}), _write(tmp_path / "b.json", {"brief": 1})
    root, child, bad = tmp_path / "root.ccx", tmp_path / "child.ccx", tmp_path / "bad.ccx"
    meta = export_exchange_package(ir, root, author="A", plan=plan, brief=brief)["manifest"]
    assert meta["format"] == "code-composer-exchange/v1"
    for name in ("composition/plan.json", "composition/brief.json"):
        _tamper(root, bad, name, lambda x: x.update(edited=True))
        with pytest.raises(ExchangePackageError, match="optional hashes"):
            inspect_exchange_package(bad)
    a, b = tmp_path / "author", tmp_path / "editor"
    import_exchange_package(root, a)
    import_exchange_package(root, b)
    assert main(["export", str(b), str(child), "--author", "B", "--remove-plan", "--remove-brief"]) == 0
    import_exchange_package(child, a)
    for work in (a, b):
        assert not (work / "composition/plan.json").exists()
        assert not (work / "composition/brief.json").exists()
    _write(a / "composition/brief.json", {"draft": True})
    with pytest.raises(DirtyWorkspaceError, match="brief"):
        import_exchange_package(child, a)
    copy = tmp_path / "copy.ccx"
    export_exchange_package(b, copy, author="B")
    assert "plan" not in inspect_exchange_package(copy)["files"]
    assert "brief" not in inspect_exchange_package(copy)["files"]


def test_renderer_pin_changes_require_explicit_upgrade(authored, tmp_path, monkeypatch):
    from code_composer.exchange import project
    song, score = authored
    root, child = tmp_path / "root.ccx", tmp_path / "child.ccx"
    export_exchange_package(song, root, score=score, author="A")
    monkeypatch.setattr(project, "STEM_CACHE_RENDERER_EPOCH", "future")
    workspace = tmp_path / "old"
    import_exchange_package(root, workspace)
    with pytest.raises(ExchangePackageError, match="upgrade-renderer"):
        export_exchange_package(workspace, child, author="B")
    export_exchange_package(workspace, child, author="B", upgrade_renderer=True)
    assert _load(workspace / "provenance/render_pins.json")["renderer_epoch"] == "future"


def test_failed_qa_does_not_publish_or_advance_workspace(authored, tmp_path, monkeypatch, capsys):
    from code_composer.exchange import project
    song, score = authored
    root, child = tmp_path / "root.ccx", tmp_path / "child.ccx"
    workspace = tmp_path / "work"
    export_exchange_package(song, root, score=score, author="A", qa=True)
    import_exchange_package(root, workspace)
    head = _load(workspace / "manifest.json")

    def failed(score, request, render_result, wav):
        assert request["source_score"]["fingerprint"] == performance_score_fingerprint(score)
        return {"integrity": {"status": "FAIL", "failed_checks": ["clipping_policy"]}}

    monkeypatch.setattr(project, "build_qa_report", failed)
    assert main(["export", str(workspace), str(child), "--author", "B"]) == 1
    assert "clipping_policy" in capsys.readouterr().err
    assert not child.exists()
    assert _load(workspace / "manifest.json") == head


def test_manual_song_change_requires_rebinding_but_no_synthetic_edit_record(authored, tmp_path):
    song, score = authored
    root, child = tmp_path / "root.ccx", tmp_path / "child.ccx"
    workspace = tmp_path / "work"
    export_exchange_package(song, root, score=score, author="A")
    import_exchange_package(root, workspace)
    changed = _load(song)
    changed["transport"]["bpm"] = 90
    _write(workspace / "composition/song.json", changed)
    with pytest.raises(ExchangePackageError, match="Song fingerprint"):
        export_exchange_package(workspace, child, author="B")
    edited_score = _load(score)
    edited_score["source_song"]["fingerprint"] = song_fingerprint(changed)
    _write(workspace / "composition/performance_score.json", edited_score)
    export_exchange_package(workspace, child, author="B")
    rows = _load(workspace / "provenance/revision_records.json")["revisions"]
    assert len(rows) == 2 and rows[-1]["record"] is None
    assert rows[-1]["song_fingerprint"] == song_fingerprint(changed)
    assert rows[-1]["performance_score_fingerprint"] == performance_score_fingerprint(edited_score)
    assert _load(workspace / "composition/resolved_ir.json")["transport"]["bpm"] == 90
