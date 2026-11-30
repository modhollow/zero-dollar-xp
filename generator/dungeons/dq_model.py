"""Which quests belong to which dungeon, and what has to be done before each can be accepted."""
import re, collections
from dq_data import clean, pos
from dq_config import PREREQ_ADD, TALK, OBJ_IN_DUNGEON, DROP

# Dungeons a guide is written for (5-player dungeons, level 13-60). Raids and battlegrounds are left out.
# id -> (guide name, level band from Blizzard's dungeon list / Classic, extra area ids that belong to it)
DUNGEONS = collections.OrderedDict([
    (16919, ("The Hall of Thanes", (13, 18), [])),
    (1581, ("The Deadmines", (17, 26), [])),
    (16611, ("Ruins of Lordaeron", (15, 20), [16612, 16614, 16615, 16617])),
    (718, ("Wailing Caverns", (17, 24), [])),
    (209, ("Shadowfang Keep", (22, 30), [])),
    (719, ("Blackfathom Deeps", (24, 32), [])),
    (717, ("The Stockade", (24, 32), [])),
    (16732, ("Excavation Site: Wetlands", (24, 29), [16877, 16878, 16879, 16880])),
    (721, ("Gnomeregan", (29, 38), [])),
    (16544, ("City of Dalaran", (28, 33), [16558, 16559, 16560, 16562])),
    (491, ("Razorfen Kraul", (29, 38), [])),
    (796, ("Scarlet Monastery", (34, 45), [])),
    (16550, ("The Drowned City", (35, 40), [])),
    (722, ("Razorfen Downs", (37, 46), [])),
    (1337, ("Uldaman", (41, 51), [])),
    (16842, ("Krol'dok Stronghold", (40, 45), [])),
    (1176, ("Zul'Farrak", (44, 54), [])),
    (2100, ("Maraudon", (46, 55), [])),
    (16620, ("Alcaz Prison", (48, 53), [])),
    (1477, ("The Temple of Atal'Hakkar", (50, 56), [])),
    (1584, ("Blackrock Depths", (52, 60), [17803])),
    (16554, ("Blackmaw Hold", (55, 60), [])),
    (1583, ("Blackrock Spire", (55, 60), [17804])),
    (2557, ("Dire Maul", (56, 60), [10022, 10023, 10024, 10025, 10026, 10027])),
    (2057, ("Scholomance", (58, 60), [])),
    (2017, ("Stratholme", (58, 60), [10001])),
    (16667, ("The Shaper's Terrace", (58, 60), [16985])),
])
ALIASES = {16919: ["Hall of Thanes"], 1581: ["Deadmines"], 16611: ["Ruins of Lordaeron"], 718: ["Wailing Caverns"], 209: ["Shadowfang Keep"],
           719: ["Blackfathom Deeps"], 717: ["Stockade"], 16732: ["Excavation Site"], 721: ["Gnomeregan"], 16544: ["City of Dalaran"],
           491: ["Razorfen Kraul"], 796: ["Scarlet Monastery"], 16550: ["Drowned City"], 722: ["Razorfen Downs"], 1337: ["Uldaman"],
           16842: ["Krol'dok Stronghold"], 1176: ["Zul'Farrak"], 2100: ["Maraudon"], 16620: ["Alcaz Prison", "Alcaz Island Prison"],
           1477: ["Sunken Temple", "Temple of Atal'Hakkar"], 1584: ["Blackrock Depths"], 16554: ["Blackmaw Hold"], 1583: ["Blackrock Spire"],
           2557: ["Dire Maul"], 2057: ["Scholomance"], 2017: ["Stratholme"], 16667: ["Shaper's Terrace"]}
# quest-sort areas that are the OUTDOOR approach to a dungeon: a quest filed under one counts for the dungeon,
# but a mob or object that spawns there is outdoors, not inside.
OUTDOOR_SORT = {133, 978, 1517, 1417, 1717, 236, 1316, 2279, 2797, 2577}

class Model:
    def __init__(self, D):
        self.D = D
        self.areas, self.inside = {}, {}
        for did, (name, band, extra) in DUNGEONS.items():
            dd = D.DUNG.get(did)
            alts = set(dd["alts"] if dd else []) | set(extra)
            if did == 2557: alts |= {10022, 10023, 10024, 10025, 10026, 10027}
            self.areas[did] = {did} | alts
            self.inside[did] = ({did} | alts) - OUTDOOR_SORT
        self.area2d = {a: d for d, s in self.areas.items() for a in s}
        self.inside2d = {a: d for d, s in self.inside.items() for a in s}
        self._npc_d, self._obj_d, self._item_d, self._qd = {}, {}, {}, {}

    # ---- where does a thing live -------------------------------------------------
    def npc_places(self, nid):
        """(set of dungeons it spawns in, True if it also spawns outdoors)"""
        if nid in self._npc_d: return self._npc_d[nid]
        n = self.D.N.get(nid) or {}
        ds, out = set(), False
        sp = n.get("7") or {}
        for a in sp:
            a = int(a)
            if a in self.inside2d: ds.add(self.inside2d[a])
            else: out = True
        if not sp:
            z = n.get("9")
            if z in self.inside2d: ds.add(self.inside2d[z])
        self._npc_d[nid] = (ds, out)
        return ds, out
    def obj_places(self, oid):
        if oid in self._obj_d: return self._obj_d[oid]
        o = self.D.O.get(oid) or {}
        ds, out = set(), False
        sp = o.get("4") or {}
        for a in sp:
            a = int(a)
            if a in self.inside2d: ds.add(self.inside2d[a])
            else: out = True
        if not sp:
            z = o.get("5")
            if z in self.inside2d: ds.add(self.inside2d[z])
        self._obj_d[oid] = (ds, out)
        return ds, out
    def item_places(self, iid, depth=0):
        if iid in self._item_d: return self._item_d[iid]
        it = self.D.I.get(iid) or {}
        ds, out, any_src = set(), False, False
        for n in it.get("2") or []:
            d2, o2 = self.npc_places(n); ds |= d2; out |= o2; any_src = any_src or bool(d2) or o2
        for o in it.get("3") or []:
            d2, o2 = self.obj_places(o); ds |= d2; out |= o2; any_src = any_src or bool(d2) or o2
        if it.get("14"): out = True                         # sold by a vendor
        if depth < 2:
            for c in it.get("4") or []:                     # found inside a container item
                d2, o2 = self.item_places(c, depth + 1); ds |= d2; out |= o2
        self._item_d[iid] = (ds, out)
        return ds, out

    # ---- objectives --------------------------------------------------------------
    def objectives(self, qid):
        """List of dicts: kind, id(s), name, dungeons (set), outdoors (bool), count text."""
        q = self.D.Q[qid]
        t = q.get("10") or []
        out = []
        for e in pos(t, 0) or []:
            ds, o = self.npc_places(e[0])
            icon = e[2] if len(e) > 2 else None
            npc = self.D.N.get(e[0]) or {}
            out.append(dict(kind="creature", q=qid, ids=[e[0]], name=clean(e[1]) if len(e) > 1 and e[1] else clean(npc.get("1")), ds=ds, out=o,
                            talk=self.talk_target([e[0]], icon), custom=bool(len(e) > 1 and e[1])))
        for e in pos(t, 4) or []:
            ids = e[0] or []
            ds, o = set(), False
            for nid in ids:
                d2, o2 = self.npc_places(nid); ds |= d2; o |= o2
            nm = clean(e[2]) if len(e) > 2 and e[2] else ", ".join(sorted({clean((self.D.N.get(i) or {}).get("1")) for i in ids if self.D.N.get(i)}))
            icon = e[3] if len(e) > 3 else None
            out.append(dict(kind="killcredit", q=qid, ids=ids, name=nm, ds=ds, out=o, custom=bool(len(e) > 2 and e[2]),
                            talk=self.talk_target(ids, icon)))
        for e in pos(t, 1) or []:
            ds, o = self.obj_places(e[0])
            out.append(dict(kind="object", ids=[e[0]], name=clean(e[1]) if len(e) > 1 and e[1] else clean((self.D.O.get(e[0]) or {}).get("1")), ds=ds, out=o))
        for e in pos(t, 2) or []:
            ds, o = self.item_places(e[0])
            out.append(dict(kind="item", ids=[e[0]], name=clean((self.D.I.get(e[0]) or {}).get("1")) or "item %d" % e[0], ds=ds, out=o))
        rep = pos(t, 3)
        if rep: out.append(dict(kind="reputation", ids=[rep[0]], name="reputation", ds=set(), out=True))
        for e in pos(t, 5) or []:
            out.append(dict(kind="spell", ids=[e[0]], name=clean(e[1]) if len(e) > 1 and e[1] else "use an ability", ds=set(), out=True))
        return out

    def talk_target(self, ids, icon=None):
        """An objective NPC that is spoken to, not fought: the objective's own talk icon, an NPC the database marks
        friendly, or a quest giver or taker that is not marked hostile (Cyrus Therepentous, Woodwyrd, Kalaran
        Windblade, Tirion Fordring). dq_config.TALK overrides it per NPC."""
        for nid in ids:
            if nid in TALK: return TALK[nid]
        if icon in (5, 17, 3): return True
        for nid in ids:
            n = self.D.N.get(nid) or {}
            if n.get("13") in ("A", "AH"): return True
            if n.get("13") != "H" and (n.get("10") or n.get("11")): return True
        return False

    def quest_dungeons(self, qid):
        """dungeon id -> reason, for every dungeon this quest needs work in, starts or ends in, or is filed under."""
        if qid in self._qd: return self._qd[qid]
        q = self.D.Q[qid]
        res = {}
        z = q.get("17") or 0
        if z in self.area2d: res[self.area2d[z]] = "filed under the dungeon"
        objs = self.objectives(qid)
        for o in objs:
            if o["ds"] and not o["out"]:
                for d in o["ds"]: res.setdefault(d, "objective only found inside: " + o["name"])
        trig = q.get("9")
        if trig and len(trig) > 1 and trig[1]:
            for a in trig[1]:
                if int(a) in self.inside2d: res.setdefault(self.inside2d[int(a)], "place to reach is inside")
        st, en = q.get("2") or [], q.get("3") or []
        for nid in (pos(st, 0) or []):
            ds, out = self.npc_places(nid)
            if not out:
                for d in ds: res.setdefault(d, "starts inside")
        for oid in (pos(st, 1) or []):
            ds, out = self.obj_places(oid)
            if not out:
                for d in ds: res.setdefault(d, "starts at an object inside")
        for iid in (pos(st, 2) or []):
            ds, out = self.item_places(iid)
            if not out:
                for d in ds: res.setdefault(d, "starts from an item found inside")
        for nid in (pos(en, 0) or []):
            ds, out = self.npc_places(nid)
            if not out:
                for d in ds: res.setdefault(d, "handed in inside")
        for oid in (pos(en, 1) or []):
            ds, out = self.obj_places(oid)
            if not out:
                for d in ds: res.setdefault(d, "handed in at an object inside")
        if qid in OBJ_IN_DUNGEON: res.setdefault(OBJ_IN_DUNGEON[qid], "objective only found inside (dq_config.OBJ_IN_DUNGEON)")
        unknown = [o for o in objs if not o["ds"] and not o["out"]]
        if unknown:
            text = clean(" ".join(q.get("8") or [])).lower()
            for d, names in ALIASES.items():
                if d not in res and any(n.lower() in text for n in names):
                    res[d] = "quest text names the dungeon and %d objective(s) have no location on record" % len(unknown)
        self._qd[qid] = res
        return res

    def city_quest(self, qid, did):
        """A quest filed under the dungeon's area that is far above the dungeon's level and has no inside-only work:
        the area doubles as an open-world place (Dalaran)."""
        q = self.D.Q[qid]
        if (q.get("5") or 0) <= DUNGEONS[did][1][1] + 10: return False
        return not any(did in o["ds"] and not o["out"] for o in self.objectives(qid))

    # ---- eligibility -------------------------------------------------------------
    def hard_reject(self, qid, allow_class=False):
        """Why this quest cannot be done by an Alliance character of any class, or None. Used for prerequisites too.
        allow_class: a class quest is not rejected for being one (its steps carry the class filter)."""
        D, q = self.D, self.D.Q.get(qid)
        if not q or not q.get("1"): return "no data"
        if qid in D.BLACKLIST: return "not in the game (Questie blacklist)"
        if not D.alliance(q): return "Horde only"
        z = q.get("17") or 0
        if z in (-22, -284, -366, -369, -370, -374, -375, -376, -21, -41, -364, -365, -25, -1, -221, -344, -1000, -404, -402, -378):
            return "seasonal or special event"
        if q.get("7") and not allow_class: return "class quest (" + "/".join(c.replace("_", " ").title() for c in D.class_names(q)) + ")"
        if q.get("18") or q.get("31") or q.get("35"): return "needs a profession"
        rep = q.get("19")
        if rep and len(rep) > 1 and ((rep[1] or 0) > 0 or rep[0] == 910): return "needs reputation"
        if q.get("20"): return "needs reputation below a cap"
        if q.get("30"): return "needs a spell"
        return None

    def reject_reason(self, qid, allow_class=False):
        """Why this quest is not one of a guide's own quests, or None. Stricter than hard_reject."""
        r = self.hard_reject(qid, allow_class)
        if r: return r
        D, q = self.D, self.D.Q[qid]
        if qid in DROP: return DROP[qid]
        if (q.get("24") or 0) & 1: return "repeatable"
        # a quest that needs the level cap pays no experience: not a leveling quest ("In Demand" collections)
        if (q.get("4") or 1) >= 60: return "needs level 60, pays no XP at the level cap"
        fl = q.get("23") or 0
        if fl & 4096 or fl & 32768: return "daily/weekly"
        if 8900 <= qid <= 9032 or qid in (97447, 97448, 97449): return "Dungeon Set 2 chain (needs your class's dungeon set)"
        if qid < 91000 and qid not in D.XP: return "no XP on record"
        if qid < 91000 and D.XP.get(qid, (0, 1))[1] == 0: return "pays no XP"
        return None

    # ---- prerequisites -----------------------------------------------------------
    def prereqs(self, qid):
        """(any_of, all_of, parent): quest ids that gate this quest."""
        q = self.D.Q[qid]
        a = list(q.get("13") or [])
        for x in PREREQ_ADD.get(qid, []):          # chains the database does not link (dq_config.PREREQ_ADD)
            if x not in a: a.append(x)
        return a, [abs(x) for x in (q.get("12") or [])], q.get("25")
