# SpeakJet Duet footprint audit

Checked 2026-12-03. Coordinates below are millimetres in the unrotated **top/component view**. All component connections are plated through holes. The custom library is `hardware/SpeakJetDuet.pretty`; `scripts/generate_connector_footprints.py` reproduces its four connector/control footprints and the relocated diode cathode marker from the installed KiCad 10 library and the verified dimensions below.

This audit checks selected parts against published drawings. It does not claim that physical sample parts or a fabricated PCB have been fitted. Stock and prices are snapshots, not a purchase quotation.

## J1 — Würth 61204021621 keyed GPIO header

**Footprint:** `SpeakJetDuet:IDC40_Wurth_61204021621_Vertical`.

The current manufacturer drawing, revision **002.001, 2026-08-30**, supersedes the older 58.32 mm drawing. It specifies a **58.46 × 9.1 mm** body, 48.26 mm between first and last pin positions, 2.54 mm pitch and row spacing, 3 mm solder tails, and recommended **Ø1.1 mm** PCB holes. The local footprint uses Ø1.1 mm drills and 1.8 mm copper pads. The body, notch, and courtyard have been adjusted from the generic KiCad IDC footprint to the current drawing.

Pad 1 is at (0,0), pad 2 at (2.54,0); each succeeding pair advances +2.54 mm in Y, ending with pads 39/40 at Y=48.26. The key notch is on the negative-X/odd-numbered side. The pin-1 marker and keyed cable socket must be checked against the Pi 500's labelled physical pin 1; neither cable colour nor keyboard orientation alone determines that mapping. The selected cable is the finished Adafruit 1988 40-way female-female assembly, Mouser 485-1988, approximately 150 mm long. **Its plug clearance and fit in the Pi 500 case recess have not been physically verified.** Verify plug seating, key orientation, and pin-1 continuity with power disconnected before use.

- [Current Würth drawing](https://www.we-online.com/components/products/datasheet/61204021621.pdf)
- [Mouser 710-61204021621](https://www.mouser.com/en/ProductDetail/Wurth-Elektronik/61204021621?qs=PhR8RmCirEaUSXS3CoqGQQ%3D%3D)
- [Mouser cable 485-1988](https://www.mouser.com/en/ProductDetail/Adafruit/1988?qs=GURawfaeGuA61sDlPzRlbQ%3D%3D)

The manufacturer's current PDF was inspected through the document retrieval service. Direct local download returned HTTP 403, so no local copy is falsely claimed.

## J2 — Kycon KCDX-5S-N full-size DIN5, 180°

**Footprint:** `SpeakJetDuet:DIN5_Kycon_KCDX-5S-N_Horizontal`.

This exact non-shielded, 10 mm mounting-pitch variant has a **20.5 mm wide × 15.5 mm deep** body and 19.5 mm maximum height. The socket axis is 10 mm above the PCB. Its front/socket edge is Y=0, centred at X=0, and the mating direction is **−Y**.

The manufacturer's recommended hole pattern is explicitly **bottom view**. It has been mirrored in X for the top-view KiCad footprint while keeping the socket edge at Y=0. This view conversion is essential; copying the printed bottom-view pin coordinates directly would swap MIDI pins 4 and 5.

| Pad | Top-view X | Top-view Y | Function |
|---|---:|---:|---|
| 1 | −7.5 | 12.5 | Unused DIN contact |
| 2 | 0 | 12.5 | Unused cable shield contact; no board-ground connection |
| 3 | +7.5 | 12.5 | Unused DIN contact |
| 4 | −5 | 15 | MIDI current-loop input |
| 5 | +5 | 15 | MIDI current-loop return |
| MP1 | −5 | 3 | Soldered mechanical retention tab; electrically isolated |
| MP2 | +5 | 3 | Soldered mechanical retention tab; electrically isolated |

All seven holes are **Ø1.4 mm plated**, with **Ø3.2 mm circular copper pads**. Pin 1 is identified by fabrication and silkscreen text instead of a square pad: a square at this diameter would encroach on the adjacent diagonal pad. The minimum adjacent pad-edge gap is approximately 0.336 mm. The two front tabs are metal solder lugs, not plastic locating pegs. All seven real holes are retained, including unused electrical contacts. The footprint courtyard is X=±10.5, Y=−0.25…16.85 mm, accommodating the rear pads as well as the plastic body.

- [Manufacturer individual drawing, revision A5](https://www.kycon.com/Pub_Eng_Draw/KCDX-5S-N.pdf)
- Local copy: `references/kycon_KCDX-5S-N_drawing.pdf`
- [Mouser 806-KCDX-5S-N](https://www.mouser.com/en/ProductDetail/Kycon/KCDX-5S-N?qs=uMQTibCNu0QKDGeRAj6hLg%3D%3D)

## J3/J4 — Neutrik NMJ4HFD2 mono ¼-inch jacks

**Footprint:** `SpeakJetDuet:Jack_6.35mm_Neutrik_NMJ4HFD2_Horizontal`.

The exact KiCad footprint was compared with Neutrik's drawing labelled **PCB layout (component side)**. Pads, fabrication geometry and courtyard were retained. It is a PCB-pin jack with a full threaded nose and supplied retaining nut. Its mouth points **+X**. The main housing front plane is X=17.05 mm, the threaded nose extends to X=25.9 mm, and the audio axis is Y=8.115 mm. The body is 18.2 mm wide. The manufacturer's panel cutout is Ø11.2 mm; the product page specifies panel thickness below 3 mm.

| Pad | X | Y | Connection |
|---|---:|---:|---|
| T | 0 | 0 | Plug tip / audio signal |
| S | 12.7 | 0 | Plug sleeve / board ground |
| TN | 0 | 16.23 | Tip normal contact; left unused |
| SN | 12.7 | 16.23 | Sleeve normal contact; left unused |

All four drills are **Ø1.4 mm**, with Ø3 mm pads. No locating pegs or mounting screw holes are required on the PCB. The switching contacts remain physical solder pads even though they are not connected in this design. The footprint courtyard includes the projecting nose, X=−7.45…26.4 and Y=−2…18.23 mm. Preserve room for the front nut and inserted plug; do not put another control in that space.

- [Manufacturer product page](https://www.neutrik.com/en/product/nmj4hfd2)
- [Manufacturer mechanical drawing](https://www.neutrik.com/media/8576/download/st-nmj4hfd2.pdf?v=2)
- Local copy: `references/neutrik_NMJ4HFD2_drawing.pdf`
- [Mouser 550-10201](https://www.mouser.com/en/ProductDetail/Neutrik/NMJ4HFD2?qs=eq47NuTtZvktECFTcsfPAA%3D%3D)

## RV1/RV2 — Bourns PTV09A-2020S-A103, 10 kΩ audio taper

**Footprint:** `SpeakJetDuet:Potentiometer_Bourns_PTV09A-2020S-A103_Horizontal`.

The `PTV09A-2` family is the **side-mount, bushingless, 10 mm shaft-axis-height** version. Bourns calls the terminal configuration vertical/side mount; its shaft lies horizontally relative to the PCB, which is why the KiCad footprint name ends in Horizontal. Do not substitute the `PTV09A-1` footprint.

The selected suffix specifies a **20 mm**, 6 mm diameter insulated knurled shaft with **18 teeth**, no centre detent, and A audio taper. The stock KiCad `PTV09A-2_Single_Horizontal` pads are correct, but its displayed shaft is 15 mm. The custom footprint extends the shaft outline and courtyard by 5 mm; pad coordinates are unchanged. The shorter generic 3D model was removed to avoid suggesting an exact 20 mm model.

At rotation zero the shaft points **+X**, along Y=−2.5 mm. The exact 20 mm shaft end is X=18.5 mm. Signal pads use Ø1.0 mm holes and Ø1.8 mm copper:

| Pad | X | Y | Meaning / connection |
|---|---:|---:|---|
| 1 | 0 | 0 | CCW end / ground |
| 2 | 0 | −2.5 | Wiper / audio output |
| 3 | 0 | −5 | CW end / filtered audio input |
| MP | −3.3 | −7.5 | Retention solder tab; no signal net |
| MP | −3.3 | +2.5 | Retention solder tab; no signal net |

The retention tabs use Ø2.3 mm plated holes and Ø4.6 mm pads. Bourns specifies 2.2 +0.2/−0.0 mm holes, so this drill is within its recommendation. The full courtyard is X=−5.85…18.76, Y=−10.05…5.06 mm. Wiring terminal 1 to ground and terminal 3 to the input makes the level increase clockwise, viewed from the shaft end; Bourns' A-taper graph is terminal 1–2 output over terminal 1–3 input. The plastic shaft can be turned directly on a prototype. No panel nut is supplied for this bushingless version and no generic 24-tooth guitar knob is specified.

- [Bourns PTV09 datasheet via Mouser](https://www.mouser.com/datasheet/3/40/1/ptv09.pdf)
- [Manufacturer datasheet URL](https://www.bourns.com/docs/Product-Datasheets/ptv09.pdf)
- [Mouser 652-PTV09A2020SA103](https://www.mouser.com/en/ProductDetail/Bourns/PTV09A-2020S-A103?qs=Zq5ylnUbLm4RSSyyMKQsbg%3D%3D)

The manufacturer drawing was inspected through document retrieval. Direct downloads returned a block page, so the local references directory does not contain a purported copy.

## Other through-hole parts

| Selected part | Footprint | Fit/polarity check |
|---|---|---|
| Yageo MFR-25FBF52 axial resistors | `Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal` | 6.3 × 2.4 mm body, nominal Ø0.55 mm leads; 10.16 mm lead forming pitch |
| KEMET R82EC2100DQ50J / R82EC2220DQ50J | `Capacitor_THT:C_Rect_L7.2mm_W2.5mm_P5.00mm` | 10 nF / 22 nF, 100 V, 5%; 7.2 × 2.5 × 6.5 mm body; 5 mm pitch; Ø0.5 mm leads; nonpolar |
| KEMET C315C104K5R5TA7301 | `Capacitor_THT:C_Disc_D3.8mm_W2.6mm_P2.50mm` | 100 nF, 50 V X7R; body L3.81, T2.54, H3.14 mm max; leads 2.54 ±0.78 mm apart, so 2.5 mm footprint pitch is compatible; nonpolar |
| Panasonic EEU-FR1H100 | `Capacitor_THT:CP_Radial_D5.0mm_P2.00mm` | 10 µF, 50 V; Ø5 × 11 mm; 2 mm lead pitch; positive terminal at pad 1 |
| onsemi 2N3904BU | `Package_TO_SOT_THT:TO-92_Inline_Wide` | Straight-lead TO-92, formed to 2.54 mm adjacent-pin pitch for this board; 1 emitter, 2 base, 3 collector; keep the centre base lead straight and match the flat face on the fabrication outline |
| Vishay 1N4148-TAP | `SpeakJetDuet:D_DO35_P7.62_K_Right` | Stock axial DO-35 pads, band and courtyard; pad 1 cathode. Only the silk K text moves from local (0, −1.8) to (0, +2.0) to clear U4 |
| Kingbright WP710A10LID | `LED_THT:LED_D3.0mm` | Red low-current T-1 LED; 2.54 mm pitch, Ø0.9 mm recommended holes; pad 1 cathode/short lead, pad 2 anode/long lead |
| C&K PTS645SL50-2 LFS | `Button_Switch_THT:SW_PUSH_6mm` | THT, 6 × 6 mm body, 5 mm actuator height; 6.5 × 4.5 mm hole grid, manufacturer's Ø1 mm holes (generic footprint Ø1.1 mm) |

### SW1 contact mapping

The C&K manufacturer drawing shows physical terminals 1 and 2 permanently joined, and physical terminals 3 and 4 permanently joined. In the chosen KiCad footprint, the two pads at Y=0 share logical pad 1, and the two pads at Y=4.5 share logical pad 2. Pressing the switch connects these two rows. This mapping matches the schematic's normally-open reset switch; the component's four legs do not represent four independent contacts. The drawing was visually checked on page 2 of `references/ck_PTS645_datasheet_distributor_mirror.pdf`, the C&K February 2018 datasheet hosted by [Farnell](https://www.farnell.com/datasheets/2706291.pdf). It agrees with the current [C&K/Littelfuse PTS645 drawing](https://www.littelfuse.com/assetdocs/littelfuse-c-k-tactile-pts645-series-datasheet?assetguid=d58fc8a8-f6e1-4527-ab68-27635e632e39).

Datasheet copies successfully downloaded are listed in `references/`. The complete purchasing BOM includes the exact Mouser codes, quantities and source URLs. Mounting holes and test pads are bare PCB features; the BOM does not prescribe separate hardware for them.

## Library provenance and limits

### Board-edge silkscreen

The selected connectors protrude beyond the PCB. Their complete mechanical geometry remains on F.Fab and in the courtyards, while the local footprints' silkscreen avoids the board edges. For the Neutrik jack, whose housing face is at X=17.05 mm, silkscreen ink is bounded to X≤16.70 mm and the nose/bushing projection is omitted. The pot's 20 mm shaft is omitted from silkscreen; the retained body/base outline ends at X=4.41 mm before the board edge at X=5 mm. For the DIN socket, whose mouth is at Y=0, the front silkscreen ink begins at Y=0.30 mm. These edits do not alter pads, drills, copper, fabrication outlines, or courtyards. The GPIO header is unchanged.

The jack footprint is from KiCad's Connector_Audio library. The pot and IDC footprints are derived from KiCad's Potentiometer_THT and Connector_IDC libraries, with the mechanical changes identified above. The diode comes from KiCad's Diode_THT library with only its silkscreen K text relocated; its original 3D model remains referenced. KiCad library assets use the [Creative Commons Attribution-ShareAlike 4.0 licence with KiCad library exception](https://www.kicad.org/libraries/license/). The DIN footprint was authored directly from Kycon's individual engineering drawing; its silk pin-1 text uses 0.15 mm line thickness. All five files were loaded using `pcbnew.FootprintLoad` in KiCad 10.0.8; the resulting pad counts are respectively 4, 5, 40, 7 and 2. This checks file parsing and pad presence, not physical fit or electrical performance.
