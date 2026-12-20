#!/usr/bin/env python3
"""Package the reviewed A0 deliverables without modifying the routed board."""
from pathlib import Path
import hashlib
import json
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_BOARD = "8d0bc821a78eb4dbc7b2cf80566b7206c8a0396d0882ce5023f4e2a37db9bbce"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    board = ROOT / "hardware/SpeakJet_Duet.kicad_pcb"
    assert digest(board) == EXPECTED_BOARD, "This packaging manifest is for the reviewed A0 board only"
    drc = json.loads((ROOT / "reports/DRC_final.json").read_text())
    assert not any(drc[key] for key in ("violations", "unconnected_items", "schematic_parity"))

    gerbers = ROOT / "fabrication/gerbers"
    suffixes = {".gtl", ".gbl", ".gto", ".gbo", ".gts", ".gbs", ".gm1", ".drl"}
    fab_files = sorted(p for p in gerbers.iterdir() if p.suffix in suffixes)
    assert len(fab_files) == 9, "Expected seven Gerbers and two drill files"
    fab_zip = ROOT / "fabrication/SpeakJet_Duet_A0_OSHPark.zip"
    with ZipFile(fab_zip, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in fab_files:
            archive.write(path, path.name)
    with ZipFile(fab_zip) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == 9

    files = [ROOT / "README.md"]
    for folder in ("hardware", "fabrication", "bom", "docs", "design_data", "scripts"):
        files.extend(
            p for p in (ROOT / folder).rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
            and p.suffix not in {".pyc", ".kicad_prl"}
            and "_unrouted" not in p.name
        )
    report_names = [
        "DRC_final.json", "erc.json", "erc.rpt", "schematic_validation.json",
        "bringup_review.json", "assembly_review.json", "fabrication_validation.json",
        "drill_report.txt", "silkscreen_reference_positions.json",
        "schematic_netlist.xml", "SpeakJet_Duet.dsn", "SpeakJet_Duet.ses",
    ]
    files.extend(ROOT / "reports" / name for name in report_names)
    files.extend((ROOT / "previews").glob("SpeakJet_Duet_*"))
    files.extend((ROOT / "previews/schematic_svg").glob("*.svg"))
    files = sorted(set(files), key=lambda p: p.relative_to(ROOT).as_posix())
    assert all(p.is_file() for p in files)

    manifest = ROOT / "MANIFEST.sha256"
    manifest.write_text("".join(f"{digest(p)}  {p.relative_to(ROOT).as_posix()}\n" for p in files))
    output = ROOT.parent / "SpeakJet_Duet_A0_Complete.zip"
    with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files + [manifest]:
            archive.write(path, "SpeakJet_Duet_A0/" + path.relative_to(ROOT).as_posix())
    with ZipFile(output) as archive:
        assert archive.testzip() is None
        assert archive.read("SpeakJet_Duet_A0/hardware/SpeakJet_Duet.kicad_pcb") == board.read_bytes()
        for path in files:
            data = archive.read("SpeakJet_Duet_A0/" + path.relative_to(ROOT).as_posix())
            assert hashlib.sha256(data).hexdigest() == digest(path)
    print(json.dumps({
        "status": "PASS",
        "board_sha256": EXPECTED_BOARD,
        "complete_zip": str(output),
        "complete_zip_sha256": digest(output),
        "complete_zip_bytes": output.stat().st_size,
        "complete_zip_files": len(files) + 1,
        "fabrication_zip": str(fab_zip),
        "fabrication_zip_sha256": digest(fab_zip),
        "fabrication_zip_bytes": fab_zip.stat().st_size,
        "fabrication_zip_files": 9,
    }, indent=2))


if __name__ == "__main__":
    main()
