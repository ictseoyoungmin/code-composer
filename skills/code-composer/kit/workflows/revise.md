# Revise Workflow

1. Freeze the current Performance Score and compute its exact fingerprint.
2. Listen to the render and inspect evidence only to locate the narrowest musical problem.
3. Write a Composer-authored `code-composer-revision-plan/v1`:
   - describe the critique;
   - name what must remain unchanged;
   - state acceptance in musical terms;
   - select explicit revision operations.
4. Run:
   ```bash
   code-composer-song revise PERFORMANCE_SCORE.json REVISION_PLAN.json REVISED_SCORE.json REVISION_RECORD.json --song SONG.json
   ```
5. The runtime must reject the plan if the source score fingerprint does not match exactly.
6. For matched listening evidence, run:
   ```bash
   code-composer-song compare-revision SONG.json PERFORMANCE_SCORE.json REVISION_PLAN.json OUTPUT_DIR/
   ```
7. Listen to `before.wav` and `after.wav`. Use `revision_record.json` to verify only the intended score scope changed.
8. Accept, refine, or reopen from listening. Metric deltas are evidence only.

## Choosing operations

Each operation in `ops` names a `track`. Scope single-event edits with an
`event_id` from that track. The following fields are required in addition to
`op` and `track`. Use `schemas/revision_plan.schema.json` for exact shapes.

| Operation | Other fields | Effect |
|---|---|---|
| `set_pitch` | `event_id`, `midi` | Set note pitch to a MIDI integer from 0 through 127. |
| `move_event` | `event_id`, `start_beat` | Place any event at an absolute beat. |
| `set_duration` | `event_id`, `duration_beats` | Set a positive gate or control length. |
| `set_velocity` | `event_id`, `velocity` | Set note or drum strength from 0 through 1. |
| `set_articulation` | `event_id`, `articulation` | Replace the note articulation. |
| `set_expression` | `event_id`, `expression` | Replace the whole numeric expression map. Include the values to preserve. |
| `set_fingering` | `event_id`, `string`, `fret` | Set guitar string and fret while retaining other techniques. The final position must sound the final pitch. |
| `set_pedal_curve` | `event_id`, `points` | Replace the sustain pedal curve with increasing `offset_beats` and `position` pairs from zero through the pedal duration. |
| `set_strum_gesture` | `event_ids`, `strum` | Replace the shared gesture on all notes of the stroke. Supply stroke ID, direction and string endpoints. Per-string mute states remain intact. |
| `insert_event` | `event` | Add a complete Performance Score event with a fresh ID. |
| `remove_event` | `event_id` | Remove just that event, including a control or an instrument action if explicitly selected. |
| `replace_phrase` | `event_ids`, `events` | Replace only the selected IDs with complete events at absolute beats. Retained IDs may be reused. |
| `copy_phrase` | `event_ids`, `id_map`, `offset_beats` | Copy selections using the transforms described below. |
| `shift_register` | `start_beat`, `end_beat`, `octaves` | Transpose notes starting within the half-open range by one or two octaves up or down. |
| `scale_velocity` | `start_beat`, `end_beat`, `factor` | Scale note velocities within the same half-open range. Optional `event_ids` narrow the selection. |
| `thin_accompaniment` | `event_ids`, `reason` | Remove explicitly selected notes only. |
| `set_track_mix_gain`, `set_track_mix_pan`, `set_track_mix_reverb_send` | `gain`, `pan`, or `reverb_send`, respectively | Change just one track route parameter. |
| `set_mix_automation` | `parameter`, `points` | Replace one gain, pan or reverb_send lane. Supply increasing beat/value pairs with optional linear or smooth curve. An empty array clears the lane. |

## Copying and verifying a phrase

Map every selected event ID to a fresh ID in `id_map`. Use `target_track` to
copy into another existing track. The first selected onset moves by
`offset_beats`. Optional positive `time_scale` scales relative offsets,
durations and pedal point offsets around that onset. Optional
`transpose_semitones` affects pitches. Optional `velocity_factor` affects note
and drum velocities and caps them at 1. Copying strums or arpeggios also
requires a `gesture_id_map` naming new stroke and gesture IDs. Keep complete
groups together. Supply compatible fingering edits for transposed guitar notes.

Operations run in order on a copy. This lets one plan change a pitch and its
fret together, or resize a pedal and supply its new curve. The final score must
validate. Use the Song render or comparison to verify timeline bounds,
playability and instrument-specific constraints.

The record retains intermediate edits under `operations`. Its
`changed_event_ids` and `changed_mix_tracks` describe net differences.
`no_op_indices` lists zero-based operations that caused no change. If every
change cancels out, `no_op` is true and the original revision and fingerprint
are preserved. Keep that record as an audit result and skip publishing a new
score revision.

Analysis modules must never author or apply these operations. Do not use bundled
fixture note or rhythm values as revision ideas.

## Verify the audio

`compare-revision` writes full matched WAVs. For an edit with a known location,
`before_excerpt.wav` and `after_excerpt.wav` preserve the original PCM with
up to one surrounding bar on each side of the edited events. Use the full files
to hear sustained tails or changes across a longer automation lane.

The comparison distinguishes the first changed internal sample from the first
changed 16-bit PCM frame. The prefix check includes earlier changes from automation
ramps and explicit negative piano attack offsets. A change after an event ends
can be caused by resonance, a held pedal or effects. Check the dry hashes and
gain reports for other causes.
