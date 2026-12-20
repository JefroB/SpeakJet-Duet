#!/usr/bin/env python3
"""Rebuild the editable SpeakJet Duet schematic from circuit_spec.json.

Only the Python standard library and installed KiCad symbol libraries are needed.
The circuit specification is the single source of pin/net connectivity; layout
code below is presentation only.  Exported netlists are checked against that
specification before release.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT / "hardware"
LIBDIR = Path("/usr/share/kicad/symbols")
NS = uuid.UUID("b2ea307e-f99c-42a3-b4d7-fec717a2c028")
PROJECT = "SpeakJet_Duet"
CHILD = "Audio_MIDI"
ROOT_UUID = str(uuid.uuid5(NS, "sheet:" + PROJECT))
CHILD_INSTANCE_UUID = str(uuid.uuid5(NS, "sheet-instance:" + CHILD))

CHILD_REFS = {"J2", "J3", "J4", "U3", "U4", "D1", "RV1", "RV2", "TP3", "TP4", "TP5"}
CHILD_REFS.update(f"R{i}" for i in range(8, 16))
CHILD_REFS.update(f"C{i}" for i in (3, 4, 6, 7, 8, 9, 10, 11))


class Q(str):
    """A quoted s-expression atom."""


def uid(name):
    return str(uuid.uuid5(NS, name))


def parse(s):
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', s)
    stack = []
    result = []
    for t in tokens:
        if t == "(":
            obj = []
            (stack[-1] if stack else result).append(obj)
            stack.append(obj)
        elif t == ")":
            stack.pop()
        elif t.startswith('"'):
            stack[-1].append(Q(json.loads(t)))
        else:
            stack[-1].append(t)
    assert not stack
    return result[0]


def sexpr(obj, indent=0):
    if isinstance(obj, Q):
        return json.dumps(str(obj), ensure_ascii=False)
    if not isinstance(obj, list):
        return str(obj)
    if not any(isinstance(x, list) for x in obj):
        return "(" + " ".join(sexpr(x) for x in obj) + ")"
    head = []
    kids = []
    for x in obj:
        (kids if isinstance(x, list) else head).append(x)
    return ("(" + " ".join(sexpr(x) for x in head) + "\n" +
            "\n".join("  " * (indent + 1) + sexpr(x, indent + 1) for x in kids)
            + ")")


def child(obj, key):
    return next((x for x in obj if isinstance(x, list) and x and x[0] == key), None)


def children(obj, key):
    return [x for x in obj if isinstance(x, list) and x and x[0] == key]


_libraries = {}


def library_symbol(lib_id):
    lib, name = lib_id.split(":", 1)
    if lib not in _libraries:
        p = HW / f"{lib}.kicad_sym" if lib == "SpeakJetDuet" else LIBDIR / f"{lib}.kicad_sym"
        tree = parse(p.read_text())
        _libraries[lib] = {str(x[1]): x for x in children(tree, "symbol")}
    original = copy.deepcopy(_libraries[lib][name])
    extends = child(original, "extends")
    if extends:
        base = library_symbol(f"{lib}:{extends[1]}")
        base_name = str(base[1]).split(":")[-1]
        props = {str(p[1]): p for p in children(base, "property")}
        props.update({str(p[1]): p for p in children(original, "property")})
        result = ["symbol", Q(name)]
        result += [x for x in base[2:] if not (isinstance(x, list) and x[0] == "property")]
        result += list(props.values())
        for x in children(result, "symbol"):
            x[1] = Q(name + str(x[1])[len(base_name):])
        original = result
    original[1] = Q(lib_id)
    return original


def effects(size=1.27, justify=None, hide=False):
    a = ["effects", ["font", ["size", size, size]]]
    if justify and justify != "center":
        a.append(["justify", *justify.split()])
    if hide:
        a.append(["hide", "yes"])
    return a


def prop(name, value, x=0, y=0, angle=0, hide=False, size=1.27, justify=None):
    return ["property", Q(name), Q(str(value)), ["at", x, y, angle], effects(size, justify, hide)]


def pin(num, name, kind, x, y, angle, length=5.08):
    return ["pin", kind, "line", ["at", x, y, angle], ["length", length],
            ["name", Q(name), effects(1.016)], ["number", Q(str(num)), effects(1.016)]]


def rect(x1, y1, x2, y2):
    return ["rectangle", ["start", x1, y1], ["end", x2, y2],
            ["stroke", ["width", 0.254], ["type", "default"]], ["fill", ["type", "background"]]]


def make_symbol(name, ref, value, shapes, pins, footprint="", description=""):
    return ["symbol", Q(name), ["pin_names", ["offset", 1.016]], ["exclude_from_sim", "no"],
            ["in_bom", "yes"], ["on_board", "yes"],
            prop("Reference", ref, 0, 15.24), prop("Value", value, 0, 12.7),
            prop("Footprint", footprint, hide=True), prop("Datasheet", "", hide=True),
            prop("Description", description, hide=True),
            ["symbol", Q(name + "_0_1"), *shapes], ["symbol", Q(name + "_1_1"), *pins]]


def unit_pins(libsym, unit):
    result = {}
    for sub in children(libsym, "symbol"):
        m = re.search(r"_(\d+)_(\d+)$", str(sub[1]))
        if m and int(m[1]) in (0, unit) and int(m[2]) in (0, 1):
            for p in children(sub, "pin"):
                result[str(child(p, "number")[1])] = p
    return result


class Sheet:
    def __init__(self, name, title, root_uuid, page="1", path=None):
        self.name = name
        self.uuid = uid("sheet:" + name)
        self.root_uuid = root_uuid
        self.path = path or f"/{root_uuid}"
        self.page = page
        self.title = title
        self.symbols = {}
        self.items = []
        self.pinpos = {}
        self.parts = {}
        self.wirecount = 0
        self.labelcount = 0

    def text(self, text, x, y, size=1.27, justify="left", angle=0):
        self.items.append(["text", Q(text), ["at", x, y, angle], effects(size, justify),
                           ["uuid", Q(uid(f"{self.name}:text:{len(self.items)}"))]])

    def line(self, a, b, width=0.254, style="dash"):
        self.items.append(["polyline", ["pts", ["xy", *a], ["xy", *b]],
                           ["stroke", ["width", width], ["type", style]],
                           ["uuid", Q(uid(f"{self.name}:line:{len(self.items)}"))]])

    def wire(self, *points):
        for a, b in zip(points, points[1:]):
            if a == b:
                continue
            self.wirecount += 1
            self.items.append(["wire", ["pts", ["xy", *a], ["xy", *b]],
                               ["stroke", ["width", 0], ["type", "default"]],
                               ["uuid", Q(uid(f"{self.name}:wire:{self.wirecount}"))]])

    def junction(self, xy):
        self.items.append(["junction", ["at", *xy], ["diameter", 0], ["color", 0, 0, 0, 0],
                           ["uuid", Q(uid(f"{self.name}:junction:{xy}"))]])

    def label(self, net, xy, angle=0, global_=True, justify=None):
        self.labelcount += 1
        # Global labels connect the two sheets without hidden power pins.
        if global_:
            obj = ["global_label", Q(net), ["shape", "passive"], ["at", *xy, angle],
                   effects(1.016, justify or ("right" if angle == 0 else "left")),
                   ["uuid", Q(uid(f"{self.name}:label:{self.labelcount}"))],
                   prop("Intersheetrefs", "${INTERSHEET_REFS}", xy[0], xy[1], hide=True)]
        else:
            obj = ["label", Q(net), ["at", *xy, angle], effects(1.016, justify or "left bottom"),
                   ["uuid", Q(uid(f"{self.name}:label:{self.labelcount}"))]]
        self.items.append(obj)

    def no_connect(self, xy):
        self.items.append(["no_connect", ["at", *xy],
                           ["uuid", Q(uid(f"{self.name}:nc:{xy}"))]])

    def place(self, comp, x, y, angle=0, unit=1, label=True, offsets=None):
        ref = comp["ref"]
        lib_id = comp.get("symbol", comp.get("lib_id"))
        sym = library_symbol(lib_id)
        self.symbols[lib_id] = sym
        instance = ["symbol", ["lib_id", Q(lib_id)], ["at", x, y, angle], ["unit", unit],
                    ["exclude_from_sim", "no"], ["in_bom", "no" if comp.get("exclude_from_bom") else "yes"],
                    ["on_board", "no" if comp.get("virtual") else "yes"], ["dnp", "no"],
                    ["uuid", Q(uid(f"part:{ref}:unit:{unit}"))]]
        pp = {str(p[1]): p for p in children(sym, "property")}
        for key, default in (("Reference", ref), ("Value", comp["value"]),
                             ("Footprint", comp.get("footprint", "")),
                             ("Datasheet", comp.get("datasheet", "")),
                             ("Description", comp.get("description", "")),
                             ("Mouser", comp.get("mouser", "")),
                             ("MPN", comp.get("mpn", ""))):
            if key in ("Reference", "Value"):
                source = pp.get(key)
                at = child(source, "at") if source else ["at", 0, 5.08, 0]
                dx, dy = float(at[1]), -float(at[2])
                if offsets and key in offsets:
                    dx, dy = offsets[key]
                elif ref.startswith(("R", "C")) and not ref.startswith("RV") and not angle:
                    dx, dy = (6.35, -1.27 if key == "Reference" else 1.27)
                elif angle:
                    # Keep all text horizontal; hand layout may override offsets.
                    if ref.startswith(("R", "C", "D")):
                        dx, dy = (0, -5.08 if key == "Reference" else -2.54)
                instance.append(prop(key, default, round(x + dx, 4), round(y + dy, 4),
                                     angle=angle if angle in (90,270) else 0))
            else:
                instance.append(prop(key, default, x, y, hide=True))
        pins = unit_pins(sym, unit)
        theta = math.radians(angle)
        for n, p in pins.items():
            instance.append(["pin", Q(n), ["uuid", Q(uid(f"part:{ref}:pin:{n}"))]])
            at = child(p, "at")
            px, py = float(at[1]), float(at[2])
            xx = x + px * math.cos(theta) - py * math.sin(theta)
            yy = y - px * math.sin(theta) - py * math.cos(theta)
            self.pinpos[(ref, n)] = (round(xx, 4), round(yy, 4))
        instance.append(["instances", ["project", Q(PROJECT), ["path", Q(self.path),
                         ["reference", Q(ref)], ["unit", unit]]]])
        self.items.append(instance)
        self.parts[(ref, unit)] = comp
        if label:
            self.auto_labels(comp, unit, sym, angle)
        return instance

    def auto_labels(self, comp, unit=1, sym=None, angle=0, length=5.08):
        sym = sym or self.symbols[comp.get("symbol", comp.get("lib_id"))]
        for n, p in unit_pins(sym, unit).items():
            pos = self.pinpos[(comp["ref"], n)]
            net = comp.get("pins", {}).get(n)
            if net is None or net in ("NC", "", "~"):
                self.no_connect(pos)
                continue
            a = (float(child(p, "at")[3]) + angle) % 360
            end = (round(pos[0] - length * math.cos(math.radians(a)), 4),
                   round(pos[1] + length * math.sin(math.radians(a)), 4))
            self.wire(pos, end)
            la = 0 if a in (0, 270) else 180
            self.label(net, end, la)

    def pin(self, ref, num):
        return self.pinpos[(ref, str(num))]

    def connect(self, ref1, pin1, ref2, pin2, via=()):
        self.wire(self.pin(ref1, pin1), *via, self.pin(ref2, pin2))

    def tag_pin(self, comp, num, direction="left", length=5.08):
        pos = self.pin(comp["ref"], num)
        dx, dy = {"left": (-length, 0), "right": (length, 0),
                  "up": (0, -length), "down": (0, length)}[direction]
        end = (round(pos[0] + dx, 4), round(pos[1] + dy, 4))
        self.wire(pos, end)
        self.label(comp["pins"][str(num)], end, 0 if direction in ("left", "up") else 180)

    def add_child(self):
        x, y = 305, 232
        obj = ["sheet", ["at", x, y], ["size", 85, 12],
               ["stroke", ["width", 0.254], ["type", "default"]], ["fill", ["color", 0, 0, 0, 0]],
               ["uuid", Q(CHILD_INSTANCE_UUID)],
               prop("Sheetname", "Audio outputs and MIDI input", x, y - 1.27, justify="left bottom"),
               prop("Sheetfile", CHILD + ".kicad_sch", x, y + 13.27, justify="left top"),
               ["instances", ["project", Q(PROJECT), ["path", Q("/" + ROOT_UUID), ["page", Q("2")]]]]]
        self.items.append(obj)
        self.text("See sheet 2", x + 42.5, y + 6, size=1.524, justify="center")

    def save(self):
        tree = ["kicad_sch", ["version", 20250114], ["generator", Q("eeschema")],
                ["generator_version", Q("10.0")], ["uuid", Q(self.uuid)], ["paper", Q("A3")],
                ["title_block", ["title", Q(self.title)], ["date", Q("2026-12-03")],
                 ["rev", Q("A0")], ["company", Q("SpeakJet Duet")],
                 ["comment", 1, Q("Through-hole Raspberry Pi GPIO synthesizer | two independent voices")]],
                ["lib_symbols", *self.symbols.values()], *self.items,
                ["sheet_instances", ["path", Q("/"), ["page", Q(self.page)]]], ["embedded_fonts", "no"]]
        path = HW / f"{self.name}.kicad_sch"
        path.write_text(sexpr(tree) + "\n")
        return path


def rename_symbol(sym, newname):
    sym = copy.deepcopy(sym)
    oldname = str(sym[1]).split(":")[-1]
    sym[1] = Q(newname)
    for sub in children(sym, "symbol"):
        sub[1] = Q(newname + str(sub[1])[len(oldname):])
    return sym


def custom_library():
    p = [pin(10, "RCX / serial", "input", -20.32, 15.24, 0),
         pin(11, "~{RESET}", "input", -20.32, 10.16, 0),
         pin(12, "M1", "input", -20.32, 2.54, 0),
         pin(13, "M0", "input", -20.32, -2.54, 0)]
    for n, name, y in ((1, "RC1 / E7", -10.16), (2, "RC0 / E6", -12.7),
                       (3, "E5", -15.24), (4, "E4", -17.78), (6, "E3", -20.32),
                       (7, "E2", -22.86), (8, "E1", -25.4), (9, "E0", -27.94)):
        p.append(pin(n, name, "input", -20.32, y, 0))
    p += [pin(14, "VDD", "power_in", 10.16, 25.4, 270),
          pin(5, "GND", "power_in", 10.16, -35.56, 90),
          pin(18, "VOut / PWM", "output", 20.32, 15.24, 180),
          pin(15, "D2 / BHF", "output", 20.32, 5.08, 180),
          pin(16, "D1 / speaking", "output", 20.32, -2.54, 180),
          pin(17, "D0 / ready", "output", 20.32, -10.16, 180)]
    sj = make_symbol("SpeakJet", "U", "SpeakJet", [rect(-15.24, 20.32, 15.24, -30.48)], p,
                     "Package_DIP:DIP-18_W7.62mm_Socket",
                     "Magnevation SpeakJet DIP-18; pinout from User Manual Rev 1.1")
    din = rename_symbol(library_symbol("Connector:DIN-5_180degree"), "DIN5_MIDI")
    jack = rename_symbol(library_symbol("Connector_Audio:AudioJack2_Switch"), "NMJ4HFD2")
    pot = rename_symbol(library_symbol("Device:R_Potentiometer"), "Pot_Log_10k")
    for p in unit_pins(pot, 1).values():
        n = str(child(p, "number")[1])
        if n in ("1", "3"):
            child(p, "number")[1] = Q("3" if n == "1" else "1")
            child(p, "name")[1] = Q("3" if n == "1" else "1")
    lib = ["kicad_symbol_lib", ["version", 20241209], ["generator", Q("kicad_symbol_editor")],
           ["generator_version", Q("10.0")], sj, din, jack, pot]
    (HW / "SpeakJetDuet.kicad_sym").write_text(sexpr(lib) + "\n")
    (HW / "sym-lib-table").write_text('(sym_lib_table\n  (version 7)\n  (lib (name "SpeakJetDuet")(type "KiCad")(uri "${KIPRJMOD}/SpeakJetDuet.kicad_sym")(options "")(descr "SpeakJet Duet project symbols"))\n)\n')


def heading(s, title, x, y, width, note=None):
    s.text(title, x, y, size=2.032)
    s.line((x, y + 4), (x + width, y + 4), width=0.3, style="solid")
    if note:
        s.text(note, x, y + 9, size=1.016)


def voice_digital(s, c, voice, center):
    idx = 1 if voice == "A" else 2
    u, r, rm, rp, cap = f"U{idx}", f"R{idx}", f"R{idx+2}", f"R{idx+17}", f"C{idx}"
    x, y = center, 88.9
    s.place(c[u], x, y, label=False, offsets={"Reference": (0, -34.29), "Value": (0, -30.48)})
    s.place(c[r], x-39.37, y-15.24, 90, label=False)
    s.place(c[rp], x-27.94, y-29.21, label=False)
    s.place(c[rm], x-39.37, y-2.54, 90, label=False)
    s.connect(r, 2, u, 10)
    pp = s.pin(rp, 2)
    rx = s.pin(u, 10)
    s.wire(pp, (pp[0], rx[1]))
    s.junction((pp[0], rx[1]))
    s.tag_pin(c[r], 1, "left")
    s.tag_pin(c[rp], 1, "up")
    s.connect(rm, 2, u, 12)
    s.tag_pin(c[rm], 1, "left")
    s.tag_pin(c[u], 11, "left")
    for p in (14, 5):
        s.tag_pin(c[u], p, "up" if p == 14 else "down")
    for p in (15, 18):
        s.tag_pin(c[u], p, "right")
    for p in (16, 17):
        s.no_connect(s.pin(u, p))
    bx = x-25.4
    ground_pins = (13, 1, 2, 3, 4, 6, 7, 8, 9)
    for p in ground_pins:
        a = s.pin(u, p)
        s.wire(a, (bx, a[1]))
        if p != ground_pins[0]:
            s.junction((bx, a[1]))
    gy = s.pin(u, 9)[1] + 5.08
    s.wire((bx, s.pin(u, 13)[1]), (bx, gy))
    s.label("GND", (bx, gy), 180)
    s.label(f"SJ_{voice}_RX", (pp[0], rx[1]), global_=True)
    s.label(f"SJ_{voice}_M1", (x-27.94, y-2.54), global_=True)
    s.place(c[cap], x+27.94, 135.89)
    s.text("All event inputs held low; M0 low, M1 high.", x-45.72, 141.0, size=1.016)
    s.text("D2 = buffer half full (active high).", x-45.72, 145.0, size=1.016)


def layout_main(s, c):
    heading(s, "SPEAKJET DUET  /  GPIO + TWO VOICES", 15.24, 20.32, 381)
    s.text("3.3 V SpeakJet logic   |   factory serial setting: 9600 baud, 8N1   |   two independent software voices", 15.24, 29.21, size=1.27)
    heading(s, "PI 500 GPIO", 20.32, 39.37, 106.68)
    s.place(c["J1"], 71.12, 88.9, offsets={"Reference": (0, -33.02), "Value": (0, -29.21)})
    s.text("J1 uses physical GPIO pin numbering.\nPin 1 is the marked end of the keyed ribbon.\nGPIO26 / pin 37: reset monitor, INPUT ONLY.\nKeep its internal pull resistor disabled.", 20.32, 128.27, size=1.016)
    heading(s, "VOICE A", 142.24, 39.37, 119.38)
    heading(s, "VOICE B", 275.59, 39.37, 119.38)
    voice_digital(s, c, "A", 207.01)
    voice_digital(s, c, "B", 340.36)
    s.line((15.24, 153.67), (396.24, 153.67), style="solid")
    heading(s, "POWER ENTRY", 20.32, 163.83, 106.68)
    s.text("The Pi is the only power source.", 20.32, 172.72, size=1.016)
    for ref, x in (("#FLG001", 35.56), ("#FLG002", 66.04), ("#FLG003", 96.52)):
        s.place(c[ref], x, 185.42)
    s.place(c["C5"], 60.96, 210.82)
    s.text("C5 near the GPIO power entry.\nC1/C2 near the SpeakJet supply pins.", 20.32, 227.33, size=1.016)
    heading(s, "SHARED HARDWARE RESET", 142.24, 163.83, 139.7)
    s.place(c["Q1"], 220.98, 200.66, label=False,
            offsets={"Reference":(12.7,-2.54),"Value":(12.7,0)})
    s.place(c["R6"], 190.5, 200.66, 90, label=False)
    s.place(c["R7"], 208.28, 215.9, label=False)
    s.place(c["R5"], 223.52, 181.61, label=False)
    s.place(c["SW1"], 251.46, 195.58, label=False,
            offsets={"Reference": (0, -7.62), "Value": (0, -5.08)})
    s.connect("R6", 2, "Q1", 2)
    s.wire(s.pin("R7",1), (208.28,200.66))
    s.junction((208.28,200.66))
    s.label("RESET_BASE",(208.28,200.66),global_=True)
    s.connect("R5",2,"Q1",3)
    s.connect("Q1",3,"SW1",1)
    s.junction(s.pin("Q1",3))
    s.tag_pin(c["R6"],1,"left")
    s.tag_pin(c["R5"],1,"up")
    s.tag_pin(c["SW1"],2,"right")
    s.wire(s.pin("Q1",1), (223.52,224.79), (208.28,224.79), s.pin("R7",2))
    s.label("GND", (223.52,224.79),180)
    s.label("SJ_RESET_N", (223.52,191.77),180)
    s.text("GPIO21 high asserts reset; SW1 resets both chips.\nR7 keeps Q1 off while Pi GPIO is unconfigured.", 142.24, 234.95, size=1.016)
    heading(s, "VOICE ACTIVITY", 302.26, 163.83, 92.71)
    for r,d,y in (("R16","D2",190.5),("R17","D3",218.44)):
        s.place(c[r],330.2,y,90,label=False)
        s.place(c[d],355.6,y,180,label=False)
        s.connect(r,2,d,2)
        s.label(c[r]["pins"]["2"],(340.36,y),global_=True)
        s.tag_pin(c[r],1,"left")
        s.tag_pin(c[d],1,"right")
    # Exposed plated test pads, with no purchased test point components.
    for ref,x in (("TP1",30.48),("TP2",68.58),("TP7",106.68),
                  ("TP6",152.4),("TP8",198.12),("TP9",243.84)):
        if ref in c:
            s.place(c[ref],x,254,offsets={"Reference":(0,-7.62),"Value":(0,-5.08)})
    s.add_child()


def audio_channel(s,c,voice,y):
    a = voice=="A"
    r1,r2,cf,cg,cc,rv,ro,j,tp,unit = (("R8","R9","C6","C7","C10","RV1","R12","J3","TP3",1)
        if a else ("R10","R11","C8","C9","C11","RV2","R13","J4","TP4",2))
    # One unity-gain Sallen-Key low-pass stage per output.
    for ref,x in ((r1,55.88),(r2,91.44)):
        s.place(c[ref],x,y,90,label=False)
    s.place(c[cf],106.68,y-20.32,90,label=False)
    s.place(c[cg],116.84,y+17.78,label=False)
    s.place(c["U3"],152.4,y+2.54,unit=unit,label=False,
            offsets={"Reference":(0,-10.16),"Value":(0,12.7)})
    s.place(c[cc],210.82,y+2.54,90,label=False)
    pc=copy.deepcopy(c[rv]);pc["symbol"]="SpeakJetDuet:Pot_Log_10k"
    s.place(pc,256.54,y+15.24,label=False,
            offsets={"Reference":(13.97,-5.08),"Value":(13.97,-2.54)})
    s.place(c[ro],307.34,y+15.24,90,label=False)
    # Jack faces left, as a physical connector at the right edge of the circuit.
    s.place(c[j],365.76,y+15.24,180,label=False,
            offsets={"Reference":(0,-12.7),"Value":(0,-10.16)})
    inp,inv,out=(3,2,1) if a else (5,6,7)
    s.connect(r1,2,r2,1)
    an=(73.66,y)
    s.wire(an,(73.66,y-20.32),s.pin(cf,1));s.junction(an)
    s.connect(r2,2,"U3",inp)
    s.wire((116.84,y),s.pin(cg,1));s.junction((116.84,y))
    outx=180.34
    outp=s.pin("U3",out)
    s.wire(outp,(outx,outp[1]),s.pin(cc,1))
    s.wire(s.pin(cf,2),(outx,y-20.32),(outx,outp[1]));s.junction((outx,outp[1]))
    # Follower feedback loop below the amplifier, kept separate from filter ground.
    ip=s.pin("U3",inv)
    s.wire(ip,(137.16,ip[1]),(137.16,y+22.86),(outx,y+22.86),(outx,outp[1]))
    s.connect(cc,2,rv,3,via=((256.54,y+2.54),))
    s.connect(rv,2,ro,1)
    s.connect(ro,2,j,"T")
    s.tag_pin(c[r1],1,"left")
    s.tag_pin(c[cg],2,"down")
    s.tag_pin(pc,1,"down")
    s.tag_pin(c[j],"S","down")
    s.no_connect(s.pin(j,"TN"));s.no_connect(s.pin(j,"SN"))
    # Explicit local labels preserve the names in the reviewed circuit spec.
    for net,xy in ((f"{voice}_FILTER_A",an),(f"{voice}_FILTER_B",(116.84,y)),
                   (f"{voice}_FILTER_OUT",(outx,outp[1])),
                   (f"{voice}_AUDIO_AC",(238.76,y+2.54)),
                   (f"{voice}_VOLUME_WIPER",(284.48,y+15.24)),
                   (f"AUDIO_{voice}_OUT",(330.2,y+15.24))):
        s.label(net,xy,global_=True)
    s.place(c[tp],outx,y-25.4,label=False,
            offsets={"Reference":(0,-7.62),"Value":(0,-5.08)})
    s.wire(s.pin(tp,1),(outx,y-20.32));s.junction((outx,y-20.32))


def layout_audio(s,c):
    heading(s,"AUDIO OUTPUTS + ISOLATED MIDI INPUT",15.24,20.32,381)
    s.text("Two independent mono line outputs. Tip = signal, sleeve = GND. Connect to a mixer, audio interface, or powered speaker.",15.24,29.21,size=1.27)
    heading(s,"VOICE A  /  LOW-PASS + LEVEL",20.32,39.37,375.92)
    audio_channel(s,c,"A",81.28)
    heading(s,"VOICE B  /  LOW-PASS + LEVEL",20.32,119.38,375.92)
    audio_channel(s,c,"B",160.02)
    # Bottom-left MIDI block; optoisolated input side has no ground connection.
    midi_start=len(s.items)
    heading(s,"MIDI IN  /  31250 BAUD, 8N1",20.32,224.79,241.3)
    s.place(c["J2"],40.64,256.54,label=False,offsets={"Reference":(0,-15.24),"Value":(0,-12.7)})
    s.place(c["R14"],68.58,246.38,90,label=False)
    s.place(c["D1"],91.44,254.0,90,label=False,
            offsets={"Reference":(-10.16,-1.27),"Value":(-10.16,1.27)})
    s.place(c["U4"],116.84,254.0,label=False,
            offsets={"Reference":(2.54,-12.7),"Value":(2.54,-10.16)})
    s.place(c["R15"],142.24,240.03,label=False)
    s.place(c["C4"],177.8,254.0)
    s.place(c["TP5"],149.86,269.24)
    # DIN pin4 and pin5 are a floating current-loop input.
    s.connect("J2",4,"R14",1,via=((25.4,254.0),(25.4,246.38)))
    s.wire(s.pin("R14",2),(101.6,246.38),(101.6,251.46),s.pin("U4",1))
    s.wire(s.pin("D1",1),(91.44,246.38));s.junction((91.44,246.38))
    s.connect("J2",5,"U4",2,via=((53.34,254),(53.34,261.62),(101.6,261.62),(101.6,256.54)))
    s.wire(s.pin("D1",2),(91.44,261.62));s.junction((91.44,261.62))
    for n in (1,2,3):s.no_connect(s.pin("J2",n))
    s.no_connect(s.pin("U4",3))
    s.wire(s.pin("U4",4),(142.24,254.0),(157.48,254.0))
    s.wire(s.pin("R15",2),(142.24,254.0));s.junction((142.24,254.0))
    s.label("MIDI_RX",(157.48,254.0),180)
    s.tag_pin(c["R15"],1,"up")
    s.tag_pin(c["U4"],6,"up")
    s.tag_pin(c["U4"],5,"down")
    for net,xy in (("MIDI_PIN4",(25.4,246.38)),("MIDI_LED_A",(91.44,246.38)),("MIDI_LED_K",(53.34,261.62))):
        s.label(net,xy,global_=True)
    # Power unit, local decoupling and notes beside the analog circuitry.
    s.place(c["U3"],228.6,254.0,unit=3,
            offsets={"Reference":(8.89,-3.81),"Value":(10.16,0)})
    s.place(c["C3"],261.62,254.0)
    s.text("U4 detector supply: 5 V.\nIts open collector pulls up to 3.3 V only.\nMIDI pins 1/2/3 and shield lugs: isolated.",285.75,231.14,size=1.016)
    s.text("Filters: 3.3k / 3.3k / 22n / 10n.\nNominal f0 = 3.25 kHz, Q = 0.742.\nC10/C11 positive lead faces U3.",285.75,248.92,size=1.016)
    # Move the complete MIDI/power group above the drawing-sheet title block.
    def shift(obj):
        if not isinstance(obj,list):return
        if obj and obj[0] in ("at","xy") and len(obj)>=3:
            obj[2]=round(float(obj[2])-17.78,4)
        else:
            for a in obj:shift(a)
    for item in s.items[midi_start:]:shift(item)


def write_uuid_map(components):
    d={"root_uuid":ROOT_UUID,"child_instance_uuid":CHILD_INSTANCE_UUID,
       "refs":{},"paths":{},"sheet_paths":{},"instance_paths":{},"unit_uuids":{}}
    for c in components:
        r=c["ref"]
        path="/"+ROOT_UUID+("/"+CHILD_INSTANCE_UUID if r in CHILD_REFS else "")
        d["refs"][r]=uid(f"part:{r}:unit:1")
        # PCB/netlist paths omit the root document UUID (KiCad native format).
        d["paths"][r]=("/"+CHILD_INSTANCE_UUID if r in CHILD_REFS else "")+"/"+d["refs"][r]
        d["instance_paths"][r]=path+"/"+d["refs"][r]
        d["sheet_paths"][r]=path
        d["unit_uuids"][r]=[uid(f"part:{r}:unit:{u}") for u in (1,2,3)] if r=="U3" else [d["refs"][r]]
    (ROOT/"design_data"/"schematic_uuids.json").write_text(json.dumps(d,indent=2)+"\n")


def write_library_tables(components):
    sym_libs=sorted({c["symbol"].split(":")[0] for c in components}|{"SpeakJetDuet"})
    fp_libs=sorted({c["footprint"].split(":")[0] for c in components if c.get("footprint")}|{"MountingHole"})
    for kind,libs,suffix,env,fn in (("sym",sym_libs,".kicad_sym","KICAD10_SYMBOL_DIR","sym-lib-table"),
                                    ("fp",fp_libs,".pretty","KICAD10_FOOTPRINT_DIR","fp-lib-table")):
        rows=[f'({kind}_lib_table', '  (version 7)']
        for lib in libs:
            prefix="${KIPRJMOD}" if lib=="SpeakJetDuet" else "${"+env+"}"
            rows.append(f'  (lib (name "{lib}")(type "KiCad")(uri "{prefix}/{lib}{suffix}")(options "")(descr ""))')
        rows.append(")")
        (HW/fn).write_text("\n".join(rows)+"\n")


def main():
    spec=json.loads((ROOT/"design_data"/"circuit_spec.json").read_text())
    comp={c["ref"]:c for c in spec["components"]}
    custom_library()
    write_library_tables(spec["components"])
    write_uuid_map(spec["components"])
    main=Sheet(PROJECT,"GPIO and SpeakJet voice engines",ROOT_UUID,page="1")
    audio=Sheet(CHILD,"Audio filters and MIDI input",ROOT_UUID,page="2",
                path=f"/{ROOT_UUID}/{CHILD_INSTANCE_UUID}")
    layout_main(main,comp)
    layout_audio(audio,comp)
    used={r for r,u in main.parts}|{r for r,u in audio.parts}
    assert used==set(comp), f"Missing components: {set(comp)-used}; unknown: {used-set(comp)}"
    main.save();audio.save()
    print(f"Generated two A3 schematic sheets with {len(comp)} components.")
    if "--export" in sys.argv:
        schematic=str(HW/(PROJECT+".kicad_sch"))
        svgdir=ROOT/"previews"/"schematic_svg"
        commands=[
            ["kicad-cli","sch","export","netlist","--output",str(HW/(PROJECT+".net")),schematic],
            ["kicad-cli","sch","export","pdf","--output",str(HW/(PROJECT+"_schematic.pdf")),schematic],
            ["kicad-cli","sch","export","svg","--output",str(svgdir),schematic],
            ["kicad-cli","sch","erc","--format","json","--exit-code-violations","--output",str(ROOT/"reports"/"erc.json"),schematic],
            ["kicad-cli","sch","erc","--format","report","--exit-code-violations","--output",str(ROOT/"reports"/"erc.rpt"),schematic],
            [sys.executable,str(ROOT/"scripts"/"validate_schematic.py")]]
        for command in commands:
            subprocess.run(command,check=True)
        verbose=svgdir/(PROJECT+"-Audio outputs and MIDI input.svg")
        if verbose.exists():verbose.replace(svgdir/(PROJECT+"_Audio_MIDI.svg"))


if __name__ == "__main__":
    main()
