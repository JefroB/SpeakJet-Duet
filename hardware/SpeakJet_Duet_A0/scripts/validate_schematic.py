#!/usr/bin/env python3
"""Check native KiCad netlist against the independently reviewed circuit spec.

Run after build_schematic.py and kicad-cli sch export netlist. This verifies
electrical net membership, intentional NC pins, footprint/value metadata, and
native symbol UUIDs used when updating the PCB. It does not replace ERC/DRC.
"""
import json
from pathlib import Path
import sys

from build_schematic import parse, child, children

ROOT = Path(__file__).resolve().parents[1]
spec = json.loads((ROOT / "design_data/circuit_spec.json").read_text())
ids = json.loads((ROOT / "design_data/schematic_uuids.json").read_text())
tree = parse((ROOT / "hardware/SpeakJet_Duet.net").read_text())
expected_components = {c["ref"]: c for c in spec["components"] if not c.get("virtual")}
actual_components = {str(child(c, "ref")[1]): c for c in child(tree, "components")[1:]}
expected_nets = {}
expected_nc = set()
for ref, c in expected_components.items():
    for pin, net in c["pins"].items():
        if net:
            expected_nets.setdefault(net, set()).add((ref, pin))
        else:
            expected_nc.add((ref, pin))

actual_nets = {}
pin_nets = {}
for net in child(tree, "nets")[1:]:
    name = str(child(net, "name")[1])
    nodes = {(str(child(n, "ref")[1]), str(child(n, "pin")[1]))
             for n in children(net, "node")}
    actual_nets[name] = nodes
    for node in nodes:
        pin_nets[node] = name

errors = []
if set(expected_components) != set(actual_components):
    errors.append({"check": "component_refs", "missing": sorted(set(expected_components)-set(actual_components)),
                   "unexpected": sorted(set(actual_components)-set(expected_components))})
for name, nodes in expected_nets.items():
    actual = actual_nets.get(name, set())
    if actual != nodes:
        errors.append({"check": "net_membership", "net": name,
                       "missing": sorted(nodes-actual), "unexpected": sorted(actual-nodes)})
for name, nodes in actual_nets.items():
    if name not in expected_nets and not (len(nodes) == 1 and nodes.issubset(expected_nc)):
        errors.append({"check": "unexpected_connected_net", "net": name, "nodes": sorted(nodes)})
for node in expected_nc:
    name = pin_nets.get(node)
    if not name or actual_nets[name] != {node}:
        errors.append({"check": "intentional_no_connect", "node": node, "actual_net": name})
for ref, c in expected_components.items():
    actual = actual_components.get(ref)
    if actual is None:
        continue
    for key in ("value", "footprint"):
        val = child(actual, key)
        if not val or str(val[1]) != c[key]:
            errors.append({"check": key, "ref": ref, "expected": c[key],
                           "actual": str(val[1]) if val else None})
    stamps = [str(x) for x in child(actual, "tstamps")[1:]]
    if set(stamps) != set(ids["unit_uuids"][ref]):
        errors.append({"check": "symbol_uuids", "ref": ref, "actual": stamps})
    sheetpath = str(child(child(actual, "sheetpath"), "tstamps")[1])
    actual_path = sheetpath + ids["refs"][ref]
    if actual_path != ids["paths"][ref]:
        errors.append({"check": "pcb_symbol_path", "ref": ref, "expected": ids["paths"][ref],
                       "actual": actual_path})

erc_path = ROOT / "reports/erc.json"
erc = json.loads(erc_path.read_text()) if erc_path.exists() else None
erc_count = sum(len(s["violations"]) for s in erc["sheets"]) if erc else None
report = {
    "status": "PASS" if not errors and erc_count == 0 else "FAIL",
    "circuit_spec": "design_data/circuit_spec.json",
    "native_netlist": "hardware/SpeakJet_Duet.net",
    "physical_component_count": len(expected_components),
    "connected_net_count": len(expected_nets),
    "intentional_no_connect_pin_count": len(expected_nc),
    "erc_violation_count": erc_count,
    "checks": ["Every specified component is present exactly once in the native netlist",
               "All connected net names and complete ref/pin memberships match the circuit specification",
               "Every intentional no-connect pin is present on an isolated one-pin net",
               "Component values and footprint IDs match the circuit specification",
               "Symbol UUIDs and PCB sheet paths agree with KiCad native netlist serialization"],
    "errors": errors,
    "limitations": "This is a design-file consistency check. It does not verify physical assembly, analog performance, GPIO software configuration, or fabrication output."
}
(ROOT / "reports/schematic_validation.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
sys.exit(0 if report["status"] == "PASS" else 1)
