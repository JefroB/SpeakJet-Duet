# Third-party design resources

The project was created using KiCad 10.0.8 and its standard symbol and footprint libraries. The custom library includes adapted KiCad footprints for the Neutrik jack, Bourns pot, Würth-compatible IDC header and DO-35 diode. Their pad patterns were checked against manufacturer drawings; local changes and sources are described in `footprint_audit.md`.

The KiCad community maintains the upstream library. Its CC-BY-SA 4.0 license and electronic-design exception are reproduced in `KiCad_Library_License.txt`. Upstream: <https://github.com/KiCad/kicad-footprints> and <https://github.com/KiCad/kicad-symbols>. The library collection's licensing does not impose a license on the board design itself; see the included upstream notice for the exact terms.

Freerouting CLI 2.6.0 was run locally to connect the placed board after critical short connections were set. Analytics were disabled. It produced a routing session that was imported into KiCad and checked there. No online routing service was used. Upstream: <https://github.com/freerouting/freerouting>.

Gerbonara 1.6.3 was used to independently read and render the exported fabrication files. The purple/gold preview is generated from those actual files; its colours are illustrative. Upstream: <https://git.jaseg.de/gerbonara.git>.

The package contains source links for manufacturer datasheets. Download the current datasheets directly from their owners for component purchasing and mechanical reference.
