#!/usr/bin/env python3
"""Render Postmark in June, an original five-player acoustic ballad in G major."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from code_composer.core.song import song_fingerprint
from code_composer.execution import performance_score_fingerprint, run_song_score_qa_to_dir
from code_composer.export.delivery import export_external_delivery


TITLE = "Postmark in June"
BPM = 80
# The guitar model reserves 2.2 seconds after the final release.
EXPECTED_SECONDS = 32 * 4 * 60 / BPM + 2.2
FORM = (
    ("opening", "G D/F# Em7 Cadd9", .30),
    ("verse", "G D/F# Em7 Bm7 Cadd9 G/B Am7 D", .44),
    ("lift", "Em7 Bm7 Cadd9 D", .58),
    ("refrain", "G D/F# Em7 Cadd9 G/B Cadd9 Am7 D", .75),
    ("reply", "Em7 Bm7 Cadd9 D", .47),
    ("closing", "G/B Cadd9 D G", .32),
)
# Degree, bass line, piano shell, guitar thumb string and frets on strings 6 to 1.
VOICES = {
    "G":     (1, 31, (47, 55, 62), 6, (3, 2, 0, 0, 0, 3)),
    "D/F#":  (5, 30, (45, 54, 62), 6, (2, None, 0, 2, 3, 2)),
    "Em7":   (6, 28, (47, 55, 62), 6, (0, 2, 2, 0, 3, 0)),
    "Cadd9": (4, 36, (48, 55, 64), 5, (None, 3, 2, 0, 3, 3)),
    "Bm7":   (3, 35, (47, 54, 62), 5, (None, 2, 4, 2, 3, 2)),
    "G/B":   (1, 35, (47, 55, 62), 5, (None, 2, 0, 0, 0, 3)),
    "Am7":   (2, 33, (48, 55, 64), 5, (None, 0, 2, 0, 1, 0)),
    "D":     (5, 38, (45, 54, 62), 4, (None, None, 0, 2, 3, 2)),
}
# The violin takes the opening piano figure up an octave in the refrain.
# Pairs give MIDI pitch and length in eighth notes. Zero marks a rest.
MELODY = (
    [(0, 8)], [(0, 8)], [(0, 6), (59, 1), (62, 1)], [(64, 3), (62, 3), (0, 2)],
    [(59, 2), (62, 1), (67, 4), (69, 1)], [(66, 3), (64, 1), (62, 4)],
    [(59, 1), (62, 1), (67, 2), (66, 1), (64, 3)], [(62, 5), (0, 2), (59, 1)],
    [(64, 4), (62, 2), (67, 2)], [(71, 3), (69, 1), (67, 2), (62, 2)],
    [(60, 2), (64, 2), (67, 1), (69, 3)], [(66, 2), (64, 1), (62, 3), (0, 2)],
    [(0, 1), (67, 2), (71, 1), (74, 4)], [(71, 3), (69, 2), (66, 3)],
    [(67, 1), (72, 3), (71, 1), (67, 3)], [(69, 5), (0, 2), (69, 1)],
    [(71, 2), (74, 1), (79, 4), (81, 1)], [(78, 3), (76, 1), (74, 4)],
    [(71, 1), (74, 1), (79, 2), (78, 1), (76, 3)], [(74, 2), (76, 4), (0, 2)],
    [(74, 3), (71, 1), (67, 3), (71, 1)], [(76, 2), (79, 2), (81, 2), (79, 1), (76, 1)],
    [(72, 3), (71, 1), (69, 1), (72, 3)], [(74, 2), (72, 1), (71, 1), (69, 3), (0, 1)],
    [(71, 3), (67, 3), (0, 2)], [(66, 2), (64, 1), (62, 3), (0, 2)],
    [(0, 8)], [(0, 6), (62, 1), (66, 1)],
    [(67, 2), (71, 1), (74, 3), (71, 2)], [(67, 3), (64, 3), (0, 2)],
    [(69, 2), (66, 2), (64, 1), (62, 3)], [(67, 6), (0, 2)],
)
# Preset, family, role, gain, pan, room send.
PLAYERS = {
    "piano": ("piano.concert_grand_balanced", "piano", "answers", 1.05, -.23, .15),
    "violin": ("bowed.violin.modeled_admittance", "violin", "melody", .78, -.045, .17),
    "guitar": ("acoustic_guitar.steel_stateful_performance", "acoustic_guitar", "fingerstyle", .23, .33, .095),
    "bass": ("bass.electric_finger_modeled", "bass", "descending line", .90, 0, .02),
    "drums": ("drums.acoustic_kit_modeled", "drums", "soft backbeat", .42, 0, .07),
}


def build_song():
    return {
        "format": "code-composer-song/v1",
        "meta": {"title": TITLE, "global_seed": 1200617},
        "intent": {"concept": "A descending bass supports a rising third and fourth. The piano answers the violin.",
                   "notes": ["Leave air between phrases. Let the steel strings ring through the last chord."]},
        "transport": {"bpm": BPM, "meter": {"beats_per_bar": 4, "beat_unit": 4}},
        "tonal": {"root": "G", "scale": "major"},
        "sections": [{"id": name, "bars": len(chords.split()), "energy": energy}
                     for name, chords, energy in FORM],
        "instruments": [{"id": tid, "family": family,
                         "render_lock": {"preset": preset, "preset_version": "1.0.0"}}
                        for tid, (preset, family, *_) in PLAYERS.items()],
        "tracks": [{"id": tid, "instrument": tid, "function": player[2]} for tid, player in PLAYERS.items()],
        "materials": [{"id": name, "kind": "progression", "degrees": [VOICES[c][0] for c in chords.split()],
                       "rhythm": [4] * len(chords.split())} for name, chords, _ in FORM],
        "parts": [{"id": f"{name}-{tid}", "section": name, "track": tid, "material": name}
                  for name, _, _ in FORM for tid in PLAYERS
                  if not (name == "opening" and tid in ("bass", "drums"))
                  and not (tid == "drums" and name in ("reply", "closing"))],
    }


def _violin(phrase, energy, add):
    cursor = 0
    for i, (pitch, units) in enumerate(phrase):
        if pitch:
            breath = i + 1 < len(phrase) and phrase[i + 1][0] == 0
            lift = .12 if breath else .018
            strength = (.27 + .53 * energy) * (1 if units > 1 else .83)
            add("violin", cursor / 2, units / 2 - lift, strength, midi=pitch,
                articulation="tenuto" if breath else "legato",
                expression={"vibrato_depth_cents": 15 if units > 2 else 6,
                            "vibrato_rate_hz": 5.1 + .4 * energy, "vibrato_onset_s": .19})
        cursor += units
    if cursor != 8:
        raise ValueError("Each phrase must fill a 4/4 bar")


def _piano(bar, shell, energy, add):
    lo, mid, hi = shell
    line = [(0, lo), (.5, mid), (1.5, hi)] if bar % 2 else [(0, lo), (.02, mid), (2.5, hi)]
    if 17 <= bar <= 24:
        line = [(0, lo), (.012, mid), (1.5, hi), (2.5, mid), (3, hi)]
    answers = {
        1: [(0, 59), (1, 62), (1.5, 67), (3.5, 69)],
        2: [(0, 66), (1.5, 64), (2, 62)],
        8: [(2.5, 69), (3, 66)], 12: [(3, 66), (3.5, 69)],
        16: [(2.5, 74), (3, 69)], 25: [(3, 71), (3.5, 74)],
        26: [(3, 69), (3.5, 66)], 27: [(0, 67), (1, 72), (1.5, 71), (2.5, 67), (3, 64)],
        28: [(0, 62), (.5, 66), (1, 69), (2, 66)],
    }
    if bar in answers:
        line = [(0, lo)] + answers[bar]
    if bar == 32:
        line = [(0, 43), (.018, 50), (.063, 59), (1, 62), (1.5, 67)]
    for i, (offset, pitch) in enumerate(line):
        duration = min(3.9 - offset, 1.55 if i == 0 or bar == 32 else .73)
        add("piano", offset, duration, (.25 + .34 * energy) * (1.12 if pitch > 61 else .86), midi=pitch)
    add("piano", 0, 4, None, kind="sustain_pedal", points=[
        {"offset_beats": beat, "position": position}
        for beat, position in [(0, 0), (.09, .86), (3.52, .73), (3.94, 0), (4, 0)]
    ])


def _guitar(bar, thumb, frets, energy, add):
    # Let the thumb anticipate the inner voice. The refrain uses paired fingers.
    line = [(0, thumb), (.52, 3), (1.5, 2), (2.02, 1), (3, 3)]
    if bar in (1, 2, 26, 27):
        line = [(0, thumb), (1.02, 3), (2.5, 2)]
    elif 17 <= bar <= 24:
        line = [(0, thumb), (.51, 3), (.51, 2), (1.5, 1), (2, thumb), (2.53, 3), (3, 2), (3.5, 1)]
    elif bar == 32:
        line = [(0, 6), (.041, 4), (.09, 3), (.14, 2), (.22, 1)]
    # On the two dominant turnarounds, pull the suspended G down to F sharp.
    pull = bar in (12, 16, 28)
    if pull:
        line = [(0, thumb), (.51, 3), (1.5, 1), (1.75, 2), (2, 1), (3, 3)]
    for offset, string in line:
        fret = 3 if pull and offset == 1.5 else frets[6 - string]
        perf = {"string": string, "fret": fret}
        if pull and offset == 2:
            perf["left_hand"] = {"technique": "pull_off"}
        else:
            perf["right_hand"] = {"method": "thumb" if string >= 4 else "finger",
                                  "pluck_position": .23 if string >= 4 else .18}
        duration = 3.78 - offset if bar == 32 else min(1.24, 3.95 - offset)
        if pull and offset == 1.5:
            duration = .50
        pitch = (40, 45, 50, 55, 59, 64)[6 - string] + fret
        add("guitar", offset, duration, .24 + .31 * energy + (.048 if string == thumb else 0),
            midi=pitch, instrument_performance=perf)


def _rhythm(bar, root, energy, add):
    if 5 <= bar <= 29:
        add("bass", 0, 2.91 if bar < 13 or bar > 24 else 1.78, .35 + .37 * energy, midi=root)
        if 13 <= bar <= 24:
            add("bass", 2, 1.21, .31 + .29 * energy, midi=root + (12 if bar % 2 == 0 else 0))
        if bar in (8, 12, 16, 20, 24):
            add("bass", 3.5, .39, .43, midi={8:35, 12:30, 16:30, 20:36, 24:30}[bar])
    if not 9 <= bar <= 24:
        return
    full = 17 <= bar <= 24
    add("drums", 0, .21, .28 + .38 * energy, kind="drum", drum="kick")
    if full:
        add("drums", 2 if bar % 2 else 2.5, .19, .42, kind="drum", drum="kick")
    for offset in ((1.016, 3.016) if bar >= 13 else (2.016,)):
        add("drums", offset, .15, .42 if full else .31, kind="drum",
            drum="snare" if full else "snare_cross_stick")
    for eighth in range(0, 8, 1 if full else 2):
        if bar == 24 and eighth > 5:
            break
        add("drums", eighth / 2 + (.017 if eighth % 2 else 0), .085,
            .15 if eighth % 2 else .24, kind="drum", drum="hat_closed")
    if bar == 17:
        add("drums", 0, .75, .30, kind="drum", drum="crash")


def build_score(song):
    tracks = {tid: [] for tid in PLAYERS}
    bar = 0
    for _, chords, energy in FORM:
        for chord in chords.split():
            bar += 1

            def add(track, offset, duration, velocity, *, kind="note", **fields):
                events = tracks[track]
                event = {"id": f"{track}-{bar}-{len(events)}", "type": kind,
                         "start_beat": 4 * (bar - 1) + offset, "duration_beats": round(duration, 5), **fields}
                if velocity is not None:
                    event["velocity"] = round(velocity, 5)
                events.append(event)

            _, root, shell, thumb, frets = VOICES[chord]
            _violin(MELODY[bar - 1], energy, add)
            _piano(bar, shell, energy, add)
            _guitar(bar, thumb, frets, energy, add)
            _rhythm(bar, root, energy, add)
    routes = [{"track": tid, "gain": gain, "pan": pan, "reverb_send": send}
              for tid, (_, _, _, gain, pan, send) in PLAYERS.items()]
    return {
        "format": "code-composer-performance-score/v1",
        "source_song": {"format": song["format"], "fingerprint": song_fingerprint(song)},
        "meta": {"title": TITLE, "revision": "ballad-1"},
        "tracks": [{"id": tid, "events": sorted(events, key=lambda event: event["start_beat"])}
                   for tid, events in tracks.items()],
        "render": {"sample_rate": 24000, "tail_seconds": 2, "piano_headroom_db": 12,
                   "mix": {"music_bus_gain": .95, "room_return_gain": .3, "master_gain": .85, "tracks": routes}},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=True)
    song = build_song()
    score = build_score(song)
    for name, data in (("song", song), ("performance_score", score)):
        (out / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    request = {
        "format": "code-composer-qa-request/v1",
        "source_score": {"format": score["format"], "fingerprint": performance_score_fingerprint(score)},
        "hard_policy": {"max_clipped_sample_ratio": 0, "require_exact_note_authority": True,
                        "require_provenance": True, "require_mechanical_realization": True},
        "evidence": {"focus": ["dynamics", "spectrum", "register", "phrase_continuity", "masking"],
                     "parameters": {"rms_window_ms": 250, "spectrum_fft_size": 4096,
                                    "high_register_midi": 76, "close_register_semitones": 12}},
    }
    result = run_song_score_qa_to_dir(song, score, request, out / "qa")
    integrity = result["report"]["integrity"]
    if integrity["status"] != "PASS":
        raise SystemExit(f"Ballad QA failed: {integrity['failed_checks']}")
    print("QA passed. Exporting aligned stems and MIDI.", flush=True)
    delivery = export_external_delivery(result["render_result"]["resolved"], out / "delivery",
                                        reference_wav=result["wav_path"])
    manifest = delivery["manifest"]
    evidence = {
        "title": TITLE, "integrity": integrity,
        "time_signature": manifest["midi"]["time_signature"], "cc64_events": manifest["midi"]["cc64_events"],
        "seconds": manifest["stems"]["timeline_seconds"], "metrics": result["render_result"]["metrics"],
        "event_counts": {t["id"]: len(t["events"]) for t in score["tracks"]},
        "hashes": manifest["hashes"], "listening_required": True,
    }
    if (evidence["time_signature"] != [4, 4] or len(manifest["tracks"]) != 5
            or evidence["seconds"] != EXPECTED_SECONDS or evidence["cc64_events"] < 64
            or any(t["stem"]["frames"] != round(EXPECTED_SECONDS * 24000) or not t["stem"]["rms_float"] for t in manifest["tracks"])):
        raise SystemExit("Delivery lost a track, meter, pedal or timeline")
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
