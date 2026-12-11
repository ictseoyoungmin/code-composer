"""CR04 Composer-authored Performance Score revision operations.

Analysis may provide evidence, but it never chooses or applies an operation.
Every plan binds to one exact source Performance Score fingerprint.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
from typing import Any

from ..performance.guitar.fingering import MAX_FRET, resolve_fingering
from ..performance.guitar.strum import _STRUM_COMMON_FIELDS, _normalized_common
from .performance_score import (
    _validate_automation,
    _validate_event,
    performance_score_fingerprint,
    validate_performance_score,
)


REVISION_PLAN_FORMAT = "code-composer-revision-plan/v1"
REVISION_RECORD_FORMAT = "code-composer-revision-record/v1"
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class PerformanceRevisionError(ValueError):
    pass


def _fail(path: str, message: str) -> None:
    raise PerformanceRevisionError(f"{path}: {message}")


def _strict(obj: dict, path: str, *, required=(), optional=()) -> None:
    if not isinstance(obj, dict):
        _fail(path, "must be an object")
    missing = set(required) - set(obj)
    if missing:
        _fail(path, f"missing field(s): {sorted(missing)}")
    unknown = set(obj) - set(required) - set(optional)
    if unknown:
        _fail(path, f"unknown field(s): {sorted(unknown)}")


def _string(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(path, "must be a non-empty string")
    return value


def _identifier(value: Any, path: str) -> str:
    value = _string(value, path)
    if not _ID_RE.fullmatch(value):
        _fail(path, "must match [A-Za-z0-9][A-Za-z0-9._-]*")
    return value


def _number(value: Any, path: str, lo=None, hi=None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, "must be numeric")
    try:
        out = float(value)
    except Exception as exc:
        raise PerformanceRevisionError(f"{path}: must be numeric") from exc
    if not math.isfinite(out):
        _fail(path, "must be finite")
    if lo is not None and out < lo:
        _fail(path, f"must be >= {lo}")
    if hi is not None and out > hi:
        _fail(path, f"must be <= {hi}")
    return out


def _integer(value: Any, path: str, lo=None, hi=None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(path, "must be an integer")
    if lo is not None and value < lo:
        _fail(path, f"must be >= {lo}")
    if hi is not None and value > hi:
        _fail(path, f"must be <= {hi}")
    return int(value)


def _sha256(value: Any, path: str) -> str:
    value = _string(value, path)
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        _fail(path, "must be lowercase sha256 hex")
    return value


def _string_array(value: Any, path: str, *, nonempty=False) -> list[str]:
    if not isinstance(value, list) or (nonempty and not value):
        _fail(path, "must be a non-empty array" if nonempty else "must be an array")
    out = []
    for i, item in enumerate(value):
        out.append(_string(item, f"{path}[{i}]"))
    return out


def validate_revision_plan(plan: dict[str, Any]) -> None:
    _strict(
        plan,
        "plan",
        required={"format", "source_score", "meta", "critique", "ops"},
    )
    if plan["format"] != REVISION_PLAN_FORMAT:
        _fail("format", f"must equal {REVISION_PLAN_FORMAT!r}")

    source = plan["source_score"]
    _strict(source, "source_score", required={"format", "fingerprint"})
    if source["format"] != "code-composer-performance-score/v1":
        _fail("source_score.format", "must be code-composer-performance-score/v1")
    _sha256(source["fingerprint"], "source_score.fingerprint")

    meta = plan["meta"]
    _strict(meta, "meta", required={"id", "summary"})
    _identifier(meta["id"], "meta.id")
    _string(meta["summary"], "meta.summary")

    critique = plan["critique"]
    _strict(critique, "critique", required={"observations", "preserve", "acceptance"})
    _string_array(critique["observations"], "critique.observations", nonempty=True)
    _string_array(critique["preserve"], "critique.preserve", nonempty=True)
    _string_array(critique["acceptance"], "critique.acceptance", nonempty=True)

    ops = plan["ops"]
    if not isinstance(ops, list) or not ops:
        _fail("ops", "must be a non-empty array")

    for i, op in enumerate(ops):
        path = f"ops[{i}]"
        if not isinstance(op, dict):
            _fail(path, "must be an object")
        kind = op.get("op")
        if not isinstance(kind, str):
            _fail(f"{path}.op", "must be a string")
        try:
            _validate_operation(op, kind, path)
        except PerformanceRevisionError:
            raise
        except ValueError as exc:
            raise PerformanceRevisionError(f"{path}: {exc}") from exc


_EVENT_FIELDS = {
    "set_pitch": "midi",
    "set_velocity": "velocity",
    "set_duration": "duration_beats",
    "move_event": "start_beat",
    "set_articulation": "articulation",
    "set_expression": "expression",
    "set_pedal_curve": "points",
}
_MIX_LIMITS = {"gain": (0, 2), "pan": (-1, 1), "reverb_send": (0, 1)}
_MIX_FIELDS = {f"set_track_mix_{key}": key for key in _MIX_LIMITS}
_COPY_OPTIONS = {"target_track", "transpose_semitones", "time_scale", "velocity_factor", "gesture_id_map"}


def _validate_mapping(mapping, path, *, event_ids=None):
    if not isinstance(mapping, dict) or not mapping:
        _fail(path, "must be a non-empty ID map")
    check = _identifier if event_ids is not None else _string
    for old, new in mapping.items():
        check(old, path)
        check(new, path)
    if len(set(mapping.values())) != len(mapping):
        _fail(path, "new IDs must be unique")
    if event_ids is not None and set(mapping) != set(event_ids):
        _fail(path, "must map each selected event exactly once")


def _validate_operation(op, kind, path):
    def fields(*required, optional=()):
        _strict(op, path, required={"op", "track", *required}, optional=optional)
        _identifier(op["track"], f"{path}.track")
        if "event_id" in op:
            _identifier(op["event_id"], f"{path}.event_id")
        if "event_ids" in op:
            ids = _string_array(op["event_ids"], f"{path}.event_ids", nonempty=True)
            for item in ids:
                _identifier(item, f"{path}.event_ids")
            if len(set(ids)) != len(ids):
                _fail(f"{path}.event_ids", "must be unique")

    if kind in _MIX_FIELDS:
        field = _MIX_FIELDS[kind]
        fields(field)
        _number(op[field], f"{path}.{field}", *_MIX_LIMITS[field])
    elif kind == "set_mix_automation":
        fields("parameter", "points")
        name = _string(op["parameter"], f"{path}.parameter")
        if name not in _MIX_LIMITS:
            _fail(path, "unknown automation parameter")
        if op["points"] != []:
            _validate_automation({name: op["points"]}, path)
    elif kind in ("shift_register", "scale_velocity"):
        if kind == "shift_register":
            fields("start_beat", "end_beat", "octaves")
            if not _integer(op["octaves"], f"{path}.octaves", -2, 2):
                _fail(f"{path}.octaves", "must not be zero")
        else:
            fields("start_beat", "end_beat", "factor", optional={"event_ids"})
            _number(op["factor"], f"{path}.factor", 0.1, 2.0)
        start = _number(op["start_beat"], f"{path}.start_beat", 0)
        if _number(op["end_beat"], f"{path}.end_beat", 0) <= start:
            _fail(path, "end_beat must be greater than start_beat")
    elif kind == "thin_accompaniment":
        fields("event_ids", "reason")
        _string(op["reason"], f"{path}.reason")
    elif kind == "remove_event":
        fields("event_id")
    elif kind in ("insert_event", "replace_phrase"):
        if kind == "insert_event":
            fields("event")
            events = [op["event"]]
        else:
            fields("event_ids", "events")
            events = op["events"]
        if not isinstance(events, list) or not events:
            _fail(path, "expected one or more replacement events")
        for i, event in enumerate(events):
            if not isinstance(event, dict):
                _fail(path, "event must be an object")
            _validate_event(event, f"{path}.events[{i}]")
        if len({e["id"] for e in events}) != len(events):
            _fail(path, "duplicate event id in replacement")
    elif kind == "copy_phrase":
        fields("event_ids", "id_map", "offset_beats", optional=_COPY_OPTIONS)
        _validate_mapping(op["id_map"], f"{path}.id_map", event_ids=op["event_ids"])
        if "gesture_id_map" in op:
            _validate_mapping(op["gesture_id_map"], f"{path}.gesture_id_map")
        if "target_track" in op:
            _identifier(op["target_track"], f"{path}.target_track")
        _number(op["offset_beats"], f"{path}.offset_beats")
        _integer(op.get("transpose_semitones", 0), f"{path}.transpose_semitones", -127, 127)
        _number(op.get("velocity_factor", 1), f"{path}.velocity_factor", 0, 2)
        if _number(op.get("time_scale", 1), f"{path}.time_scale") <= 0:
            _fail(path, "time_scale must be positive")
    elif kind == "set_fingering":
        fields("event_id", "string", "fret")
        _integer(op["string"], f"{path}.string", 1, 6)
        _integer(op["fret"], f"{path}.fret", 0, MAX_FRET)
    elif kind == "set_strum_gesture":
        fields("event_ids", "strum")
        if len(op["event_ids"]) < 2:
            _fail(path, "a strum requires at least two notes")
        _strict(op["strum"], f"{path}.strum",
                required={"stroke_id", "direction", "from_string", "to_string"},
                optional=_STRUM_COMMON_FIELDS)
        _normalized_common(op["strum"])
        for name, value in op["strum"].items():
            if name not in ("stroke_id", "direction"):
                _number(value, f"{path}.strum.{name}")
    elif kind in _EVENT_FIELDS:
        key = _EVENT_FIELDS[kind]
        fields("event_id", key)
        value = op[key]
        where = f"{path}.{key}"
        if key == "midi":
            _integer(value, where, 0, 127)
        elif key == "velocity":
            _number(value, where, 0, 1)
        elif key == "start_beat":
            _number(value, where, 0)
        elif key == "duration_beats":
            _number(value, where, 1e-9)
        elif key == "articulation":
            _string(value, where)
        elif key == "expression":
            if not isinstance(value, dict):
                _fail(where, "must be an expression object")
            for k, v in value.items():
                _string(k, where)
                _number(v, f"{where}.{k}")
        elif key == "points":
            if not isinstance(value, list) or len(value) < 2:
                _fail(where, "must contain at least two pedal points")
            previous = None
            for point in value:
                _strict(point, where, required={"offset_beats", "position"})
                beat = _number(point["offset_beats"], where, 0)
                _number(point["position"], where, 0, 1)
                if (previous is None and beat != 0) or (previous is not None and beat <= previous):
                    _fail(where, "offsets must increase from zero")
                previous = beat
    else:
        _fail(f"{path}.op", "unsupported revision operation")


def canonical_revision_plan_json(plan: dict[str, Any]) -> str:
    validate_revision_plan(plan)
    return json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def revision_plan_fingerprint(plan: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_revision_plan_json(plan).encode("utf-8")).hexdigest()


def _mix_edit(route, op):
    if op["op"] == "set_mix_automation":
        field = "automation"
        value = dict(route.get(field, {}))
        parameter = op["parameter"]
        if op["points"]:
            value[parameter] = deepcopy(op["points"])
        else:
            value.pop(parameter, None)
        value = value or None
    else:
        field = _MIX_FIELDS[op["op"]]
        value = float(op[field])
    before = route.get(field)
    if before == value:
        return []
    if value is None:
        route.pop(field)
    else:
        route[field] = value
    return [{"track": op["track"], "field": f"mix.{field}", "before": before, "after": value}]


def _selection(events, op, path):
    kind = op["op"]
    if kind in ("scale_velocity", "shift_register"):
        selected = set(op.get("event_ids", ()))
        matches = [
            e for e in events.values()
            if e["type"] == "note" and op["start_beat"] <= float(e["start_beat"]) < op["end_beat"]
            and (not selected or e["id"] in selected)
        ]
        missing = selected - {e["id"] for e in matches}
        if missing:
            _fail(path, f"{kind} unknown/out-of-range event id(s): {sorted(missing)}")
        if not matches:
            _fail(path, f"{kind} matched no note events")
        return matches
    ids = [op["event_id"]] if "event_id" in op else op.get("event_ids", [])
    missing = [eid for eid in ids if eid not in events]
    if missing:
        _fail(path, f"unknown event id(s) on {op['track']}: {missing}")
    return [events[eid] for eid in ids]


def _gesture_ids(events, path):
    for event in events:
        performance = event.get("instrument_performance", {})
        for gesture, key in (("strum", "stroke_id"), ("arpeggio", "gesture_id")):
            if gesture in performance:
                payload = performance[gesture]
                if not isinstance(payload, dict):
                    _fail(path, f"malformed {gesture} in {event['id']}")
                yield _string(payload.get(key), f"{path}.{gesture}.{key}")


def _copy_events(op, selected, path):
    anchor = min(float(e["start_beat"]) for e in selected)
    scale = op.get("time_scale", 1)
    mapping = op.get("gesture_id_map", {})
    used = set()
    copies = []
    for event in selected:
        clone = deepcopy(event)
        clone["id"] = op["id_map"][event["id"]]
        start = float(event["start_beat"])
        clone["start_beat"] = anchor + op["offset_beats"] + (start - anchor) * scale
        if scale != 1:
            clone["duration_beats"] = float(event["duration_beats"]) * scale
            for point in clone.get("points", ()):
                point["offset_beats"] = float(point["offset_beats"]) * scale
        if "midi" in clone:
            clone["midi"] += op.get("transpose_semitones", 0)
        if "velocity" in clone and op.get("velocity_factor", 1) != 1:
            clone["velocity"] = min(1.0, float(clone["velocity"]) * op["velocity_factor"])
        performance = clone.get("instrument_performance", {})
        for gesture, key in (("strum", "stroke_id"), ("arpeggio", "gesture_id")):
            if gesture in performance:
                payload = performance[gesture]
                old = payload.get(key) if isinstance(payload, dict) else None
                if not isinstance(old, str) or old not in mapping or mapping[old] == old:
                    _fail(path, f"gesture_id_map requires a new ID for {key} {old!r}")
                payload[key] = mapping[old]
                used.add(old)
        copies.append(clone)
    if set(mapping) != used:
        _fail(path, "gesture_id_map contains unselected gestures")
    return copies


def _change_field(event, op, path):
    kind = op["op"]
    if kind == "scale_velocity":
        before = float(event["velocity"])
        value = before if op["factor"] == 1 else round(min(1.0, before * op["factor"]), 9)
        return "velocity", value
    if kind == "shift_register":
        value = int(event["midi"]) + 12 * op["octaves"]
        if not 0 <= value <= 127:
            _fail(path, f"event {event['id']} would leave MIDI range")
        return "midi", value
    if kind in ("set_fingering", "set_strum_gesture"):
        if event["type"] != "note":
            _fail(path, f"{kind} requires note events")
        performance = deepcopy(event.get("instrument_performance", {}))
        if kind == "set_fingering":
            performance.update(string=op["string"], fret=op["fret"])
        else:
            if "arpeggio" in performance or not isinstance(performance.get("right_hand"), dict):
                _fail(path, "strum requires authored right_hand and cannot coexist with arpeggio")
            previous = performance.get("strum", {})
            strum = deepcopy(op["strum"])
            if "state" in previous:
                strum["state"] = previous["state"]
            performance["strum"] = strum
        return "instrument_performance", performance
    key = _EVENT_FIELDS[kind]
    if key in ("articulation", "expression"):
        if event["type"] != "note":
            _fail(path, f"{kind} requires a note")
    elif key not in event:
        _fail(path, f"{kind} cannot target {event['type']} event {event['id']}")
    return key, deepcopy(op[key])


def _event_edits(tracks, owners, op, path):
    tid, kind = op["track"], op["op"]
    events = tracks[tid]
    selected = _selection(events, op, path)
    changes = []

    if kind in ("insert_event", "replace_phrase", "copy_phrase", "thin_accompaniment", "remove_event"):
        if kind == "insert_event":
            incoming = [deepcopy(op["event"])]
        elif kind == "replace_phrase":
            incoming = deepcopy(op["events"])
        elif kind == "copy_phrase":
            incoming = _copy_events(op, selected, path)
            gesture_ids = op.get("gesture_id_map", {})
            if gesture_ids:
                others = (e for eid, e in events.items() if eid not in op["id_map"])
                if set(gesture_ids).intersection(_gesture_ids(others, path)):
                    _fail(path, "copy_phrase must select each complete gesture")
            tid = op.get("target_track", tid)
            if tid not in tracks:
                _fail(path, f"unknown target track: {tid}")
            events = tracks[tid]
            if gesture_ids and set(gesture_ids.values()).intersection(_gesture_ids(events.values(), path)):
                _fail(path, "gesture_id_map must use fresh target IDs")
            selected = []
        else:
            if kind == "thin_accompaniment" and any(e["type"] != "note" for e in selected):
                _fail(path, "thin_accompaniment may remove note events only")
            incoming = []
        removed = {e["id"] for e in selected}
        replacements = {e["id"]: e for e in incoming}
        for eid in replacements:
            if eid in owners and eid not in removed:
                _fail(path, f"duplicate event id: {eid}")
        # Retained IDs keep their stable position among simultaneous events.
        for eid in dict.fromkeys([e["id"] for e in selected] + list(replacements)):
            old, new = events.get(eid), replacements.get(eid)
            if old == new:
                continue
            if new is None:
                del events[eid], owners[eid]
            else:
                events[eid], owners[eid] = new, tid
            changes.append({"track": tid, "event_id": eid, "field": "event",
                            "before": deepcopy(old), "after": deepcopy(new)})
        return changes

    if kind == "set_strum_gesture":
        if len({float(e["start_beat"]) for e in selected}) != 1:
            _fail(path, "strum notes must share an onset")
        strokes = {op["strum"]["stroke_id"], *_gesture_ids(selected, path)}
        ids = set(op["event_ids"])
        others = (e for eid, e in events.items() if eid not in ids)
        if strokes.intersection(_gesture_ids(others, path)):
            _fail(path, "select all notes belonging to each affected stroke")

    for event in selected:
        key, value = _change_field(event, op, path)
        before = event.get(key)
        if before != value:
            event[key] = value
            changes.append({"event_id": event["id"], "field": key, "before": before, "after": value})
    return changes


def _event_map(score):
    return {e["id"]: (t["id"], e) for t in score["tracks"] for e in t["events"]}


def _mix_map(score):
    return {r["track"]: r for r in score["render"]["mix"]["tracks"]}


def apply_revision_plan(score: dict, plan: dict) -> tuple[dict, dict]:
    before_fp = performance_score_fingerprint(score)
    validate_revision_plan(plan)
    expected = plan["source_score"]["fingerprint"]
    if before_fp != expected:
        raise PerformanceRevisionError(
            f"source score fingerprint mismatch: expected {expected}, got {before_fp}"
        )

    # Apply operations in order to detached, ID-addressable state. Validate the
    # complete result so related changes such as a pitch and its fret are atomic.
    out = deepcopy(score)
    tracks = {t["id"]: {e["id"]: e for e in t["events"]} for t in out["tracks"]}
    before = _event_map(score)
    owners = {eid: tid for eid, (tid, _) in before.items()}
    routes = _mix_map(out)
    operations = []
    for index, op in enumerate(plan["ops"]):
        path = f"ops[{index}]"
        if op["track"] not in tracks:
            _fail(path, f"unknown track: {op['track']}")
        if op["op"] in _MIX_FIELDS or op["op"] == "set_mix_automation":
            changes = _mix_edit(routes[op["track"]], op)
        else:
            changes = _event_edits(tracks, owners, op, path)
        operations.append({"index": index, "op": op["op"], "track": op["track"], "changes": changes})

    for track in out["tracks"]:
        track["events"] = sorted(tracks[track["id"]].values(), key=lambda e: float(e["start_beat"]))
    after = _event_map(out)
    changed_ids = sorted(eid for eid in before.keys() | after.keys() if before.get(eid) != after.get(eid))
    changed_mix = sorted(tid for tid, route in _mix_map(score).items() if route != routes[tid])
    no_op = not changed_ids and not changed_mix
    if no_op:
        out = deepcopy(score)
    else:
        out["meta"]["revision"] = plan["meta"]["id"]
        try:
            validate_performance_score(out)
            for eid in changed_ids:
                if eid not in after:
                    continue
                _, event = after[eid]
                perf = event.get("instrument_performance", {})
                if "string" in perf or "fret" in perf:
                    resolve_fingering(event["midi"], perf)
        except ValueError as exc:
            raise PerformanceRevisionError(f"invalid revised score: {exc}") from exc

    record = {
        "format": REVISION_RECORD_FORMAT,
        "revision_id": plan["meta"]["id"],
        "summary": plan["meta"]["summary"],
        "source_score_fingerprint": before_fp,
        "revision_plan_fingerprint": revision_plan_fingerprint(plan),
        "after_score_fingerprint": performance_score_fingerprint(out),
        "source_song_fingerprint": score["source_song"]["fingerprint"],
        "critique": deepcopy(plan["critique"]),
        "operations": deepcopy(operations),
        "no_op_indices": [item["index"] for item in operations if not item["changes"]],
        "no_op": no_op,
        "changed_event_ids": changed_ids,
        "changed_mix_tracks": changed_mix,
    }
    return out, record


__all__ = [
    "REVISION_PLAN_FORMAT",
    "REVISION_RECORD_FORMAT",
    "PerformanceRevisionError",
    "validate_revision_plan",
    "canonical_revision_plan_json",
    "revision_plan_fingerprint",
    "apply_revision_plan",
]
