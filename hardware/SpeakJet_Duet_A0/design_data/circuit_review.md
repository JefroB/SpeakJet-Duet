# SpeakJet Duet — electrical design review

**Revision A0 — 3 December 2026.** The board contains two independent SpeakJet voices, a shared isolated MIDI input, two filtered mono line outputs, and a Raspberry Pi 500 ribbon connection. Both voice chips are supplied by the user. All purchased board components are through-hole.

The authoritative pin-to-net data is `circuit_spec.json`. It includes every component pin, explicit unused pins, complete net membership, GPIO assignments and primary-source links. No board ordering or physical bench validation has occurred. ERC and DRC are separate checks performed on the generated KiCad files; this document does not treat either as a substitute for a powered prototype.

## 1. Power and interface decisions

The Pi supplies **3.3 V** to both SpeakJets and the MCP6002. Only the H11L1M detector uses **5 V**. Its open-collector output is pulled to **3.3 V**, so it does not apply 5 V to the Pi input. No external power jack, regulator or separate supply is used.

C1–C4 are individual 100 nF supply bypass capacitors placed beside U1–U4 respectively. C5 is a 10 µF bulk capacitor on the 3.3 V supply at the ribbon entry. All header ground contacts connect to board ground. Pins 1 and 17 carry 3.3 V; pins 2 and 4 carry 5 V. This small board does not need an additional regulator merely to translate the SpeakJet supply: the chip's specified operating range includes 3.3 V. [S1, S2, S3]

The selected header is Würth **61204021621**. Its physical pin 1, the ribbon stripe, and the Pi 500's marked physical pin 1 must agree. The Pi 500 connector's case orientation must not be used as a pin-numbering reference. The board is a GPIO ribbon peripheral and does not contain a HAT identification EEPROM. [S6]

### GPIO allocation

| Physical pin | BCM GPIO | Direction at Pi | Board net | Function |
|---:|---:|---|---|---|
| 8 | 14 | Output | PI_SJ_A_TX | Voice A UART transmit, default 9600 baud |
| 32 | 12 | Output | PI_SJ_B_TX | Voice B UART transmit, default 9600 baud |
| 29 | 5 | Input | MIDI_RX | MIDI UART receive, 31,250 baud |
| 36 | 16 | Input | SJ_A_BUSY | Voice A buffer-half-full status |
| 38 | 20 | Input | SJ_B_BUSY | Voice B buffer-half-full status |
| 40 | 21 | Output | PI_RESET | High asserts shared hardware reset through Q1 |
| 37 | 26 | **Input only** | SJ_RESET_N | Observes physical and software hardware reset |
| 15 | 22 | Output | PI_LED_A | Voice A activity LED |
| 16 | 23 | Output | PI_LED_B | Voice B activity LED |

GPIO26 must remain an input with bias disabled. GPIO21, GPIO22 and GPIO23 should start low. The firmware must enable the appropriate independent Pi 500 UART functions and disable Linux console traffic on the synthesizer UARTs. Pi 500 supports the `uart0-pi5` through `uart4-pi5` overlays. Do not enable firmware debug traffic on GPIO14/15 with `enable_rp1_uart=1`. UART device names and exact setup belong in the firmware configuration; the physical connections above are fixed. [S7]

## 2. SpeakJet connections

U1 and U2 have identical wiring except for their UART, status and audio nets. Each uses an 18-pin, 7.62 mm row-spacing socket.

| Pin(s) | Function | Connection |
|---|---|---|
| 1, 2, 3, 4, 6, 7, 8, 9 | Unused event inputs | Ground |
| 5 | Supply ground | Ground |
| 10 | RCX serial input | SJ_A_RX / SJ_B_RX |
| 11 | Active-low reset | Shared SJ_RESET_N |
| 12 | M1 | Individual 10 kΩ pull-up to 3.3 V |
| 13 | M0 | Ground |
| 14 | Supply | 3.3 V |
| 15 | D2 / buffer half full | Separate Pi input |
| 16, 17 | D1 / speaking and D0 / ready | Explicitly unconnected |
| 18 | PWM audio | Separate voice filter input |

R1/R2 are **330 Ω series resistors** in the two UART transmit paths. R18/R19 are **10 kΩ idle-high pull-ups** at the SpeakJet serial inputs. These prevent an unconfigured Pi input pin from leaving a receiver floating. R3/R4 pull M1 high. The unused event grounds, mode biases and reset pull-up follow the manufacturer manual. [S1]

The two voices have separate control streams and can carry separate lyrics and MIDI channels. Their male-like and female-like character is a synthesis/software choice; the two analog circuits deliberately have the same response.

### Stored settings on existing chips

The design assumes the factory 9600-baud setting and D2 configured as active-high buffer-half-full. Previously used chips can retain different EEPROM settings. Firmware should establish known configuration before performance and must not overwrite EEPROM on every note.

M0 is hard-grounded in this revision. The board therefore does not offer the manufacturer's physical demo/auto-baud configuration sequence. A chip with an unknown stored baud can be investigated over supported baud rates or reconfigured in a separate fixture. This is a commissioning limitation, not a reason to connect either serial input to an RS-232 voltage source. [S1]

## 3. Shared reset and panic

**SW1 physically grounds both SpeakJet reset inputs. Q1 provides a separate safe software route to the same reset net.**

- R5, **4.7 kΩ**, pulls SJ_RESET_N to 3.3 V. This stronger pull-up improves the high-level margin while GPIO26 still has its boot-time weak pull-down.
- Q1 is **2N3904BU**: pin 1 emitter to ground, pin 2 base, pin 3 collector to SJ_RESET_N.
- R6, 10 kΩ, connects GPIO21 to the base.
- R7, 100 kΩ, holds the base low while GPIO21 is unconfigured.
- SW1 is normally open between SJ_RESET_N and ground.
- GPIO26 senses the reset net as an input only.

**Q1 lead forming:** The PCB uses the wide TO-92 footprint, with 2.54 mm between adjacent pins and 5.08 mm between pins 1 and 3. Gently form the two outer leads of the straight-lead 2N3904BU below the plastic body, leaving the middle base lead straight. Match the flat body face to the footprint outline. The pin assignment remains 1 emitter, 2 base, 3 collector. This footprint provides the specified copper clearance and more room for hand soldering.

The physical switch cannot short a high GPIO21 output because GPIO21 drives only the transistor base through R6. Both software and physical reset clear both synthesizers together. Per-voice musical panic is a serial/software operation. The monitor input lets software recognize a physical reset, rewind both lyric cursors and reinitialize the chips after release. Debounce the switch and allow chip startup before transmitting new data.

The reset does not erase stored EEPROM settings. A programmed startup phrase can play again after reset; silence that startup behavior during commissioning if appropriate. [S1]

## 4. Audio filters and outputs

U3 is **MCP6002-I/P**, a dual op-amp in DIP8. One section implements a unity-gain Sallen–Key low-pass filter for each voice. It operates from 3.3 V; a separate midrail bias network is unnecessary because the SpeakJet PWM signal already lies inside the positive supply range. The device supports rail-to-rail inputs/outputs and has 1 MHz gain bandwidth. [S3]

### Exact filter topology

For voice A, the signal passes through R8 from SJ_A_PWM to A_FILTER_A, then R9 to A_FILTER_B. U3 pin 3 connects to A_FILTER_B. U3 pins 1 and 2 are joined at A_FILTER_OUT. **C6, 22 nF, runs from A_FILTER_A to A_FILTER_OUT. C7, 10 nF, runs from A_FILTER_B to ground.**

Voice B mirrors this circuit using R10/R11, C8/C9 and U3 pins 5, 6 and 7. The 22 nF capacitor belongs in the feedback path; the 10 nF capacitor goes to ground. Exchanging these values materially changes the response.

| Parameter | Calculated nominal value |
|---|---:|
| Both resistors per voice | 3.3 kΩ |
| Feedback capacitor | 22 nF |
| Ground capacitor | 10 nF |
| Natural frequency | 3.25 kHz |
| Q | 0.742 |
| Approximate −3 dB frequency | 3.40 kHz |
| Maximum passband peaking | 0.04 dB |
| Attenuation at 32 kHz | 39.7 dB |

These values follow the ideal unity-gain Sallen–Key transfer function:

\[
f_0=\frac{1}{2\pi\sqrt{R_1R_2C_fC_g}},\qquad
Q=\frac{\sqrt{R_1R_2C_fC_g}}{(R_1+R_2)C_g}.
\]

The SpeakJet output uses a 32 kHz PWM carrier, and the manufacturer recommends a two-pole output filter. [S1] The chosen filter values are an engineering starting point to preserve useful speech formants while rejecting that carrier. They are **not a measured claim of final audio quality**. Residual carrier, actual signal amplitude, clipping and subjective brightness must be checked on the prototype.

### Output chain

Each filter output feeds a **10 µF DC-blocking capacitor**, positive terminal toward the op-amp, then the top of a **10 kΩ audio-taper pot**. Pot pin 1 is ground, pin 2 the wiper and pin 3 the clockwise/top terminal. A **220 Ω resistor** connects each wiper to its output jack tip. Jack sleeve is ground; both normally closed contacts are unconnected.

C10/RV1/R12/J3 form voice A's output. C11/RV2/R13/J4 form voice B's. The jacks are **NMJ4HFD2**, with pad names T, S, TN and SN. The pots are **PTV09A-2020S-A103**, using the verified horizontal footprint with a 20 mm shaft.

At full volume into a 10 kΩ external input, the coupling capacitor sees approximately 5.05 kΩ. Its calculated high-pass corner is about **3.15 Hz**. A 1 µF capacitor would raise this to approximately 31.5 Hz, making low bass notes less even.

These are unbalanced line outputs intended for a mixer, interface, pedals or other relatively high-impedance input. The passive volume control means source impedance varies with knob setting, reaching roughly 2.7 kΩ at the electrical midpoint including the series resistor. No headphone or speaker power amplifier is included, and a professional +4 dBu output level is not guaranteed from this 3.3 V signal path.

## 5. MIDI input

J2 is the five-pin DIN **KCDX-5S-N**. Only pins 4 and 5 carry the current loop:

1. DIN pin 4 → R14, 220 Ω → U4 pin 1, LED anode.
2. U4 pin 2, LED cathode → DIN pin 5.
3. D1 is antiparallel across the optocoupler LED: **D1 cathode/pin 1 at U4 pin 1**, D1 anode/pin 2 at U4 pin 2.
4. U4 pin 6 receives 5 V; pin 5 is board ground; pin 3 is unconnected.
5. U4 pin 4 is MIDI_RX, pulled to 3.3 V by R15, 2.2 kΩ, and connected to GPIO5.

U4 must be **H11L1M**. Its specified maximum turn-on threshold is 1.6 mA, comfortably below the MIDI receiver limit. The similarly named H11L2M and H11L3M have different thresholds and must not be substituted without review. [S2]

There is **no DC connection** between any MIDI input pin or shield lug and board ground. Do not pour ground copper through the LED side of the optocoupler. The receiver resistor, reverse diode and isolation follow the MIDI electrical specification; optional RF capacitors and ferrites are omitted for this prototype. MIDI is 31,250 baud, 8 data bits, no parity and one stop bit. [S4]

The Kycon drawing is explicitly a **bottom view**. Its footprint must be mirrored correctly when represented as a board top view. [S5]

## 6. Indicators and test points

D2 and D3 are low-current red **WP710A10LID** LEDs, each driven by a Pi GPIO through 1 kΩ. Pin 1 is cathode/ground and pin 2 is anode. Activity indication is software-controlled. The SpeakJet D0/D1 outputs are not loaded by LEDs.

| Test point | Net |
|---|---|
| TP1 | 3.3 V |
| TP2 | Ground |
| TP3 | Voice A filtered output, before DC blocking |
| TP4 | Voice B filtered output, before DC blocking |
| TP5 | MIDI_RX, 3.3 V logic |
| TP6 | SJ_RESET_N |
| TP7 | 5 V |
| TP8 | Voice A serial input after R1 |
| TP9 | Voice B serial input after R2 |

These are bare plated test pads, not purchased components. PWR_FLAG symbols declare the Pi header as the power source for ERC and do not appear on the PCB or BOM.

## 7. Independent design audit

The exported KiCad native netlist was parsed independently and compared with the frozen electrical specification. **All 54 physical components, 158 connected pins and 31 explicitly unconnected pins match.** Component values and footprint identifiers also match. The report in `circuit_netlist_audit.json` records the exact source hashes.

The Kycon DIN bottom-view drawing was checked visually against the mirrored top-view footprint. The H11L1M, MCP6002 DIP8 and 2N3904BU pinout diagrams were inspected directly in the manufacturer PDFs. Their power, input and output pin assignments match the exported netlist. The Sallen–Key capacitor positions, MIDI diode polarity, isolated input nets, output-jack contacts and transistor reset path also pass the electrical audit.

The final routed PCB also passes the independent physical audit: **54 expected footprints and 197 physical pads** match the specification, with two copper layers and five vias. The four additional mounting-hole footprints are deliberately unconnected. Native KiCad reports **zero DRC violations, zero unconnected items and zero schematic-parity differences** in `reports/DRC_final.json`. The final PCB hash and detailed comparisons are in `pcb_connectivity_audit.json`.

Two 2.5 mm square holes in the ground pours remove unhelpful thermal stubs at J1 pin 39 on the front and C5 pin 2 on the back. Both pads retain their routed 0.6 mm ground traces and normal opposite-layer connections; no pad connection override was introduced. The finalization script includes these exact holes.

This audit found no critical electrical connection error. It does not assert measured audio performance or powered hardware operation.

## 8. Prototype validation needed

Before inserting the owned SpeakJets, confirm the ribbon pin mapping and the 3.3 V/5 V rails at the intended IC pins. Verify that both the physical switch and GPIO21 pull the common reset net low, and that it returns high after release. GPIO26 must remain an input during this test.

Then verify idle-high 3.3 V UART signals, known spoken test phrases on both channels, and correct busy-input behavior. Test MIDI reception from both ordinary 5 V and compliant 3.3 V MIDI transmitters if available. Confirm that MIDI_RX never rises to the detector's 5 V supply.

Measure both filtered outputs with sustained vowels, check level with the intended external load, and inspect the 32 kHz residual. Compare both channels and turn each knob through its range. The design is complete enough to fabricate a prototype; these checks resolve the real behavior that connectivity and geometry checks cannot establish.

## Primary sources

- **[S1]** Magnevation, *SpeakJet User's Manual*, revision 1.1, 17 September 2004. Manufacturer-authored manual hosted by Cornell: <https://people.ece.cornell.edu/land/courses/ece4760/Speech/speakjetusermanual.pdf>.
- **[S2]** onsemi, *H11L1M, H11L2M, H11L3M — 6-Pin DIP Schmitt Trigger Output Optocoupler*, revision 4, September 2024: <https://www.onsemi.com/pdf/datasheet/h11l3m-d.pdf>.
- **[S3]** Microchip, *MCP6001/1R/1U/2/4 — 1 MHz, Low-Power Op Amp*, DS20001733L: <https://ww1.microchip.com/downloads/aemDocuments/documents/MSLD/ProductDocuments/DataSheets/MCP6001-1R-1U-2-4-1-MHz-Low-Power-Op-Amp-DS20001733L.pdf>.
- **[S4]** MMA/AMEI, *MIDI 1.0 Electrical Specification Update*, CA-033, 2014: <https://www.midi.org/wp-content/uploads/wpforo/default_attachments/1709416667-ca33-MIDI-10-Electrical-Specification-Update.pdf>.
- **[S5]** Kycon, *KCDX-5S-N manufacturer drawing*: <https://www.kycon.com/Pub_Eng_Draw/KCDX-5S-N.pdf>.

- **[S6]** Raspberry Pi, official GPIO documentation: <https://github.com/raspberrypi/documentation/blob/master/documentation/asciidoc/computers/raspberry-pi/gpio-on-raspberry-pi.adoc>.
- **[S7]** Raspberry Pi, official interface and UART configuration documentation: <https://github.com/raspberrypi/documentation/blob/master/documentation/asciidoc/computers/configuration/interfaces.adoc>.

Component mechanical selection and current Mouser availability are documented separately by the hardware sourcing review. The passive filter equations and loading estimates above are independent circuit calculations.
