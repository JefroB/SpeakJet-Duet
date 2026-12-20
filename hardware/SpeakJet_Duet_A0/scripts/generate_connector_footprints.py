#!/usr/bin/env python3
"""Create local THT connector library, using manufacturer-checked pad geometry.
See footprint_audit.md for source drawings and view transformations.
"""
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'hardware/SpeakJetDuet.pretty'
DEST.mkdir(parents=True,exist_ok=True)
LIB=Path('/usr/share/kicad/footprints')
def copy(src,new=None,transform=None):
    p=LIB/src
    s=p.read_text()
    if new:
        s=s.replace(p.stem,new)
    if transform:s=transform(s)
    name=new or p.stem
    (DEST/(name+'.kicad_mod')).write_text(s)
    print(name)
def silk_lines(s, transform):
    """Transform only F.SilkS line primitives; leave copper/Fab/courtyard intact."""
    def change(match):
        block=match.group(0)
        if '(layer "F.SilkS")' not in block:return block
        start=re.search(r'\(start ([^ ]+) ([^)]+)\)',block)
        end=re.search(r'\(end ([^ ]+) ([^)]+)\)',block)
        return transform(block,start,end)
    return re.sub(r'\n\t\(fp_line\n.*?\n\t\)',change,s,flags=re.S)

def jack(s):
    # Housing face is x=17.05 at the PCB edge. Bound ink to x<=16.70,
    # including the 0.12 mm stroke, so the nose/bushing is Fab-only.
    limit=16.64
    def trim(block,start,end):
        a=list(map(float,start.groups())); b=list(map(float,end.groups()))
        if a[0]>limit and b[0]>limit:return ''
        if a[0]<=limit and b[0]<=limit:return block
        t=(limit-a[0])/(b[0]-a[0])
        crossing=(limit,a[1]+t*(b[1]-a[1]))
        key='start' if a[0]>limit else 'end'
        return re.sub(r'\('+key+r' [^)]+\)',f'({key} {crossing[0]:g} {crossing[1]:g})',block)
    return silk_lines(s,trim)
copy(Path('Connector_Audio.pretty/Jack_6.35mm_Neutrik_NMJ4HFD2_Horizontal.kicad_mod'),transform=jack)
def pot(s):
    # Installed generic drawing is L=15; selected part is L=20. Pads unchanged.
    for old,new in [('13.61','18.61'),('13.76','18.76'),('13.5','18.5')]:s=s.replace(old,new)
    s=s.replace('Potentiometer, horizontal, Bourns PTV09A-2 Single,','Bourns PTV09A-2020S-A103, 10k audio, 20mm shaft, 18 teeth,')
    # Generic 3D model has the shorter shaft; do not imply exact 20mm mechanics.
    i=s.index('\n\t(model ')
    s=s[:i]+'\n)\n'
    # Only the plastic body/base is drawn on silk. The full 20 mm shaft
    # remains on F.Fab and in the courtyard; it protrudes beyond the PCB.
    return silk_lines(s,lambda block,start,end: '' if max(float(start.group(1)),float(end.group(1)))>4.41 else block)
copy(Path('Potentiometer_THT.pretty/Potentiometer_Bourns_PTV09A-2_Single_Horizontal.kicad_mod'),'Potentiometer_Bourns_PTV09A-2020S-A103_Horizontal',pot)
# Wuerth revision 002.001 (2026-08-30): 58.46 x 9.1 mm, 1.1 mm holes.
def idc(s):
    for old,new in [('-3.18','-3.28'),('5.72','5.82'),('-3.29','-3.39'),('5.83','5.93'),('-3.68','-3.78'),('6.22','6.32'),('-4.68','-4.78'),('22.08','21.88'),('26.18','26.38')]:
        s=s.replace(old,new)
    s=s.replace('(size 1.7 1.7)','(size 1.8 1.8)').replace('(drill 1)','(drill 1.1)')
    s=s.replace('Through hole IDC box header, 2x20, 2.54mm pitch, DIN 41651 / IEC 60603-13, double rows, https://docs.google.com/spreadsheets/d/16SsEcesNF15N3Lb4niX7dcUr-NY5_MFPQhobNuNppn4/edit#gid=0','Wuerth 61204021621, 2x20 IDC, 2.54mm grid, 58.46x9.1mm body, 1.1mm holes; drawing rev002.001 2026-08-30; https://www.we-online.com/components/products/datasheet/61204021621.pdf')
    s=s.replace('Connector_IDC.3dshapes/IDC40_Wurth_61204021621_Vertical.step','Connector_IDC.3dshapes/IDC-Header_2x20_P2.54mm_Vertical.step')
    return s
copy(Path('Connector_IDC.pretty/IDC-Header_2x20_P2.54mm_Vertical.kicad_mod'),'IDC40_Wurth_61204021621_Vertical',idc)
name='DIN5_Kycon_KCDX-5S-N_Horizontal'
s=[f'(footprint "{name}" (version 20260206) (generator "SpeakJetDuet") (layer "F.Cu")',
'  (descr "Kycon KCDX-5S-N, DIN5 180 degree, non-shielded, 10mm mounting pitch. TOP/component view; mouth faces -Y; origin front centre. Manufacturer bottom-view drawing mirrored X. https://www.kycon.com/Pub_Eng_Draw/KCDX-5S-N.pdf")',
'  (tags "DIN MIDI 5 pin 180 right angle through hole")',
'  (attr through_hole)',
f'  (property "Reference" "REF**" (at 0 6) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',
f'  (property "Value" "KCDX-5S-N" (at 0 18) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))',
'  (fp_rect (start -10.25 0) (end 10.25 15.5) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab"))',
'  (fp_rect (start -10.5 -0.25) (end 10.5 16.85) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))',
'  (fp_line (start -10.4 15.65) (end -10.4 0.36) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))',
'  (fp_line (start -10.4 0.36) (end 10.4 0.36) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))',
'  (fp_line (start 10.4 0.36) (end 10.4 15.65) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))',
'  (fp_text user "MATING EDGE" (at 0 1.2) (layer "F.Fab") (effects (font (size 0.8 0.8) (thickness 0.1))))',
'  (fp_text user "${REFERENCE}" (at 0 7.5) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))',
'  (fp_text user "1" (at -7.5 10.1) (layer "F.Fab") (effects (font (size 0.8 0.8) (thickness 0.1))))',
'  (fp_text user "1" (at -7.5 10.1) (layer "F.SilkS") (effects (font (size 0.8 0.8) (thickness 0.15))))']
for num,x,y in [('1',-7.5,12.5),('2',0,12.5),('3',7.5,12.5),('4',-5,15),('5',5,15),('MP1',-5,3),('MP2',5,3)]:
    s.append(f'  (pad "{num}" thru_hole circle (at {x} {y}) (size 3.2 3.2) (drill 1.4) (layers "*.Cu" "*.Mask"))')
s.append(')')
(DEST/(name+'.kicad_mod')).write_text('\n'.join(s)+'\n')
print(name)

def diode(s):
    # Routed-board cathode marker clearance: only the silk K moves.
    # Keep the stock cathode band, pads, fabrication drawing and courtyard.
    old='(fp_text user "K"\n\t\t(at 0 -1.8 0)\n\t\t(layer "F.SilkS")'
    new='(fp_text user "K"\n\t\t(at 0 2 0)\n\t\t(layer "F.SilkS")'
    assert s.count(old)==1
    s=s.replace(old,new)
    s=s.replace('Diode_THT.3dshapes/D_DO35_P7.62_K_Right.step','Diode_THT.3dshapes/D_DO-35_SOD27_P7.62mm_Horizontal.step')
    return s
copy(Path('Diode_THT.pretty/D_DO-35_SOD27_P7.62mm_Horizontal.kicad_mod'),'D_DO35_P7.62_K_Right',diode)
