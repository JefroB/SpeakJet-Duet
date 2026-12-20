# Mechanical information — SpeakJet Duet A0

All dimensions are millimetres. Coordinates refer to the component-side/top view, with the PCB's rear-left bounding corner at (0, 0), X increasing to the right and Y increasing toward the front audio/control edge. The bare board is 90 × 70 mm with 2 mm corner radii and nominal 1.6 mm thickness.

## Mounting holes

Four non-plated 3.2 mm holes accept M3 hardware. Hardware and standoffs are not included in the purchasing BOM. The four locations are deliberately asymmetric to keep clear of the rear DIN connector, front audio jacks and their solder joints.

| Hole | X | Y |
|---|---:|---:|
| H1 | 4 | 18 |
| H2 | 86 | 25 |
| H3 | 4 | 41 |
| H4 | 86 | 41 |

The plated mounting holes belonging to the pots and DIN connector are component retention points, not enclosure mounting holes.

## Connector and control arrangement

| Feature | Position / orientation |
|---|---|
| GPIO J1 | Pad 1 at (7, 10); long axis across the rear edge; pin 2 at (7, 7.46) |
| DIN J2 | Mouth centered at (76, 0), facing the rear, toward negative Y |
| Output A J3 | Plug axis X = 15; housing front at Y = 70; faces positive Y |
| Output B J4 | Plug axis X = 77; housing front at Y = 70; faces positive Y |
| Level A RV1 | Shaft axis X = 37; faces positive Y |
| Level B RV2 | Shaft axis X = 55; faces positive Y |

The jack noses, pot shafts and ribbon cable extend beyond the bare-board envelope. The fabrication-layer drawing preserves those projections. Do not size an enclosure from the 90 × 70 mm outline alone.

The pot shafts and jack axes need not have identical heights above the PCB. Establish panel-hole heights from the manufacturer drawings and actual parts before printing an enclosure. No enclosure or final front-panel drilling template is supplied in this hardware revision.

The selected Neutrik jacks include their nuts. Their manufacturer limits panel thickness to less than 3 mm. Use the exact NMJ4HFD2 PCB-mount part, not a solder-lug variant. The Bourns selected shaft is 20 mm; its drawing in the custom footprint reflects that length.

## Footprint fidelity

The DIN drawing is a bottom view. Its X coordinates were mirrored into the top-view KiCad footprint; pins 4 and 5 were independently checked. The current Würth header drawing specifies 58.46 × 9.1 mm housing dimensions with 1.1 mm recommended PCB holes. Those current dimensions are used.

Connector silkscreen is clipped to the board; the full housings and projections remain on F.Fab and the courtyard layers. The custom diode footprint changes only the position of its cathode letter, preserving the standard pad geometry and cathode-band drawing.

Before ordering a case, print an assembly view at 100% and compare the purchased connectors, sockets and controls against it. This does not replace the electrical CAD checks; it verifies the remaining physical-fit assumptions.
