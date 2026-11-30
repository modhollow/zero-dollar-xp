"""Data layer for the dungeon quest guides: loads the decoded QuestieDB JSON and support tables.

Nothing from the QuestieDB / Questie checkouts is executed: their Lua files are read as text.
"""
import os, re, json, math, collections
from luatext import tokenize, Reader, Scope, Undef

class Data:
    def __init__(self, data_dir, qdb, questie):
        ld = lambda n: {int(k): v for k, v in json.load(open(os.path.join(data_dir, n + ".json"))).items()}
        self.Q, self.N, self.O, self.I = ld("quest"), ld("npc"), ld("object"), ld("item")
        self.E = json.load(open(os.path.join(data_dir, "enums.json")))
        self.ALL_A = self.E["raceKeys"]["ALL_ALLIANCE"]
        self.ALL_H = self.E["raceKeys"]["ALL_HORDE"]
        self.RACES = {v: k for k, v in self.E["raceKeys"].items() if not k.startswith("ALL") and v}
        self.CLASSES = {v: k for k, v in self.E["classKeys"].items() if v and k not in ("ALL_CLASSES",)}
        self.ZONE_NAME_BY_ID = {}
        for k, v in self.E["zoneIDs"].items(): self.ZONE_NAME_BY_ID.setdefault(v, k)
        z = os.path.join(qdb, "support", "Forever", "Zones")
        self.AREA2MAP = self._pairs(os.path.join(z, "areaIdToUiMapId.lua"))
        self.PARENT = self._pairs(os.path.join(z, "subZoneToParentZone.lua"))
        self.MAP2AREA = self._pairs(os.path.join(z, "uiMapIdToAreaId.lua"))
        self._load_xp(os.path.join(qdb, "support", "Forever", "QuestXP"))
        self._load_dungeons(os.path.join(z, "dungeons.lua"))
        self._load_blacklist(os.path.join(questie, "Database", "Corrections", "QuestieQuestBlacklist.lua"))
        self._load_geometry(os.path.join(qdb, "data", "Forever", "conversion.json"))
        self._load_drops(os.path.join(qdb, "support", "Forever", "DropTables", "classicItemDrops.lua"))
        self._zone_names()
        self._fix_places()

    def _fix_places(self):
        """NPCs the database places wrongly (dq_config.NPC_INSIDE): they stand inside the named dungeon."""
        from dq_config import NPC_INSIDE
        for nid, did in NPC_INSIDE.items():
            rec = self.N.get(nid)
            if rec is not None:
                rec["7"] = {str(did): [[-1, -1]]}
                rec["9"] = did

    @staticmethod
    def _pairs(path):
        return {int(a): int(b) for a, b in re.findall(r"\[(\d+)\]\s*=\s*(-?\d+)", open(path, encoding="utf-8").read())}

    def _load_xp(self, d):
        self.XP, self.XP_SRC = {}, {}
        for f in ("xpDB-classic.lua", "xpDB-traces.lua"):      # values recorded on Forever override the Classic table
            for qid, lvl, xp in re.findall(r"\[(\d+)\]\s*=\s*\{(-?\d+),\s*(\d+)\}", open(os.path.join(d, f)).read()):
                qid, lvl, xp = int(qid), int(lvl), int(xp)
                old = self.XP.get(qid)
                # a trace at 50/60/80% of the Classic value was recorded by an over-levelled character: keep Classic
                if old and old[1] > 0 and any(abs(xp / old[1] - r) < 0.035 for r in (0.5, 0.6, 0.8)): continue
                self.XP[qid] = (lvl, xp); self.XP_SRC[qid] = "forever" if "traces" in f else "classic"

    def _load_dungeons(self, path):
        src = open(path, encoding="utf-8").read()
        src = src[:src.index("if Expansions.Current >= Expansions.Wotlk")]
        self.DUNG = {}
        for m in re.finditer(r'^\s*\[(\d+)\]\s*=\s*\{"([^"]+)",\s*(nil|\{[\d,\s]*\}),\s*(\d+),\s*\{(.*?)\}\},?\s*(--.*)?$', src, re.M):
            aid, name, alts, parent, locs = int(m.group(1)), m.group(2), m.group(3), int(m.group(4)), m.group(5)
            alt = [int(x) for x in re.findall(r"\d+", alts)] if alts != "nil" else []
            pts = [tuple(float(x) for x in l.split(",")) for l in re.findall(r"\{([\d.,\s]+)\}", locs)]
            self.DUNG[aid] = dict(id=aid, name=name, alts=alt, parent=parent, locs=[(int(p[0]), p[1], p[2]) for p in pts if len(p) == 3])

    def _load_blacklist(self, path):
        toks = tokenize(open(path, encoding="utf-8").read())
        g = Scope()
        g["QuestieLoader"] = {"ImportModule": lambda _s, n, *a: mods.setdefault(n, {}), "CreateModule": lambda _s, n, *a: mods.setdefault(n, {})}
        mods = {"Expansions": {"Era": 1, "Tbc": 2, "Wotlk": 3, "Cata": 4, "MoP": 5, "Current": 1},   # Forever uses Era content (Questie Modules/Expansions.lua)
                "ContentPhases": {}}
        g["Questie"] = {k: False for k in ("IsSoD", "IsSoM", "IsTBC", "IsMoP", "IsAnniversaryEra", "IsAnniversaryHardcore", "IsChinaRegion",
                                         "IsTitanReforged", "IsEra", "IsClassic", "IsWotlk", "IsCata", "IsHardcore", "IsEraSeasonal", "IsAnniversary")}
        g["Questie"]["IsForever"] = True
        r = Reader(toks, g); r.chunk()
        f = g["__functions__"]["QuestieQuestBlacklist.Load"]
        body = Reader(toks, Scope(f.scope)); body.i = f.start
        body.chunk(stop_at_end=True)                      # stops at the function's `if Questie.IsSoD` block; the local table is in scope
        tbl = body.scope.get("questsToBlacklist")
        assert isinstance(tbl, dict) and len(tbl) > 3000, "blacklist table not read"
        self.BLACKLIST = {k for k, v in tbl.items() if v is True or v == "HIDE_ON_MAP"}
        self.BLACKLIST_UNKNOWN = {k for k, v in tbl.items() if isinstance(v, Undef)}

    def _load_geometry(self, path):
        d = json.load(open(path))
        self.BOUNDS = {}       # uiMapId -> (left, right, top, bottom, continent)
        for t in d["geometry"]["transforms"]:
            b = t["target_bounds"]
            self.BOUNDS[t["ui_map_id"]] = (b["left"], b["right"], b["top"], b["bottom"], t["map_id"])

    def _load_drops(self, path):
        self.DROP, cur = {}, None
        for line in open(path, encoding="utf-8"):
            m = re.match(r"\s*\[(\d+)\]\s*=\s*\{", line)
            if m: cur = self.DROP.setdefault(int(m.group(1)), {}); continue
            m = re.match(r"\s*\[(\d+)\]\s*=\s*([\d.]+)", line)
            if m and cur is not None: cur[int(m.group(1))] = float(m.group(2))

    def _zone_names(self):
        self.AREA_NAME = {}
        for name, aid in self.E["zoneIDs"].items():
            pretty = " ".join(w.capitalize() for w in name.split("_"))
            self.AREA_NAME.setdefault(aid, pretty)
        fix = {1519: "Stormwind City", 1537: "Ironforge", 1657: "Darnassus", 1497: "Undercity", 1637: "Orgrimmar", 1638: "Thunder Bluff",
               33: "Stranglethorn Vale", 8: "Swamp of Sorrows", 36: "Alterac Mountains", 267: "Hillsbrad Foothills", 17: "The Barrens",
               47: "The Hinterlands", 490: "Un'Goro Crater", 85: "Tirisfal Glades", 130: "Silverpine Forest", 28: "Western Plaguelands",
               139: "Eastern Plaguelands", 400: "Thousand Needles", 406: "Stonetalon Mountains", 16591: "Riverglades", 616: "Mount Hyjal",
               16651: "Shen'dralas", 10074: "the Eastern Kingdoms", 10073: "Kalimdor"}
        self.AREA_NAME.update(fix)

    # ------------------------------------------------------------ helpers
    def zone_of(self, area):
        seen = set()
        while area in self.PARENT and self.PARENT[area] != area and area not in seen:
            seen.add(area); area = self.PARENT[area]
        return area
    def area_name(self, area):
        return self.AREA_NAME.get(area) or ("area %d" % area)
    def world(self, area, x, y):
        """(continent, wx, wy) in yards for a zone-percent point, or None when the map has no bounds on record."""
        m = self.AREA2MAP.get(area)
        b = self.BOUNDS.get(m)
        if not b or x is None or x < 0: return None
        left, right, top, bottom, cont = b
        return (cont, left + (right - left) * x / 100.0, top + (bottom - top) * y / 100.0)
    def alliance(self, q):
        r = q.get("6") or 0
        return r == 0 or bool(r & self.ALL_A)
    def race_names(self, q):
        r = q.get("6") or 0
        if r == 0 or (r & self.ALL_A) == self.ALL_A: return []
        return [self.RACES[b] for b in sorted(self.RACES) if r & b and b & self.ALL_A]
    def class_names(self, q):
        c = q.get("7") or 0
        return [self.CLASSES[b] for b in sorted(self.CLASSES) if c & b]

def clean(s):
    if s is None: return ""
    s = str(s).replace("\r", " ").replace("\n", " ").replace("|", "/")
    return re.sub(r"\s+", " ", s).strip()

def pos(lst, i):
    return lst[i] if isinstance(lst, list) and len(lst) > i and lst[i] else None
