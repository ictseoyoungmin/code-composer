# Song Contract Workflow

For new work, write the Song and run `code-composer-song prepare SONG.json DRAFT`. Continue with both files in DRAFT. The pinned Song fingerprint binds the score. Fill the empty event lists with your performance.

New drafts set `render.piano_headroom_db` to 12. The allowed range is 0 to 36 dB. Omission retains legacy peak-dependent scaling. Explicit preset locks are retained. Unlocked steel-string guitars use `acoustic_guitar.steel_stateful_performance`. Use `check` to verify string assignments, playing techniques and score bounds before rendering.

The meter denominator is the unit of each score beat. In 6/8, 120 eighths per minute correspond to 60 MIDI quarter notes per minute. Each bar spans 3 seconds.

## Validate an authored Song

1. Author a Song document using `kit/schemas/song.schema.json`.
2. Keep track IDs/functions arbitrary; do not map them onto the legacy six-role vocabulary.
3. Describe instrument identity with `family` / `variant`. Add `render_lock` only when the user or Composer explicitly intends to lock an engine/preset.
4. Run:
   ```bash
   code-composer-song validate SONG.json
   ```
5. Treat structural/cross-reference/lock errors as hard failures.
6. Treat `intent`, section intent, and part intent as soft musical context; the validator never converts them into presets, notes, or scores.
7. Use the returned SHA-256 fingerprint to identify the exact authored Song state.
8. When runtime planning is needed, run:
   ```bash
   code-composer-song lower SONG.json EXECUTION_PLAN.json
   ```
9. Treat lowering failures as explicit missing/unsupported execution information. Do not repair them by inventing a seed IR, generic instrument fallback, hidden voicing, or register shift.

The Execution Plan remains symbolic with respect to exact notes/voicings.

For artistic rendering, author a Performance Score that owns exact notes, voicings, register, explicit rests, dynamics, articulation, controls, and mix intent, then run:

```bash
code-composer-song check SONG.json PERFORMANCE_SCORE.json
code-composer-song render SONG.json PERFORMANCE_SCORE.json OUTPUT.wav [RESOLVED.json] [ANALYSIS.json]
```

The runtime may validate and physically realize mechanics, but it must not rewrite the authored note decisions. Do not build a compatibility adapter from the old CompositionBrief into Song.
