#!/usr/bin/env python3
"""The Sounding Line. Original 6/8 chamber study for the v1.20 delivery checks."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from code_composer.core.song import song_fingerprint
from code_composer.execution import performance_score_fingerprint, run_song_score_qa_to_dir
from code_composer.export.delivery import export_external_delivery

TITLE = "The Sounding Line"
SUBSTITUTE = "Low bowed substitute using the synthetic warm violin preset in a lower register"
# Each row holds eight bars. The piano and low voice follow this harmonic plan.
SECTIONS = (
    ("soundings", 0.32, [6, 4, 1, 5, 6, 2, 4, 5]),
    ("crossing", 0.49, [1, 3, 4, 1, 2, 6, 4, 5]),
    ("swell", 0.74, [4, 5, 6, 3, 4, 2, 5, 5]),
    ("shore", 0.31, [6, 4, 1, 5, 2, 4, 5, 1]),
)
# Bass pitch, then a close upper piano voicing in ascending order.
VOICINGS = {
    1: (38, 57, 62, 66), 2: (40, 59, 64, 67), 3: (42, 57, 61, 66),
    4: (43, 59, 62, 67), 5: (45, 57, 61, 64), 6: (47, 59, 62, 66),
}
# (sounding MIDI pitch, eighths) per bar. Zero pitch is an authored rest.
FIRST = [
    [(0, 6)], [(0, 6)], [(0, 3), (66, 2), (69, 1)], [(73, 3), (71, 1), (69, 2)],
    [(71, 2), (74, 1), (78, 3)], [(76, 3), (74, 2), (71, 1)], [(67, 4), (69, 1), (71, 1)], [(69, 4), (0, 2)],
    [(0, 6)], [(0, 3), (69, 1), (71, 1), (73, 1)], [(74, 5), (0, 1)], [(73, 1), (74, 2), (78, 3)],
    [(79, 2), (78, 1), (76, 3)], [(74, 4), (71, 2)], [(0, 3), (71, 2), (74, 1)], [(76, 2), (73, 4)],
    [(74, 2), (79, 1), (78, 1), (76, 2)], [(73, 2), (76, 1), (81, 3)], [(78, 4), (74, 2)], [(73, 4), (0, 2)],
    [(71, 1), (74, 1), (79, 1), (83, 3)], [(81, 1), (79, 2), (76, 3)], [(74, 3), (73, 2), (71, 1)], [(69, 3), (0, 3)],
    [(0, 6)], [(0, 6)], [(0, 3), (66, 2), (69, 1)], [(73, 2), (76, 1), (74, 2), (73, 1)],
    [(71, 3), (67, 2), (64, 1)], [(67, 2), (71, 1), (74, 3)], [(76, 2), (74, 1), (73, 3)], [(74, 5), (0, 1)],
]
SECOND = [
    [(0, 6)], [(0, 3), (59, 2), (62, 1)], [(64, 1), (62, 3), (0, 2)], [(0, 6)],
    [(0, 6)], [(0, 3), (64, 1), (66, 1), (67, 1)], [(71, 3), (67, 3)], [(64, 3), (61, 2), (64, 1)],
    [(66, 2), (69, 1), (74, 3)], [(73, 3), (69, 2), (66, 1)], [(67, 2), (71, 1), (69, 1), (67, 2)], [(66, 3), (0, 3)],
    [(0, 6)], [(0, 3), (62, 2), (66, 1)], [(67, 3), (62, 3)], [(64, 4), (0, 2)],
    [(0, 3), (62, 2), (67, 1)], [(69, 3), (64, 2), (69, 1)], [(71, 2), (69, 1), (66, 3)], [(66, 2), (64, 1), (61, 3)],
    [(62, 3), (67, 3)], [(71, 3), (67, 2), (64, 1)], [(69, 3), (64, 3)], [(61, 3), (64, 2), (66, 1)],
    [(71, 2), (69, 1), (66, 3)], [(67, 2), (62, 1), (59, 3)], [(62, 4), (0, 2)], [(0, 6)],
    [(0, 6)], [(0, 3), (62, 1), (64, 1), (67, 1)], [(69, 3), (64, 3)], [(66, 4), (0, 2)],
]
# Independent dynamic arcs, with the second violin leading the middle entry.
DYNAMICS = [
    .28, .33, .37, .4, .48, .45, .39, .34,
    .49, .51, .55, .46, .57, .51, .42, .49,
    .56, .65, .62, .49, .7, .64, .56, .42,
    .39, .35, .33, .42, .37, .41, .38, .28,
]


def build_song():
    instruments = [
        ("keys", "piano", "Concert grand", "piano.concert_grand_balanced"),
        ("first", "violin", "Violin I", "bowed.violin.modeled_coupled"),
        ("second", "violin", "Violin II", "bowed.violin.modeled_continuous"),
        ("low", "low_bowed_substitute", SUBSTITUTE, "bowed.violin.synthetic_warm"),
    ]
    return {
        "format": "code-composer-song/v1",
        "meta": {"title": TITLE, "global_seed": 1200611},
        "intent": {"concept": "An answering duet above two slow pulses per bar.",
                   "notes": [SUBSTITUTE, "BPM counts eighth notes. Each phrase spans eight bars."]},
        "transport": {"bpm": 120, "meter": {"beats_per_bar": 6, "beat_unit": 8}},
        "tonal": {"root": "D", "scale": "major"},
        "sections": [{"id": name, "bars": 8, "energy": energy} for name, energy, _ in SECTIONS],
        "instruments": [
            {"id": name, "family": family, "name": label,
             "render_lock": {"preset": preset, "preset_version": "1.0.0"}}
            for name, family, label, preset in instruments
        ],
        "tracks": [
            {"id": "keys", "instrument": "keys", "function": "two-pulse-arpeggios"},
            {"id": "first", "instrument": "first", "function": "upper-call"},
            {"id": "second", "instrument": "second", "function": "lower-answer"},
            {"id": "low", "instrument": "low", "function": "low-bowed-substitute"},
        ],
        "materials": [{"id": name + "-changes", "kind": "progression",
                       "degrees": degrees, "rhythm": [6] * 8} for name, _, degrees in SECTIONS],
        "parts": [{"id": name + "-" + tid, "section": name, "track": tid,
                   "material": name + "-changes"} for name, _, _ in SECTIONS for tid, *_ in instruments],
    }


def _note(eid, beat, duration, pitch, strength, **extra):
    return {"id": eid, "type": "note", "start_beat": beat, "duration_beats": duration,
            "midi": pitch, "velocity": round(strength, 4), **extra}


def _violin(tid, bars):
    events = []
    for bar, phrase in enumerate(bars):
        offset = 0
        for pitch, units in phrase:
            if pitch:
                strength = DYNAMICS[bar] * (1 if offset in (0, 3) else .86)
                if tid == "second":
                    strength *= 1.08 if bar in (8, 9, 24, 25) else .83
                gap = .24 if offset + units == 6 and bar % 4 == 3 else .055
                events.append(_note(
                    f"{tid}-{bar+1}-{offset}", bar * 6 + offset, units - gap, pitch, strength,
                    articulation="legato" if units < 3 else "tenuto",
                    expression={"vibrato_depth_cents": 13 if units > 1 else 5,
                                "vibrato_rate_hz": 5.3 if tid == "first" else 5.0},
                ))
            offset += units
        if offset != 6:
            raise ValueError(f"{tid} bar {bar + 1} does not fill the meter")
    return events


def build_score(song):
    piano, low = [], []
    harmony = [d for _, _, degrees in SECTIONS for d in degrees]
    for bar, degree in enumerate(harmony):
        start = bar * 6
        root, inner, middle, high = VOICINGS[degree]
        strength = DYNAMICS[bar]
        if bar == 31:
            line = [(0, root), (1, inner), (2, middle), (3, high), (3, 69)]
        elif bar in (7, 15, 23, 30):
            line = [(0, root), (1, middle), (2, high), (3, inner), (3, middle)]
        elif 16 <= bar < 22:
            line = list(enumerate([root, inner, middle, high, middle, inner]))
        elif bar % 2:
            line = [(0, root), (1, middle), (3, inner), (4, high)]
        else:
            line = [(0, root), (1, inner), (2, middle), (3, high), (5, middle)]
        piano.append({
            "id": f"pedal-{bar+1}", "type": "sustain_pedal", "start_beat": start,
            "duration_beats": 6,
            "points": [{"offset_beats": offset, "position": level}
                       for offset, level in [(0, 0), (.13, .86), (5.45, .65), (5.91, 0), (6, 0)]],
        })
        for i, (offset, pitch) in enumerate(line):
            duration = 2.1 if offset in (0, 3) else .84
            piano.append(_note(f"key-{bar+1}-{i}", start + offset, duration, pitch,
                               strength * (.91 if offset in (0, 3) else .73)))
        if bar not in (0, 1, 7, 11, 19, 23, 24, 25):
            low.append(_note(f"bow-{bar+1}", start + .06, 5.4 if bar % 2 else 4.35,
                             root, strength * .78, articulation="legato",
                             expression={"vibrato_depth_cents": 7, "bow_noise_gain": .006}))
    tracks = {"keys": piano, "first": _violin("first", FIRST),
              "second": _violin("second", SECOND), "low": low}
    routes = [("keys", .74, 0, .14), ("first", .66, -.31, .19),
              ("second", .63, .33, .19), ("low", .39, .08, .12)]
    return {
        "format": "code-composer-performance-score/v1",
        "source_song": {"format": song["format"], "fingerprint": song_fingerprint(song)},
        "meta": {"title": TITLE, "revision": "chamber-1"},
        "tracks": [{"id": tid, "events": events} for tid, events in tracks.items()],
        "render": {
            "sample_rate": 24000, "tail_seconds": 2, "piano_headroom_db": 12,
            "mix": {"music_bus_gain": .94, "room_return_gain": .29, "master_gain": .86,
                    "tracks": [{"track": tid, "gain": gain, "pan": pan, "reverb_send": send}
                               for tid, gain, pan, send in routes]},
        },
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
        raise SystemExit(f"Chamber QA failed: {integrity['failed_checks']}")
    print("QA passed. Exporting aligned stems and MIDI.", flush=True)
    rendered = result["render_result"]
    delivery = export_external_delivery(rendered["resolved"], out / "delivery", reference_wav=result["wav_path"])
    manifest = delivery["manifest"]
    evidence = {
        "title": TITLE, "substitute": SUBSTITUTE, "integrity": integrity,
        "time_signature": manifest["midi"]["time_signature"],
        "seconds": manifest["stems"]["timeline_seconds"],
        "note_counts": {t["id"]: sum(e["type"] == "note" for e in t["events"]) for t in score["tracks"]},
        "hashes": manifest["hashes"], "listening_required": True,
    }
    if evidence["time_signature"] != [6, 8] or len(manifest["tracks"]) != 4 or evidence["seconds"] != 98:
        raise SystemExit("Delivery lost the meter, track count or timeline")
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
