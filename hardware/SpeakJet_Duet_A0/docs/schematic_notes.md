# Schematic source and validation

Open `hardware/SpeakJet_Duet.kicad_pro` in KiCad 10. The project contains two editable A3 schematic sheets:

- `SpeakJet_Duet.kicad_sch`: Pi GPIO, both SpeakJets, supply entry, reset circuit and activity LEDs.
- `Audio_MIDI.kicad_sch`: separate audio filters and volume controls, line output jacks, and the isolated MIDI input.

The main schematic links to the audio/MIDI sheet. Global net labels connect the sheets. `SpeakJetDuet.kicad_sym`, `sym-lib-table`, `fp-lib-table`, and `SpeakJetDuet.pretty` travel with the project. Stock symbols and footprints resolve through the normal KiCad 10 library variables.

`hardware/SpeakJet_Duet_schematic.pdf` is the two-page reading copy. SVG reading copies are in `previews/schematic_svg/`.

## Rebuild from the reviewed specification

From the project directory:

```sh
python3 scripts/build_schematic.py --export
```

This command rebuilds both schematic files and the project symbol library, exports the native KiCad netlist/PDF/SVG, runs ERC, and checks the resulting native netlist against `design_data/circuit_spec.json`. It stops on an ERC violation or a failed comparison.

The generator is reproducible and uses deterministic symbol UUIDs. It does not preserve manual edits to the generated schematic. Either keep changes in the circuit specification and generator, or continue editing the native KiCad project without rebuilding from the script.

## Checks included

The delivered schematic passes KiCad 10 ERC with zero violations and no exclusion entries. `reports/erc.json` and `reports/erc.rpt` contain the results.

`scripts/validate_schematic.py` independently compares the native KiCad netlist to the reviewed circuit specification. It checks all 54 physical component references, the exact membership and names of all 36 connected nets, all 31 intentional no-connect pins, component values and footprint IDs, and the symbol UUID paths used to link PCB footprints to schematic symbols. Results are saved to `reports/schematic_validation.json`.

The three power flags declare the supplies entering from the Pi connector; they are virtual symbols without PCB footprints. The nine test points are bare plated PCB pads and do not require purchased components. Board-only mounting holes are not schematic components.

U1 through U4 use DIP socket footprints, including the larger socket body courtyards. These footprint choices match the sockets included in the bill of materials; the IC pin numbers and electrical connections are unchanged.

The custom pot symbol is drawn with terminal 3 at the top, terminal 1 at the bottom, and terminal 2 as the wiper. Its terminal numbers remain identical to the selected physical potentiometer and the reviewed circuit specification.

These checks establish consistency of the design files. The first assembled board still needs the electrical bring-up and listening checks described in the project documentation.
