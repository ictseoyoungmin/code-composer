# Render and QA Workflow

Run `code-composer-song check SONG.json SCORE.json` before synthesis. Run `code-composer-song qa SONG.json SCORE.json QA_REQUEST.json OUTPUT_DIR` with a request bound to the current score. Read `qa_report.json` even when the command returns 1. Check each violin and physical guitar under `integrity.checks`.

Use `compare-revision` to inspect `revision_comparison.json`. Its `impact` field gives the first and last changed stereo frame, the error before the first edit, dry audio hashes, renderer choices and piano soundboard gains. A missing prefix verdict means there was no isolated lead-in to compare. Check reverberation and sustained tails after the edit by ear. Existing Music IR projects use `code-composer`.

Minimum closure checks:
- validation succeeds;
- render completes deterministically;
- clipping/artifact checks are acceptable for the task;
- important user constraints remain true in resolved IR;
- before/after comparisons use matched conditions when revising;
- hashes are recorded when compatibility/reproducibility matters.
