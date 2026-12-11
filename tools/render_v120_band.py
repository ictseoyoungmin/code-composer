#!/usr/bin/env python3
"""Render and export Window Seat, the v1.20 five-player integration performance."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from code_composer.core.song import song_fingerprint
from code_composer.execution import build_qa_report, performance_score_fingerprint, render_song_score_to_files
from code_composer.export.delivery import export_external_delivery


BPM = 102
# One chord per bar. The band cuts out for a piano answer in bars 25–28.
FORM = [
    ("opening", "Em C G D", .34),
    ("verse", "Em C G D Em G Am B7", .55),
    ("lift", "C D Am B7", .68),
    ("refrain", "G D Em C G D Am B7", .86),
    ("break", "Em C Am B7", .26),
    ("return", "G D Em C Am C D B7", .90),
    ("coda", "Em C B7 Em", .35),
]
DEGREES = {"Em": 1, "G": 3, "Am": 4, "B7": 5, "C": 6, "D": 7}
# Bass root, guitar strings 4/3/2/1 in standard tuning, piano answer.
VOICES = {
    "Em": (28, (2, 0, 0, 0), (71, 76, 74, 67)),
    "C":  (36, (2, 0, 1, 0), (67, 72, 71, 64)),
    "G":  (31, (0, 0, 0, 3), (71, 74, 79, 78)),
    "D":  (38, (0, 2, 3, 2), (78, 74, 69, 66)),
    "Am": (33, (2, 2, 1, 0), (69, 72, 76, 79)),
    "B7": (35, (1, 2, 0, 2), (78, 75, 71, 69)),
}
# Family, preset, part, gain, pan, room send.
PLAYERS = {
    "steel": ("acoustic_guitar", "acoustic_guitar.steel_stateful_performance", "fingerstyle", .19, -.28, .08),
    "bass": ("bass", "bass.electric_finger_modeled", "syncopated roots", 1.16, 0., .01),
    "kit": ("drums", "drums.acoustic_kit_modeled", "backbeat", .64, 0., .055),
    "piano": ("piano", "piano.concert_grand_balanced", "hook and answer", 1.5, .10, .12),
    "pad": ("synth_pad", "generic.soft_pad", "sustained inner pair", .53, .22, .19),
}


def build_song():
    players_by_section = {"opening": ("steel", "piano"), "break": ("piano",), "coda": ("steel", "piano")}
    return {
        "format": "code-composer-song/v1",
        "meta": {"title": "Window Seat", "global_seed": 120003},
        "transport": {"bpm": BPM, "meter": {"beats_per_bar": 4, "beat_unit": 4}},
        "tonal": {"root": "E", "scale": "natural_minor"},
        "sections": [{"id": name, "bars": len(chords.split()), "energy": energy}
                     for name, chords, energy in FORM],
        "instruments": [
            {"id": key, "family": family, "render_lock": {"preset": preset, "preset_version": "1.0.0"}}
            for key, (family, preset, *_) in PLAYERS.items()
        ],
        "tracks": [{"id": key, "instrument": key, "function": player[2]}
                   for key, player in PLAYERS.items()],
        "materials": [{"id": name, "kind": "progression",
                       "degrees": [DEGREES[c] for c in chords.split()],
                       "rhythm": [4] * len(chords.split())} for name, chords, _ in FORM],
        "parts": [{"id": f"{name}-{key}", "track": key, "section": name, "material": name}
                  for name, _, _ in FORM for key in players_by_section.get(name, PLAYERS)],
    }


def _lane(*pairs):
    return [{"beat": beat, "value": value, "curve": "smooth"} for beat, value in pairs]


def build_score(song):
    parts = {key: [] for key in PLAYERS}
    bar = 0
    for section, progression, energy in FORM:
        chords = progression.split()
        full = section in ("refrain", "return")
        groove = full or section in ("verse", "lift")
        for i, chord in enumerate(chords):
            root, frets, melody = VOICES[chord]
            downbeat = 4 * bar
            final = bar == 39

            def add(track, at, length, kind="note", **fields):
                events = parts[track]
                events.append({"id": f"{track}-{len(events)+1}", "type": kind,
                               "start_beat": downbeat + at, "duration_beats": length, **fields})

            # The same melodic cell switches from a pickup to the downbeat in the refrain.
            if full:
                line = [(0, .84, 0), (1, .36, 1), (1.5, 1.12, 2), (3, .76, 3)]
                if section == "return" and i % 2 == 0:
                    line = [(0, 1.24, 2), (1.5, .40, 1), (2, .41, 2), (2.5, 1.25, 0)]
            elif final:
                line = [(0, 3.7, 3), (.025, 3.6, 0), (.055, 3.55, 1)]
            else:
                line = [(.5, .85, 0), (1.5, .42, 1), (2, 1.65, 2)] if i % 2 == 0 else [(0, 1.7, 1), (2.5, 1.25, 3)]
            for at, length, index in line:
                add("piano", at, length, midi=melody[index], velocity=.31 + .31 * energy - .023 * index)
            if section == "break":
                add("piano", 0, 2.7, midi=root + 12, velocity=.33)
                add("piano", .025, 2.2, midi=root + 19, velocity=.26)
            add("piano", 0, 4, "sustain_pedal", points=[
                {"offset_beats": b, "position": v}
                for b, v in [(0, 0), (.075, .78 if full else 1.), (2.82 if full else 3.5, .75), (4, 0)]
            ])

            if section != "break":
                # Alternating thumb and fingers, with an offbeat double stop on the return.
                pattern = [(0, 4), (.5, 2), (1.5, 3), (2, 1), (2.5, 2), (3.5, 3)]
                if full:
                    pattern = [(0, 4), (.5, 3), (.51, 2), (1.5, 1), (2, 4), (2.5, 2), (3.5, 3), (3.51, 1)]
                if final:
                    pattern = [(0, 4), (.04, 3), (.085, 2), (.14, 1)]
                for at, string in pattern:
                    fret = frets[4 - string]
                    pitch = (50, 55, 59, 64)[4 - string] + fret
                    add("steel", at, 3.6 if final else min(.81, 3.97 - at), midi=pitch,
                        velocity=.32 + .26 * energy + (.07 if string == 4 else 0),
                        instrument_performance={"string": string, "fret": fret,
                                                "right_hand": {"method": "thumb" if string == 4 else "finger"}})
                if section == "opening" and i >= 2:
                    add("steel", 3, .07, "instrument_action", action="body_tap", parameters={"strength": .51})

            if groove:
                add("bass", 0, 1.3, midi=root, velocity=.68)
                add("bass", 1.5, .34, midi=root + 7, velocity=.43)
                add("bass", 2, .87 if full else 1.5, midi=root + (12 if i % 2 else 0), velocity=.57)
                if full:
                    add("bass", 3.5, .41, midi=root + 7, velocity=.46)
                for at in ([0, 1.5, 2.5] if full else [0, 2]):
                    add("kit", at, .14, "drum", drum="kick", velocity=.69 if at == 0 else .53)
                for at in (1.012, 3.012):
                    add("kit", at, .14, "drum", drum="snare" if full else "snare_cross_stick", velocity=.60)
                for j in range(8):
                    add("kit", j * .5, .10, "drum", drum="hat_half_open" if j == 7 and full else "hat_closed",
                        velocity=(.22 if j % 2 else .31) + .09 * energy)
                if i == len(chords) - 1:
                    for j, drum in enumerate(("tom_high", "tom_mid", "tom_floor")):
                        add("kit", 3.25 + .25 * j, .18, "drum", drum=drum, velocity=.45 + .09 * j)
                if full and i == 0:
                    add("kit", 0, .65, "drum", drum="crash", velocity=.47)
            if full or section == "lift" or (section == "verse" and i >= 4):
                for pitch in (55 + frets[1], 59 + frets[2]):
                    add("pad", .04, 3.78, midi=pitch, velocity=.41)
            bar += 1

    automation = {
        "piano": {"gain": _lane((0, .94), (64, 1.), (95, .97), (96, 1.14), (111, 1.07), (112, 1.), (160, .84)),
                  "reverb_send": _lane((0, .12), (92, .09), (97, .29), (111, .19), (112, .1), (160, .26))},
        "steel": {"pan": _lane((0, -.12), (16, -.29), (64, -.34), (144, -.25), (160, -.08))},
        "pad": {"gain": _lane((0, .25), (48, .61), (64, 1.), (93, .9), (96, .1), (112, 1.), (144, .42))},
    }
    tracks = [{"track": key, "gain": gain, "pan": pan, "reverb_send": send,
               **({"automation": automation[key]} if key in automation else {})}
              for key, (_, _, _, gain, pan, send) in PLAYERS.items()]
    return {
        "format": "code-composer-performance-score/v1",
        "source_song": {"format": song["format"], "fingerprint": song_fingerprint(song)},
        "meta": {"title": song["meta"]["title"]},
        "tracks": [{"id": key, "events": sorted(events, key=lambda e: e["start_beat"])}
                   for key, events in parts.items()],
        "render": {"sample_rate": 24000, "tail_seconds": 2.8, "piano_headroom_db": 12,
                   "mix": {"tracks": tracks, "music_bus_gain": .94, "room_return_gain": .22, "master_gain": .9}},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=True)
    song = build_song()
    score = build_score(song)
    for filename, value in (("song.json", song), ("performance_score.json", score)):
        (out / filename).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    wav = out / "window_seat.wav"
    result = render_song_score_to_files(song, score, wav, plan_path=out / "plan.json", render_ir_path=out / "render_ir.json")
    audio = result["audio"]
    request = {
        "format": "code-composer-qa-request/v1",
        "source_score": {"format": score["format"], "fingerprint": performance_score_fingerprint(score)},
        "hard_policy": {"max_clipped_sample_ratio": 0, "require_exact_note_authority": True,
                        "require_provenance": True, "require_mechanical_realization": True},
        "evidence": {"focus": ["dynamics", "spectrum", "register", "masking"],
                     "parameters": {"rms_window_ms": 250, "spectrum_fft_size": 4096,
                                    "high_register_midi": 76, "close_register_semitones": 12}},
    }
    qa = build_qa_report(score, request, result, wav)
    (out / "qa_report.json").write_text(json.dumps(qa, indent=2) + "\n", encoding="utf-8")
    if qa["integrity"]["status"] != "PASS":
        raise ValueError(f"Band QA failed: {qa['integrity']['failed_checks']}")
    delivery = export_external_delivery(result["resolved"], out / "delivery", reference_wav=wav)
    manifest = delivery["manifest"]
    samples_per_beat = result["sr"] * 60 / BPM
    levels = {}
    for section in result["plan"]["sections"]:
        left = section["start_beat"]
        right = left + section["duration_beats"]
        segment = audio[round(left * samples_per_beat):round(right * samples_per_beat)]
        levels[section["id"]] = float(10 * np.log10(np.mean(segment ** 2)))
    stats = {
        "title": song["meta"]["title"],
        "integrity": qa["integrity"]["status"],
        "listening_required": True,
        "duration_seconds": len(audio) / result["sr"],
        "section_rms_dbfs": levels,
        "peak": float(np.max(np.abs(audio))),
        "rms": float(np.sqrt(np.mean(audio ** 2))),
        "clipped_samples": int(np.count_nonzero(np.abs(audio) >= 1.0)),
        "events": {t["id"]: len(t["events"]) for t in score["tracks"]},
        "automation_lanes": len(result["resolved"]["automation"]),
        "cc64_events": manifest["midi"]["cc64_events"],
        "omitted_events": manifest["midi"]["omitted_events"],
        "reference_sha256": manifest["hashes"]["reference_mix_sha256"],
    }
    if not np.isfinite(audio).all() or stats["clipped_samples"] or any(
        track["stem"]["frames"] != len(audio) or not track["stem"]["rms_float"] for track in manifest["tracks"]
    ):
        raise ValueError("audio or stem integrity failed")
    (out / "report.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
