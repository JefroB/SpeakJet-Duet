# Beats design

[Requirements](requirements.md) · [Implementation tasks](tasks.md)

Proposed changes against `06e2e3d`. Module paths below are relative to `src/speakjet_duet/`.

## Role and project state (1.1–1.3, 2.1, 3.1–3.2)

Put `role` on `VoiceTrack` in `models/project.py`, independent of preset, mute, solo and timeline enable. Add project-owned patterns, active pattern ID, A/B beat speeds and effect nicknames keyed by code. Use a new schema version for beat data so older builds reject files they would strip. Migrate v1 in memory with both voices singing, no hits and Speed 114. Write the current version on save. Reject bad references, unknown roles and duplicate chip/step hits before replacing the open project.

Use the existing deep-copy `ProjectUndoStack`. One gesture saves one pre-edit snapshot. Refresh both editors from the restored project through `ui/main_window.py`. Never serialize playheads, locks, estimates or outstanding auditions. Create starter rows for a chip the first time it takes the Beatbox role. Preserve an intentionally emptied set on subsequent switches.

| A / B | Editable vocal parts | Editable Beats rows | Song sources |
|---|---|---|---|
| Sing / Sing | A, B | None | Both vocal parts |
| Sing / Beatbox | A | B | A vocal, B rhythm |
| Beatbox / Sing | B | A | A rhythm, B vocal |
| Beatbox / Beatbox | None | A, B | Both rhythms |

`ui/piano_roll.py` has one active canvas and an optional ghost voice. Keep both voice cards reachable. Dim parked notes even as ghosts. On a role change clear stale selections and drags, then guard the canvas commands themselves, including toolbar Quantize with no selection. Do not redirect an edit to the other singer. With both voices parked, keep navigation and role controls available.

Route role changes and role-changing undo through one controller operation. Stop transport, cancel pending auditions and invalidate delayed releases from the previous role. Respect any residual chip busy time. Refresh the views and resume only on Play. Gate live notes, MIDI controllers and direct syllable auditions in `engine/controller.py`. For playback, bypass both initial reconstructed singing actions and later vocal events for Beatbox tracks. Preserve the original track for editing and duration calculations.

## Builder and grid (2.1–2.3, 3.1–3.3)

Put role controls and pattern transport above the grid in a proposed `ui/beats_view.py`. Keep sounds down the left and time across. Pin names and chip labels when scrolling. Give the builder the right pane, collapsible on narrow displays. Highlight the playing column in the header and outline the edit cell independently. Use each chip's existing color plus A/B text.

Proposed `BeatRow` stores a stable ID, chip, name, ordered typed components and mute. `BeatPattern` stores ID, name, step count, rows and hit references keyed by chip and zero-based step. Copy with fresh IDs and remap references. Reject a chip reassignment listing conflicting steps. Confirm before trimming occupied steps or deleting a populated row. Undo restores all lost cells. Muting leaves ownership of the step intact.

Parse tokens directly, using `lyrics/cmu.py` consonant aliases and `lyrics/allophones.py` codes. For example, `T S` resolves to TT + SE (191, 187), while `TS` is one component (193). Do not run a consonant through word pronunciation or insert a vowel. Distinguish B from B0. Store validated component codes and optional single prefixes. Reserve raw commands for the encoder. Offer effects by canonical ID and show nicknames alongside. Use one compiler for the builder, row audition and playback.

Use the [SpeakJet manual, MSA commands and Tables D–E](https://coecsl.ece.illinois.edu/se423/spring06/crickets/files/speakjetusermanual.pdf#page=14) for beat durations and codes. Cover effects 200–239, DTMF 240–251 and miscellaneous 252–254. At Speed 114, PE + FF is 99 + 70 = 169 ms. The app's current speech table estimates 45 + 65 = 110 ms. Use a separate beat timing table and leave sung phrasing unchanged. Fast halves and Slow multiplies the next phoneme time by 1.5. Model Stress and Relax without a timing change.

Before trusting Speed scaling, compare PE + FF, Fast PE + FF, Ping and Pistol on each board port at 114 and 127. Record onset and duration against predictions. Start with the planner's guarded Speed ratio for speech. Keep effect durations nominal until measured. If the measurements change which cell first fits, adjust the timing model and fixtures. Mark estimates visibly until verified. Check complete payload length including setup against the 64-byte input buffer and available headroom before sending. Reject oversize phrases and defer or report unavailable capacity without blocking the other port.

## One timing plan (3.3, 4.1–4.3)

Propose a pure `engine/beats.py` planner returning chip, row, nominal tick, effective onset, estimated duration, encoded components and conflict status. Use the same events for tails, hardware, Qt preview and offline rendering.

1. Derive sixteenth positions from absolute step index times PPQ / 4, rounding each absolute tick once. Group columns by meter. Start at zero for pattern playback. For songs use absolute song tick modulo pattern span, through the existing `Project.total_ticks()` or loop region. Keep pattern audition separate from saved loop settings. Apply voice mute and solo to either role, then row mute to hits. Respect timeline enable for song playback. Pattern Play excludes singing.
2. Use half-open intervals. A seek discards earlier attacks. A continuous loop carries each chip's remaining busy time across the seam. Inspect the next pass for wrap warnings. Do not reset availability by reusing an unconditional cached loop plan.
3. On each audible chip use the later of nominal time and chip-free time. Delay a hit by less than one step and mark it amber. **Proposed overload rule** — if the delay reaches a full step, mark the hit skipped, retain its cell and leave chip availability unchanged. Never shift the song clock. On stop discard pending events, allowing an already sounding component to finish.
4. At 120 BPM and PPQ 960 the step is 240 ticks or 125 ms. With nominal timings and both chips beatboxing, B plays P F on step 1. Put a K on both chips on step 2. B's K moves to 169 ms (+44 ms) while A's stays at 125 ms. Fast P F lasts 119.5 ms, clearing that warning. A 250 ms Pistol followed one step later triggers the proposed skip rule. A hit two steps later fits exactly.

Merge beat writes with singing in `hardware/planner.py`. Apply wire lead only to dispatch, initialize chip settings including volume and speed, and use the existing player lock and port mapping. In `hardware/player.py` account for busy time across loop restart and timeline refresh. Avoid a blocking wait on one port in the shared dispatch thread. Report actual overruns separately from predicted warnings.

Feed the same schedule into `audio/qt_output.py` and `audio/wav_export.py`, both of which independently reconstruct voices. Render short speech components and deterministic effect substitutes through `audio/formant_synth.py` with existing pan and gain. Round absolute offsets to frames. Rebuild only future hits on live edit, retaining already started tails. Test using the [verification checklist](tasks.md) before claiming board timing.
