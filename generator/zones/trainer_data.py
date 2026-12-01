#!/usr/bin/env python3
"""Write trainers.json: the Alliance class trainers of the database and the few numbers the zone guides need to place
class training on the way (generate.py, "Class trainers and side trips").

usage: trainer_data.py <data-dir> [out, default trainers.json next to this script]

- trainers: every NPC whose subname is "<Class> Trainer" (not beast or pet trainers) that Alliance characters can use
  (faction A or AH) and that has a spawn: [npc id, name, area, x, y], one row per spawn area.
- The rest are constants written below: the time to learn the new ranks, how many levels a character may fall behind
  before the guide asks for a stop, the widths of the capital maps (walks from the flight master inside a city), the
  Darnassus portal, and the class teleports.
- Not checked on Forever: that a trainer outside a capital teaches every rank (as in Classic), the portal walk and the
  teleport levels. The guide steps say so.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "trainers.json")
CLASSES = ("Warrior", "Paladin", "Hunter", "Rogue", "Priest", "Shaman", "Mage", "Warlock", "Druid")

npc = json.load(open(os.path.join(DB, "npc.json"), encoding="utf-8"))
rows = {c: [] for c in CLASSES}
for nid in sorted(npc, key=int):
    n = npc[nid]
    sub = n.get("14") or ""
    if n.get("13") not in ("A", "AH") or not sub.endswith(" Trainer") or "Beast" in sub or "Pet" in sub: continue
    c = sub[:-len(" Trainer")]
    if c not in rows: continue
    sp = n.get("7") or {}
    if isinstance(sp, list): sp = {str(i + 1): v for i, v in enumerate(sp) if v}
    for a in sorted(sp, key=int):
        pts = [p for p in sp[a] if len(p) >= 2 and p[0] is not None]
        if pts: rows[c].append([int(nid), n.get("1"), int(a), round(pts[0][0], 2), round(pts[0][1], 2)])

out = {
    "_about": "Made by trainer_data.py. trainers: class -> [npc, name, area, x, y]. The other keys are the numbers the guides "
              "use to place class training on the way between and inside guides.",
    "train_sec": 30,
    "_train_sec": "talking to the trainer and learning the new ranks",
    "max_levels_behind": 4,
    "_max_levels_behind": "a stop is placed so that the character is never more than this many levels past the last training, "
                          "where the route offers one (new ranks come every 2 levels)",
    "city_width": {"1519": 1700, "1537": 790.6, "1657": 1058.3},
    "_city_width": "map widths of Stormwind, Ironforge and Darnassus in yards (height 2/3 of the width), for the walk from "
                   "the flight master or the portal to a trainer or a quest giver",
    "portals": {"1657": {"via": "Rut'theran Village, Teldrassil", "sec": 70,
                         "why": "Darnassus has no flight master: from Rut'theran's, the portal up into the city and the walk to its trainers"}},
    "teleports": {
        "Mage": {"level": 20, "to": ["Stormwind, Elwynn", "Ironforge, Dun Morogh"], "cast_sec": 10,
                 "spell": "Teleport: Stormwind or Teleport: Ironforge", "needs": "a Rune of Teleportation"},
        "Druid": {"level": 10, "to": ["Nighthaven, Moonglade"], "cast_sec": 10, "spell": "Teleport: Moonglade", "needs": ""},
    },
    "_teleports": "class teleports as in Classic (not checked on Forever); 'to' names the flight point the character arrives at",
    "trainers": rows,
}
# one trainer per line, so a change in the data reads as a one-line difference
head = json.dumps({k: v for k, v in out.items() if k != "trainers"}, indent=1, ensure_ascii=False)
text = head[:head.rindex("}")].rstrip() + ',\n "trainers": {\n' + ",\n".join(
    f'  "{c}": [\n' + ",\n".join("   " + json.dumps(r, ensure_ascii=False) for r in rows[c]) + "\n  ]" for c in CLASSES) + "\n }\n}\n"
assert json.loads(text) == out
with open(OUT, "w", encoding="utf-8", newline="\n") as f: f.write(text)
print(OUT, {c: len(v) for c, v in rows.items()})
