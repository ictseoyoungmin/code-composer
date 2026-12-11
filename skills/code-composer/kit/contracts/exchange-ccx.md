# Exchange checkpoint contract

A `.ccx` archive contains a manifest, Music IR, resolved IR, reference WAV, handoff metadata and a content-addressed revision chain. Imports accept a clean current revision or its direct child. A dirty workspace, sibling revision or changed locked scope blocks the operation. Locks refer to rendered Music IR scopes and constrain the next handoff. Repeat a lock on export to apply it again.

## Authored projects

`code-composer-exchange/v2` preserves the original Song and Performance Score bytes, including event IDs. The two authored files are editable after import. The score, generated execution plan, Music IR and resolved IR must agree on the source fingerprints. Both forms of IR retain the exact resolved patches. The engine version, renderer epoch, engine names, preset IDs, preset versions and patch hashes are recorded in `provenance/render_pins.json`.

Import restores the checkpoint without synthesizing audio. A new checkpoint renders the current sources again. When switching engine version or renderer epoch, use `--upgrade-renderer` after reviewing the original reference. This accepts updated pins for the child and leaves the original archive unchanged.

Each exchange checkpoint has one corresponding entry in `provenance/revision_records.json`. Direct edits store the Song and score fingerprints. A supplied revision record also binds the previous score, revision plan and resulting score. Checkpoint each recorded revision in order. Historical entries preserve the edits and provenance. Retain earlier archives when you need their exact audio or full source snapshots.

An optional `analysis/qa.json` records objective checks and musical evidence for this exact state. The QA request binds the score fingerprint. The report also binds the reference WAV hash.

## Legacy state and optional context

`code-composer-exchange/v1` keeps Music IR as the editable source. v1 and v2 use separate chains. Both formats validate the full file map, all payload hashes, head state, optional context and parent IDs before import. The plan and brief are optional context documents. Fast-forward removes previously managed context that is absent from the new head. New local context counts as dirty.

Revision IDs include the parent, author, message and state and optional payload hashes. Display timestamps are excluded. A fixed `--timestamp` also makes identical exports byte-reproducible on the same numerical stack. Hashes detect inconsistency. They do not authenticate a collaborator.
