# SpeakJet Duet purchasing list

The BOM covers one populated two-voice board and one GPIO ribbon cable. Added Mouser components total **$22.10 USD** using the observed quantity-one prices checked on 2026-12-03. The two owned SpeakJets are included at $0. All four IC sockets are included. The Raspberry Pi 500 and bare PCB are outside this component total. Shipping, taxes and tariffs are additional. Mouser currently flags a possible 30% US tariff on the TE sockets. Prices and stock can change.

## Mouser import

Paste the full contents of Mouser_bulk_import.txt into [Mouser's Price and Availability Assistant](https://www.mouser.com/en/price-availability/), using its first format: Mouser or manufacturer part number followed by quantity. The file contains 26 lines in Mouser-part-number|quantity format. Mouser's help explicitly accepts a consistent pipe, tab or comma delimiter. Review the matched parts and current prices before ordering. No cart has been created and nothing has been purchased.

The CSV is the annotated bill of materials, with reference designators, manufacturer numbers, distributor numbers, quantities, unit prices, extended prices and source URLs. BOM_pricing.json contains the same sourcing data for automated checks.

## Assembly and cable notes

- CABLE1 is the Adafruit 1988 finished 40-way female-to-female ribbon, approximately 150 mm long. Its plug fit in the Pi 500 case recess has not been physically confirmed. Check full seating, key orientation and pin-1 continuity with power disconnected.
- U1 and U2 are the owned SpeakJets. Buy two 18-pin sockets, plus the listed 8-pin and 6-pin sockets for U3 and U4. Socket entries share the IC placement locations and do not add extra board footprints.
- The pots have 20 mm long, 6 mm diameter, 18-tooth shafts that can be turned directly. Optional separate knobs are not included. The Neutrik output jacks include their retaining nuts.
- Q1 uses a wider footprint for hand soldering. Form its outer leads gently to 2.54 mm adjacent-pin pitch, keeping the centre base lead straight.
- The 100 nF capacitor is the specified taped variant, selected because the bulk variant was out of stock. Select cut tape rather than an added reeling service.
- Test pads and mounting holes are bare PCB features. No separate test terminals, screws, standoffs or enclosure are included.
