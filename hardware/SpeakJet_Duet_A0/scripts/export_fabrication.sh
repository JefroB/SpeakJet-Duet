#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p fabrication/gerbers reports
kicad-cli sch erc --exit-code-violations --format json -o reports/erc.json hardware/SpeakJet_Duet.kicad_sch
kicad-cli pcb drc --refill-zones --save-board --schematic-parity --exit-code-violations --format json -o reports/DRC_final.json hardware/SpeakJet_Duet.kicad_pcb
kicad-cli pcb export gerbers --layers F.Cu,B.Cu,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts --precision 6 --no-x2 --subtract-soldermask -o fabrication/gerbers/ hardware/SpeakJet_Duet.kicad_pcb
kicad-cli pcb export drill --format excellon --excellon-units mm --excellon-zeros-format decimal --excellon-separate-th --generate-report --report-path reports/drill_report.txt -o fabrication/gerbers/ hardware/SpeakJet_Duet.kicad_pcb
kicad-cli pcb export ipcd356 -o fabrication/SpeakJet_Duet_A0.ipc hardware/SpeakJet_Duet.kicad_pcb
python3 - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
folder=Path('fabrication/gerbers')
suffixes={'.gtl','.gbl','.gto','.gbo','.gts','.gbs','.gm1','.drl'}
files=sorted(p for p in folder.iterdir() if p.suffix in suffixes)
assert len(files)==9, 'Expected seven Gerbers and two drill files'
with ZipFile('fabrication/SpeakJet_Duet_A0_OSHPark.zip','w',ZIP_DEFLATED) as z:
    for p in files:z.write(p,p.name)
print('Created fabrication/SpeakJet_Duet_A0_OSHPark.zip')
PY
