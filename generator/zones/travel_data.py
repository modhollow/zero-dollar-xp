#!/usr/bin/env python3
"""Write travel.json: where each zone map lies in world coordinates and where the Alliance flight points are, for the
chain planner's travel times between guides (generate.py, "Travel between guides").

usage: travel_data.py <data-dir> <questiedb-dir> <rxpguides-dir> [out, default travel.json next to this script]

- World placement of a zone map: the Spirit Healer records of the decoded database (map positions per area) matched to
  the addon's SpiritHealerWorld table (world positions), with the zone widths of generate.py (height = 2/3 of the
  width, as generate.py assumes). A zone whose healers do not all land on a graveyard of the table takes the pairing
  that lands most of them, then the one whose graveyard carries the zone's name; three zones with one graveyard in the
  table and several healers are pinned to the healer that stands at it (checked: the zone's flight point then lies
  within 30-170 yards of its Classic world position).
- Flight points: every Alliance flight master in the database, matched to the addon's flight point names by zone
  (config "flight" names the place where a zone has two).
- Stormwind and Ironforge have no healer inside the city map: their gryphon masters' Classic world positions are used,
  and a point in either city counts as its flight master.
- Riverglades and Mount Hyjal have no healer: they keep their own map only and are reached through their gateways.
The boats, gateways, the flight points known at the start and the three costs are written as constants below.
"""
import json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB, QDB, RXP = sys.argv[1:4]
OUT = sys.argv[4] if len(sys.argv) > 4 else os.path.join(HERE, "travel.json")

src = open(os.path.join(HERE, "generate.py"), encoding="utf-8").read()
WIDTH = {int(a): float(b) for a, b in re.findall(r"(\d+): (\d+)", re.search(r"WIDTH = \{(.*?)\}", src, re.S).group(1))}
cfg = json.load(open(os.path.join(HERE, "kalimdor_all.json"), encoding="utf-8"))
WIDTH.update({int(k): float(v) for k, v in cfg.get("width", {}).items()})
ZONES = {int(a): n for a, n in re.findall(r'(\d+): "([^"]+)"', re.search(r"^ZONES = \{(.*?)\n\}", src, re.S | re.M).group(1))}
EK_AREAS = set(ZONES) | {1519, 1537, 1497}
ZONES.update({int(a): n for a, n in cfg["zones"].items()})
KAL_AREAS = {int(a) for a in cfg["zones"]} | {int(x) for v in cfg.get("groups", {}).values() for x in v} | {1637, 1638, 1657, 493}
NAMES = dict(ZONES); NAMES.update({1519: "Stormwind", 1537: "Ironforge", 1657: "Darnassus", 493: "Moonglade"})
def cont_of_area(a): return 1 if a in KAL_AREAS else 0

NPC = json.load(open(os.path.join(DB, "npc.json"), encoding="utf-8"))

# ---- world placement of each map ----
sh = open(os.path.join(RXP, "DB", "forever", "SpiritHealerDB.lua"), encoding="utf-8").read()
GRAVES = {}
for blk in re.finditer(r"\[(\d)\]\s*=\s*\{(.*?)\n\s*\},", sh, re.S):
    GRAVES[int(blk.group(1))] = [(float(m.group(1)), float(m.group(2)), m.group(3).strip())
                                 for m in re.finditer(r'wx = (-?[\d.]+), wy = (-?[\d.]+), name = "([^"]*)"', blk.group(2))]
heal = {}
for i, n in NPC.items():
    if n.get("1") == "Spirit Healer":
        for a, pts in (n.get("7") or {}).items():
            heal.setdefault(int(a), []).extend(tuple(p[:2]) for p in pts if p and p[0] is not None)
def to_world(a, x, y, off):
    W = WIDTH.get(a, 3500.0); H = W * 2 / 3
    return off[0] - y * H / 100.0, off[1] - x * W / 100.0
PIN = {440: (53.9, 28.8), 406: (57.53, 61.34), 490: (80.33, 50.28)}     # Tanaris, Stonetalon Mountains, Un'Goro Crater
WORLD = {}
for a in sorted(heal):
    if a not in NAMES or a not in WIDTH: continue
    W = WIDTH[a]; H = W * 2 / 3
    graves = GRAVES.get(cont_of_area(a), [])
    zn = NAMES[a].split(" and ")[0]
    best = None
    for (x, y) in ([PIN[a]] if a in PIN else heal[a]):
        for (wx, wy, nm) in graves:
            off = (wx + y * H / 100.0, wy + x * W / 100.0)
            hits = sum(1 for (x2, y2) in heal[a] if any(math.hypot(to_world(a, x2, y2, off)[0] - g[0], to_world(a, x2, y2, off)[1] - g[1]) < 40 for g in graves))
            key = (hits, 1 if nm.startswith(zn[:8]) else 0)
            if best is None or key > best[0]: best = (key, off)
    if best and best[0][1]: WORLD[a] = [round(best[1][0], 1), round(best[1][1], 1), cont_of_area(a)]
CITY = {"Stormwind, Elwynn": (1519, -8835.8, 490.1), "Ironforge, Dun Morogh": (1537, -4821.1, -1152.4)}
for nm, (a, wx, wy) in CITY.items(): WORLD.setdefault(a, None)

# ---- flight points ----
fd = open(os.path.join(RXP, "DB", "forever", "flightData.lua"), encoding="utf-8").read()
ia, ih = fd.index('["Alliance"]'), fd.index('["Horde"]')
sec = fd[ia:] if ia > ih else fd[ia:ih]
FPN = [m.group(1) for m in re.finditer(r'\["name"\]\s*=\s*"([^"]+)"', sec)]
FLIGHT_WORDS = ("Gryphon Master", "Hippogryph Master", "Flight Master", "Flight Mistress")
hint = cfg.get("flight", {})
FP = {}
for i in sorted(NPC, key=int):
    n = NPC[i]; sub = n.get("14") or ""
    if n.get("13") not in ("A", "AH") or not any(w in sub for w in FLIGHT_WORDS) or "DEBUG" in (n.get("1") or "") or "Thunder Bluff" in sub: continue
    for a, pts in sorted((n.get("7") or {}).items()):
        a = int(a); zn = NAMES.get(a, "")
        for p in pts:
            if not p or p[0] is None: continue
            c = [f for f in FPN if (hint.get(n["1"]) and f.partition(", ")[0] == hint[n["1"]]) or
                 (not hint.get(n["1"]) and f.partition(", ")[2] and (zn.startswith(f.partition(", ")[2]) or f.partition(", ")[2].startswith(zn) or f.partition(", ")[0] == zn))]
            if len(c) == 1 and c[0] not in FP and c[0] not in CITY: FP[c[0]] = [a, round(p[0], 2), round(p[1], 2)]
for nm, (a, wx, wy) in CITY.items(): FP[nm] = [a, None, None, wx, wy]

out = {
    "_about": "Made by travel_data.py. world: area -> [X0, Y0, continent 0 Eastern Kingdoms / 1 Kalimdor], a map point (x, y) "
              "lies at world (X0 - y * height / 100, Y0 - x * width / 100). flight_points: name -> [area, x, y] (cities: "
              "[area, null, null, world x, world y]).",
    "ride_detour": 1.3,          # a straight line between two points, times this, is the way by road
    "flight_extra_sec": 45,      # talking to the flight master, take-off and landing
    "boat_min": 6.5,             # waiting for a boat (half its round) and the crossing
    "boats": [["Menethil Harbor, Wetlands", "Auberdine, Darkshore"], ["Menethil Harbor, Wetlands", "Theramore, Dustwallow Marsh"],
              ["Booty Bay, Stranglethorn", "Ratchet, The Barrens"], ["Rut'theran Village, Teldrassil", "Auberdine, Darkshore"]],
    "gateways": [{"from": "Lakeshire, Redridge", "to": "Farhold Keep, Riverglades", "yards": 1500,
                  "why": "Riverglades has no world placement; its flight master links only to Lakeshire, so the zone is entered from Redridge"},
                 {"from": "Everlook, Winterspring", "to": "Tainted Foothills, Mount Hyjal", "sec": 90,
                  "why": "the only way into Mount Hyjal in the data; whether a first visit is offered it is not confirmed"}],
    "known_at_start": {"Dun Morogh": ["Stormwind, Elwynn", "Ironforge, Dun Morogh", "Menethil Harbor, Wetlands"],
                       "Elwynn Forest": ["Stormwind, Elwynn", "Ironforge, Dun Morogh", "Menethil Harbor, Wetlands"],
                       "Zephras Isle": ["Stormwind, Elwynn", "Ironforge, Dun Morogh", "Menethil Harbor, Wetlands"],
                       "Teldrassil": ["Rut'theran Village, Teldrassil"]},
    "world": {str(a): v for a, v in sorted(WORLD.items()) if v},
    "flight_points": dict(sorted(FP.items())),
}
json.dump(out, open(OUT, "w", encoding="utf-8", newline="\n"), indent=1, ensure_ascii=False)
print(f"{OUT}: {len(out['world'])} maps placed, {len(FP)} flight points ({len([f for f in FPN if f not in FP])} not found: "
      f"{', '.join(f for f in FPN if f not in FP)})")
