#!/usr/bin/python3
"""Build the placed board from the audited circuit and placement tables.

Requires KiCad 10 pcbnew Python bindings; run with the Python bundled with KiCad.
Routing is subsequently imported with finish_board.py. This command intentionally
generates an UNROUTED intermediate, never overwrites the delivered routed board.
"""
from pathlib import Path
import json, uuid, subprocess, xml.etree.ElementTree as ET
import pcbnew as p

ROOT=Path(__file__).resolve().parents[1]
HW=ROOT/'hardware'
NAME='SpeakJet_Duet'
mm=p.FromMM
def v(x,y): return p.VECTOR2I(mm(x),mm(y))
def uid(s): return p.KIID(str(uuid.uuid5(uuid.NAMESPACE_URL,'https://th3rdwave.com/speakjet-duet/pcb/'+s)))

def load_fp(lib_id):
    lib,name=lib_id.split(':',1)
    directory=HW/(lib+'.pretty')
    if not directory.exists(): directory=Path('/usr/share/kicad/footprints')/(lib+'.pretty')
    f=p.FootprintLoad(str(directory),name)
    if not f: raise RuntimeError('Missing footprint '+lib_id)
    f.SetFPID(p.LIB_ID(lib,name))
    return f

def text(board,s,x,y,size=1.0,layer=p.F_SilkS,rotation=0):
    t=p.PCB_TEXT(board); t.SetText(s);t.SetPosition(v(x,y));t.SetTextSize(v(size,size));t.SetTextThickness(mm(0.16 if size<1.5 else 0.22));t.SetLayer(layer);t.SetTextAngle(p.EDA_ANGLE(rotation,p.DEGREES_T))
    if layer==p.B_SilkS:t.SetMirrored(True)
    board.Add(t);return t

def outline(board,w,h,r=2):
    # A continuous rounded rectangle, with no duplicated edge lines.
    lines=[((r,0),(w-r,0)),((w,r),(w,h-r)),((w-r,h),(r,h)),((0,h-r),(0,r))]
    for a,b in lines:
        s=p.PCB_SHAPE();s.SetShape(p.SHAPE_T_SEGMENT);s.SetStart(v(*a));s.SetEnd(v(*b));s.SetLayer(p.Edge_Cuts);s.SetWidth(mm(.05));board.Add(s)
    arcs=[((w-r,0),(w-r+r/2**.5,r-r/2**.5),(w,r)),((w,h-r),(w-r+r/2**.5,h-r+r/2**.5),(w-r,h)),((r,h),(r-r/2**.5,h-r+r/2**.5),(0,h-r)),((0,r),(r-r/2**.5,r-r/2**.5),(r,0))]
    for a,b,c in arcs:
        s=p.PCB_SHAPE();s.SetShape(p.SHAPE_T_ARC);s.SetArcGeometry(v(*a),v(*b),v(*c));s.SetLayer(p.Edge_Cuts);s.SetWidth(mm(.05));board.Add(s)

def main():
    spec=json.loads((ROOT/'design_data/circuit_spec.json').read_text())
    place=json.loads((ROOT/'design_data/placement.json').read_text())
    uuids=json.loads((ROOT/'design_data/schematic_uuids.json').read_text())
    b=p.BOARD();b.SetFileName(str(HW/(NAME+'_unrouted.kicad_pcb')))
    b.SetCopperLayerCount(2)
    title=p.TITLE_BLOCK();title.SetTitle('SpeakJet Duet — two-voice MIDI synthesizer');title.SetRevision('A');title.SetCompany('TH3RDWAVE');title.SetDate('2026-12-03');b.SetTitleBlock(title)
    settings=b.GetDesignSettings();settings.SetBoardThickness(mm(1.6))
    settings.m_MinClearance=mm(.25);settings.m_TrackMinWidth=mm(.25);settings.m_ViasMinSize=mm(.8);settings.m_MinThroughDrill=mm(.4);settings.m_ViasMinAnnularWidth=mm(.15);settings.m_CopperEdgeClearance=mm(.5);settings.m_HoleClearance=mm(.25);settings.m_HoleToHoleMin=mm(.25);settings.m_SilkClearance=mm(.15);settings.m_SolderMaskExpansion=mm(.05);settings.m_SolderMaskMinWidth=mm(.1)
    ns=settings.m_NetSettings; nc=ns.GetDefaultNetclass();nc.SetClearance(mm(.25));nc.SetTrackWidth(mm(.3));nc.SetViaDiameter(mm(.8));nc.SetViaDrill(mm(.4))
    power=p.NETCLASS('Power');power.SetClearance(mm(.25));power.SetTrackWidth(mm(.6));power.SetViaDiameter(mm(1));power.SetViaDrill(mm(.5));ns.SetNetclass('Power',power)
    for net in ['+3V3','+5V','GND']: ns.SetNetclassPatternAssignment(net,'Power')
    # The KiCad netlist is authoritative when present (including named NC pads).
    padnets={}; netfile=ROOT/'reports/schematic_netlist.xml'
    sch=HW/(NAME+'.kicad_sch')
    if sch.exists():
        subprocess.run(['kicad-cli','sch','export','netlist','--format','kicadxml','--output',str(netfile),str(sch)],check=True)
    if netfile.exists():
        tree=ET.parse(netfile)
        for n in tree.findall('.//nets/net'):
            for node in n.findall('node'):padnets[node.attrib['ref'],node.attrib['pin']]=n.attrib['name']
    else:
        for c in spec['components']:
            for pin,net in c['pins'].items():
                if net:padnets[c['ref'],pin]=net
    allnets=sorted(set(padnets.values()))
    nets={}
    for name in allnets:
        n=p.NETINFO_ITEM(b,name);b.Add(n);nets[name]=n
    fps={}
    for c in spec['components']:
        if not c.get('footprint'):continue
        ref=c['ref']; d=place['components'][ref]
        f=load_fp(c['footprint']);f.SetReference(ref);f.SetValue(c['value']);f.SetUuid(uid(ref));f.SetPosition(v(d[0],d[1]));f.SetOrientationDegrees(d[2])
        if c.get('exclude_from_bom') or ref.startswith('TP'): f.SetAttributes(f.GetAttributes()|p.FP_EXCLUDE_FROM_BOM|p.FP_EXCLUDE_FROM_POS_FILES)
        if ref in uuids['paths']:
            path=p.KIID_PATH()
            for part in uuids['paths'][ref].strip('/').split('/'):path.push_back(p.KIID(part))
            f.SetPath(path)
        for pad in f.Pads():
            net=padnets.get((ref,pad.GetNumber()))
            if net:pad.SetNet(nets[net])
        b.Add(f);fps[ref]=f
        for key,label in [('mpn','MPN'),('mouser','Mouser'),('description','Description')]:
            f.SetField(label,c.get(key,''));f.GetField(label).SetVisible(False)
        f.Value().SetVisible(False)
        field=f.Reference();field.SetTextSize(v(1,1));field.SetTextThickness(mm(.15));field.SetTextAngle(p.EDA_ANGLE(0,p.DEGREES_T));field.SetKeepUpright(True)
        if ref in place.get('references',{}):field.SetPosition(v(*place['references'][ref]))
        else:field.SetPosition(v(d[0],d[1]-2.2))
    for i,(x,y) in enumerate(place['mounting_holes'],1):
        f=load_fp('MountingHole:MountingHole_3.2mm_M3');f.SetReference('H'+str(i));f.SetValue('M3 mounting');f.SetPosition(v(x,y));f.SetUuid(uid(f.GetReference()));f.SetAttributes(p.FP_BOARD_ONLY|p.FP_EXCLUDE_FROM_BOM|p.FP_EXCLUDE_FROM_POS_FILES);b.Add(f);f.Value().SetVisible(False);f.Reference().SetVisible(False)
    outline(b,*place['size_mm'])
    for item in place.get('labels',[]):text(b,**item)
    # Track list is explicit so critical connections can be held fixed.
    for t in place.get('tracks',[]):
        net=t['net']; pts=t['points']
        for a,z in zip(pts,pts[1:]):
            track=p.PCB_TRACK(b);track.SetStart(v(*a));track.SetEnd(v(*z));track.SetWidth(mm(t.get('width',.3)));track.SetLayer(p.F_Cu if t.get('layer','F.Cu')=='F.Cu' else p.B_Cu);track.SetNet(nets[net]);track.SetLocked(t.get('locked',True));b.Add(track)
    b.BuildConnectivity()
    path=HW/(NAME+'_unrouted.kicad_pcb');p.SaveBoard(str(path),b)
    # Apply the matching project settings to the intermediate for DRC/export.
    pro=HW/(NAME+'.kicad_pro')
    if pro.exists():(HW/(NAME+'_unrouted.kicad_pro')).write_bytes(pro.read_bytes())
    p.ExportSpecctraDSN(b,str(ROOT/'reports'/f'{NAME}.dsn'))
    print(f'Placed {len(fps)} circuit footprints, {len(place["mounting_holes"])} mounting holes; {len(nets)} nets')
    print(path)

if __name__=='__main__':main()
