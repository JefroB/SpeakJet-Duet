SPEAKJET DUET DESKTOP APPLICATION DEVELOPER HANDOFF
Design revision 1.2 - 3 December 2026
The v1 filenames identify the major design series; this archive contains revision 1.2.

Start with SpeakJet_Duet_Desktop_App_Specification_v1.md.
This archive is a development specification, not a built desktop application or installer.

Editable specification:
https://chatgpt.com/space/page_a009ba9a663c819194a576853b952a0f

Contents:
- SpeakJet_Duet_Desktop_App_Specification_v1.md: complete product and technical specification.
- reference/Hardware_Contract_A0.json: verified physical pin mapping and proposed Pi500/Pi400 profiles.
- reference/Pi500_Bringup.md: existing board bring-up instructions, specific to Pi500 hardware.
- reference/speakjet_ready.py: existing audible test helper, copied without modification.
- MANIFEST.sha256: hashes of this handoff's files.

NEW IN REVISION 1.2
- Two-voice piano roll, shared timeline, velocity editing, snap and undo/redo.
- Visible syllable groups: overlapping notes continue a vowel; touching/separated notes advance.
- Deterministic playback, pause, seek and looping without lyric-cursor drift.
- Local software vocal preview before any hardware is assembled.
- Separate approximate audio rendering and documented protocol/queue simulation.
- Supported MIDI file import/export and software-preview WAV export.
- Hardware-free setup on Pi500 and Pi400, with no GPIO access or Bluetooth changes.
- Separate preview capability results and actual hardware proof gates.

DEVELOPMENT PRIORITY
1. Build the two-track project model, piano roll, lyric compiler and articulation engine.
2. Deliver two independent approximate vocal renderers and native Qt audio output.
3. Complete file exchange, protocol simulation and software acceptance tests on both Pis.
4. Commission the assembled A0 board and characterize each physical chip.
5. Enable only demonstrated hardware singing behavior and validate both Pi hardware profiles.

TARGET HARDWARE
The ordered SpeakJet Duet A0 board, two SpeakJet chips, GPIO ribbon cable,
onboard isolated DIN MIDI input and two independent mono line outputs.
The Pi400 uses the same board pins with different UART assignments.
Its baseline hardware profile disables onboard Bluetooth to release UART0;
software preview needs no such configuration change.

The software preview uses the Pi's normal audio system, such as HDMI or a configured
USB audio device. Its sound and timing are approximate. It does not establish the
chips' exact timbre, sustained-vowel control, per-voice stopping or physical latency.

ARTICULATION
Each voice owns its own script and MIDI channel. Overlapping accepted notes share
one vowel and lyric token. A new note after all earlier keys are released starts
the next syllable. Pedal-held sound and release tails do not count as key overlap.
Switching backend must preserve this policy or explicitly reject incompatible
playback; it must not silently remap the lyrics.

REFERENCE LIMITS
The helper is only an audible Ready probe, not a MIDI or singing engine.
The JSON contract is reference data, not a script to apply boot settings.
No application was implemented or tested by this specification update.
The assembled board and both hardware profiles still require bench validation.
The existing PCB, enclosure and hardware reference files are unchanged.
