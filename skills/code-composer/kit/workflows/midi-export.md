# MIDI Export Workflow

Use MIDI when a collaborator needs note/timing/velocity interchange rather than Code Composer's full editable state.

- `code-composer-midi` exports a single Type 1 MIDI representation.
- `code-composer-collab` additionally includes reference WAV, resolved IR and a manifest.

MIDI does not carry Code Composer's synthesis/DSP faithfully. Never claim General MIDI patches reproduce the reference sound. Use the reference WAV as sound authority.

Explicit piano sustain curves produce 7-bit CC64 messages. At a shared tick, note-off precedes pedal changes and note-on follows them. A final held pedal is released at the end of the piece and recorded in `cc64_release_at_end`. A player with a switch-only sustain input may ignore partial pedal depth. Guitar actions and continuous drum controls stay in the IR and audio. Check `omitted_events` and `tracks[].omissions` in the MIDI manifest for their counts and names.

The transport BPM counts denominator beats per minute. A 6/8 Song at 96 eighth notes per minute exports 6/8 at 48 MIDI quarter notes per minute. The bar lasts 3.75 seconds in both WAV and MIDI. Older IR without `transport.beat_unit` uses quarter notes.
