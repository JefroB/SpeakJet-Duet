#!/usr/bin/python3
"""Create short protected follower/decoupling/MIDI routes before autorouting."""
import json
import pcbnew as p
from build_board import ROOT

b=p.LoadBoard(str(ROOT/'hardware/SpeakJet_Duet_unrouted.kicad_pcb'))
fps={f.GetReference():f for f in b.GetFootprints()}
def pt(ref,pin):
    q=next(q for q in fps[ref].Pads() if q.GetNumber()==str(pin))
    return [round(p.ToMM(q.GetPosition().x),4),round(p.ToMM(q.GetPosition().y),4)]

tracks=[]
def route(net,pts,width=.3,layer='F.Cu'):
    tracks.append(dict(net=net,points=pts,width=width,layer=layer,locked=True))

route('A_FILTER_OUT',[pt('U3',1),pt('U3',2)])
route('B_FILTER_OUT',[pt('U3',7),pt('U3',6)])
route('+3V3',[pt('C3',1),pt('U3',8)],.4)
for cap,ic in [('C1','U1'),('C2','U2')]:
    a=pt(cap,1);z=pt(ic,14)
    route('+3V3',[a,[a[0],z[1]-abs(z[0]-a[0])],z],.4)
route('+5V',[pt('U4',6),pt('C4',1)],.4)
route('MIDI_PIN4',[pt('J2',4),[71,17],pt('R14',1)])
route('MIDI_LED_A',[pt('R14',2),[78.16,24.84],pt('U4',1)])
a=pt('D1',1)
route('MIDI_LED_A',[pt('U4',1),[79,a[1]],a])
route('MIDI_LED_K',[pt('J2',5),pt('D1',2)],layer='B.Cu')
route('MIDI_LED_K',[pt('D1',2),[80,17.28],[74.5,17.28],[74.5,24.04],pt('U4',2)],layer='B.Cu')

path=ROOT/'design_data/placement.json'
data=json.loads(path.read_text());data['tracks']=tracks
path.write_text(json.dumps(data,indent=2)+'\n')
print('Prepared',len(tracks),'protected short connections.')
