#!/usr/bin/python3
"""Courtyard-aware placement helper; fixed connectors and near-node passives.

The resulting table is editable. Routing and DRC are separate explicit stages.
"""
import json, math
from pathlib import Path
import pcbnew as p
from build_board import load_fp, v, ROOT

W,H=90,70
FIXED={
 'J1':[7,10,90], 'J2':[76,0,0],
 'J3':[23.115,52.95,270], 'J4':[85.115,52.95,270],
 'RV1':[34.5,65,270], 'RV2':[52.5,65,270],
 'U1':[11,31,90], 'U2':[39,31,90],
 'U3':[37,45,90], 'U4':[78,25,270],
 'SW1':[74,37,0],
}
HOLES=[[4,18],[86,25],[4,41],[86,41]]
TARGETS={
 'C1':[20,19.5,0], 'C2':[47,19.5,0], 'C3':[34,37.38,180], 'C4':[81,32.62,0],
 'R14':[68,20,0], 'D1':[81,25,90],
 'R8':[13,36,0], 'R9':[22,41,0], 'R10':[39,34,0], 'R11':[50,35,270],
 'C6':[27,35,0], 'C7':[28,46,0], 'C8':[54,47,90], 'C9':[48,51,0],
 'C10':[30,48,0], 'C11':[59,48,0],
 'R1':[10,16.5,0], 'R18':[23,16.5,0], 'R2':[37,16.5,0], 'R19':[50,16.5,0],
 'R3':[24,20,0], 'R4':[51,20,0],
 'R5':[55,37,0], 'R6':[58,40.5,0], 'R7':[58,44,0], 'Q1':[69.5,41,90],
 'R15':[63,17,270],
 'R12':[26,57,0], 'R13':[53,57,0], 'R16':[27,51,0], 'R17':[54,52.5,0],
 'D2':[5,29,0], 'D3':[63,31.5,0], 'C5':[8.5,35,0],
 'TP1':[10,13,0], 'TP2':[5,29,0], 'TP3':[34,48,0], 'TP4':[43,35,0],
 'TP5':[71,34,0], 'TP6':[68,44,0], 'TP7':[84,34,0],
 'TP8':[33,20,0], 'TP9':[60,21,0],
}

def bbox(f):
    items=[g for g in f.GraphicalItems() if g.GetLayer()==p.F_CrtYd]
    if not items: items=list(f.Pads())
    bs=[g.GetBoundingBox() for g in items]
    return (min(p.ToMM(b.GetX()) for b in bs), min(p.ToMM(b.GetY()) for b in bs),
            max(p.ToMM(b.GetRight()) for b in bs),max(p.ToMM(b.GetBottom()) for b in bs))

def overlap(a,b,gap=.1):return a[0]<b[2]+gap and a[2]>b[0]-gap and a[1]<b[3]+gap and a[3]>b[1]-gap

def main():
    spec=json.loads((ROOT/'design_data/circuit_spec.json').read_text())
    comps={c['ref']:c for c in spec['components'] if c.get('footprint')}
    missing=set(comps)-set(TARGETS)-set(FIXED)
    if missing:raise RuntimeError('Missing placement targets '+str(missing))
    footprints={ref:load_fp(c['footprint']) for ref,c in comps.items()}
    occupied={}; positions={}
    for i,(x,y) in enumerate(HOLES,1):occupied['H'+str(i)]=(x-3.4,y-3.4,x+3.4,y+3.4)
    for ref,pos in FIXED.items():
        f=footprints[ref];f.SetPosition(v(*pos[:2]));f.SetOrientationDegrees(pos[2]);positions[ref]=pos;occupied[ref]=bbox(f)
    fixederrors=[(a,b) for i,a in enumerate(occupied) for b in list(occupied)[i+1:] if overlap(occupied[a],occupied[b],0)]
    if fixederrors:print('FIXED OVERLAPS:',fixederrors)
    # First local decoupling, then routing-critical filters, then general controls.
    order=['D2','D3','C5','C1','C2','C3','C4','Q1','R14','D1','R8','R9','R10','R11','C6','C7','C8','C9','C10','C11',
           'R1','R18','R2','R19','R3','R4','R5','R6','R7','R15','R12','R13','R16','R17']
    order += [r for r in comps if r.startswith('TP')]
    for ref in order:
        target=TARGETS[ref];f=footprints[ref]; candidates=[]
        angles=[target[2]] if ref.startswith('TP') else [target[2],(target[2]+90)%360,(target[2]+180)%360,(target[2]+270)%360]
        for dx in range(-36,37):
            for dy in range(-36,37):
                dist=math.hypot(dx*.5,dy*.5)
                if dist>18:continue
                for ai,ang in enumerate(angles):candidates.append((dist+ai*.8, target[0]+dx*.5, target[1]+dy*.5,ang))
        candidates.sort()
        for _,x,y,ang in candidates:
            f.SetPosition(v(x,y));f.SetOrientationDegrees(ang); box=bbox(f)
            if box[0]<.8 or box[1]<.8 or box[2]>W-.8 or box[3]>H-.8:continue
            if any(overlap(box,b) for b in occupied.values()):continue
            # Reserve the optically isolated MIDI connector side.
            if ref not in ['R14','D1'] and overlap(box,(65,0,89.5,28.7),0):continue
            if ref in ['R14','D1'] and (box[0]<65 or box[3]>28.7):continue
            positions[ref]=[round(x,3),round(y,3),ang];occupied[ref]=box;break
        else:raise RuntimeError('No courtyard-clear position for '+ref)
        shift=math.hypot(positions[ref][0]-target[0],positions[ref][1]-target[1])
        print(f'{ref:4} {positions[ref]} shift={shift:.1f} mm')
    labels=[
      dict(s='SPEAKJET DUET',x=43,y=67.8,size=1.5),
      dict(s='TH3RDWAVE  /  REV A',x=45,y=69.1,size=.8),
      dict(s='MIDI IN',x=76,y=2.7,size=1.2),
      dict(s='GPIO 40 / PI 500',x=30,y=2.0,size=1.1),
      dict(s='A OUT',x=15,y=68,size=1.2),dict(s='B OUT',x=77,y=68,size=1.2),
      dict(s='A LEVEL',x=37,y=62,size=1.1),dict(s='B LEVEL',x=55,y=62,size=1.1),
      dict(s='RESET',x=76,y=44.7,size=1.0),
      dict(s='SPEAKJET DUET / TH3RDWAVE',x=45,y=19,size=1.4,layer=p.B_SilkS),
      dict(s='3.3 V LOGIC  |  POWER FROM PI ONLY',x=45,y=22,size=1.0,layer=p.B_SilkS),
      dict(s='POWER OFF BEFORE CONNECTING GPIO RIBBON',x=45,y=25,size=.9,layer=p.B_SilkS),
      dict(s='MATCH PIN 1 AT BOTH ENDS',x=45,y=28,size=1.0,layer=p.B_SilkS),
      dict(s='UNBALANCED LINE OUTPUTS',x=45,y=55,size=1.0,layer=p.B_SilkS),
    ]
    data=dict(size_mm=[W,H],mounting_holes=HOLES,components=positions,references={},labels=labels,tracks=[])
    (ROOT/'design_data/placement.json').write_text(json.dumps(data,indent=2)+'\n')
    (ROOT/'reports/placement_boxes.json').write_text(json.dumps(occupied,indent=2)+'\n')

if __name__=='__main__':main()
