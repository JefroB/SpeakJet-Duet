#!/usr/bin/env python3
"""Write the supporting-component sourcing snapshot; does not edit circuit_spec."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
rows=[]
def add(function,mpn,mouser,quantity,price,url,footprint='',note=''):
 rows.append(dict(function=function,manufacturer_part_number=mpn,mouser_part_number=mouser,quantity=quantity,unit_usd=price,line_usd=round(quantity*price,2),source_url=url,footprint=footprint,note=note))
add('GPIO cable','1988','485-1988',1,2.95,'https://www.mouser.com/en/ProductDetail/Adafruit/1988?qs=GURawfaeGuA61sDlPzRlbQ%3D%3D',note='Adafruit finished female-female 40-way ribbon, approximately150mm; external assembly')
add('GPIO header','61204021621','710-61204021621',1,1.21,'https://www.mouser.com/en/ProductDetail/Wurth-Elektronik/61204021621?qs=PhR8RmCirEaUSXS3CoqGQQ%3D%3D','SpeakJetDuet:IDC40_Wurth_61204021621_Vertical')
add('MIDI DIN input','KCDX-5S-N','806-KCDX-5S-N',1,1.61,'https://www.mouser.com/en/ProductDetail/Kycon/KCDX-5S-N?qs=uMQTibCNu0QKDGeRAj6hLg%3D%3D','SpeakJetDuet:DIN5_Kycon_KCDX-5S-N_Horizontal')
add('Mono audio outputs','NMJ4HFD2','550-10201',2,1.45,'https://www.mouser.com/en/ProductDetail/Neutrik/NMJ4HFD2?qs=eq47NuTtZvktECFTcsfPAA%3D%3D','SpeakJetDuet:Jack_6.35mm_Neutrik_NMJ4HFD2_Horizontal','Mounting nut included; normal contacts left unconnected')
add('10k audio level pots','PTV09A-2020S-A103','652-PTV09A2020SA103',2,1.13,'https://www.mouser.com/en/ProductDetail/Bourns/PTV09A-2020S-A103?qs=Zq5ylnUbLm4RSSyyMKQsbg%3D%3D','SpeakJetDuet:Potentiometer_Bourns_PTV09A-2020S-A103_Horizontal','20mm shaft,18tooth6mm; no separate knobs; bushingless')
add('Panic/reset switch','PTS645SL50-2 LFS','611-PTS645SL502',1,.28,'https://www.mouser.com/en/ProductDetail/CK/PTS645SL50-2-LFS?qs=rqnA19JZHeTZYaJU%252B5olWA%3D%3D','Button_Switch_THT:SW_PUSH_6mm')
resfp='Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal'
res=[('330R',2,.11,'https://www.mouser.com/en/ProductDetail/YAGEO/MFR-25FBF52-330R?qs=oAGoVhmvjhwdjPByEjp44A%3D%3D'),
('10K',5,.10,'https://www.mouser.com/en/c/passive-components/resistors/film-resistors/metal-film-resistors-through-hole/?resistance=10+kOhms&voltage+rating=250+V'),
('4K7',1,.12,'https://www.mouser.com/en/ProductDetail/YAGEO/MFR-25FBF52-4K7?qs=oAGoVhmvjhyEuU2iU0uA4w%3D%3D'),
('100K',1,.10,'https://www.mouser.com/en/c/passive-components/?length=6.3+mm&resistance=100+kOhms'),
('3K3',4,.10,'https://www.mouser.com/en/ProductDetail/YAGEO/MFR-25FBF52-3K3?qs=oAGoVhmvjhyFP90zxNOWaQ%3D%3D'),
('220R',3,.10,'https://www.mouser.com/en/c/passive-components/resistors/through-hole-resistors/?qualification=AEC-Q200&resistance=220+Ohms&temperature+coefficient=100+PPM+%2F+C'),
('2K2',1,.10,'https://www.mouser.com/en/c/passive-components/resistors/through-hole-resistors/?qualification=AEC-Q200&resistance=2.2+kOhms&temperature+coefficient=100+PPM+%2F+C'),
('1K',2,.10,'https://www.mouser.com/en/ProductDetail/YAGEO/MFR-25FBF52-1K?qs=oAGoVhmvjhwCAC47ReWjsQ%3D%3D')]
for value,q,price,url in res:
 mpn='MFR-25FBF52-'+value
 add(value+' resistor,1%,1/4W',mpn,'603-'+mpn,q,price,url,resfp,'Body6.3×2.4mm; nominal0.55mm axial leads')
capfp='Capacitor_THT:C_Rect_L7.2mm_W2.5mm_P5.00mm'
add('10nF filter capacitors','R82EC2100DQ50J','80-R82EC2100DQ50J',2,.31,'https://www.mouser.com/en/ProductDetail/KEMET/R82EC2100DQ50J?qs=06HLYMEcjuXuGuNSuZqayw%3D%3D',capfp,'100V5% polyester;7.2×2.5mm;5mm pitch')
add('22nF filter capacitors','R82EC2220DQ50J','80-R82EC2220DQ50J',2,.33,'https://www.mouser.com/en/ProductDetail/KEMET/R82EC2220DQ50J?qs=06HLYMEcjuWpRvG82iV1eg%3D%3D',capfp,'100V5% polyester;7.2×2.5mm;5mm pitch')
add('100nF decoupling','C315C104K5R5TA7301','80-C315C104K5R5TATU',4,.60,'https://www.mouser.com/en/ProductDetail/KEMET/C315C104K5R5TA7301?qs=iPDhk94WBkU0%2FVvDIVREVA%3D%3D','Capacitor_THT:C_Disc_D3.8mm_W2.6mm_P2.50mm','50V10%X7R;choosecut tape not paid reeling;bulk versioncurrentlyoutofstock')
add('10uF bulk and output coupling','EEU-FR1H100','667-EEU-FR1H100',3,.40,'https://www.mouser.com/en/ProductDetail/Panasonic-Industry/EEU-FR1H100?qs=tfZGHB2PWd1NAbdNSgjToQ%3D%3D','Capacitor_THT:CP_Radial_D5.0mm_P2.00mm','50V20%;Ø5×11mm;2mmpitch;polarized')
add('Reset transistor','2N3904BU','512-2N3904BU',1,.29,'https://www.mouser.com/en/ProductDetail/onsemi/2N3904BU?qs=or4AE2qAS%252Bd0Jdpn%2F8ktKg%3D%3D','Package_TO_SOT_THT:TO-92_Inline','1=E,2=B,3=C')
add('MIDI reverse protection diode','1N4148-TAP','78-1N4148-TAP',1,.26,'https://www.mouser.com/en/ProductDetail/Vishay-Semiconductors/1N4148-TAP?qs=j6bfm3UnQnzzWicd%2FOfTEw%3D%3D','SpeakJetDuet:D_DO35_P7.62_K_Right','Cathode at footprint pad1')
add('Voice activity indicators','WP710A10LID','604-WP710A10LID',2,.27,'https://www.mouser.com/en/ProductDetail/Kingbright/WP710A10LID?qs=jBF9H7RTBaSn1LemoiEgcA%3D%3D','LED_THT:LED_D3.0mm','Low-current red3mm LED;2.54mmpitch;pad1cathode')
obj=dict(checked_date='2026-12-03',currency='USD',scope='Supporting connectors/controls/passives/discretes and ribbon. Excludes owned SpeakJets/Pi, opamp/opto and IC sockets, PCB, testpoints, mounting hardware, shipping/tax/tariffs. Merge with electrical BOM.',pricing_basis='Observed quantity-one pricing multiplied by required quantity; prices/stock change, not a purchase quote.',subtotal_usd=round(sum(r['line_usd'] for r in rows),2),parts=rows)
(root/'design_data/parts_sourcing.json').write_text(json.dumps(obj,indent=2)+'\n')
print(len(rows),'lines; subtotal USD',obj['subtotal_usd'])
