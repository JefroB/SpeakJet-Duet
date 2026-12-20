#!/usr/bin/python3
"""Import the completed local routing session and add grounded copper pours."""
import pcbnew as p
from build_board import ROOT,v,mm

def main():
    b=p.LoadBoard(str(ROOT/'hardware/SpeakJet_Duet_unrouted.kicad_pcb'))
    if not p.ImportSpecctraSES(b,str(ROOT/'reports/SpeakJet_Duet.ses')):
        raise RuntimeError('Routing session import failed')
    b.SetFileName(str(ROOT/'hardware/SpeakJet_Duet.kicad_pcb'))
    # Avoid ground planes beneath the cable-side MIDI loop and optocoupler input.
    polygon=[(.5,.5),(64,.5),(64,28.9),(89.5,28.9),(89.5,69.5),(.5,69.5)]
    net=b.FindNet('GND')
    for layer in [p.F_Cu,p.B_Cu]:
        zone=p.ZONE(b);zone.SetLayer(layer);zone.SetNet(net)
        zone.SetLocalClearance(mm(.3));zone.SetMinThickness(mm(.25));zone.SetPadConnection(p.ZONE_CONNECTION_THERMAL)
        zone.SetThermalReliefGap(mm(.3));zone.SetThermalReliefSpokeWidth(mm(.35))
        zone.SetIslandRemovalMode(p.ISLAND_REMOVAL_MODE_ALWAYS)
        zone.SetMinIslandArea(mm(1)*mm(1))
        outline=zone.Outline();outline.NewOutline()
        for x,y in polygon:outline.Append(mm(x),mm(y))
        # These two tiny pockets would otherwise retain starved thermal stubs.
        # Their pads already have full routed ground connections. Only zone fill
        # is removed, and the opposite-layer pour remains available.
        x,y=(55.26,10) if layer==p.F_Cu else (11.5,35.5)
        hole=outline.NewHole(0)
        for hx,hy in [(x-1.25,y-1.25),(x-1.25,y+1.25),(x+1.25,y+1.25),(x+1.25,y-1.25)]:
            outline.Append(mm(hx),mm(hy),0,hole)
        b.Add(zone)
    b.BuildConnectivity()
    p.SaveBoard(str(ROOT/'hardware/SpeakJet_Duet.kicad_pcb'),b)
    print('Imported routing:',len(list(b.GetTracks())),'track/via objects; added two ground pours')

if __name__=='__main__':main()
