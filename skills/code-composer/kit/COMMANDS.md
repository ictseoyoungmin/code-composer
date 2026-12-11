# Public Commands

Install first with `python -m pip install ./kit` from the skill root.

## Render

```bash
code-composer INPUT_IR.json OUTPUT.wav [RESOLVED.json] [ANALYSIS.json]
```

Validates canonical Music IR, resolves it deterministically, renders WAV, and can emit resolved/analysis JSON.

## Song contract / execution lowering

```bash
code-composer-song validate SONG.json
code-composer-song prepare SONG.json NEW_DIR
code-composer-song check SONG.json PERFORMANCE_SCORE.json
code-composer-song lower SONG.json EXECUTION_PLAN.json
code-composer-song render SONG.json PERFORMANCE_SCORE.json OUTPUT.wav [RESOLVED.json] [ANALYSIS.json]
code-composer-song revise PERFORMANCE_SCORE.json REVISION_PLAN.json REVISED_SCORE.json REVISION_RECORD.json [--song SONG.json]
code-composer-song compare-revision SONG.json PERFORMANCE_SCORE.json REVISION_PLAN.json OUTPUT_DIR/
code-composer-song preview SONG.json PERFORMANCE_SCORE.json PREVIEW_REQUEST.json OUTPUT.wav CACHE_DIR [REPORT.json]
code-composer-song qa SONG.json PERFORMANCE_SCORE.json QA_REQUEST.json OUTPUT_DIR/
```

`validate` checks the seedless Composer-first Song contract, cross-references, user locks, and explicitly locked runtime resources.

`prepare` writes a pinned Song and an empty score in a new directory. Keep them together. `check` validates the score against the Song timeline, presets and playing mechanics without rendering. Pass `--song` to run that check before saving a revision.

`qa` writes a report and returns status 1 on a failed integrity gate. Listening and expressive decisions remain with the user.

`lower` deterministically resolves the section timeline, material durations, repeated part instances, current-runtime scale compatibility, and instrument engine/preset patches into `code-composer-execution-plan/v1`. It does **not** invent notes, voicings, register shifts, dynamics, or fixed arrangement roles.

`render` consumes an authored `code-composer-performance-score/v1`, validates its exact-note authority against the Song/Execution Plan, attaches instrument mechanics such as violin fingering/bow realization without changing note pitch/timing, and renders through the existing validated engine path.

`revise` applies an explicit Composer-authored `code-composer-revision-plan/v1` to one exact Performance Score fingerprint and writes the revised score plus a complete before/plan/after provenance record.

`compare-revision` renders matched before/after WAVs under the same Song/runtime path and emits a comparison document. Analysis deltas are evidence only; they do not choose the revision or decide musical acceptance.

`preview` renders a draft bar/beat range from selected tracks using deterministic full-timeline dry-stem caching. Stateful instruments always develop from piece start; slicing happens after mixing. Preview is explicitly not final/master authority.

## Compose (pre-refactor render path)

```bash
code-composer-compose SEED_IR.json COMPOSITION_BRIEF.json OUTPUT_IR.json [PLAN.json]
```

This command supports existing Composition Brief projects. Start new compositions with the Song and Performance Score workflow.

## MIDI

```bash
code-composer-midi INPUT_IR.json OUTPUT.mid
```

Exports deterministic SMF Type 1. MIDI is interchange, not the sound authority.

## Collaboration bundle

```bash
code-composer-collab INPUT_IR.json OUTPUT_DIR/
```

Produces MIDI, reference mix, resolved IR and manifest.

## Internal Code Composer exchange

```bash
code-composer-exchange export SONG.json OUTPUT.ccx --score PERFORMANCE_SCORE.json --author "NAME" [--qa]
code-composer-exchange export WORKSPACE NEXT.ccx --author "NAME" [--score REVISED_SCORE.json --revision-record RECORD.json]
code-composer-exchange export INPUT_OR_WORKSPACE OUTPUT.ccx --author "NAME"
code-composer-exchange import INPUT.ccx WORKSPACE/
code-composer-exchange inspect INPUT.ccx
```

`.ccx` preserves editable canonical state, provenance, handoff intent and locks. Imports are fast-forward only; divergence is explicit rather than silently merged.

## External delivery

```bash
code-composer-delivery INPUT_IR.json OUTPUT_DIR/
```

Produces authoritative reference mix, full-song MIDI, per-track MIDI, aligned float stems, resolved IR, manifest and delivery notes.

## `code-composer-presets`

- `code-composer-presets list [--engine ...] [--family ...] [--role ...]` — list factory preset metadata without raw patch values.
- `code-composer-presets show <preset-id> [--version x.y.z]` — inspect one preset's capability metadata.
- `code-composer-presets materialize <preset-id> [...]` — output the fully materialized patch when operationally necessary.

## Violin performance realization

```bash
code-composer-violin INPUT_IR.json TRACK_ID OUTPUT_IR.json [--allow-challenging]
```

Resolves one `bowed_string` / `family=violin` track into explicit left-hand fingering and bow mechanics. S4 supports monophonic notes plus conservative synchronous adjacent-string double stops; triple stops and staggered overlapping voices remain out of scope. Default mode rejects a path that exceeds the comfortable transition/gesture threshold. `--allow-challenging` preserves the path with a playability report instead. This command does not invent melody, intervals, rhythm, or vibrato style.

## Bridge-admittance fitting

```bash
code-composer-admittance-fit BRIDGE_ADMITTANCE_IR.wav OUTPUT_PROFILE.json --order 24 [--channel 0] [--source-id ID]
```

The input is expected to be an already prepared **force-to-bridge-velocity impulse response**, not ordinary recorded violin audio. Measurement preprocessing belongs upstream and should remain explicit in provenance: repeated impact measurements may be averaged; bridge velocity should be normalized by applied force; noisy tails may be cropped; and minimum-phase conversion may be used when that is part of the measurement methodology. The fitter does not silently perform these measurement-specific steps.

The emitted `code-composer-bridge-admittance-era/v1` profile contains stable poles/residues plus fit metadata. Embed it under `bowed_waveguide_graph.body.bridge_feedback.fitted_response` when a measured mechanical response is intentionally being used. This affects mechanical bridge feedback only; radiation/microphone response remains a separate modeling problem.


`qa` renders the exact bound Performance Score, applies objective hard-integrity
checks, and emits descriptive musical evidence. It has no aesthetic score, automatic
musical acceptance, or automatic revision authority. QA-target changes are provenance
and must not be presented as improvement.
