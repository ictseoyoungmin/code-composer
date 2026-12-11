# Code Composer exchange workflow

Use a v2 project when the recipient will continue editing the Song and Performance Score. For a Music IR checkpoint, keep the v1 workflow below.

## Start an editable project

```sh
code-composer-exchange export song.json first.ccx --score performance_score.json --author A --qa
code-composer-exchange inspect first.ccx
code-composer-exchange import first.ccx work
```

Read the handoff requests and scope locks. Edit `work/composition/song.json` and `work/composition/performance_score.json`. Keep the score bound to the exact Song fingerprint. The execution plan, Music IR, resolved IR, audio and QA are generated files.

## Checkpoint an edit

For a structured revision, create a revision plan bound to the received score and retain its record.

```sh
code-composer-song revise work/composition/performance_score.json revision_plan.json revised.json record.json --song work/composition/song.json
code-composer-exchange export work next.ccx --score revised.json --revision-record record.json --author B --status review
```

For direct edits in the workspace, use `code-composer-exchange export work next.ccx --author B`. A successful export advances that workspace to the child revision. The other collaborator can run `code-composer-exchange import next.ccx work` in their own clean copy of the parent. Dirty workspaces and sibling revisions require explicit reconciliation.

`--qa` checks the rendered audio and binds evidence to the score, plan and reference WAV. A checked parent carries its QA settings forward. A failed integrity check stops export. Listen to the reference WAV before making musical decisions.

Use `--plan` or `--brief` to attach additional JSON context. Drop those files with `--remove-plan` or `--remove-brief`. These flags leave the v2 execution plan intact.

## Continue a Music IR checkpoint

```sh
code-composer-exchange export music_ir.json first.ccx --author A
code-composer-exchange import first.ccx work
```

Edit `work/composition/music_ir.json` and export the workspace to continue the v1 chain. A v1 source cannot recover the original Song and Performance Score. Start a new v2 project from those authored files when available.

See the exchange contract in `kit/contracts/exchange-ccx.md` for renderer upgrades, fingerprints and revision identity.
