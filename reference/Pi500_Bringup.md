# Pi 500 bring-up: SpeakJet Duet A0

This procedure takes the assembled board from unpowered inspection to two independently speaking outputs and a checked MIDI input. The supplied `speakjet_ready.py` is a short serial/audio bench probe. MIDI-to-lyrics playback, sustained-note handling and the singing application are later software work.

The board is powered entirely by the Pi GPIO connector. U1 and U2 are the SpeakJets, U3 is the MCP6002, and U4 is the H11L1M. The two mono outputs feed line inputs on a mixer, interface or powered speaker. Start with the receiving equipment's gain low.

`previews/SpeakJet_Duet_Assembly.pdf` is a component-side assembly and position reference at 1:1 scale. Print it using **Actual size / 100%**, with Fit disabled. Check that the board outline is **90 mm wide** or that mounting-hole centres H3-H4 are **82 mm apart** before using the print as a position template. The longer PDF page includes connector and shaft projections beyond the 70 mm board depth; use the supplied fabrication drill files for PCB manufacture.

## 1. Assemble and inspect with power disconnected

Fit the low parts first, then sockets, connectors, pots and the larger capacitors. Leave U1-U4 out of their sockets for the first power check. Inspect both sides for solder bridges and incomplete joints.

Check these details against the assembly drawing and each component's own pin-1 mark:

- The band on D1 is its cathode and aligns with the marked K end.
- The negative stripes on C5, C10 and C11 face the negative pads. C10/C11 positive terminals face the amplifier electrically.
- LED cathodes go to the K/pin-1 pads.
- Q1 uses the wide TO-92 footprint: gently form the two outer leads to the footprint's 2.54 mm spacing, leaving the centre base lead straight. Match the flat face to the outline; the selected 2N3904BU has emitter/base/collector on pins 1/2/3.
- Fit all four DIP sockets with their notches matching the board outlines. In the supplied component-side layout, with GPIO at the top and audio jacks at the bottom, U1/U2/U3 notches face left and U4's notch faces right. Check the pin-1 pad rather than assuming every IC faces the same way.

Use resistance/continuity mode while the board is disconnected from the Pi:

| Measurement | Expected connection |
|---|---|
| J1 pin 1 to TP1 | Direct continuity: +3V3 |
| J1 pin 2 to TP7 | Direct continuity: +5V |
| J1 pin 6 to TP2 | Direct continuity: GND |
| TP1 to U1/U2 socket pin 14 and U3 socket pin 8 | Direct continuity |
| TP7 to U4 socket pin 6 | Direct continuity |
| TP2 to U1/U2 pin 5, U3 pin 4 and U4 pin 5 | Direct continuity |
| TP1 to TP2; TP7 to TP2; TP1 to TP7 | No persistent near-zero-ohm short; capacitor charging can briefly change the reading |
| MIDI input contacts and shield tabs to TP2 | No direct continuity: this is the isolated input side |

## 2. Check the Pi 500 cable orientation

The Pi 500's rear GPIO header is rotated 180 degrees relative to the usual Raspberry Pi board illustrations. Raspberry Pi labels physical pins 1 and 40; use those marks and the pin-1 mark on J1. Do not select orientation from a remembered left/right picture or from the cable stripe alone. [Raspberry Pi GPIO orientation documentation](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio).

With the ribbon unplugged at both ends, verify the cable is straight through: position 1 to position 1, 2 to 2, 39 to 39 and 40 to 40. Recheck the marked position 1 on the Pi end and on J1 before attaching it. The Pi connector may allow a plug to be fitted incorrectly despite the board-side key.

Always shut down the Pi and remove its power before inserting/removing the ribbon or socketed ICs. Keep the board on insulating standoffs during testing.

## 3. Configure three hardware UARTs

Use a current Raspberry Pi OS installation for the Pi 500. The Pi 5-family overlays also apply to Pi 500. In `/boot/firmware/config.txt`, add these lines in a section that applies to the Pi 500, such as `[all]`:

```ini
# SpeakJet Duet A0: no CTS/RTS parameters
dtoverlay=uart0-pi5
dtoverlay=uart2-pi5
dtoverlay=uart4-pi5
```

The overlays enable the UARTs. Leave CTS/RTS and RS485 options disabled. In particular, UART4's optional CTS/RTS would take GPIO14/15 away from voice A; UART0's optional CTS/RTS would take GPIO16 away from the voice A busy input. The unused TX/RX partners in the following table are unconnected on this PCB. [Official overlay definitions](https://raw.githubusercontent.com/raspberrypi/firmware/master/boot/overlays/README).

| Function | Overlay / UART | GPIO used | J1 physical pin | UART partner left unconnected | Serial settings |
|---|---|---:|---:|---|---|
| Voice A data to U1 | `uart0-pi5` / UART0 | GPIO14 TX | 8 | GPIO15 RX, pin 10 | 9600 baud, 8N1 by chip factory default |
| MIDI input from U4 | `uart2-pi5` / UART2 | GPIO5 RX | 29 | GPIO4 TX, pin 7 | **31250 baud, 8N1** |
| Voice B data to U2 | `uart4-pi5` / UART4 | GPIO12 TX | 32 | GPIO13 RX, pin 33 | 9600 baud, 8N1 by chip factory default |

Disable the serial login console while keeping serial hardware available. In `sudo raspi-config`, choose Interface Options, Serial Port, answer **No** to a serial login shell and **Yes** to serial hardware. Check `/boot/firmware/cmdline.txt` for serial `console=` or `earlycon` settings that target these UARTs; remove those assignments while preserving the other boot arguments and the file's single-line format. Disable any manually configured serial-getty service on the three selected devices.

Keep firmware debug output off GPIO14/15: do not enable `enable_rp1_uart=1`. Do not add `enable_uart=1` merely to select this board's ports; on Pi 5-family machines that setting can move console output onto GPIO14/15, so console settings must be checked if it already exists. Reboot after editing the configuration. [Official UART and console documentation](https://github.com/raspberrypi/documentation/blob/master/documentation/asciidoc/computers/configuration/interfaces.adoc).

### Verify the actual devices and pin functions

Read the installed overlay help, which describes the software actually on your Pi:

```sh
dtoverlay -h uart0-pi5
dtoverlay -h uart2-pi5
dtoverlay -h uart4-pi5
pinctrl get 5,12,14
ls -l /dev/ttyAMA* /dev/serial*
```

GPIO14 should show TXD0, GPIO12 TXD4, and GPIO5 RXD2. Use the real UART device nodes identified on your installation. Do not assume `/dev/serial0` means voice A; on Pi 5-family systems it can refer to the debug UART. The commands below use `/dev/ttyAMA0` and `/dev/ttyAMA4` as examples to replace with the devices you have verified. If mapping remains unclear, confirm the selected port's TX waveform on TP8 or TP9 with a logic analyser before relying on audio.

### General GPIO assignments and initial states

These are BCM GPIO numbers, separate from the physical connector numbers:

| Signal | BCM GPIO | Physical pin | Initial mode |
|---|---:|---:|---|
| U1 buffer half full | 16 | 36 | Input, pull disabled |
| U2 buffer half full | 20 | 38 | Input, pull disabled |
| Shared reset request through Q1 | 21 | 40 | Output low; high asserts reset |
| Voice A LED | 22 | 15 | Output low |
| Voice B LED | 23 | 16 | Output low |
| Physical/shared reset monitor | 26 | 37 | **Input only, pull disabled** |

For a manual bench session with no competing GPIO application, set those states explicitly:

```sh
pinctrl set 21 op pn dl
pinctrl set 26 ip pn
pinctrl set 16,20 ip pn
pinctrl set 22,23 op pn dl
pinctrl get 16,20-23,26
```

Do not apply ordinary GPIO-mode commands to the UART pins. Do not drive GPIO26: SW1 and Q1 can both ground the reset net. `pinctrl set` is a direct bench/debug operation; a later application should request and own its GPIO lines through a Pi 5-compatible GPIO interface. [Official pinctrl command syntax](https://github.com/raspberrypi/utils/blob/master/pinctrl/pinctrl.c).

## 4. Measure the empty sockets

With U1-U4 still removed, connect the checked ribbon and power the Pi. Configure the GPIO initial states above. Clip the meter's ground lead to TP2 and use a fine probe for the supply pads.

| Point | Expected DC voltage relative to TP2 |
|---|---:|
| TP1; U1/U2 pin 14; U3 pin 8 | About **3.3 V** |
| TP7; U4 pin 6 | About **5 V** |
| U1/U2 pin 5; U3 pin 4; U4 pin 5 | 0 V |
| TP6 / U1/U2 pin 11, button released | Near 3.3 V after GPIO26 pull is disabled |
| TP6 while SW1 is held | Near 0 V |
| U1/U2 pin 12, M1 | Near 3.3 V |
| U1/U2 pin 13, M0 | 0 V |
| TP8 and TP9, configured UARTs idle | Near 3.3 V |
| TP5, MIDI receiver output | Near 3.3 V from its pull-up |

If the 3.3 V and 5 V supplies are swapped, a ground pin has supply voltage, or pressing/releasing SW1 does not change TP6, power off and correct the assembly or cable mapping before fitting ICs. These voltages are expected from this schematic; they are not measurements of a built prototype.

## 5. Fit the ICs and test the two audio paths

Shut down and unplug power. Insert U3 and U4, then the two SpeakJets, matching every pin-1/notch mark. Power up again, repeat the rail checks, and press/release SW1 after the UARTs have initialised. This clears any startup bytes from both chips without rewriting their stored configuration.

Connect voice A's J3 output to one line input, turn RV1 down, then raise it cautiously. From the project directory, preview the short probe command:

```sh
python3 scripts/speakjet_ready.py /dev/ttyAMA0 --dry-run
```

Then send it to the verified voice A UART:

```sh
python3 scripts/speakjet_ready.py /dev/ttyAMA0
```

Listen for **Ready**. Repeat with voice B's verified UART, J4 and RV2:

```sh
python3 scripts/speakjet_ready.py /dev/ttyAMA4
```

The helper configures only the explicitly selected terminal at 9600 baud, eight data bits, no parity, one stop bit, and no software/hardware flow control. It sends exactly `5c 30 56 5c 41`: the ASCII sequence `\0V\A`. The first byte is a literal backslash, **not** a NUL character. This enters SCP, asks for the audible acknowledgement, and exits SCP. Entry clears pending serial input; no EEPROM-write command is issued. The helper restores the terminal settings when it exits and receives no acknowledgement bytes. [SpeakJet manual, SCP examples on printed pages 6-8](https://people.ece.cornell.edu/land/courses/ece4760/Speech/speakjetusermanual.pdf).

Previously used SpeakJets can retain a nondefault baud rate or other EEPROM settings. If the waveform is correct but a chip does not answer at 9600, check its previous configuration before changing hardware. This board holds M0 low and does not provide the demo/auto-baud mode controls. The helper deliberately does not reset the chip's EEPROM or sweep baud rates.

For each voice, verify the correct jack speaks, the other voice remains independent, and its level control changes the output. TP3 and TP4 are the filtered signals before the coupling capacitors; they can have a DC offset. The jack signals are after the coupling capacitors and level controls. If using a scope, check UART activity at TP8/TP9, the chip's PWM output at pin 18, then filtered audio at TP3/TP4 to locate a silent stage.

The activity LEDs are controlled by software, so they need not flash during this probe. Test them separately with `pinctrl set 22 op pn dh` or GPIO23, and return them low afterwards.

## 6. Check MIDI input independently

Connect a known working keyboard/controller's DIN MIDI OUT to J2. TP5 should idle near 3.3 V and produce transitions when the controller sends data. A scope or logic analyser connected to TP5 and TP2 should decode **31250 baud, 8N1, normal TTL polarity**; one bit lasts 32 microseconds. Do not connect the analyser's ground to the floating MIDI-input side of U4.

For a Linux receive test, open the verified UART2 device in a serial tool that supports the exact 31250 rate, with XON/XOFF and CTS/RTS disabled. Confirm bytes arrive when notes are played; clock or active-sensing bytes may also arrive between notes. Some ordinary terminal tools cannot select this nonstandard rate, so their failure is not proof of a board fault. DIN MIDI data will not automatically make this board sing until the MIDI/lyrics application is implemented.

## 7. Initial pass criteria and useful fault checks

Record rail voltages, device names and which voice answered. The initial board passes this procedure when both separate UARTs produce Ready on their intended outputs, both pots work, the shared reset works, LEDs respond to their GPIOs, and MIDI data reaches UART2 at the correct rate.

| Symptom | First useful check |
|---|---|
| Neither voice responds | Pin-1 cable mapping, supply measurements, reset released, UART console disabled |
| One voice responds | Its device mapping, UART activity at TP8/TP9, chip orientation and stored baud |
| Chip PWM exists but jack is silent | U3 supply/orientation, filter components, coupling capacitor polarity, pot and jack contact numbering |
| Serial writes appear to stall | Hardware/software flow control disabled; no other process owns the UART |
| Unexpected words at boot | Console/firmware debug output on GPIO14; reset after UART initialisation |
| MIDI stays high | Keyboard actually using DIN OUT, MIDI cable, D1 direction, U4 orientation/supply, J2 pins 4/5 |
| MIDI stays low or has wrong levels | U4 and R15, shorts on TP5, correct 3.3 V pull-up rail |

The subsequent software work should use separate MIDI channels and lyric state for the two chips, respect their busy outputs, and validate vowel sustain, note-off and panic behaviour on the real hardware. This bring-up procedure establishes the electrical paths and basic speech response first.
