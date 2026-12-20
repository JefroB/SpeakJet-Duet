import fs from 'node:fs/promises';
import path from 'node:path';
import { Workbook } from '@oai/artifact-tool';

// Run a copy from a temporary directory with the primary runtime node_modules linked.
// SOURCE_ROOT may be set when regenerating this project elsewhere.
const projectDir = process.env.SOURCE_ROOT || '/workspace/scratch/d3a35ac39fd9/speakjet_duet';
const outputDir = '/workspace/scratch/d3a35ac39fd9/outputs/speakjet_duet_bom';
const deliveryDir = path.join(projectDir, 'bom');
await fs.mkdir(outputDir, {recursive:true});
await fs.mkdir(deliveryDir, {recursive:true});
const supporting = JSON.parse(await fs.readFile(path.join(projectDir,'design_data/parts_sourcing.json'),'utf8'));
const spec = JSON.parse(await fs.readFile(path.join(projectDir,'design_data/circuit_spec.json'),'utf8'));
const boardParts = spec.components.filter(c => c.mpn);
const manufacturerByMpn = {
  '1988':'Adafruit', '61204021621':'Würth Elektronik', 'KCDX-5S-N':'Kycon',
  'NMJ4HFD2':'Neutrik', 'PTV09A-2020S-A103':'Bourns', 'PTS645SL50-2 LFS':'C&K',
  'C315C104K5R5TA7301':'KEMET', 'R82EC2100DQ50J':'KEMET', 'R82EC2220DQ50J':'KEMET',
  'EEU-FR1H100':'Panasonic', '2N3904BU':'onsemi', '1N4148-TAP':'Vishay',
  'WP710A10LID':'Kingbright', 'MCP6002-I/P':'Microchip Technology', 'H11L1M':'onsemi',
  '1-2199298-5':'TE Connectivity', '1-2199298-2':'TE Connectivity', '1-2199298-1':'TE Connectivity'
};
const core = [
  {function:'Dual operational amplifier, PDIP-8',manufacturer_part_number:'MCP6002-I/P',mouser_part_number:'579-MCP6002-I/P',quantity:1,unit_usd:0.45,source_url:'https://www.mouser.com/en/ProductDetail/579-MCP6002-I-P',note:'Fits the separately listed 8-pin socket.'},
  {function:'MIDI Schmitt optocoupler, DIP-6',manufacturer_part_number:'H11L1M',mouser_part_number:'512-H11L1M',quantity:1,unit_usd:1.28,source_url:'https://www.mouser.com/en/ProductDetail/onsemi/H11L1M?qs=P36CEcFBmYxn5ViwkIckpw%3D%3D',note:'Fits the separately listed 6-pin socket.'},
  {function:'18-pin DIP socket, 7.62 mm row spacing',manufacturer_part_number:'1-2199298-5',mouser_part_number:'571-1-2199298-5',quantity:2,unit_usd:0.36,source_url:'https://www.mouser.com/en/ProductDetail/TE-Connectivity/1-2199298-5?qs=fK8dlpkaUMueo3Hs5tYsDw%3D%3D',references:'U1 socket; U2 socket',footprint:'Package_DIP:DIP-18_W7.62mm_Socket',note:'Separate purchased socket under each owned SpeakJet. Mouser lists a possible US tariff; excluded from base price.'},
  {function:'8-pin DIP socket, 7.62 mm row spacing',manufacturer_part_number:'1-2199298-2',mouser_part_number:'571-1-2199298-2',quantity:1,unit_usd:0.27,source_url:'https://www.mouser.com/en/ProductDetail/TE-Connectivity/1-2199298-2?qs=fK8dlpkaUMtEKa4wabwOXQ%3D%3D',references:'U3 socket',footprint:'Package_DIP:DIP-8_W7.62mm_Socket',note:'Install at U3 before inserting MCP6002. Mouser lists a possible US tariff; excluded from base price.'},
  {function:'6-pin DIP socket, 7.62 mm row spacing',manufacturer_part_number:'1-2199298-1',mouser_part_number:'571-1-2199298-1',quantity:1,unit_usd:0.26,source_url:'https://www.mouser.com/en/ProductDetail/TE-Connectivity/1-2199298-1?qs=fK8dlpkaUMsQ%252BTzExsKLsw%3D%3D',references:'U4 socket',footprint:'Package_DIP:DIP-6_W7.62mm_Socket',note:'Install at U4 before inserting H11L1M. Mouser lists a possible US tariff; excluded from base price.'}
];
const parts = [...supporting.parts, ...core].map(p=>{
  const match=boardParts.filter(c=>c.mpn===p.manufacturer_part_number);
  const isSocket=Boolean(p.references);
  const isCable=p.manufacturer_part_number==='1988';
  if (!isSocket && !isCable && match.length!==p.quantity) throw Error(`Quantity mismatch for ${p.manufacturer_part_number}: BOM ${p.quantity}, circuit ${match.length}`);
  const result={...p,manufacturer:manufacturerByMpn[p.manufacturer_part_number] || (p.manufacturer_part_number.startsWith('MFR-')?'YAGEO':null),references:p.references || (isCable?'CABLE1':match.map(c=>c.ref).join('; ')),footprint:isSocket?p.footprint:(isCable?'External cable assembly':match[0].footprint),procurement:'Buy from Mouser'};
  if (!result.manufacturer) throw Error(`Missing manufacturer ${p.manufacturer_part_number}`);
  if (isCable) result.note='40-way female-to-female GPIO ribbon, approximately 150 mm. Plug fit in the Pi 500 case recess has not been physically verified. Check full seating and pin-1 continuity before powering.';
  if (p.manufacturer_part_number==='2N3904BU') result.note='Form outer leads to 2.54 mm adjacent-pin pitch for TO-92_Inline_Wide. Pad 1 emitter, 2 base, 3 collector.';
  if (p.manufacturer_part_number==='C315C104K5R5TA7301') result.note='100 nF, 50 V, X7R. Select cut tape rather than paid reeling. The untaped bulk variant was out of stock when checked.';
  if (p.manufacturer_part_number==='PTV09A-2020S-A103') result.note='20 mm long, 6 mm diameter, 18-tooth shaft. Bushingless. Can be turned directly; separate knobs are not included.';
  if (p.manufacturer_part_number.startsWith('MFR-')) result.note='1% metal film, 0.25 W. Form axial leads to 10.16 mm pitch.';
  if (p.manufacturer_part_number==='R82EC2100DQ50J' || p.manufacturer_part_number==='R82EC2220DQ50J') result.note='100 V, 5% polyester film. 7.2 x 2.5 mm body, 5 mm lead pitch.';
  if (p.manufacturer_part_number==='EEU-FR1H100') result.note='10 uF, 50 V, 20%. Polarized, diameter 5 mm, height 11 mm, lead pitch 2 mm. Pad 1 positive.';
  if (p.manufacturer_part_number==='1N4148-TAP') result.note='Pad 1 cathode; align the body stripe with the cathode mark.';
  if (p.manufacturer_part_number==='WP710A10LID') result.note='Red low-current 3 mm LED. 2.54 mm lead pitch. Pad 1 cathode, pad 2 anode.';
  return result;
});
const owned = {references:'U1; U2',quantity:2,manufacturer:'Magnevation',manufacturer_part_number:'SpeakJet DIP-18',mouser_part_number:'',function:'Two owned SpeakJet speech synthesizer ICs',unit_usd:0,procurement:'Already owned',footprint:'Package_DIP:DIP-18_W7.62mm_Socket',source_url:'',note:'User supplied. No chips to purchase. The two required sockets are listed separately.'};
const rows=[owned,...parts];
const covered = new Set(parts.flatMap(p=>p.references.split('; ')).concat(['U1','U2']));
const missing=boardParts.filter(c=>!covered.has(c.ref));
if (missing.length) throw Error(`Uncovered board references: ${missing.map(c=>c.ref).join(', ')}`);
const headers=['References','Quantity','Manufacturer','Manufacturer part number','Mouser part number','Description','Unit price USD (qty 1)','Extended price USD','Procurement','Footprint','Source URL','Notes'];
const workbook=Workbook.create();
const sheet=workbook.worksheets.add('BOM');
sheet.getRange('A1:L1').values=[headers];
sheet.getRange(`A2:L${rows.length+1}`).values=rows.map(p=>[p.references,p.quantity,p.manufacturer,p.manufacturer_part_number,p.mouser_part_number,p.function,p.unit_usd,null,p.procurement,p.footprint,p.source_url,p.note||'']);
sheet.getRange('H2').formulas=[['=B2*G2']];
sheet.getRange(`H2:H${rows.length+1}`).fillDown();
const totalRow=rows.length+2;
sheet.getRange(`F${totalRow}`).values=[['TOTAL ADDED PARTS (USD)']];
sheet.getRange(`H${totalRow}`).formulas=[[`=SUM(H2:H${totalRow-1})`]];
sheet.getRange(`L${totalRow}`).values=[['Quantity-one prices checked 2026-12-03. Excludes PCB, shipping, tax, tariffs, optional knobs and mounting hardware. Price and stock can change; this is not a quotation or an order.']];
workbook.recalculate();
const expectedCents=parts.reduce((sum,p)=>sum+Math.round(p.unit_usd*100)*p.quantity,0);
const observedCents=Math.round(sheet.getRange(`H${totalRow}`).values[0][0]*100);
if (expectedCents!==observedCents || expectedCents!==2210) throw Error(`Total reconciliation failed: ${expectedCents} vs ${observedCents}`);
const errors=await workbook.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:10},summary:'BOM formula check'});
console.log(errors.ndjson);
const csvField=v=>{const s=v==null?'':String(v);return /[",\r\n]/.test(s)?`"${s.replaceAll('"','""')}"`:s;};
const csv=sheet.getRange(`A1:L${totalRow}`).values.map((row,i)=>row.map((v,j)=>i>0 && [6,7].includes(j) && typeof v==='number'?v.toFixed(2):csvField(v)).join(',')).join('\r\n')+'\r\n';
const importText=parts.map(p=>`${p.mouser_part_number}|${p.quantity}`).join('\n')+'\n';
const finalData={checked_date:'2026-12-03',currency:'USD',pricing_basis:'Observed quantity-one prices multiplied by quantities for one populated board. Excludes PCB, shipping, taxes and tariffs. Not a checkout quotation.',subtotal_usd:expectedCents/100,owned_chips:owned,parts:parts.map(p=>({...p,line_usd:Math.round(p.unit_usd*100)*p.quantity/100})),import_help_url:'https://www.mouser.com/en/price-availability/',excluded_pcb_features:spec.components.filter(c=>!c.mpn).map(c=>c.ref)};
for (const [name,data] of [['SpeakJet_Duet_BOM.csv',csv],['Mouser_bulk_import.txt',importText],['BOM_pricing.json',JSON.stringify(finalData,null,2)+'\n']]) {
  await fs.writeFile(path.join(outputDir,name),data);
  await fs.copyFile(path.join(outputDir,name),path.join(deliveryDir,name));
}
const readme=`# SpeakJet Duet purchasing list\n\nThe BOM covers one populated two-voice board and one GPIO ribbon cable. Added Mouser components total **$${(expectedCents/100).toFixed(2)} USD** using the observed quantity-one prices checked on 2026-12-03. The two owned SpeakJets are included at $0. All four IC sockets are included. The Raspberry Pi 500 and bare PCB are outside this component total. Shipping, taxes and tariffs are additional. Mouser currently flags a possible 30% US tariff on the TE sockets. Prices and stock can change.\n\n## Mouser import\n\nPaste the full contents of Mouser_bulk_import.txt into [Mouser's Price and Availability Assistant](https://www.mouser.com/en/price-availability/), using its first format: Mouser or manufacturer part number followed by quantity. The file contains ${parts.length} lines in Mouser-part-number|quantity format. Mouser's help explicitly accepts a consistent pipe, tab or comma delimiter. Review the matched parts and current prices before ordering. No cart has been created and nothing has been purchased.\n\nThe CSV is the annotated bill of materials, with reference designators, manufacturer numbers, distributor numbers, quantities, unit prices, extended prices and source URLs. BOM_pricing.json contains the same sourcing data for automated checks.\n\n## Assembly and cable notes\n\n- CABLE1 is the Adafruit 1988 finished 40-way female-to-female ribbon, approximately 150 mm long. Its plug fit in the Pi 500 case recess has not been physically confirmed. Check full seating, key orientation and pin-1 continuity with power disconnected.\n- U1 and U2 are the owned SpeakJets. Buy two 18-pin sockets, plus the listed 8-pin and 6-pin sockets for U3 and U4. Socket entries share the IC placement locations and do not add extra board footprints.\n- The pots have 20 mm long, 6 mm diameter, 18-tooth shafts that can be turned directly. Optional separate knobs are not included. The Neutrik output jacks include their retaining nuts.\n- Q1 uses a wider footprint for hand soldering. Form its outer leads gently to 2.54 mm adjacent-pin pitch, keeping the centre base lead straight.\n- The 100 nF capacitor is the specified taped variant, selected because the bulk variant was out of stock. Select cut tape rather than an added reeling service.\n- Test pads and mounting holes are bare PCB features. No separate test terminals, screws, standoffs or enclosure are included.\n`;
await fs.writeFile(path.join(deliveryDir,'README.md'),readme);
console.log(JSON.stringify({purchased_lines:parts.length,purchased_quantity:parts.reduce((n,p)=>n+p.quantity,0),board_component_references:boardParts.length,total_usd:expectedCents/100,files:['SpeakJet_Duet_BOM.csv','Mouser_bulk_import.txt','BOM_pricing.json','README.md'].map(n=>path.join(deliveryDir,n))},null,2));
