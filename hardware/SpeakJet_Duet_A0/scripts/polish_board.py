#!/usr/bin/python3
"""Place legible reference text without touching copper, and add board legends."""
from pathlib import Path
import json, math
import pcbnew as p
from build_board import ROOT, v, mm, text

def box(item,grow=0):
    b=item.GetBoundingBox()
    return (p.ToMM(b.GetX())-grow,p.ToMM(b.GetY())-grow,p.ToMM(b.GetRight())+grow,p.ToMM(b.GetBottom())+grow)
def hit(a,b):return a[0]<b[2] and a[2]>b[0] and a[1]<b[3] and a[3]>b[1]
def graphic_boxes(g):
    # A rectangle's interior is available for a reference designator.
    if isinstance(g,p.PCB_SHAPE) and g.GetShape()==p.SHAPE_T_RECT:
        x1,y1,x2,y2=box(g)
        return [(x1,y1,x2,y1+.17),(x1,y2-.17,x2,y2),(x1,y1,x1+.17,y2),(x2-.17,y1,x2,y2)]
    return [box(g,.05)]

def main():
    name=ROOT/'hardware/SpeakJet_Duet.kicad_pcb'
    b=p.LoadBoard(str(name)); fplist=list(b.GetFootprints());W,H=90,70
    for g in list(b.GetDrawings()):
        if isinstance(g,p.PCB_TEXT):g.SetText('')
    legends=[
      ('TH3RDWAVE / SPEAKJET DUET',30,1.9,1.05,p.F_SilkS,0),
      ('MIDI IN',76,3.2,.9,p.F_SilkS,0),
      ('A OUT',2.1,57,1.1,p.F_SilkS,90),
      ('B OUT',88.1,57,1.1,p.F_SilkS,90),
      ('A',37,61,1.2,p.F_SilkS,0),('B',55,61,1.2,p.F_SilkS,0),
      ('RESET',88.0,33,1.0,p.F_SilkS,90),
      ('GPIO: MATCH PIN 1',31,4.2,1,p.B_SilkS,0),
      ('POWER OFF BEFORE CONNECTING RIBBON',31,13.1,.9,p.B_SilkS,0),
      ('SPEAKJET DUET / TH3RDWAVE / A0',36,27,1.1,p.B_SilkS,0),
      ('A LINE OUT',15,57,1,p.B_SilkS,0),('TIP = A',15,59.4,.9,p.B_SilkS,0),('SLEEVE = GND',15,61.8,.9,p.B_SilkS,0),
      ('B LINE OUT',77,57,1,p.B_SilkS,0),('TIP = B',77,59.4,.9,p.B_SilkS,0),('SLEEVE = GND',77,61.8,.9,p.B_SilkS,0),
    ]
    for s,x,y,size,layer,rot in legends:text(b,s,x,y,size,layer,rot)
    obstacles={p.F_SilkS:[],p.B_SilkS:[]}
    for f in fplist:
        for pad in f.Pads():
            for layer in obstacles:obstacles[layer].append(box(pad,.24))
        for g in f.GraphicalItems():
            if g.GetLayer() in obstacles:obstacles[g.GetLayer()].extend(graphic_boxes(g))
    for g in b.GetDrawings():
        if isinstance(g,p.PCB_TEXT) and g.GetText() and g.GetLayer() in obstacles:obstacles[g.GetLayer()].append(box(g,.1))
    preferred={'J1':(31,8.7),'J2':(76,8),'J3':(15,57),'J4':(77,57),'RV1':(37,67),'RV2':(55,67),
               'U1':(21,27.2),'U2':(49,27.2),'U3':(41,41),'U4':(75.5,28.5),'SW1':(77.25,39.25),'Q1':(69.5,38.46)}
    bodies={}
    for f in fplist:
        items=[g for g in f.GraphicalItems() if g.GetLayer()==p.F_Fab and isinstance(g,p.PCB_SHAPE)]
        if items:
            bs=[box(g) for g in items]
            bodies[f.GetReference()]=(min(z[0] for z in bs),min(z[1] for z in bs),max(z[2] for z in bs),max(z[3] for z in bs))
    result={};failures=[]
    ordered=sorted(fplist,key=lambda f:(0 if f.GetReference() in preferred else 2 if f.GetReference().startswith('TP') else 1,f.GetReference()))
    for f in ordered:
        ref=f.GetReference(); field=f.Reference()
        if ref.startswith('H'):field.SetVisible(False);continue
        pads=list(f.Pads());xs=[p.ToMM(q.GetPosition().x) for q in pads];ys=[p.ToMM(q.GetPosition().y) for q in pads]
        cx,cy=preferred.get(ref,((min(xs)+max(xs))/2,(min(ys)+max(ys))/2))
        field.SetVisible(True);field.SetLayer(p.F_SilkS);field.SetTextThickness(mm(.15));field.SetKeepUpright(True)
        # Horizontal references in horizontal parts, vertical in narrow vertical resistors.
        base=90 if ref.startswith('R') and not ref.startswith('RV') and abs(max(xs)-min(xs))<abs(max(ys)-min(ys)) else 0
        candidates=[]
        for ix in range(-24,25):
            for iy in range(-24,25):
                dx,dy=ix*.25,iy*.25
                if math.hypot(dx,dy)>6:continue
                for rot in [base,90-base]:candidates.append((math.hypot(dx,dy)+(0 if rot==base else .7),cx+dx,cy+dy,rot))
        candidates.sort()
        found=False
        for size in [1.0,.9,.8]:
            field.SetTextSize(v(size,size))
            for _,x,y,rot in candidates:
                field.SetPosition(v(x,y));field.SetTextAngle(p.EDA_ANGLE(rot,p.DEGREES_T));bb=box(field,.06)
                if bb[0]<.3 or bb[1]<.3 or bb[2]>W-.3 or bb[3]>H-.3:continue
                if any(hit(bb,o) for o in obstacles[p.F_SilkS]):continue
                if any(hit(bb,o) for other,o in bodies.items() if other!=ref):continue
                obstacles[p.F_SilkS].append(bb);found=True;result[ref]={'x':x,'y':y,'angle':rot,'size':size};break
            if found:break
        if not found:failures.append(ref)
    b.GetTitleBlock().SetRevision('A0')
    p.SaveBoard(str(name),b)
    (ROOT/'reports/silkscreen_reference_positions.json').write_text(json.dumps({'positions':result,'failures':failures},indent=2)+'\n')
    print('Placed',len(result),'references; unresolved:',failures)
    if failures:raise SystemExit(1)

if __name__=='__main__':main()
