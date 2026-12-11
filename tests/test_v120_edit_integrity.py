"""Exercise the public Song path and compare the earlier samples, not just peaks."""
import json
from pathlib import Path

import numpy as np
import pytest

from code_composer.app import song_cli
from code_composer.execution import render_song_score_to_files, performance_score_fingerprint
from code_composer.execution.authoring import check_score, prepare_project
from code_composer.execution.preview import render_song_score_preview
from code_composer.execution.qa import _mechanical_coverage
from code_composer.execution.revision_compare import render_revision_comparison_to_dir

ROOT = Path(__file__).resolve().parents[1]


def source(family, preset=None, ids=("lead",)):
    inst = dict(id="voice", family=family)
    if preset:
        inst["render_lock"] = dict(preset=preset, preset_version="1.0.0")
    return dict(
        format="code-composer-song/v1", meta=dict(title="Prefix test", global_seed=43),
        transport=dict(bpm=120, meter=dict(beats_per_bar=4, beat_unit=4)),
        tonal=dict(root="E", scale="major"), sections=[dict(id="verse", bars=2)],
        instruments=[inst], tracks=[dict(id=i, instrument="voice", function="melody") for i in ids],
        materials=[dict(id="m", kind="motif", intervals=[0], rhythm=[1])],
        parts=[dict(id="part-" + i, section="verse", track=i, material="m") for i in ids],
    )


def note(key, beat, midi, velocity=.45, **tech):
    data = dict(type="note", id=key, start_beat=beat, duration_beats=.5, midi=midi, velocity=velocity)
    if tech:
        data["instrument_performance"] = tech
    return data


def bind(score):
    return dict(format=score["format"], fingerprint=performance_score_fingerprint(score))


def revision(score):
    return dict(format="code-composer-revision-plan/v1", source_score=bind(score),
                meta=dict(id="louder", summary="Emphasize second chord"),
                critique=dict(observations=["Quiet ending"], preserve=["First bar"], acceptance=["Stronger attack"]),
                ops=[dict(op="scale_velocity", track="lead", start_beat=4, end_beat=8, factor=2)])


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("preset", ["natural", "balanced"])
@pytest.mark.parametrize("fixed", [True, False])
def test_soundboard_gain_and_first_actual_waveform_change(tmp_path, preset, fixed):
    song, score = prepare_project(source("piano", "piano.concert_grand_" + preset))
    score["tracks"][0]["events"] = [note("opening", 0, 60, .4)] + [
        note("chord-" + str(m), 4, m) for m in (48, 55, 60, 64, 67, 72)]
    for event in score["tracks"][0]["events"]:
        event["duration_beats"] = 1
    score["render"]["mix"]["tracks"][0]["gain"] = .32
    if not fixed:
        del score["render"]["piano_headroom_db"]
    out = render_revision_comparison_to_dir(song, score, revision(score), tmp_path)
    impact = out["comparison"]["impact"]
    assert impact["prefix_samples"] == 48000
    assert impact["prefix_equal"] is fixed
    assert (impact["first_changed_sample"] >= 48000) is fixed
    track = impact["tracks"]["lead"]
    assert not track["dry_equal"] and not track["renderer_changed"]
    assert track["before"]["piano_gain_policy"] == ("fixed" if fixed else "legacy_peak")
    assert (track["before"]["soundboard_gain"] == track["after"]["soundboard_gain"]) is fixed
    assert json.loads((tmp_path / "revision_comparison.json").read_text())["impact"] == impact


def test_preflight_and_guitar_overlap_preserve_intro(tmp_path):
    original = source("acoustic_guitar")
    song, score = prepare_project(original)
    assert "render_lock" not in original["instruments"][0]
    assert song["instruments"][0]["render_lock"]["preset"].endswith("steel_stateful_performance")
    events = score["tracks"][0]["events"]
    events.extend([
        note("hit", 0, 64, .65, string=1, fret=0, right_hand={"method":"finger"}),
        note("rise", .5, 67, .65, string=1, fret=3, left_hand={"technique":"hammer_on"}),
        note("fall", 1, 64, .65, string=1, fret=0, left_hand={"technique":"pull_off"}),
        note("g4", 4, 67),
    ])
    a = render_song_score_to_files(song, score, tmp_path / "before.wav")
    events.insert(-1, note("e4", 4, 64))
    b = render_song_score_to_files(song, score, tmp_path / "after.wav")
    assert np.array_equal(a["audio"][:48000], b["audio"][:48000])
    assert not np.array_equal(a["audio"], b["audio"])
    notes = b["render_ir"]["tracks"][0]["events"][-2:]
    assert [e["performance"]["guitar_realization"]["string"] for e in notes] == [2, 1]
    assert _mechanical_coverage(score, b)[0]
    notes[0]["performance"]["guitar_realization"]["string"] = 1
    assert not _mechanical_coverage(score, b)[0]
    events[-2]["instrument_performance"] = dict(string=1, fret=0)
    events[-1]["instrument_performance"] = dict(string=1, fret=3)
    with pytest.raises(ValueError, match="same-string conflict.*e4.*g4"):
        check_score(song, score)


def test_violins_are_accounted_separately_and_failed_check_sets_exit_status(tmp_path, monkeypatch):
    song, score = prepare_project(source("violin", "bowed.violin.modeled_admittance", ("high", "low")))
    for i, t in enumerate(score["tracks"]):
        t["events"] = [note(t["id"] + "-a", 0, (69, 62)[i])]
    res = render_song_score_to_files(song, score, tmp_path / "both.wav")
    assert _mechanical_coverage(score, res)[0]
    del res["violin_performance_reports"]["high"]
    ok, observed = _mechanical_coverage(score, res)
    assert not ok
    assert [x["passed"] for x in observed["reports"]] == [False, True]
    request = json.loads((ROOT / "examples/cr06/lantern_current_qa/qa_request.json").read_text())
    request["source_score"] = bind(score)
    def drop_first_report(*args, **kwargs):
        rendered = render_song_score_to_files(*args, **kwargs)
        del rendered["violin_performance_reports"]["high"]
        return rendered

    monkeypatch.setattr("code_composer.execution.qa.render_song_score_to_files", drop_first_report)
    args = [write(tmp_path / (name + ".json"), doc) for name, doc in
            (("song", song), ("score", score), ("request", request))]
    assert song_cli.main(["qa", *args, str(tmp_path / "qa")]) == 1
    report = json.loads((tmp_path / "qa/qa_report.json").read_text())
    assert report["integrity"]["failed_checks"] == ["mechanical_realization"]


def test_mix_automation_reuses_stems_but_changes_preview(tmp_path):
    song, score = prepare_project(source("piano"))
    score["tracks"][0]["events"] = [note("a", 0, 60), note("b", 4, 72)]

    def preview(cache):
        req = dict(format="code-composer-preview-request/v1", source_score=bind(score),
                   range=dict(start_bar=1, end_bar=2), tracks=["lead"], sample_rate=24000)
        return render_song_score_preview(song, score, req, tmp_path / "clip.wav", tmp_path / cache)

    first = preview("cache")
    route = score["render"]["mix"]["tracks"][0]
    route["automation"] = {k: [{"beat":0,"value":x}, {"beat":5,"value":y,"curve":"smooth"}]
                           for k, x, y in (("gain", 1, .5), ("pan", -.8, .8), ("reverb_send", 0, .3))}
    warm = preview("cache")
    cold = preview("fresh")
    assert warm["report"]["cache"]["hits"] == 1
    assert not np.array_equal(first["audio"], warm["audio"])
    assert np.array_equal(cold["audio"], warm["audio"])
    route["automation"]["pan"][-1]["beat"] = 9
    with pytest.raises(ValueError, match="automation"):
        check_score(song, score)


def test_prepare_and_checked_revision_cli(tmp_path):
    path = write(tmp_path / "input.json", source("piano"))
    out = tmp_path / "draft"
    assert song_cli.main(["prepare", path, str(out)]) == 0
    with pytest.raises(FileExistsError):
        song_cli.main(["prepare", path, str(out)])
    score = json.loads((out / "performance_score.json").read_text())
    assert score["tracks"][0]["events"] == []
    score["tracks"][0]["events"] = [note("note-one", 4, 67)]
    score_path = write(out / "performance_score.json", score)
    assert song_cli.main(["check", str(out / "song.json"), score_path]) == 0
    plan = revision(score)
    dest = tmp_path / "revised.json"
    args = ["revise", score_path, write(tmp_path / "plan.json", plan), str(dest),
            str(tmp_path / "record.json"), "--song", path]
    with pytest.raises(ValueError, match="fingerprint"):
        song_cli.main(args)
    assert not dest.exists()
    args[-1] = str(out / "song.json")
    assert song_cli.main(args) == 0
    assert json.loads(dest.read_text())["tracks"][0]["events"][0]["velocity"] == .9


def test_automation_change_reports_start_of_ramp_and_exact_excerpt(tmp_path):
    import wave
    song, score = prepare_project(source("piano"))
    score["tracks"][0]["events"] = [note("a", 0, 60), note("b", 4, 72)]
    plan = revision(score)
    plan["ops"] = [dict(op="set_mix_automation", track="lead", parameter="gain",
                        points=[{"beat":4,"value":1}, {"beat":6,"value":.5}])]
    result = render_revision_comparison_to_dir(song, score, plan, tmp_path)
    report = result["comparison"]
    impact = report["impact"]
    assert impact["tracks"]["lead"]["dry_equal"]
    assert impact["first_mix_change_sample"] == 48001
    assert impact["first_changed_pcm_sample"] >= 48001
    assert impact["prefix_equal"]
    clip = report["excerpt"]
    for side in ("before", "after"):
        with wave.open(str(tmp_path / (side + ".wav"))) as full, \
                wave.open(str(tmp_path / clip[side]["wav"])) as excerpt:
            full.setpos(clip["start_sample"])
            frames = clip["end_sample_exclusive"] - clip["start_sample"]
            assert excerpt.getnframes() == frames
            assert excerpt.readframes(frames) == full.readframes(frames)
