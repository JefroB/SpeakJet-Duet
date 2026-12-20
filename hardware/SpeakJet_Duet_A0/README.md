# TH3RDWAVE SpeakJet Duet — revision A0

A two-voice, through-hole MIDI vocal-synthesizer daughterboard for a Raspberry Pi 500. It uses the two SpeakJet chips already owned by the builder. Each chip has an independent serial control connection and its own filtered, level-controlled, unbalanced ¼-inch line output. One optically isolated 5-pin DIN input carries MIDI for both voices. The Pi connects through a short 40-way GPIO ribbon cable and supplies board power.

## Start here

Open `hardware/SpeakJet_Duet.kicad_pro` in **KiCad 10**. The project includes its custom symbols and connector footprints. The schematic has two A3 sheets. `hardware/SpeakJet_Duet_schematic.pdf` is the reading copy.

For fabrication, use **SpeakJet_Duet_A0_OSHPark.zip** from the delivered package. It contains only the seven Gerber layers and separate plated/non-plated Excellon drill files. The complete design ZIP is for editing and assembly; the smaller OSH Park ZIP is for uploading to the fabricator.

Use `bom/Mouser_bulk_import.txt` with Mouser's Price and Availability Assistant. `bom/SpeakJet_Duet_BOM.csv` includes quantities, exact ordering codes, references, prices and source links. Buy the specified connector variants; similarly named parts may have different pin layouts.

Read `docs/Pi500_Bringup.md` before connecting the board. It contains the GPIO assignments, UART setup, connector orientation and first-power checks.

## Design at a glance

| Item | Design |
|---|---|
| PCB | 90 × 70 mm, 2 mm corner radii, two copper layers |
| Fabrication | OSH Park standard two-layer, nominal 1.6 mm, 1 oz copper, ENIG |
| Assembly | Through-hole components throughout; all four ICs socketed |
| Voices | Two SpeakJets, independently controlled |
| MIDI input | One isolated 5-pin DIN input, H11L1M receiver |
| Audio | Two separate mono ¼-inch outputs with 10 kΩ logarithmic level controls |
| Filters | Two unity-gain Sallen–Key low-pass filters, one MCP6002 dual amplifier |
| Filter values | 3.3 kΩ / 3.3 kΩ; 22 nF feedback; 10 nF to ground |
| Calculated filter | Natural frequency about 3.25 kHz; Q about 0.742 |
| Coupling | 10 µF per output; 220 Ω jack isolation resistor |
| Power | Pi GPIO 3.3 V for both SpeakJets and audio amplifier; 5 V for optocoupler detector |
| Reset | Shared hardware button and transistor-driven software reset; Pi can monitor reset |
| Indicators | Two red LEDs controlled by the Pi software |
| Test access | Nine bare plated test pads; no test-point hardware required |

## Price estimate

The sourced added components total **$22.10 USD**, including the approximately 150 mm GPIO ribbon and all four sockets, using observed quantity-one prices on December 3, 2026. The two SpeakJets are listed as already owned. Shipping, sales tax, tariffs, optional knobs, enclosure and mounting hardware are excluded.

At OSH Park's published $5 per square inch for three copies, a 90 × 70 mm rectangular bounding area gives approximately **$48.83 for three PCBs**. The website's actual uploaded-board quotation controls the final price. Rounded corners and panel processing may affect that quotation. One parts set plus the three-board purchase is approximately **$70.93 before the excluded costs**. When allocating one third of the board purchase to each populated unit, the parts-plus-PCB estimate is approximately **$38.38 per unit**, excluding the owned Pi and SpeakJets.

Sources: <https://docs.oshpark.com/services/two-layer/> and the distributor URLs in the BOM. The BOM is an estimate, not a submitted order or checkout quotation.

## Hardware status and software boundary

This is a **first hardware prototype**, designed and checked in CAD. The package contains the routed board, electrical schematic, fabrication files, component sourcing and build notes. It has not been fabricated or powered during this work.

The hardware provides the independent voice connections required for channel 1/channel 2 singing, two lyric scripts, and distinct vocal presets. The complete MIDI-to-lyrics performance application is a separate software task. Its planned default behavior is one monophonic vocal part per chip, with independent lyric position, pitch, articulation and expression. MIDI channel numbers are software settings.

The first powered build must establish analog level/noise, residual PWM carrier, preferred filter voicing, actual chip baud rates, Pi serial timing and practical vowel sustain/release. The bench helper, if used, is a serial connection test; it is not the finished musical application.

## Assembly decisions

- Install the two 18-pin SpeakJet sockets and the 8-pin and 6-pin sockets in the orientations shown by pin 1 and the silkscreen notch. U4 faces a different direction from U1/U2/U3.
- Q1 uses a wider footprint for hand soldering. Form the two outer leads of the specified 2N3904BU to 2.54 mm adjacent spacing, without swapping emitter and collector; align its flat face with the fabrication drawing.
- C5, C10 and C11 are polarized. Their positive pads are marked. D1's band goes at the marked cathode; the LED cathodes go to the square pads.
- The Bourns pots have usable plastic shafts. Separate knob caps are optional and are not in the BOM.
- The Neutrik outputs are line outputs intended for mixer/interface inputs. Their normal contacts are deliberately unused.
- Keep the cable-side MIDI loop isolated from board ground. DIN pin 2 and the two DIN mounting tabs are intentionally not connected to ground.
- Use a straight-through 40-way ribbon, matching physical pin 1 at both ends. The chosen cable's connector fit in the Pi 500 case recess has not been physically checked.

## Files and reproducibility

- `hardware/`: authoritative editable KiCad design, custom libraries and schematic PDF.
- `fabrication/`: Gerbers, drills and fabricator ZIP.
- `bom/`: complete purchasing list and import text.
- `previews/`: actual CAD-generated views and assembly drawings.
- `docs/`: bring-up, schematic and mechanical information.
- `design_data/`: explicit pin/net specification, placement table and independent audit records.
- `reports/`: final ERC, DRC, connectivity and fabrication verification results.
- `scripts/`: generators, validators and export helpers. KiCad's `pcbnew` Python module is required for board scripts. Use the Python interpreter associated with the installed KiCad package.

The delivered `.kicad_pcb` is the routed design. `build_board.py` deliberately creates an `_unrouted` intermediate; it does not overwrite the completed board. Rebuilding the final board requires the routing session and the finishing/verification steps, not just the placement generator. Normal KiCad edits should be made to the authoritative project and then checked again before fabrication.

## Primary technical references

- SpeakJet manufacturer manual: <https://people.ece.cornell.edu/land/courses/ece4760/Speech/speakjetusermanual.pdf>
- Raspberry Pi configuration: <https://www.raspberrypi.com/documentation/computers/configuration.html>
- Raspberry Pi overlay definitions: <https://raw.githubusercontent.com/raspberrypi/firmware/master/boot/overlays/README>
- H11L1M family datasheet: <https://www.onsemi.com/pdf/datasheet/h11l3m-d.pdf>
- MCP6002 datasheet: <https://ww1.microchip.com/downloads/aemDocuments/documents/MSLD/ProductDocuments/DataSheets/MCP6001-1R-1U-2-4-1-MHz-Low-Power-Op-Amp-DS20001733L.pdf>
- OSH Park two-layer service: <https://docs.oshpark.com/services/two-layer/>

Detailed connector drawing references and checked pad coordinates are in `docs/footprint_audit.md`.
