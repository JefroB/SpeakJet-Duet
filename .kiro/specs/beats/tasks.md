# Beats implementation checklist

[Requirements](requirements.md) · [Design and timing examples](design.md) · CodeFire #1000207

Each heading maps to an existing CodeFire task. Begin with failing tests for each behavior. Work on the catalog and timing measurements can run alongside role work. Integrate the builder after role switching, then the grid, then transport. Record observed results below before checking items.

## 1. Protect each chip's role · #1000208

- [x] 1.1 Add role serialization and migration. Load a v1 duet with modifiers, lyrics and controllers. Switch through all four combinations, save, reopen, undo and redo. Compare both stored vocal parts field by field. Reject invalid roles without replacing the open song. **Covers 1.1, 1.3.**
- [x] 1.2 Wire voice cards and a minimal Beats tab to the same change handler. Extend `tests/test_piano_roll_interactions.py` for draw, double-click, erase, drag, resize, Alt-copy, paste, delete, modifiers and Quantize with no selection. Locked commands must change neither notes nor undo depth. Verify the other voice remains usable and both switches remain reachable. **Covers 1.1, 1.2, 1.3.**
- [x] 1.3 Gate singing at transport start, seek into a held note, future events, MIDI and direct audition. Switch during playback and during a timed audition. Check no old release interrupts the new role. Verify no sung writes or vocal stem from a parked part, then switch back and reproduce the original. **Covers 1.2, 1.3, 4.3.**

## 2. Build and audition sounds · #1000209

- [x] 2.1 Add the beat catalog and compiler. Check 55 distinct effect and phone codes against Table E, all nine starter sounds, B versus B0, T S versus TS and renamed effect reload. Check Fast P F emits component bytes `7, 198, 186`. Test all four prefixes, dangling modifiers, invalid tokens and oversized payloads. **Covers 2.1, 2.2.**
- [ ] 2.2 Implement the shared duration estimate. Test P F at 169 ms and Fast P F at 119.5 ms at default Speed. Compare with the board at two speeds per the design. Record which sounds change and revise predictions if measured overlaps disagree. Software work can continue with labeled estimates. **Covers 2.2, 3.3, 4.2.**
- [x] 2.3 Add builder controls, target selection and audition. Verify each idle port independently with fake ports, busy/disconnected feedback, Cancel and invalid input with zero writes. Expose a validated Add as row command for 3.1. **Covers 2.1, 2.2, 2.3.**

## 3. Edit the pattern · #1000210

- [x] 3.1 Persist patterns, hit references, active ID and A/B speed. Connect Add as row, mute, audition and assignment. Test replacement, clearing, collisions on reassignment, resize with occupied steps, duplicate independence, save/reopen and single-action undo. **Covers 1.3, 2.3, 3.1, 3.2.**
- [x] 3.2 Render 16 and 32 steps. At 1280 pixels wide inspect a populated grid with both chips, coincident cursor and playhead, long nicknames and a collapsed builder. Verify locked rows reject edits and keyboard actions. **Covers 1.2, 3.1, 3.2.**
- [x] 3.3 Implement the shared event planner and draw tails from it. Check 125 ms contact, +44 ms delay, full-step overload, wrap from last to first, muted rows, tempo changes and independent speeds. Compare symbols and tooltips with actual planned onsets. **Covers 3.3, 4.1, 4.2.**

## 4. Play on the board and in preview · #1000211

- [x] 4.1 Connect pattern once/loop and full-song transport. Test both chips beatboxing with no notes, mixed roles in both directions, seek on and between hits, nonzero loop start, live edit, pause and stop. Assert no duplicated boundary hits or changed song loop settings. **Covers 1.3, 4.1.**
- [x] 4.2 Extend `tests/test_hardware_backend.py` with exact ordered bytes, destination, wire lead and timing. Simulate one busy port over repeated loops and verify bounded pending work, timely writes on the free chip and cancellation on stop. **Covers 3.3, 4.1, 4.2.**
- [x] 4.3 Connect Qt preview and WAV rendering. At 48 kHz compare scheduled frame offsets 6000 and 8112 for the simultaneous A and delayed B example. Check mix and isolated stems, mute, solo, no parked vocals, deterministic substitutes and the preview disclaimer. **Covers 1.3, 4.3.**
- [ ] 4.4 Run `python -m pytest tests -q`. On a connected Pi and duet board, audition both targets, play a singer plus a rhythm, swap roles, then loop two beat parts through a long effect and stop. Compare a saved/reopened take with the expected port timings and audible results. Record measurements separately from simulation. **Covers 1.1, 1.2, 1.3, 2.3, 3.3, 4.1, 4.2, 4.3.**

## Verification log

2026-12-20 · Windows, Python 3.13, PyQt6 offscreen, working tree based on `06e2e3d`.

- 1.1–1.3 — `tests/test_beats_project.py`, `test_piano_roll_interactions.py` and `test_beats_integration.py` exercised both roles, v1 conversion, undo, blocked pointer and keyboard edits, delayed audition release, live MIDI and a seek into a parked phrase.
- 2.1, 2.3 and 3.1–3.2 — `test_beats_engine.py`, `test_beats_view.py`, project tests and fake-device tests passed. Inspected 1280 × 760 captures with both chips, 16 and 32 steps, focused delayed cell, long nickname, scrolled rows and collapsed builder. Rechecked the role lock on the piano roll.
- 4.2–4.3 — `test_hardware_backend.py` and `test_beats_integration.py` exercised exact beat writes, hardware lead, a blocked A across repeated loops on B, stop, preview frames 6000 and 8112 at 48 kHz, WAV stems and solo. These tests use fake ports or software rendering.
- 2.2 and 4.4 remain open for the Pi/A0 listening and timing checks. No physical measurements have been made. Use the [check song](../../../docs/Beats-Check.sjduet) and [capture procedure](../../../docs/Beats-board-check.md).

- 2.2 software portion and 3.3 — Cross-checked all 127 nominal times for codes 128–254 against the manual. Verified P F at 169 ms, Fast P F at 119.5 ms, the +44 ms tooltip, tempo changes, exact contact, mute, per-chip speeds and wrap warnings. Actual effect scaling remains unmeasured.
- 4.1 — Tested the preview stream, project snapshots and mock UART plans with no vocal notes, either mixed role, both beat voices, nonzero loop restart, delayed events during live edits and seeks. A controller check paused at tick 89, resumed without earlier attacks and stopped at tick 0. Both local v1 All Is Well files loaded as Sing / Sing.
- 4.4 software portion — `QT_QPA_PLATFORM=offscreen` and `python -B -m pytest tests -q --tb=short -p no:cacheprovider --basetemp=build/pytest-codex` passed 102 tests. The three example patterns survived reload, produced the expected port plans and rendered 48 kHz preview mixes and stems with no clipping or nonfinite samples.

### Hardware dispatch follow-up · 2026-12-20

- 4.2 and 4.4 software verification — A four-pass virtual-clock test of the actual hardware worker reproduced three extra CH hits on the Overlap pattern. Preserving the musical onset separately from serial dispatch fixed it. At both 10 ms and 25 ms lead, A now sends CH only on pass one and K plus Pistol on all four passes. B sends P F then K on every pass. The full offscreen test run passed 104 tests.
- Made a local Pi source archive at `build/SpeakJet-Duet-Beats-Pi.zip`. Verified the archive and loaded its extracted app and three-pattern check song on Windows. On a configured Pi, from the extracted `SpeakJet-Duet-Beats` directory, run `source ~/SpeakJet-Duet/.venv/bin/activate` if using that existing environment, then `bash scripts/run_pi.sh docs/Beats-Check.sjduet`.
- 2.2 and 4.4 physical verification is still pending. The Windows USB devices reported a 16A keyboard rack interface and an Original Prusa MINI. Neither was used as a SpeakJet target. No Pi connection or recorded board takes were available.

### Mixed playback and Stop · 2026-12-20

- 4.2 — A virtual-clock regression reproduced missing B hits while A's singing FIFO was full. A now retains one pending phrase, expires it after one second or on replacement, and cancels it on Stop. B dispatched at 0, 115 and 240 ms with A blocked for either 150 ms or the entire test. These are wire dispatch times with 10 ms lead.
- 2.3 and 4.2 — In the player and builder tests, Stop during A7 WOW cleared the queued WOW and kept the current A7 alarm busy at 400 ms. K was available again at 620 ms. These are simulated checks of the estimate, not hardware measurements.
- 4.4 software portion — The full Windows offscreen suite passed 108 tests. The piano-roll fixture keeps the top-level window alive through Qt's final repaint. No Pi/A0 target or physical captures were available for 2.2 or 4.4.
- The extracted 71-file Pi source archive also passed 108 tests under Windows with its own src directory on PYTHONPATH. SHA-256 `30f56b80301269247dad403c0f5e3ae557e1e00b2e4738922536ca94eca0a845`.

### Loop-seam review · 2026-12-21

- 4.2 software verification — A virtual-clock regression showed that a stalled singing phrase at the loop seam was dropped when the next plan cleared pending work. The loop now retains one pending phrase per chip and uses an absolute monotonic retry deadline. A second regression verifies expiration when the FIFO stays busy. A one-frame preview check verifies that sub-sample effects do not round to zero samples.
- `QT_QPA_PLATFORM=offscreen` with `python -B -m pytest tests -q --tb=short -p no:cacheprovider --basetemp=build/pytest-codex-dev-final` passed 111 tests on Windows. `git diff --check` found no whitespace errors. The Pi/A0 measurements for 2.2 and 4.4 remain open; this host has no reachable Pi target or matching serial board.
- Rebuilt `build/SpeakJet-Duet-Beats-Pi.zip` from its 71-file source manifest after the loop-seam fix. Verified every archive entry against the current source, extracted it to an isolated temporary directory, and passed all 111 tests from that extracted tree with its `src` on `PYTHONPATH`. Archive SHA-256: `5d6c1314dc4d5ef1d6fcf5e2b19b037c14b3dd7aedf27c8cf14cda9e90b46df2`.
