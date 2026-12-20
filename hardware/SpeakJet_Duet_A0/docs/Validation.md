# A0 validation and release record

## Completed CAD checks

- KiCad 10 schematic electrical-rules check: **zero violations**, with no ERC exclusions.
- KiCad 10 board design-rules check, including refilled zones and schematic parity: **zero violations**, **zero unconnected items**, **zero schematic-parity issues**.
- Independent schematic/specification comparison: **54 physical references**, **36 connected nets**, **31 deliberate no-connect pins**, with matching component values and footprint IDs.
- Independent PCB/specification comparison: **54 expected circuit footprints**, **197 pads**, **two copper layers**, and four board-only mounting holes. No pin/net/value/footprint mismatch.
- Actual exported Gerber/Excellon files opened with an independent parser: all **seven expected graphics layers**, **202 plated holes** including five vias, and **four non-plated mounting holes**.
- Both schematic PDF pages were rendered and visually reviewed. The assembly PDF was inspected and its dimensions checked: board outline **90 × 70 mm**, preserved at **1:1 scale**.
- Serial bench helper verified against a pseudo-terminal: exact five-byte SCP command, no extra newline, terminal settings restored. No physical UART or chip was used in that test.

The raw reports and final board hashes are included in `reports/` and `design_data/`. There are no suppressed DRC errors in the project. The extra custom rule increases clearance between the isolated MIDI-input copper and the rest of the circuit to 1 mm.

## Layout decisions checked during review

The optocoupler input is isolated from board ground, including unused DIN contacts and retention tabs. Ground pours are absent from the input area. Both channels use the manufacturer's proper supply, mode and reset pin connections; every Pi-facing signal is in the 3.3 V domain.

The 22 nF filter capacitors connect from the first RC nodes to the amplifier outputs; the 10 nF capacitors connect the second nodes to ground. These positions are intentional. Each amplifier is a unity-gain follower. There is a separate 10 µF coupling capacitor and output pot for each channel.

The 2N3904 footprint was widened for soldering clearance. The DIN's pin-1 pad was made circular so its diagonal neighbour has about 0.336 mm copper spacing. Socket courtyards are included for U3 and U4 as well as both SpeakJets.

Two small zone-only holes remove isolated thermal-relief fragments: one around J1 pad 39 on F.Cu, and one around C5 pad 2 on B.Cu. Their existing 0.6 mm routed ground connections remain intact; the opposite-layer pours remain. This is a copper-geometry correction, not a DRC waiver or a change to electrical connections.

The fabrication parser reports KiCad's G90 absolute-coordinate command after the Excellon header as an informational syntax warning. It successfully parses the coordinates and all 206 holes. The manufacturer's normal KiCad drill output was retained.

## Print check

Print `previews/SpeakJet_Duet_Assembly.pdf` at **Actual size / 100%**, with Fit/Shrink disabled. Verify either the 90 mm board width or the 82 mm centre spacing between H3 and H4. The PDF page is approximately 90.05 × 83.60 mm so it includes the control shafts and jack projections beyond the PCB.

## Still to establish on the first physical build

CAD checks establish connectivity and manufacturing geometry. They do not measure actual hardware. The first populated board should verify connector fit, rail voltages, reset and GPIO states, both serial speech paths, MIDI reception, audio output level/noise and PWM rejection. The musical application must then validate lyric timing, sustained vowels, note release and the two voice-character presets.

The GPIO cable is a sourced 40-way cable; its plug clearance in the Pi 500 recess remains a physical-fit check. The project includes no enclosure or verified panel-cutout drawing.
