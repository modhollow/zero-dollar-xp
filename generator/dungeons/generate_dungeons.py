"""Generate RXPGuides dungeon quest guides (Alliance) for WoW Forever from decoded QuestieDB data.

usage: generate_dungeons.py <data_dir> <questiedb_checkout> <questie_checkout> <out_dir>

One guide per dungeon: every Alliance quest done inside it, every quest that has to be done first, the run
itself, the hand-ins and whatever follows from them. Nothing in a guide skips itself: a step is finished
by doing it or by the player ticking it. Where the character cannot do something (level, another dungeon
first, no data), the step says so.

Inputs are read-only data; nothing from them is executed.
"""
import sys, os, re, json, math, collections, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dq_data import Data, clean, pos
from dq_model import Model, DUNGEONS
from dq_verdicts import Verdicts
from dq_who import Who, VALID
import dq_config as CFG

DATA, QDB, QUESTIE, OUT = sys.argv[1:5]
D = Data(DATA, QDB, QUESTIE)
M = Model(D)
V = Verdicts(D)       # NPC verdicts (confirm_data): who talks to an Alliance character, and on what condition
W = Who(D, M.prereqs)  # race x class: the addon's "<<" filter for race- and class-limited quests
GROUP = "Zero Dollar XP Dungeon Quests (A)"
CONT = {0: "Eastern Kingdoms", 1: "Kalimdor"}
# zones with no world bounds on record: which continent they sit on, for travel ordering only
ZONE_CONT = {16591: 0, 616: 1, 16651: 1}
# a stop the database places on a continent map: (area, x, y, radius) -> (name, zone point used for travel ordering)
CONTINENT_SPOTS = [((10074, 49.1, 64.1, 6.0), ("Blackrock Mountain", (51, 34.8, 85.3)))]
def continent_spot(area, x, y):
    for (a, cx, cy, r), v in CONTINENT_SPOTS:
        if a == area and x is not None and abs(x - cx) <= r and abs(y - cy) <= r: return v
    return None
RANK = {1: "elite", 2: "rare elite", 3: "boss", 4: "rare"}

def lua_safe(s):
    """Text that cannot break the guide parser: no comment marker, no filter marker, no long-bracket end."""
    s = clean(s)
    s = s.replace("--", "-").replace("<<", "<").replace(">>", ">").replace("]]", "] ]").replace("[[", "[ [")
    return s
def qname(q): return lua_safe(D.Q[q].get("1"))
def dname(e): return DUNGEONS[e][0] if e in DUNGEONS else (D.DUNG.get(e) or {}).get("name", "another dungeon")
def the(name): return name if name.startswith("The ") else "the " + name if name.split()[0] in ("City", "Ruins", "Temple") else name
def fmt_xp(n): return "{:,}".format(n)

# Things the data cannot say, from how the quest works in Classic. Not checked on Forever.
NOTES = CFG.NOTES

# =============================================================== places
class Loc:
    """Where something is. cls: world (zone coordinates), inside (dungeon id in .dungeon), none (no location on record)."""
    def __init__(self, cls, kind="npc", ident=None, name="", area=None, x=None, y=None, dungeon=None, pins=None, note=""):
        self.cls, self.kind, self.id, self.name = cls, kind, ident, name
        self.area, self.x, self.y, self.dungeon, self.pins, self.note = area, x, y, dungeon, pins or [], note
    def key(self): return (self.cls, self.kind, self.id, self.area, self.dungeon)
    def wpos(self):
        if self.cls != "world": return None
        sp = continent_spot(self.area, self.x, self.y)
        if sp: return D.world(*sp[1])
        return D.world(self.area, self.x, self.y)
    def zone(self):
        return D.zone_of(self.area) if self.area else None
    def zone_name(self):
        sp = continent_spot(self.area, self.x, self.y) if self.cls == "world" else None
        return sp[0] if sp else D.area_name(self.zone())

def good_pts(pts):
    return [p for p in (pts or []) if p and len(p) >= 2 and p[0] is not None and p[0] >= 0 and p[1] is not None and p[1] >= 0]

def spawn_loc(kind, ident, rec, spawn_field, zone_field):
    """Best place for an NPC or object: an open-world spawn if it has one, else the dungeon it is inside."""
    name = lua_safe(rec.get("1"))
    world, inside = [], set()
    for a, pts in (rec.get(spawn_field) or {}).items():
        a = int(a)
        if a in M.inside2d: inside.add(M.inside2d[a]); continue
        g = good_pts(pts)
        if g and D.AREA2MAP.get(a): world.append((a, g))
        elif a in M.area2d and not g: inside.add(M.area2d[a])
    if world:
        a, g = max(world, key=lambda t: len(t[1]))
        return Loc("world", kind, ident, name, area=a, x=g[0][0], y=g[0][1], pins=[(a, p[0], p[1]) for p in g])
    if inside: return Loc("inside", kind, ident, name, dungeon=sorted(inside)[0])
    z = rec.get(zone_field)
    if z in M.inside2d: return Loc("inside", kind, ident, name, dungeon=M.inside2d[z])
    return Loc("none", kind, ident, name, area=z if z else None)

def npc_loc(nid):
    n = D.N.get(nid)
    if not n: return Loc("none", "npc", nid, "NPC %d" % nid)
    return spawn_loc("npc", nid, n, "7", "9")
def obj_loc(oid):
    o = D.O.get(oid)
    if not o: return Loc("none", "object", oid, "object %d" % oid)
    return spawn_loc("object", oid, o, "4", "5")

def drop_sources(iid, limit=4):
    """Names of what drops or holds an item, best first: [(kind, id, name, rate or None)]"""
    it = D.I.get(iid) or {}
    rates = D.DROP.get(iid, {})
    out, givers = [], []
    for n in it.get("2") or []:
        if n in CFG.DROP_EXCLUDE.get(iid, ()): continue
        rec = D.N.get(n)
        # "AH" in the data marks many neutral and scripted mobs (grubs, Sergeant Bly, Pusillin): they do drop the item
        if rec and rec.get("1") and rec.get("13") != "A":
            out.append(("npc", n, re.sub(r" Shapeshift$", "", lua_safe(rec["1"])), rates.get(n)))
        elif rec and rec.get("1"):
            givers.append(("giver", n, lua_safe(rec["1"]), None))   # a friendly NPC hands it over (Bailor Stonehand)
    placed = [t for t in out if D.N[t[1]].get("7")]
    if placed: out = placed                                 # a source with no spawn on record is named only when nothing else is
    out.sort(key=lambda t: (-(t[3] or 0), -((D.N[t[1]].get("6") or 0) == 3), t[2]))
    if not out: out = givers                                # nobody drops it: the friendly NPCs who give it are the source
    for o in it.get("3") or []:
        rec = D.O.get(o)
        if rec and rec.get("1"): out.append(("object", o, lua_safe(rec["1"]), None))
    seen, uniq = set(), []
    for t in out:
        if t[2] not in seen: seen.add(t[2]); uniq.append(t)
    return uniq[:limit], len(uniq)

SRC_COLOR = {"npc": "|cRXP_ENEMY_%s|r", "giver": "|cRXP_FRIENDLY_%s|r", "object": "|cRXP_PICK_%s|r"}

def item_loc(iid):
    """Where a quest-starting item is found."""
    it = D.I.get(iid) or {}
    name = lua_safe(it.get("1")) or "item %d" % iid
    ds, out = M.item_places(iid)
    if ds and not out: return Loc("inside", "item", iid, name, dungeon=sorted(ds)[0])
    pins, area_count = [], collections.Counter()
    for kind, sid, _n, _r in drop_sources(iid, 6)[0]:
        l = npc_loc(sid) if kind in ("npc", "giver") else obj_loc(sid)
        if l.cls == "world":
            for p in l.pins: area_count[p[0]] += 1; pins.append(p)
    if pins:
        a = area_count.most_common(1)[0][0]
        pp = [p for p in pins if p[0] == a]
        return Loc("world", "item", iid, name, area=a, x=pp[0][1], y=pp[0][2], pins=pp)
    if ds: return Loc("inside", "item", iid, name, dungeon=sorted(ds)[0])
    return Loc("none", "item", iid, name)

def friendly(nid):
    n = D.N.get(nid) or {}
    return n.get("13") != "H"

def best_loc(locs, did):
    """Prefer an open-world place, then inside this dungeon, then inside another, then unknown."""
    order = {"world": 0, "inside": 1, "none": 3}
    def rank(l):
        r = order[l.cls]
        if l.cls == "inside" and l.dungeon != did: r = 2
        return r
    return min(locs, key=rank) if locs else None

def start_loc(qid, did):
    st = D.Q[qid].get("2") or []
    if CFG.START_INSIDE.get(qid) == did and pos(st, 2):
        i_ = pos(st, 2)[0]
        return Loc("inside", "item", i_, lua_safe((D.I.get(i_) or {}).get("1")) or "item %d" % i_, dungeon=did)
    locs = [npc_loc(n) for n in (pos(st, 0) or []) if friendly(n)] + [obj_loc(o) for o in (pos(st, 1) or [])] + \
           [item_loc(i) for i in (pos(st, 2) or [])]
    return best_loc(locs, did)
def end_loc(qid, did):
    en = D.Q[qid].get("3") or []
    locs = [npc_loc(n) for n in (pos(en, 0) or []) if friendly(n)] + [obj_loc(o) for o in (pos(en, 1) or [])]
    return best_loc(locs, did)

def cluster_pins(pins, limit=5):
    """Reduce spawn points in one zone to a few pins: densest 8x8 cells first."""
    if not pins: return []
    area = collections.Counter(p[0] for p in pins).most_common(1)[0][0]
    cells = collections.defaultdict(list)
    for a, x, y in pins:
        if a == area: cells[(int(x // 8), int(y // 8))].append((x, y))
    best = sorted(cells.values(), key=len, reverse=True)[:limit]
    return [(area, round(sum(p[0] for p in c) / len(c), 1), round(sum(p[1] for p in c) / len(c), 1)) for c in best]

# =============================================================== objectives
def near_entrance_pin(pin, did, yards=900.0):
    w = D.world(*pin)
    for (a, x, y) in (D.DUNG.get(did) or {}).get("locs") or []:
        e = D.world(a, x, y)
        if w and e and dist(w, e) <= yards: return True
    return False

def dungeon_in_text(text_l, name):
    """The dungeon a quest text names right after an objective's name ("... a Mark of Xavius from Varrox Bleakhoof in
    Blackmaw Hold, and ..."), or None."""
    from dq_model import ALIASES
    i = text_l.find((name or "").lower())
    if i < 0 or not name: return None
    best = None
    for d_, names in ALIASES.items():
        for n_ in names:
            j = text_l.find(n_.lower(), i)
            if j >= 0 and (best is None or j < best[0]): best = (j, d_)
    if best and best[0] - i <= 90: return best[1]
    return None

def objective_parts(qid, did, core):
    """Split a quest's objectives by where the work is.
    -> list of parts: dict(where='inside'|'world'|'none', dungeon, objs=[...], pins, idxs)"""
    q = D.Q[qid]
    objs = M.objectives(qid)
    kinds = {o["kind"] for o in objs}
    order_known = len(kinds) <= 1                    # with one kind of objective the game keeps the database order
    text_l = clean(" ".join(q.get("8") or [])).lower()
    home = M.area2d.get(q.get("17") or 0)             # the dungeon this quest is filed under, if any
    st_ = start_loc(qid, did)
    started_inside = bool(st_ and st_.cls == "inside" and st_.dungeon == did)
    parts = collections.OrderedDict()
    for idx, o in enumerate(objs, 1):
        o = dict(o, idx=idx)
        pins, src_names, vendor = [], [], None
        if o["kind"] in ("creature", "killcredit"):
            for nid in o["ids"]:
                l = npc_loc(nid)
                if l.cls == "world": pins += l.pins
            ranks = [(D.N.get(n) or {}).get("6") or 0 for n in o["ids"]]
            o["rank"] = RANK.get(max(ranks) if ranks else 0)
        elif o["kind"] == "object":
            for oid in o["ids"]:
                l = obj_loc(oid)
                if l.cls == "world": pins += l.pins
        elif o["kind"] == "item":
            srcs, total = drop_sources(o["ids"][0], 4)
            o["srcs"], o["src_total"] = srcs, total
            for kind, sid, _n, _r in srcs:
                l = npc_loc(sid) if kind in ("npc", "giver") else obj_loc(sid)
                if l.cls == "world": pins += l.pins
            it = D.I.get(o["ids"][0]) or {}
            for v in (it.get("14") or [])[:6]:
                l = npc_loc(v)
                if l.cls == "world" and friendly(v): vendor = l; break
            o["vendor"] = vendor
            npc_srcs = [t_ for t_ in srcs if t_[0] in ("npc", "giver")]
            cls_ = it.get("12")
            n_vend = len(it.get("14") or [])
            generic = cls_ == 7 and (not npc_srcs or total > 8 or any(t_[0] == "object" for t_ in srcs))   # herbs, bars, cloth, leather
            if (generic or (cls_ in (0, 5) and not srcs) or (cls_ in (0, 5, 7) and n_vend >= 3)) and not (o["ds"] and not o["out"]):
                o["bring"] = True; pins = []                 # a trade item: bought, crafted, gathered or from the auction house
                o["count"] = CFG.COUNT.get(qid, {}).get(o["ids"][0]) or count_in_text(qid, o["name"])
            elif vendor and not pins: pins = [(vendor.area, vendor.x, vendor.y)]
        o["pins"] = cluster_pins(pins)
        if started_inside and o["pins"] and not o["ds"] and near_entrance_pin(o["pins"][0], did):
            o["ds"], o["pins"] = {did}, []                 # the quest starts inside and this spot is the dungeon's own: inside
        if not o["ds"] and not o["pins"] and o["kind"] in ("creature", "killcredit", "object", "item") and not o.get("bring"):
            named = dungeon_in_text(text_l, o["name"])
            if named: o["ds"], o["guess"] = {named}, "text"
            elif home and home != did: o["ds"], o["guess"] = {home}, "filed"
        if o["ds"] and (not o["out"] or did in o["ds"]):
            dd = did if did in o["ds"] else sorted(o["ds"])[0]
            key = ("inside", dd)
        elif o["pins"]:
            # objectives of one quest that sit together are one step
            key = None
            p0 = D.world(*o["pins"][0])
            for k2, lst in parts.items():
                if k2[0] != "world": continue
                q0 = D.world(*lst[0]["pins"][0])
                same_zone = lst[0]["pins"][0][0] == o["pins"][0][0]
                if (p0 and q0 and p0[0] == q0[0] and math.hypot(p0[1] - q0[1], p0[2] - q0[2]) <= 600.0) or \
                   (not (p0 and q0) and same_zone and math.hypot(lst[0]["pins"][0][1] - o["pins"][0][1], lst[0]["pins"][0][2] - o["pins"][0][2]) <= 12.0):
                    key = k2; break
            if key is None: key = ("world", o["pins"][0][0], idx)
        elif o["kind"] in ("reputation", "spell") or o.get("bring"): key = ("none", idx)
        elif core: key = ("inside", did)              # filed under this dungeon and the data has no location: presumed inside
        else: key = ("none", idx)
        parts.setdefault(key, []).append(o)
    trig = q.get("9")
    if trig and len(trig) > 1:
        areas = [int(a) for a in (trig[1] or {})]
        idx = len(objs) + 1
        o = dict(kind="event", ids=[], name=lua_safe(trig[0]) or "reach the place", idx=idx, pins=[], ds=set(), out=False)
        ins = [M.inside2d[a] for a in areas if a in M.inside2d]
        if ins: parts.setdefault(("inside", did if did in ins else ins[0]), []).append(o)
        else:
            pts = [(a, p[0], p[1]) for a in areas for p in good_pts(trig[1][str(a)])]
            o["pins"] = cluster_pins(pts)
            if o["pins"] and started_inside and near_entrance_pin(o["pins"][0], did):
                o["pins"] = []; parts.setdefault(("inside", did), []).append(o)
            elif o["pins"]: parts.setdefault(("world", o["pins"][0][0], idx), []).append(o)
            elif core: parts.setdefault(("inside", did), []).append(o)
            else: parts.setdefault(("none", idx), []).append(o)
        objs = objs + [o]
    if not objs and qid in CFG.OBJ_IN_DUNGEON:
        # no objectives on record, but the quest text says the work is inside a dungeon (dq_config.OBJ_IN_DUNGEON)
        e_ = CFG.OBJ_IN_DUNGEON[qid]
        o = dict(kind="unknown", ids=[], name="", idx=1, pins=[], ds={e_}, out=False)
        parts.setdefault(("inside", e_), []).append(o)
        objs = [o]
    if not objs and qid >= 91000 and WORK.search(clean(" ".join(q.get("8") or []))):
        o = dict(kind="unknown", ids=[], name="", idx=1, pins=[], ds=set(), out=False)
        parts.setdefault(("inside", did) if core else ("none", 1), []).append(o)
        objs = [o]
    if qid in CFG.INSIDE_FIRST:
        # part of the work is inside although the database places it all outside (dq_config.INSIDE_FIRST)
        o = dict(kind="note", ids=[], name=CFG.INSIDE_FIRST[qid], idx=None, pins=[], ds={did}, out=False, synthetic=True)
        parts.setdefault(("inside", did), []).append(o)
    res = []
    for key, lst in parts.items():
        res.append(dict(where=key[0], dungeon=key[1] if key[0] == "inside" else None, objs=lst, total=len(objs), order_known=order_known))
    return res, len(objs)

INTERNAL = re.compile(r"\[DNT\]|kill credit|credit|bunny|invisible|\btrigger\b|\(DND\)|quest ?credit", re.I)
def internal(name): return bool(INTERNAL.search(name or ""))

def count_in_text(q, name):
    """How many of an item the quest text asks for, if it says."""
    text = clean(" ".join(D.Q[q].get("8") or []))
    words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "twelve": 12, "fifteen": 15, "twenty": 20}
    base = re.escape(name.rstrip("s"))
    m = re.search(r"(\d+|%s)\s+(?:[A-Z][\w']*\s+){0,2}?%s" % ("|".join(words), base), text, re.I)
    if not m: return None
    v = m.group(1).lower()
    return int(v) if v.isdigit() else words.get(v)

WORK = re.compile(r"\b(slay|kill|collect|rescue|acquire|recover|obtain|defeat|destroy|gather|use the|eavesdrop|fill out|retrieve|capture|free the|escort|plant|learn what|investigate|examine|search the)\b", re.I)

def describe(o, inside=False):
    """One instruction line for an objective. Inside a dungeon everything is elite, so only bosses and rares are marked."""
    k = o["kind"]
    if k == "note": return "|cRXP_WARN_%s|r" % lua_safe(o["name"])
    if (o.get("q"), o.get("idx")) in CFG.OBJ_LINE: return CFG.OBJ_LINE[(o["q"], o["idx"])]
    if k in ("creature", "killcredit") and o.get("talk"):
        if o.get("custom") or internal(o["name"]): return lua_safe(o["name"]) if o.get("custom") and not internal(o["name"]) else None
        # an NPC that needs a standing or a condition, or is not confirmed to talk to an Alliance character: say so
        r = next((V.rule(n) for n in o["ids"] if V.rule(n)), None)
        if r: return "Speak with |cRXP_WARN_%s|r |cRXP_WARN_(%s %s)|r" % (lua_safe(o["name"]), lua_safe(r["name"]), lua_safe(r["short"]))
        return "Speak with |cRXP_FRIENDLY_%s|r" % lua_safe(o["name"])
    if k in ("creature", "killcredit"):
        if internal(o["name"]): return None                 # an internal marker, not a mob: the quest text says what to do
        if o.get("custom"): return lua_safe(o["name"])       # the game's own wording for this objective ("Vines healed")
        tag = " (%s)" % o["rank"] if o.get("rank") and not (inside and o["rank"] == "elite") else ""
        return "Kill |cRXP_ENEMY_%s|r%s" % (lua_safe(o["name"]), tag)
    if k == "object": return "Use |cRXP_PICK_%s|r" % lua_safe(o["name"])
    if k == "event": return "|cRXP_WARN_Event:|r " + lua_safe(o["name"])
    if k == "unknown": return "|cRXP_WARN_Objectives not on record: see your quest log|r"
    if k == "reputation": return "Reach the reputation the quest asks for"
    if k == "spell": return lua_safe(o["name"])
    item = "{icon:%d}[|cRXP_LOOT_%s|r]" % (o["ids"][0], lua_safe(o["name"]))
    if o.get("shared"):
        item += (" |cRXP_WARN_(%s needs these too and each hand-in takes its own. Quest drops normally stop at the count shown, so expect to "
                 "come back for the second quest after the first hand-in)|r" % " and ".join(o["shared"][:2]))
    if o.get("srcs"):
        names = []
        for kind, sid, nm, rate in o["srcs"][:3]:
            if kind == "npc":
                r = RANK.get((D.N.get(sid) or {}).get("6") or 0)
                names.append("|cRXP_ENEMY_%s|r%s" % (nm, " (%s)" % r if r in ("boss", "rare", "rare elite") else ""))
            elif kind == "giver": names.append("|cRXP_FRIENDLY_%s|r (talk to them)" % nm)
            else: names.append("|cRXP_PICK_%s|r" % nm)
        more = " and %d more" % (o["src_total"] - 3) if o.get("src_total", 0) > 3 else ""
        return "Get %s from %s%s" % (item, ", ".join(names), more)
    if o.get("vendor"): return "Buy %s from |cRXP_FRIENDLY_%s|r" % (item, o["vendor"].name)
    if o.get("bring"):
        n_ = "%dx " % o["count"] if o.get("count") else ""
        return "Bring %s%s |cRXP_WARN_(not a drop: craft it, buy it or use the auction house)|r" % (n_, item)
    if o["ids"][0] in CFG.ITEM_SOURCE: return "Get %s: |cRXP_WARN_%s|r" % (item, lua_safe(CFG.ITEM_SOURCE[o["ids"][0]]))
    return "Get %s |cRXP_WARN_(the database does not say where it comes from)|r" % item

# =============================================================== guide model
class Act:
    def __init__(self, kind, q, loc, part=None, tag=""):
        self.kind, self.q, self.loc, self.part, self.tag = kind, q, loc, part, tag
        self.deps = set()
        self.key = (kind, q, tag)
        self.optional = False
    def __repr__(self): return "<%s %s %s %s>" % (self.kind, self.q, self.loc.cls, self.tag)

def choose_pre(opts, have, did):
    """The options of a preQuestSingle list, best first: one already in the guide, then one every character can take,
    then one that is not itself inside another dungeon, then the lowest id."""
    ok = [o for o in opts if o in D.Q and not M.hard_reject(o, True) and W.tag(o) is not None]
    had = [o for o in ok if o in have]
    rest = sorted((o for o in ok if o not in have), key=lambda o: (W.tag(o) != "", bool(set(M.quest_dungeons(o)) - {did}), o))
    return had + rest

def build(did, drop=None):
    """drop: {lead-in quest id: reason} for lead-ins the route test rejected."""
    drop = drop or {}
    name, band, _ = DUNGEONS[did]
    info = dict(id=did, name=name, band=band, notes=[], skipped=[], blocked=[], gaps=[])
    follow = CFG.FOLLOW.get(did, {})
    # ---- the dungeon's own quests, the follow-ups past its hand-ins (dq_config.FOLLOW) and the class quests
    cand, rejected, classq = [], [], set()
    for qid in sorted(D.Q):
        q = D.Q[qid]
        if not q.get("1"): continue
        why = M.quest_dungeons(qid).get(did)
        if not why and qid not in follow: continue
        if qid in CFG.MOVED.get(did, {}):
            rejected.append((qid, CFG.MOVED[did][qid])); continue
        r = M.reject_reason(qid)
        if r and r.startswith("class quest"):
            # a class quest: in the guide with the class filter when it is a leveling quest
            r2 = M.reject_reason(qid, allow_class=True)
            if r2 is None and (q.get("4") or 1) > CFG.CLASS_MAX_REQ: r2 = "class quest for level 60 (%s)" % r[len("class quest ("):-1]
            if r2 is None and W.tag(qid) is None: r2 = "no Alliance character of that race and class"
            if r2 is None: classq.add(qid); r = None
            elif not r2.startswith("Dungeon Set 2") and not r2.startswith("class quest for level 60") and r2 != "no Alliance character of that race and class": r = r2
        if not r and qid not in follow and M.city_quest(qid, did): r = "open-world quest in the same area, level %s" % q.get("5")
        if r: rejected.append((qid, r)); continue
        cand.append(qid)
    # one quest out of each mutually exclusive set: the Alliance-only version first
    core, taken = [], set()
    for qid in sorted(cand, key=lambda x: (0 if (D.Q[x].get("6") or 0) else 1, x)):
        ex = set(D.Q[qid].get("16") or [])
        if ex & taken:
            rejected.append((qid, "same quest as " + ", ".join(qname(x) for x in ex & taken) + " (only one version can be taken)")); continue
        taken.add(qid); core.append(qid)
    core.sort()
    # ---- prerequisites
    need, order, blocked = set(), [], {}
    pre_choice = {}
    def visit(q, stack):
        if q in need: return True
        if q in blocked: return False
        if q in stack: return True
        a, g, p = M.prereqs(q)
        reqs = []
        if a:
            opts_ = choose_pre(a, need | set(core), did)
            if not opts_:
                blocked[q] = "needs %s, which is not available: %s" % (" or ".join('"%s"' % (clean((D.Q.get(x) or {}).get("1")) or x) for x in a[:3]),
                                                                    M.hard_reject(a[0], True) or "no Alliance character can take it"); return False
            # the first option whose own chain can be done (any one of them is enough)
            c = next((o for o in opts_ if visit(o, stack | {q})), None)
            if c is None:
                blocked[q] = 'its chain stops at "%s" (%s)' % (qname(opts_[0]), blocked.get(opts_[0], "")); return False
            reqs.append(c); pre_choice[q] = c
        for x in g:
            if x not in D.Q or M.hard_reject(x, True):
                blocked[q] = 'needs "%s", which is not available: %s' % (clean((D.Q.get(x) or {}).get("1")) or x, M.hard_reject(x, True)); return False
            reqs.append(x)
        if p:
            if p not in D.Q or M.hard_reject(p, True): blocked[q] = "its parent quest is not available"; return False
            reqs.append(p)
        for r in reqs:
            if not visit(r, stack | {q}):
                blocked[q] = 'its chain stops at "%s" (%s)' % (qname(r), blocked.get(r, "")); return False
        need.add(q); order.append(q)
        return True
    for q in core: visit(q, frozenset())
    info["blocked"] = [(q, blocked[q]) for q in core if q in blocked]
    core = [q for q in core if q in need]
    quests = list(order)                                   # prerequisites first, in dependency order
    coreset = set(core)
    info["follow"] = {q: m for q, m in follow.items() if q in need}
    info["who"] = {q: W.tag(q) or "" for q in quests}
    info["classq"] = classq & need

    # ---- lead-in ("breadcrumb") quests: talk-only, open world to open world, not required by anything
    required = set()
    for q in quests:
        a, g, p = M.prereqs(q)
        if q in pre_choice: required.add(pre_choice[q])
        required |= set(g)
        if p: required.add(p)
    parts_of, nobj, bring = {}, {}, collections.defaultdict(list)
    for q in quests:
        parts_of[q], nobj[q] = objective_parts(q, did, q in coreset and q not in follow)
        keep = []
        for part in parts_of[q]:
            if all(o.get("bring") for o in part["objs"]): bring[q] += part["objs"]      # carried in, not a step
            else: keep.append(part)
        parts_of[q] = keep
    info["bring"] = bring
    sloc = {q: start_loc(q, did) for q in quests}
    eloc = {q: end_loc(q, did) for q in quests}
    crumbs = {}
    order_extra = []                                         # (target, lead-in): the lead-in has to be handed in first
    def has_work(q): return bool(nobj[q])
    for q in list(quests):
        t27 = D.Q[q].get("27")
        a_, g_, p_ = M.prereqs(q)
        if q in required:
            if t27 in quests: order_extra.append((t27, q))
            continue
        if t27 in quests and (a_ or g_ or p_):
            # a lead-in that itself needs a quest first: by then the route stands at the target's giver already
            info["skipped"].append((q, 'optional lead-in to "%s", left out: it would mean a trip back for it' % qname(t27)))
            quests.remove(q); continue
        if nobj[q]: continue
        if a_ or g_ or p_: continue                          # a lead-in starts a chain; it never has prerequisites of its own
        s, e = sloc[q], eloc[q]
        if not s or not e or s.cls != "world" or e.cls != "world": continue
        if s.kind == e.kind and s.id == e.id: continue          # starts and ends at the same NPC: a quest, not a lead-in
        target = None
        bc = D.Q[q].get("27")
        if bc in coreset or bc in need: target = bc
        if not target:
            for t in quests:
                if t != q and sloc.get(t) and sloc[t].cls == "world" and sloc[t].kind == e.kind and sloc[t].id == e.id: target = t; break
        if target and q in coreset: crumbs[q] = target
    # extra lead-ins the database lists for our quests but that are filed elsewhere
    for t in list(quests):
        for b in D.Q[t].get("28") or []:
            if b in quests or b not in D.Q or M.hard_reject(b) or (D.Q[b].get("24") or 0) & 1: continue
            s, e = start_loc(b, did), end_loc(b, did)
            if s and e and s.cls == "world" and e.cls == "world" and not (s.kind == e.kind and s.id == e.id) and not M.objectives(b) and not any(M.prereqs(b)[:2]):
                quests.append(b); crumbs[b] = t; sloc[b], eloc[b] = s, e; parts_of[b], nobj[b] = [], 0
    # a lead-in is worth taking only where the route goes anyway: its giver's zone must hold another stop
    must_zones = collections.Counter()
    for q in quests:
        if q in crumbs: continue
        for l in (sloc[q], eloc[q]):
            if l and l.cls == "world": must_zones[l.zone()] += 1
    kept_for = set()
    for q in sorted(crumbs, key=lambda x: (-(D.XP.get(x, (0, 0))[1]), x)):
        t = crumbs[q]
        z = sloc[q].zone()
        ex = set(D.Q[q].get("16") or [])
        if q not in drop and must_zones.get(z) and t not in kept_for and not (ex & kept_for):
            kept_for.add(t); kept_for.add(q); continue
        why = drop[q] if q in drop else ("a second lead-in to the same quest" if t in kept_for else "its giver is in %s, where nothing else in this guide is" % D.area_name(z))
        info["skipped"].append((q, 'optional lead-in to "%s", left out: %s' % (qname(t), why)))
        quests.remove(q); del crumbs[q]
    info.update(core=core, quests=quests, coreset=coreset, crumbs=crumbs, rejected=rejected, pre_choice=pre_choice,
                sloc=sloc, eloc=eloc, parts=parts_of, nobj=nobj)

    # ---- actions
    acts = {}
    def add(a): acts[a.key] = a; return a
    for q in quests:
        s, e = sloc[q], eloc[q]
        corequest = q in coreset
        home = M.area2d.get(D.Q[q].get("17") or 0)
        guess_d = did if corequest else (home if home and home != did else None)
        if s is None: s = Loc("inside" if guess_d else "none", "npc", None, "", dungeon=guess_d, note="nostart")
        if e is None: e = Loc("inside" if guess_d else "none", "npc", None, "", dungeon=guess_d, note="noend")
        if s.cls == "none" and corequest and s.kind == "item": s = Loc("inside", "item", s.id, s.name, dungeon=did, note="guess")
        sloc[q], eloc[q] = s, e
        acc = add(Act("accept", q, s))
        tin = add(Act("turnin", q, e))
        tin.deps.add(acc.key)
        for n, part in enumerate(parts_of[q]):
            if part["where"] == "inside": loc = Loc("inside", "obj", None, "", dungeon=part["dungeon"])
            elif part["where"] == "world":
                p0 = part["objs"][0]["pins"][0]
                loc = Loc("world", "obj", (q, n), "", area=p0[0], x=p0[1], y=p0[2])
            else: loc = Loc("none", "obj", (q, n), "")
            o = add(Act("obj", q, loc, part=part, tag="p%d" % n))
            o.deps.add(acc.key); tin.deps.add(o.key)
        if q in CFG.INSIDE_FIRST:
            first = [k_ for k_, a_ in acts.items() if a_.q == q and a_.kind == "obj" and any(o_.get("synthetic") for o_ in a_.part["objs"])]
            for k_, a_ in list(acts.items()):
                if a_.q == q and a_.kind == "obj" and k_ not in first: a_.deps |= set(first)
    for q in quests:
        a, g, p = M.prereqs(q)
        acc = acts[("accept", q, "")]
        if q in pre_choice: acc.deps.add(("turnin", pre_choice[q], ""))
        for x in g: acc.deps.add(("turnin", x, ""))
        if p and ("accept", p, "") in acts:
            acc.deps.add(("accept", p, "")); acts[("turnin", p, "")].deps.add(("turnin", q, ""))
    for c, t in crumbs.items():
        acts[("accept", t, "")].deps.add(("turnin", c, ""))
        for k in ("accept", "turnin"): acts[(k, c, "")].optional = True
    for t, c in order_extra:
        if ("accept", t, "") in acts and ("turnin", c, "") in acts and c not in crumbs:
            acts[("accept", t, "")].deps.add(("turnin", c, ""))
    # quest givers and takers at the dungeon's door: their steps are part of the run (step out and straight back in,
    # the instance stays). Eva Sarkhoff and Magistrate Marduke stand at Scholomance's gate.
    for a in acts.values():
        if a.kind in ("accept", "turnin") and a.loc.cls == "world" and a.loc.kind == "npc" and at_door(a.loc, did) and \
                any(p_["where"] == "inside" and p_["dungeon"] == did for p_ in parts_of.get(a.q, [])):
            a.door = True
    # the dungeon's door needs a quest done first (dq_config.RUN_NEEDS, Skeleton Key)
    for x in CFG.RUN_NEEDS.get(did, []):
        if ("turnin", x, "") in acts:
            for a in acts.values():
                if (a.loc.cls == "inside" and a.loc.dungeon == did) or getattr(a, "door", False): a.deps.add(("turnin", x, ""))
    elsewhere = collections.defaultdict(list)
    for k, a in list(acts.items()):
        if a.kind != "obj" or a.loc.cls != "inside" or a.loc.dungeon == did: continue
        tk = ("turnin", a.q, "")
        if any(k in b.deps for kk, b in acts.items() if kk != tk): continue
        if any(tk in b.deps for b in acts.values()): continue                 # the hand-in unlocks something: this part gates it
        elsewhere[a.q].append((a.loc.dungeon, a.part))
        acts[tk].deps.discard(k); del acts[k]
    info["elsewhere"] = elsewhere
    info["acts"] = acts
    # the same item asked for by more than one quest here: each hand-in takes its own
    need = collections.defaultdict(set)
    for a in acts.values():
        if a.part:
            for o in a.part["objs"]:
                if o["kind"] == "item": need[o["ids"][0]].add(a.q)
    for a in acts.values():
        if a.part:
            for o in a.part["objs"]:
                if o["kind"] == "item" and len(need[o["ids"][0]]) > 1:
                    own = lua_safe(D.Q[a.q]["1"])
                    o["shared"] = sorted({("the other quest of this name" if lua_safe(D.Q[q]["1"]) == own else lua_safe(D.Q[q]["1"]))
                                          for q in need[o["ids"][0]] if q != a.q})
    info["shared_items"] = {i: sorted(qs) for i, qs in need.items() if len(qs) > 1}
    return info

# =============================================================== routing
DOOR_YD = 80.0            # an NPC this close to the entrance is "at the door"

def at_door(loc, did):
    w = loc_pos(loc)
    for (a, x, y) in (D.DUNG.get(did) or {}).get("locs") or []:
        e = loc_pos(Loc("world", area=a, x=x, y=y))
        if w and e and w[0] == e[0] and math.hypot(w[1] - e[1], w[2] - e[2]) <= DOOR_YD: return True
    return False

def dist(a, b):
    """Travel cost between two world positions (continent, x, y); None means unknown."""
    if a is None or b is None: return 4000.0
    if a[0] != b[0]: return 60000.0 + abs(a[0] - b[0])
    return math.hypot(a[1] - b[1], a[2] - b[2])

def _center(m):
    l, r, t, b, c = D.BOUNDS[m]
    return (c, (l + r) / 2.0, (t + b) / 2.0)
def _avg(pts, shift=(0.0, 0.0)):
    return (pts[0][0], sum(p_[1] for p_ in pts) / len(pts) + shift[0], sum(p_[2] for p_ in pts) / len(pts) + shift[1])
# Zones new to Forever have no map bounds in the data. Where they sit comes from public zone descriptions:
# Riverglades borders the Badlands, Burning Steppes and Redridge on the east coast; Shen'dralas lies south-east of
# Desolace between Feralas and Mulgore; Mount Hyjal is entered from Winterspring. Used for travel ordering only.
ANCHOR = {16591: _avg([_center(1418), _center(1428), _center(1433)], (-1500.0, 0.0)),
          16651: _avg([_center(1443), _center(1444), _center(1412)]),
          616: _avg([_center(1452), _center(1448)])}
def loc_pos(loc):
    if loc.cls != "world": return None
    w = loc.wpos()
    if w: return w
    z = loc.zone()
    a = ANCHOR.get(z)
    if a: return (a[0], a[1] - 30.0 * ((loc.x or 50) - 50), a[2] - 20.0 * ((loc.y or 50) - 50))
    # a zone with no bounds and no anchor: its own far-off block, so its stops at least stay together
    return (100 + (z or 0), (loc.x or 0) * 40.0, (loc.y or 0) * 40.0)

EXTRA_YD = 500.0          # a hand-in that unlocks nothing is made before the run only if it adds less than this to the walk
# Changing zones costs more than the straight line says (a flight, a boat, a loading screen, a mountain pass): each
# change counts this much on top, so the route keeps a zone's stops together (Krol'dok, Sunken Temple).
ZONE_HOP = 1000.0
# work that can be done in a zone the walk visits anyway is taken along if it adds less than this (doing it later
# means coming back: at least two zone changes)
SAME_ZONE_YD = 2 * ZONE_HOP

def act_pos(a):
    return loc_pos(a.loc) if a.loc.cls == "world" else None
def act_zone(a):
    return a.loc.zone() if a.loc.cls == "world" else None

_WHO = {}
def act_who(a):
    """The race or class filter of an action's quest: its steps are routed for that character only."""
    if a.q not in _WHO: _WHO[a.q] = W.tag(a.q) or ""
    return _WHO[a.q]

def route_cost(seq, start, end, who=""):
    """Walk of one character through seq: every action for everyone, plus those for the given filter. Steps for other
    races and classes cost the others nothing, so they do not bend the route everyone follows."""
    cur, c, z = start, 0.0, None
    for a in seq:
        if act_who(a) not in ("", who): continue
        p_ = act_pos(a)
        if p_ is not None:
            if cur is not None: c += dist(cur, p_)
            cur = p_
            z2 = act_zone(a)
            if z is not None and z2 != z: c += ZONE_HOP
            z = z2
    if end is not None and cur is not None: c += dist(cur, end)
    return c

def optimize(seq, start, end, before):
    """Shorten the walk through one open-world block: move steps (singly or in runs of up to four) and reverse
    stretches, keeping every step after the steps it depends on. Then each race or class step is moved to where it
    costs that character least: the shared walk ignores them, so without this pass a step for one class could stand
    anywhere (a Mage sent back to Kalimdor for a pickup at the NPC of an earlier hand-in). Moving them does not
    change the walk of anyone else."""
    n = len(seq)
    if n < 3: return seq
    def valid(order):
        seen = set(before)
        for a in order:
            if not a.deps <= seen: return False
            seen.add(a.key)
        return True
    best = route_cost(seq, start, end)
    improved, rounds = True, 0
    while improved and rounds < 40:
        improved, rounds = False, rounds + 1
        for blen in (1, 2, 3, 4):
            i = 0
            while i + blen <= len(seq):
                block, rest = seq[i:i + blen], seq[:i] + seq[i + blen:]
                moved = False
                for j in range(len(rest) + 1):
                    if j == i: continue
                    cand = rest[:j] + block + rest[j:]
                    c = route_cost(cand, start, end)
                    if c < best - 1.0 and valid(cand):
                        seq, best, improved, moved = cand, c, True, True
                        break
                if not moved: i += 1
        for i in range(len(seq) - 1):
            for j in range(i + 2, min(len(seq), i + 12) + 1):
                cand = seq[:i] + seq[i:j][::-1] + seq[j:]
                c = route_cost(cand, start, end)
                if c < best - 1.0 and valid(cand):
                    seq, best, improved = cand, c, True
    for _round in range(6):
        moved = False
        for blen in (1, 2, 3, 4):                 # a hand-in and the pickup it unlocks move together
            i = 0
            while i + blen <= len(seq):
                block = seq[i:i + blen]
                w = act_who(block[0])
                if not w or any(act_who(b) != w for b in block): i += 1; continue
                rest = seq[:i] + seq[i + blen:]
                best_j, best_c = None, route_cost(seq, start, end, w) - 1.0
                for j in range(len(rest) + 1):
                    if j == i: continue
                    cand = rest[:j] + block + rest[j:]
                    c = route_cost(cand, start, end, w)
                    if c < best_c and valid(cand): best_j, best_c = j, c
                if best_j is not None: seq, moved = rest[:best_j] + block + rest[best_j:], True
                i += 1
        if not moved: break
    return seq

def tidy(seq, before):
    """Within a stop (consecutive steps at one NPC or object) hand in before picking up, where the order allows."""
    out, seen, i = [], set(before), 0
    while i < len(seq):
        a = seq[i]
        j = i + 1
        if a.loc.cls == "world" and a.loc.kind in ("npc", "object"):
            while j < len(seq) and seq[j].loc.cls == "world" and seq[j].loc.kind == a.loc.kind and seq[j].loc.id == a.loc.id and seq[j].kind != "obj": j += 1
        group = seq[i:j] if a.kind != "obj" else [a]
        if a.kind == "obj": j = i + 1
        pend = list(group)
        while pend:
            ready = [g for g in pend if g.deps <= seen]
            if not ready: ready = [pend[0]]
            g = sorted(ready, key=lambda g: (g.kind != "turnin", pend.index(g)))[0]
            out.append(g); seen.add(g.key); pend.remove(g)
        i = j
    return out

def schedule(info):
    """Order the work.

    The first run comes as early as it can: before it, only what its quests need is done, plus anything the walk passes
    anyway (within EXTRA_YD). Chains that go through another dungeon are prepared before the LAST run this dungeon's own
    chains force, so they share that run instead of adding one. Each open-world block is then shortened.

    info["split"] (a dungeon whose runs become guides of their own, split_units): before a run, only the work for that
    run's own quests; after a run that another follows, the hand-ins of what it finished, so that each run's guide
    hands in its own quests."""
    did = info["id"]
    acts = info["acts"]
    split = bool(info.get("split"))
    dd = D.DUNG.get(did) or {}
    def epos(l): return loc_pos(Loc("world", area=l[0], x=l[1], y=l[2]))
    ent = epos(dd["locs"][0]) if dd.get("locs") else None
    info["entrance"] = dd.get("locs") or []
    def ent_of(e):
        de = D.DUNG.get(e) or {}
        return epos(de["locs"][0]) if de.get("locs") else None
    def is_door(a): return getattr(a, "door", False)
    def is_world(a): return a.loc.cls in ("world", "none") and not is_door(a)
    def is_own(a): return (a.loc.cls == "inside" and a.loc.dungeon == did) or is_door(a)
    def is_foreign(a): return a.loc.cls == "inside" and a.loc.dungeon != did

    def plan(foreign_is_free):
        remaining = dict(acts)
        done, segs, state = set(), [], dict(cur=None, runs=0, walk=0.0)
        def avail(): return [a for a in remaining.values() if a.deps <= done]
        def take(a, seg): seg["acts"].append(a); done.add(a.key); del remaining[a.key]
        def worldish(a): return is_world(a) or (foreign_is_free and is_foreign(a))
        def pure_world(k, memo):
            if k in memo: return memo[k]
            if k not in remaining: memo[k] = True; return True
            memo[k] = False
            a = acts[k]
            ok = worldish(a) and all(pure_world(d_, memo) for d_ in a.deps)
            memo[k] = ok
            return ok
        def wave(pred):
            """Remaining actions matching pred that can be done in one go once pure open-world work is finished."""
            memo, N, changed = {}, set(), True
            cand = [a for a in remaining.values() if pred(a)]
            while changed:
                changed = False
                for a in cand:
                    if a.key in N: continue
                    if all(d_ not in remaining or d_ in N or pure_world(d_, memo) for d_ in a.deps):
                        N.add(a.key); changed = True
            return N
        def world_ancestors(keys):
            out, stack = set(), list(keys)
            while stack:
                k = stack.pop()
                for d_ in acts[k].deps:
                    if d_ in remaining and d_ not in out and worldish(acts[d_]): out.add(d_); stack.append(d_)
            return out
        def run_prep(N):
            """Open-world work before a run: what the run's quests need, and every pickup and open-world objective of
            the dungeon's own quests that can be done by now (their hand-ins wait until after)."""
            memo = {}
            qn = {acts[k].q for k in N}
            own = {a.key for a in remaining.values() if a.q in info["coreset"] and a.kind in ("accept", "obj") and worldish(a)
                   and pure_world(a.key, memo) and (not split or a.q in qn)}
            return world_ancestors(N) | own | world_ancestors(own)
        def block(allowed, end, extras=True, post=False):
            """Do the allowed open-world actions (None = all), nearest first, then shorten; then add whatever else the
            walk passes within EXTRA_YD (extras)."""
            before, start = set(done), state["cur"]
            seg = dict(kind="out", acts=[], post=post)
            while True:
                pool = [a for a in avail() if worldish(a) and (allowed is None or a.key in allowed)]
                if not pool: break
                cur = state["cur"]
                if cur is None:
                    cand = [a for a in pool if a.loc.cls == "world"]
                    pick = max(cand, key=lambda a: dist(loc_pos(a.loc), ent)) if cand and ent else (cand[0] if cand else pool[0])
                else:
                    pick = min(pool, key=lambda a: 0.0 if act_pos(a) is None else dist(cur, act_pos(a)))
                take(pick, seg)
                if act_pos(pick) is not None and not act_who(pick): state["cur"] = act_pos(pick)
            seq = optimize(seg["acts"], start, end, before) if seg["acts"] else []
            if allowed is not None and extras:
                grew = True
                while grew:
                    grew = False
                    for a in sorted([a for a in avail() if worldish(a) and act_pos(a) is not None], key=lambda a: (a.kind != "accept", a.q)):
                        w_ = act_who(a)
                        base = route_cost(seq, start, end, w_)
                        best_j, best_c, seen = None, None, set(before)
                        for j in range(len(seq) + 1):
                            if a.deps <= seen:
                                c = route_cost(seq[:j] + [a] + seq[j:], start, end, w_)
                                if best_c is None or c < best_c: best_j, best_c = j, c
                            if j < len(seq): seen.add(seq[j].key)
                        zs = {act_zone(b) for b in seq if act_who(b) in ("", w_)}
                        lim = SAME_ZONE_YD if act_zone(a) in zs else EXTRA_YD
                        if best_j is not None and best_c - base <= lim:
                            seq = seq[:best_j] + [a] + seq[best_j:]
                            done.add(a.key); del remaining[a.key]; grew = True
            if seq:
                seg["acts"] = tidy(seq, before)
                segs.append(seg)
                state["walk"] += route_cost(seg["acts"], start, end)
                last = [act_pos(a) for a in seg["acts"] if act_pos(a) is not None and not act_who(a)]
                if last: state["cur"] = last[-1]
            return bool(seq)
        def inside_segment(kind, pred, e=None):
            seg = dict(kind=kind, acts=[])
            if e is not None: seg["dungeon"] = e
            while True:
                more = [a for a in avail() if pred(a)]
                if not more: break
                for a in sorted(more, key=lambda a: ({"accept": 0, "obj": 1, "turnin": 2}[a.kind], a.q)): take(a, seg)
            if seg["acts"]: segs.append(seg)
            return bool(seg["acts"])
        def after_run():
            """(split) another run follows: hand in what this run finished (with what is left of it outside) and
            whatever else is ready to hand in, nothing else on the way"""
            if not split or not any(is_own(a) for a in remaining.values()): return
            ran = {a.q for a in segs[-1]["acts"]}
            close = {q for q in ran if ("turnin", q, "") in remaining and worldish(acts[("turnin", q, "")])}
            post = {k for k, a in remaining.items() if worldish(a) and
                    ((a.q in close and a.kind in ("obj", "turnin")) or (a.kind == "turnin" and a.deps <= done))}
            if post: block(post, None, extras=False, post=True)
        guard = 0
        while remaining and guard < 300:
            guard += 1
            urgent = {a.key for a in avail() if a.kind == "turnin" and a.q in CFG.URGENT and worldish(a)}
            if urgent and block(urgent, None): continue        # an item that decays: hand it in first
            N = wave(is_own)
            F = set() if foreign_is_free else wave(is_foreign)
            last_forced = state["runs"] >= info.get("forced_runs", 1) - 1
            if N and not (F and last_forced):
                block(run_prep(N), ent)
                if inside_segment("run", is_own): state["runs"] += 1; state["cur"] = ent or state["cur"]; after_run()
                continue
            if F:
                # the other dungeon whose part needs the least open-world work first
                by_d = collections.defaultdict(set)
                for k in F: by_d[acts[k].loc.dungeon].add(k)
                e = min(by_d, key=lambda e_: (len(world_ancestors(by_d[e_])), e_))
                block(world_ancestors(by_d[e]), ent_of(e))
                if inside_segment("foreign", lambda a: is_foreign(a) and a.loc.dungeon == e, e): state["cur"] = ent_of(e) or state["cur"]
                continue
            if N:
                block(run_prep(N), ent)
                if inside_segment("run", is_own): state["runs"] += 1; state["cur"] = ent or state["cur"]; after_run()
                continue
            if not block(None, None): break
        return segs, list(remaining.values()), state["runs"], state["walk"]

    # how many runs do this dungeon's own chains force, other dungeons aside?
    _s, _r, forced, _w = plan(True)
    info["forced_runs"] = max(forced, 1)
    segs, stuck, runs, walk = plan(False)
    info["walk"] = walk
    info["stuck"] = stuck
    n = 0
    for s_ in segs:
        if s_["kind"] == "run": n += 1; s_["n"] = n
    info["runs"] = n
    info["segs"] = segs
    info["travel"] = info["walk"]
    return info

def plan_dungeon(did, split=False):
    """Build and order a guide; then test each optional lead-in against the route and leave out the ones that cost a trip."""
    def sched(drop_):
        i_ = build(did, drop_)
        i_["split"] = split
        return schedule(i_)
    info = sched({})
    drop = {}
    for _round in range(6):
        changed = False
        for c in sorted(info["crumbs"], key=lambda x: (D.XP.get(x, (0, 0))[1], x)):
            t_drop = dict(drop); t_drop[c] = ""
            trial = sched(t_drop)
            extra = info["walk"] - trial["walk"]
            if extra > EXTRA_YD and trial["runs"] <= info["runs"]:
                drop[c] = "it adds about %s yards of travel for %s" % (fmt_xp(int(round(extra, -2))), ("%s XP" % fmt_xp(xp_of(c))) if xp_of(c) else "no XP on record")
                info = sched(drop); changed = True
                break
        if not changed: break
    return info

# =============================================================== one guide per run
def obj_names(o):
    """The names an objective goes by: its own, its NPCs or objects, and what drops its item."""
    out = [o.get("name")]
    for i_ in o.get("ids") or []:
        rec = (D.O if o["kind"] == "object" else D.N).get(i_) or {}
        out.append(clean(rec.get("1")))
    out += [t_[2] for t_ in o.get("srcs") or []]
    return out

def wing_of(did, acts_):
    """The wing (dq_config.WINGS) of one quest's lines in a run, by the NPCs, objects and items they name; None if none."""
    w = CFG.WINGS.get(did, {})
    names = [a.loc.name for a in acts_ if a.kind in ("accept", "turnin")] + \
            [n_ for a in acts_ if a.kind == "obj" for o in a.part["objs"] for n_ in obj_names(o)]
    return next((w[n_] for n_ in names if n_ and n_ in w), None)

def split_units(info):
    """The guides of one dungeon: one per run, and in a dungeon with wings (dq_config.WING_GUIDES) one per wing a run
    visits. Each action goes with its run: the work before a run with that run, the hand-ins after it (and everything
    after the last run) with that run. Within a run, a quest's lines go with its wing (no wing: the run's first wing);
    work before the run with the first wing whose lines need it, work after it with the last wing it follows from. No
    action goes in an earlier guide than one it needs, so the guides, played in order (#next), keep every dependency.
    -> [dict(run, wing, segs)] in play order."""
    did, segs, acts = info["id"], info["segs"], info["acts"]
    wl = [t_ for t_, _n in CFG.WING_GUIDES.get(did, [])]
    runs = [i for i, s in enumerate(segs) if s["kind"] == "run"]
    if not runs: return [dict(run=0, wing=None, segs=segs)]
    seg_run = {}
    for i, s in enumerate(segs):
        if s["kind"] == "run": seg_run[i] = runs.index(i)
        elif s.get("post") or not any(r > i for r in runs): seg_run[i] = max([runs.index(r) for r in runs if r < i] or [0])
        else: seg_run[i] = runs.index(min(r for r in runs if r > i))
    qw, dflt = {}, {}
    for i in runs:
        k = runs.index(i)
        byq = collections.OrderedDict()
        for a in segs[i]["acts"]: byq.setdefault(a.q, []).append(a)
        for q, lst in byq.items():
            w_ = wing_of(did, lst) if wl else None
            qw[(k, q)] = wl.index(w_) if w_ in wl else None
        present = sorted(v for (k2, _q), v in qw.items() if k2 == k and v is not None)
        dflt[k] = present[0] if present else 0
        for q in byq:
            if qw[(k, q)] is None: qw[(k, q)] = dflt[k]
    in_run = {a.key: runs.index(i) for i in runs for a in segs[i]["acts"]}
    rev = collections.defaultdict(set)
    for k_, a in acts.items():
        for d_ in a.deps: rev[d_].add(k_)
    def reach(start, nxt, k):
        """the wings of run k's actions reached from start (following nxt)"""
        out, seen, stack = set(), {start}, [start]
        while stack:
            for y in nxt(stack.pop()):
                if y in seen or y not in acts: continue
                seen.add(y); stack.append(y)
                if in_run.get(y) == k: out.add(qw[(k, acts[y].q)])
        return out
    U = {}
    for i, s in enumerate(segs):
        k = seg_run[i]
        for a in s["acts"]:
            if s["kind"] == "run" or (k, a.q) in qw: U[a.key] = (k, qw[(k, a.q)])
            elif s.get("post") or i > runs[k]:
                ws = reach(a.key, lambda x: acts[x].deps, k)
                U[a.key] = (k, max(ws) if ws else dflt[k])
            else:
                ws = reach(a.key, lambda x: rev[x], k)
                U[a.key] = (k, min(ws) if ws else dflt[k])
    for s in segs:                                     # never before an action it needs (the segments are in play order)
        for a in s["acts"]:
            for d_ in a.deps:
                if d_ in U and U[d_] > U[a.key]: U[a.key] = U[d_]
    with_run = sorted({U[a.key] for i in runs for a in segs[i]["acts"]})
    for k_, u in list(U.items()):                      # a guide needs a run: work left without one goes to the next
        if u not in with_run:
            U[k_] = next((v for v in with_run if v > u), with_run[-1])
    units = []
    for u in with_run:
        pieces = []
        for s in segs:
            sel = [a for a in s["acts"] if U[a.key] == u]
            if sel: pieces.append(dict(s, acts=sel))
        units.append(dict(run=u[0], wing=wl[u[1]] if wl else None, segs=pieces))
    return units

# =============================================================== writing steps
TALK = "|Tinterface/worldmap/chatbubble_64grey.blp:20|t"
def xp_of(q):
    v = D.XP.get(q)
    return v[1] if v else None
def xp_note(q):
    x = xp_of(q)
    return " (+%s XP)" % fmt_xp(x) if x else ""

RUN_NOTES = []        # a run where one character would see more than one race or class step (printed at the end)
NEXT_MAIN = "#completewith @NEXT_MAIN@"     # placeholder: closed by the next step that is not a side step

def npc_rule(loc):
    """The NPC verdict rule for a talk step at loc (None: talks to an Alliance character, nothing to say)."""
    if loc is None or loc.kind != "npc" or loc.id is None: return None
    return V.rule(loc.id)

class Writer:
    def __init__(self, info, level0, display, wing=None, nlab=0):
        """One guide: level0 its level step, display its dungeon or wing name, wing the WINGS tag of a wing's guide;
        nlab the side-step labels the dungeon's earlier guides used (labels stay unique across a dungeon's guides)."""
        self.i, self.L, self.steps = info, [], 0
        self.zone = None
        self.hinted = False
        self.abbr = "dq%d" % info["id"]
        self.level0 = level0
        self.display = display
        self.wing_tag = "|cRXP_WARN_[%s]|r " % wing if wing else ""
        self.pending, self.pending_who, self.nlab = [], [], nlab
        self.verdict_steps = []           # (step number, NPC name, kind) for the notes file
        # quests started or finished at an NPC that needs a standing or a condition: their other steps say so
        self.gated_start, self.gated_end = {}, {}
        for seg in info["segs"]:
            for a in seg["acts"]:
                r = npc_rule(a.loc) if a.kind in ("accept", "turnin") else None
                if r:
                    (self.gated_start if a.kind == "accept" else self.gated_end).setdefault(a.q, (a.loc.name, r))
        # what an open-world step hangs on: a pickup inside a run, or a part inside another dungeon, anywhere before it in
        # the chain. Worked out per action from the actions it depends on.
        own = {}
        for seg in info["segs"]:
            for a in seg["acts"]:
                if seg["kind"] == "foreign":
                    own[a.key] = ("foreign", seg["dungeon"], a.q)
                elif seg["kind"] == "run" and a.kind == "accept" and a.loc.cls == "inside":
                    own[a.key] = ("inside", info["id"], a.q)
        acts_ = info["acts"]
        self.acond = {}
        def acond(k, stack=()):
            if k in self.acond: return self.acond[k]
            if k in stack or k not in acts_: return []
            out = []
            for d_ in sorted(acts_[k].deps, key=str):
                for c in ([own[d_]] if d_ in own else []) + acond(d_, stack + (k,)):
                    if c not in out: out.append(c)
            self.acond[k] = out
            return out
        for k in acts_: acond(k)
        # quests whose open-world steps are side steps: optional follow-ups out of the way, and quests whose open-world
        # part needs something from inside first (dq_config.FOLLOW "opt", INSIDE_FIRST)
        self.sideq = {}
        for q, m in info.get("follow", {}).items():
            if m == "opt":
                self.sideq[q] = "Optional and out of the way: do %s only if you are going there anyway." % qname(q)
        for q in CFG.INSIDE_FIRST:
            if q in info["quests"]:
                self.sideq[q] = "Only if you did the part inside (see the run step) in time; otherwise go on without it."
        for q in CFG.QUEST_STANDING:
            for seg in info["segs"]:
                for a in seg["acts"]:
                    if a.q == q and a.kind == "accept" and a.loc.kind == "npc":
                        self.gated_start.setdefault(q, (a.loc.name, {"kind": "reputation", "short": "offers it only at a standing (written on that step)", "line": ""}))
        self.rep_checked = set()
        self.after_run = False
        self.where_who, self.dirty = {}, False
    def wq(self, q):
        """The race or class filter of a quest's steps ("" = everyone)."""
        return W.tag(q) or ""
    def step(self, lines, who=""):
        """A side step written with NEXT_MAIN is closed by the next step that is not itself a side step: that step
        gets a label (or keeps its own). '#completewith next' is not used for these: the addon closes it only when
        step n+1 is done, and n+1 is often another side step (GuideWindow.lua:698-713). A step with a race or class
        filter ("step << Paladin") is never that step: other characters do not see it.
        At most two side steps are open at once for any character, so that no more than three steps are on screen:
        a third one is preceded by a step that closes the first two (flush)."""
        if NEXT_MAIN in lines and self.pending:
            mine = W.covers(who)
            if any(sum(1 for w_ in self.pending_who if c in W.covers(w_)) >= 2 for c in mine): self.flush()
        if self.pending and not who and not any(l.startswith("#completewith") for l in lines):
            lab = next((l.split(None, 1)[1] for l in lines if l.startswith("#label ")), None)
            if lab is None:
                self.nlab += 1
                lab = "%s_s%d" % (self.abbr, self.nlab)
                lines = ["#label " + lab] + lines
            for idx in self.pending:
                self.L[idx] = "    #completewith " + lab
            self.pending, self.pending_who = [], []
        lines = self.resolve_travel(lines, who)
        # the same bring line or level line twice in one step (two quests of one NPC): once is enough
        seen_, kept = set(), []
        for l in lines:
            if (l.startswith(">>|cRXP_WARN_Have in your bags") or l.startswith(".xp ")) and l in seen_: continue
            seen_.add(l); kept.append(l)
        lines = kept
        self.L.append("step << " + who if who else "step")
        for l in lines:
            if l == NEXT_MAIN: self.pending.append(len(self.L)); self.pending_who.append(who)
            self.L.append("    " + l)
        self.steps += 1
    def flush(self):
        """A step that closes the side steps still open: before a run (none stays on screen through it), before a third
        open side step, and before the guide's last step (the guide is never past its last step)."""
        self.step([">>|cRXP_WARN_The steps above that close by themselves are optional.|r Do what you can of them",
                   "+Tick this when you are done with them, or to go on without them"])
    def verdict_lines(self, r, quests, inside=False):
        """The lines a talk step at a rule NPC carries: the verdict's sentence, and where the sources disagree on
        the standing, that sentence too. Out in the world the step is a side step, so it says how it ends."""
        out = [">>|cRXP_WARN_%s|r" % lua_safe(r["line"])] if r["line"] else []
        if r["kind"] == "reputation" and self.after_run and not inside and r.get("faction_id") not in self.rep_checked:
            self.rep_checked.add(r.get("faction_id"))
            out.append(">>|cRXP_WARN_Look at your %s standing now: the dungeon's own quests and kills pay some. At %s the steps of "
                       "these NPCs work.|r" % (r["faction"], r["standing"]))
        d_ = V.disputed_line(quests, r)
        if d_: out.append(">>|cRXP_WARN_%s|r" % lua_safe(d_))
        if not inside and r["kind"] != "condition":
            out.append(">>|cRXP_WARN_This step closes by itself when you do the next one.|r")
        elif not inside:
            out.append(">>|cRXP_WARN_If it does not work, go on: this step closes by itself when you do the next one.|r")
        V.counts[r["kind"]] = V.counts.get(r["kind"], 0) + 1
        return out
    def cond_lines(self, acts):
        """Open-world steps that hang on a pickup inside a run or on another dungeon: say so."""
        out, seen = [], set()
        for a in acts:
            for kind, d_, root in self.acond.get(a.key, []):
                if (kind, d_) in seen: continue              # the nearest link of the chain is enough
                seen.add((kind, d_))
                if kind == "foreign":
                    nm_ = dname(d_); art = "" if nm_.startswith("The ") else "the "
                    out.append(">>|cRXP_WARN_Only if you did %s%s part of this chain (%s%s guide); otherwise tick this.|r" % (art, nm_, art, nm_))
                else:
                    out.append(">>|cRXP_WARN_Only if you picked up %s inside %s; otherwise tick this.|r" % (qname(root), dname(d_)))
        return out
    def dependent_lines(self, q, at=None):
        """A step for quest q that is not at the NPC that needs the standing or condition: say so in one line."""
        out = []
        s_ = self.gated_start.get(q)
        if s_ and s_[0] != at:
            out.append(">>|cRXP_WARN_Only if %s gave you %s (%s %s); otherwise tick this.|r" % (s_[0], qname(q), s_[0], s_[1]["short"]))
        e_ = self.gated_end.get(q)
        if e_ and e_[0] != at and not s_:
            out.append(">>|cRXP_WARN_%s is handed in to %s, who %s.|r" % (qname(q), e_[0], e_[1]["short"]))
        return out
    def travel(self, loc):
        """A 'travel to' line when the zone changes. Written as a marker that step() resolves, because whether the
        zone changed depends on who sees the step: a step with a race or class filter is seen by that character only."""
        if loc.cls != "world": return []
        w = loc.wpos()
        c = w[0] if w else ZONE_CONT.get(loc.zone())
        return ["@TRAVEL@%s@%s" % (loc.zone_name(), c if c in CONT else -1)]
    def resolve_travel(self, lines, who):
        out = []
        for l in lines:
            if not l.startswith("@TRAVEL@"):
                out.append(l); continue
            z, c = l[len("@TRAVEL@"):].rsplit("@", 1)
            c = int(c)
            if who:
                pz, pc = self.where_who.get(who, (self.zone, getattr(self, "cont", None)))
                self.where_who[who] = (z, c if c >= 0 else pc)
                if z != self.zone: self.dirty = True
            else:
                was_dirty = self.dirty
                pz, pc = self.zone, getattr(self, "cont", None)
                self.zone, self.dirty, self.where_who = z, False, {}
                if c >= 0: self.cont = c
                if z == pz and was_dirty:
                    # everyone else is here already; only a character whose own step went elsewhere has to come back
                    out.append(">>|cRXP_WARN_Back to %s, if a step for your race or class took you elsewhere|r" % z)
                    continue
            if z == pz: continue
            cont = " (%s)" % CONT[c] if c >= 0 and pc is not None and pc != c else ""
            out.append(">>|cRXP_WARN_Travel to %s%s|r" % (z, cont))
        return out
    def goto(self, loc):
        m = D.AREA2MAP.get(loc.area)
        if loc.cls != "world" or not m: return []
        return [".goto %d,%.1f,%.1f" % (m, loc.x, loc.y)]
    def who(self, loc, r=None):
        if loc.kind == "object": return "Click |cRXP_PICK_%s|r" % loc.name
        if loc.kind == "item": return "Use {icon:%d}[|cRXP_LOOT_%s|r]" % (loc.id, loc.name)
        if r and r["kind"] in ("reputation", "unconfirmed", "drop"):
            return TALK + "Try to talk to |cRXP_WARN_%s|r" % (loc.name or "the quest giver")
        return TALK + "Talk to |cRXP_FRIENDLY_%s|r" % (loc.name or "the quest giver")
    def level_gate(self, q):
        req = D.Q[q].get("4") or 1
        if req > self.level0:
            if q in CFG.LEVEL_NOTE:
                return [".xp %d >>|cRXP_WARN_Needs level %d by the database:|r %s Tick this line if %s is offered to you earlier, or tick this and the line under it to go on without it" % (req, req, lua_safe(CFG.LEVEL_NOTE[q]), qname(q))]
            return [".xp %d >>|cRXP_WARN_Needs level %d:|r %s cannot be taken below it. Tick this and the line under it to go on without the quest" % (req, req, qname(q))]
        return []
    def accept_lines(self, a):
        q = a.q
        note = ""
        extra = [">>|cRXP_WARN_%s|r" % lua_safe(NOTES[q])] if q in NOTES else []
        cn = CFG.CHAIN_NOTES.get(self.i["id"], {}).get(q)
        if cn: extra.append(">>|cRXP_WARN_%s|r" % lua_safe(cn))
        if q in CFG.OBJ_NOTES and not self.i["parts"].get(q): extra.append(">>|cRXP_WARN_%s|r" % lua_safe(CFG.OBJ_NOTES[q]))
        return extra + self.dependent_lines(q, a.loc.name if a.loc.kind == "npc" else None) + self._accept_lines(a)
    def bring_line(self, q):
        b = self.i["bring"].get(q)
        if not b: return []
        return [">>|cRXP_WARN_Have in your bags for %s:|r %s" % (qname(q), ", ".join("%s{icon:%d}[|cRXP_LOOT_%s|r]" % ("%dx " % o["count"] if o.get("count") else "", o["ids"][0], lua_safe(o["name"])) for o in b))]
    def _accept_lines(self, a):
        q = a.q
        note = ""
        if q in self.i["crumbs"]: note = " (optional lead-in%s)" % xp_note(q).replace(" (", ", ").rstrip(")") if xp_note(q) else " (optional lead-in)"
        return self.bring_line(q) + self.level_gate(q) + [".accept %d >>Accept %s%s" % (q, qname(q), note)]
    def turnin_lines(self, a):
        pre = self.dependent_lines(a.q, a.loc.name if a.loc.kind == "npc" else None)
        req_ = D.Q[a.q].get("4") or 1
        els_ = self.i["elsewhere"].get(a.q)
        if els_ or req_ > self.level0:
            why_ = ["level %d" % req_] if req_ > self.level0 else []
            if els_: why_.append("parts from " + " and ".join(sorted({dname(e) for e, _ in els_})))
            pre.append(">>|cRXP_WARN_Only if %s is in your quest log and complete (it needs %s); otherwise tick this to skip it.|r" % (qname(a.q), " and ".join(why_)))
        for e, part in self.i["elsewhere"].get(a.q, []):
            ds = [d_ for d_ in (describe(o, True) for o in part["objs"]) if d_]
            pre.append(">>|cRXP_WARN_%s also needs, from %s:|r %s" % (qname(a.q), dname(e), "; ".join(ds) or "part of its objectives"))
        if self.i["bring"].get(a.q) and not self.i["parts"].get(a.q):
            # nothing to do but bring the goods: show them and their count on the hand-in itself
            pre += self.bring_line(a.q) + [".complete %d,%d" % (a.q, o["idx"]) for o in self.i["bring"][a.q]]
        post = [">>|cRXP_WARN_%s|r" % lua_safe(CFG.CONTINUES[a.q])] if a.q in CFG.CONTINUES else []
        return pre + [".turnin %d >>Turn in %s%s" % (a.q, qname(a.q), xp_note(a.q))] + post

    # ---- open-world segment
    def out_segment(self, seg, after_run):
        acts = seg["acts"]
        i = 0
        while i < len(acts):
            a = acts[i]
            if a.kind in ("accept", "turnin") and a.loc.cls == "world" and a.loc.kind in ("npc", "object"):
                group = [a]
                j = i + 1
                # one step per NPC, race or class filter and kind (optional quests apart, so that they cannot hold it)
                def gkey(b): return (self.wq(b.q), b.q in self.sideq, b.kind == "accept" and b.q in CFG.QUEST_STANDING)
                gk = gkey(a)
                while j < len(acts) and acts[j].kind in ("accept", "turnin") and acts[j].loc.cls == "world" and \
                        acts[j].loc.kind == a.loc.kind and acts[j].loc.id == a.loc.id and gkey(acts[j]) == gk:
                    group.append(acts[j]); j += 1
                r = npc_rule(a.loc)
                if r:
                    # an NPC that needs a standing or a condition: a side step that says so and cannot hold the guide
                    lines = [NEXT_MAIN] + self.goto(a.loc) + self.travel(a.loc) + self.verdict_lines(r, [g.q for g in group]) + [">>" + self.who(a.loc, r)]
                    self.verdict_steps.append((self.steps + 1, a.loc.name, r["kind"]))
                elif gk[2]:
                    # a friendly giver that offers the quest only at a standing (dq_config.QUEST_STANDING): a side step
                    lines = [NEXT_MAIN] + self.goto(a.loc) + self.travel(a.loc) + [">>|cRXP_WARN_%s This step closes by itself when you do the next one.|r" % lua_safe(CFG.QUEST_STANDING[a.q]), ">>" + self.who(a.loc)]
                elif all(g.q in self.gated_start for g in group):
                    # every quest of the step hangs on an NPC that needs a standing or a condition: a side step too
                    lines = [NEXT_MAIN] + self.goto(a.loc) + self.travel(a.loc) + [">>|cRXP_WARN_This step closes by itself when you do the next one.|r", ">>" + self.who(a.loc)]
                elif gk[1]:
                    # optional or conditional quests (dq_config.FOLLOW "opt", INSIDE_FIRST): a side step
                    lines = [NEXT_MAIN] + self.goto(a.loc) + self.travel(a.loc) + [">>|cRXP_WARN_%s This step closes by itself when you do the next one.|r" % lua_safe(self.sideq[a.q]), ">>" + self.who(a.loc)]
                else:
                    lines = self.goto(a.loc) + self.travel(a.loc) + [">>" + self.who(a.loc)]
                lines += self.cond_lines(group)
                tins = [g for g in group if g.kind == "turnin"]
                if after_run and not self.hinted and any(self.inside_work(g.q) for g in tins):
                    lines.append(">>|cRXP_WARN_A hand-in you could not finish? Tick its line to skip it; the quest stays in your log for another run|r")
                    self.hinted = True
                for g in group:
                    lines += self.turnin_lines(g) if g.kind == "turnin" else self.accept_lines(g)
                if a.loc.kind == "npc" and "," not in a.loc.name and a.loc.name: lines.append(".target " + a.loc.name)
                self.step(lines, gk[0]); i = j; continue
            if a.kind == "obj": self.out_objective(a)
            elif a.kind == "accept": self.odd_accept(a)
            else: self.odd_turnin(a)
            i += 1
    def inside_work(self, q):
        return any(p["where"] == "inside" for p in self.i["parts"].get(q, []))
    def keep_line(self, o):
        """Whether an objective keeps an instruction line beside the addon's own objective line (which shows the game's
        objective text): only where it says what that text does not (a corrected objective, an NPC that needs a
        standing or a condition, an item that does not drop, an item two quests share)."""
        k = o["kind"]
        if (o.get("q"), o.get("idx")) in CFG.OBJ_LINE: return True
        if k in ("creature", "killcredit") and o.get("talk"): return any(V.rule(n) for n in o["ids"])
        if k == "item": return bool(o.get("shared")) or not o.get("srcs")
        return False
    def objective_lines(self, q, part, inside=False):
        """A part's objectives, one line each: the addon's objective line (`.complete` ticks itself), and an instruction
        line only where keep_line says so. Where the objectives cannot be named by number: their instructions and a tick
        box (in the open world), or one line (in a run, whose step the 'finished inside' tick closes). No objectives on
        record: one line that says so. No quest text anywhere: the quest log has it."""
        cl = self.complete_lines(q, part)
        nm = qname(q)
        def say(t): return ">>|cRXP_WARN_%s:|r %s" % (nm, t) if inside else ">>" + t
        if any(o["kind"] == "unknown" for o in part["objs"]):
            return [">>|cRXP_WARN_%s:|r objectives not on record: see your quest log" % nm] + cl
        if any(l.startswith("+") for l in cl):
            ds = [d_ for d_ in (describe(o, True) for o in part["objs"]) if d_]
            if inside: return [say("; ".join(ds) or "see your quest log")]
            return [say(d_) for d_ in ds] + cl
        return [say(d_) for d_ in (describe(o, True) for o in part["objs"] if self.keep_line(o)) if d_] + cl
    def complete_lines(self, q, part):
        """`.complete` lines for one part of a quest. Whole quest in one place: every objective. Part of a mixed quest:
        the objective numbers are only reliable when all objectives are of one kind; otherwise a tick box."""
        total = self.i["nobj"][q]
        if all(o.get("synthetic") for o in part["objs"]): return ["+Tick this when you have done this part of %s" % qname(q)]
        if len([p_ for p_ in self.i["parts"][q] if not all(o.get("synthetic") for o in p_["objs"])]) == 1:
            return [".complete %d,%d" % (q, n) for n in range(1, total + 1)]
        if part["order_known"]:
            return [".complete %d,%d" % (q, o["idx"]) for o in part["objs"] if not o.get("synthetic")]
        return ["+Tick this when that part of %s is done (the objective numbering of this quest is not known)" % qname(q)]
    def mob_lines(self, part):
        names = []
        for o in part["objs"]:
            if o["kind"] in ("creature", "killcredit") and not o.get("talk"):
                for n in o["ids"][:3]:
                    nm = lua_safe((D.N.get(n) or {}).get("1"))
                    if nm and "," not in nm and nm not in names and not internal(nm): names.append(nm)
            elif o["kind"] == "item":
                for kind, sid, nm, _r in (o.get("srcs") or [])[:3]:
                    if kind == "npc" and "," not in nm and nm not in names: names.append(nm)
        return [".mob " + n for n in names[:5]]
    def out_objective(self, a):
        q, part = a.q, a.part
        # the quest comes from an NPC that needs a standing or a condition: its work is a side step, so that a
        # character who could not get the quest is not held here
        lines = [NEXT_MAIN] if q in self.gated_start or q in self.sideq else []
        pins, k_ = [], 0
        while len(pins) < 5 and any(k_ < len(o["pins"]) for o in part["objs"]):       # first pin of each objective, then the second, ...
            for o in part["objs"]:
                if k_ < len(o["pins"]) and o["pins"][k_] not in pins: pins.append(o["pins"][k_])
            k_ += 1
        pins = [p for p in pins if D.AREA2MAP.get(p[0])]
        if pins:
            m = D.AREA2MAP[pins[0][0]]
            lines.append(".goto %d,%.1f,%.1f" % (m, pins[0][1], pins[0][2]))      # arrow and pin; the rest are pins only
            for p in pins[1:5]:
                if D.AREA2MAP.get(p[0]) == m: lines.append(".goto %d,%.1f,%.1f,0" % (m, p[1], p[2]))
            lines += self.travel(Loc("world", area=pins[0][0], x=pins[0][1], y=pins[0][2]))
        elif any(o.get("bring") for o in part["objs"]):
            pass
        else:
            self.i["gaps"].append((q, "open-world objective with no location on record"))
            lines.append(">>|cRXP_WARN_No location on record for this: go by your quest log and your map|r")
        lines += self.dependent_lines(q) + self.cond_lines([a])
        if q in self.sideq: lines.append(">>|cRXP_WARN_%s|r" % lua_safe(self.sideq[q]))
        if q in CFG.OBJ_NOTES: lines.append(">>|cRXP_WARN_%s|r" % lua_safe(CFG.OBJ_NOTES[q]))
        for o in part["objs"]:
            d_ = describe(o, True)
            if d_ and not o.get("talk") and o.get("rank") in ("elite", "rare elite", "boss"): lines.append(">>|cRXP_WARN_%s is %s: bring help|r" % (lua_safe(o["name"]), o["rank"]))
            if d_ and o["kind"] == "item":
                # the item drops from elites (Foreman Thistlenettle, the undead miners)
                el = [nm for kind, sid, nm, _r in (o.get("srcs") or [])[:3] if kind == "npc" and ((D.N.get(sid) or {}).get("6") or 0) in (1, 2)]
                if el: lines.append(">>|cRXP_WARN_%s %s elite: bring your group|r" % (" and ".join(el), "is" if len(el) == 1 else "are"))
        if pins and q in self.i["coreset"] and self.near_dungeon(pins[0]):
            lines.append(">>|cRXP_WARN_This is at the dungeon itself (outside the entrance, or in the open part of it): do it on the way in|r")
        if q in self.gated_start or q in self.sideq: lines.append(">>|cRXP_WARN_This step closes by itself when you do the next one.|r")
        lines += self.objective_lines(q, part) + self.mob_lines(part)
        self.step(lines, self.wq(q))
    def near_dungeon(self, pin):
        w = D.world(*pin)
        for (a, x, y) in self.i["entrance"]:
            e = D.world(a, x, y)
            if w and e and dist(w, e) <= 700.0: return True
        return False
    def odd_accept(self, a):
        """An accept with no usable NPC/object location: item-started in the open world, or nothing on record."""
        q, loc = a.q, a.loc
        lines = []
        if loc.kind == "item" and loc.cls == "world":
            pins = cluster_pins(loc.pins)
            m = D.AREA2MAP.get(pins[0][0]) if pins else None
            if m:
                lines.append(".goto %d,%.1f,%.1f" % (m, pins[0][1], pins[0][2]))      # arrow and pin; the rest are pins only
                lines += self.travel(Loc("world", area=pins[0][0], x=pins[0][1], y=pins[0][2]))
            srcs = drop_sources(loc.id, 3)[0]
            if srcs and all(s_[0] == "object" for s_ in srcs):
                # it lies on the ground or in a container (Henrig Lonebrow's Journal)
                lines.append(">>Click %s to get {icon:%d}[|cRXP_LOOT_%s|r], then use it to start the quest" %
                             (" or ".join("|cRXP_PICK_%s|r" % s_[2] for s_ in srcs), loc.id, loc.name))
            else:
                lines.append(">>Get {icon:%d}[|cRXP_LOOT_%s|r] from %s, then use it to start the quest" %
                             (loc.id, loc.name, ", ".join(SRC_COLOR[s_[0]] % s_[2] for s_ in srcs) or "its source"))
            lines += self.cond_lines([a]) + self.level_gate(q) + [".collect %d,1,%d" % (loc.id, q), ".accept %d >>Accept %s" % (q, qname(q)), ".use %d" % loc.id]
        else:
            where = " (it should be in %s)" % D.area_name(loc.area) if loc.area and loc.area > 0 else ""
            self.i["gaps"].append((q, "no starting place on record"))
            lines.append(">>|cRXP_WARN_The database has no starting place for this quest%s.|r" % where)
            lines += self.accept_lines(a)
        self.step(lines, self.wq(q))
    def odd_turnin(self, a):
        q, loc = a.q, a.loc
        where = " (it should be in %s)" % D.area_name(loc.area) if loc.area and loc.area > 0 else ""
        self.i["gaps"].append((q, "no hand-in place on record"))
        lines = [NEXT_MAIN] if q in self.gated_start or q in self.sideq else []
        lines += [">>|cRXP_WARN_The database has no hand-in place for this quest%s.|r" % where]
        lines += self.cond_lines([a])
        lines += self.turnin_lines(a)
        self.step(lines, self.wq(q))

    def short_note(self, loc):
        r = npc_rule(loc)
        return ", who %s" % r["short"] if r else ""

    # ---- another dungeon first
    def foreign_segment(self, seg):
        e = seg["dungeon"]
        ename = dname(e)
        by_who = collections.OrderedDict()                 # one step per race or class filter
        for a in seg["acts"]: by_who.setdefault(self.wq(a.q), []).append(a)
        for who_, acts_ in by_who.items():
            lines = [">>|cRXP_WARN_Not here: this part is done inside %s.|r Use the guide for %s, then come back. Tick the lines to go on without it; what depends on them cannot be done" % (ename, ename)]
            for a in acts_:
                if a.kind == "accept":
                    if a.loc.kind == "item":
                        srcs = drop_sources(a.loc.id, 2)[0] if a.loc.id else []
                        frm = " from " + " or ".join(s_[2] for s_ in srcs) if srcs else ""
                        lines.append(".accept %d >>Accept %s (starts from {icon:%d}[|cRXP_LOOT_%s|r]%s, inside %s)" % (a.q, qname(a.q), a.loc.id, a.loc.name, frm, ename))
                    else: lines.append(".accept %d >>Accept %s (inside %s%s)" % (a.q, qname(a.q), ename, ", from " + a.loc.name + self.short_note(a.loc) if a.loc.name else ""))
                elif a.kind == "turnin": lines.append(".turnin %d >>Turn in %s (inside %s%s)" % (a.q, qname(a.q), ename, ", to " + a.loc.name + self.short_note(a.loc) if a.loc.name else ""))
                else:
                    lines += [l_.replace(">>", ">>Inside %s: " % ename, 1) if l_.startswith(">>") else l_ for l_ in self.objective_lines(a.q, a.part)]
            self.step(lines, who_)
        self.zone, self.where_who, self.dirty = None, {}, False

    # ---- the run
    def wing(self, names):
        """The wing of a dungeon (dq_config.WINGS) a line belongs to, as a tag: "[UBRS] "."""
        w = CFG.WINGS.get(self.i["id"], {})
        for n_ in names:
            if n_ and n_ in w: return "|cRXP_WARN_[%s]|r " % w[n_]
        return ""
    def obj_names(self, o):
        out = [o.get("name")]
        for i_ in o.get("ids") or []:
            rec = (D.O if o["kind"] == "object" else D.N).get(i_) or {}
            out.append(clean(rec.get("1")))
        out += [t_[2] for t_ in o.get("srcs") or []]
        return out
    def place(self, a):
        """Where a pickup or hand-in of the run is made, after the NPC's name: inside, or at the door (step out and
        straight back in)."""
        return ", at the door: step out, same instance" if getattr(a, "door", False) else ""
    def by_whom(self, loc, a, more=()):
        """The NPC or object of a pickup or hand-in in the run, and what else the line says (the XP first, as readers of
        this file take it from "(+N XP"), in one parenthesis."""
        w_ = "click |cRXP_PICK_%s|r" % loc.name if loc.kind == "object" else "|cRXP_FRIENDLY_%s|r" % loc.name if loc.kind == "npc" and loc.name else ""
        t_ = "; ".join(x_ for x_ in list(more) + [w_ + self.place(a) if w_ else ""] if x_)
        return " (%s)" % t_ if t_ else ""
    def xp_word(self, q):
        x = xp_of(q)
        return ["+%s XP" % fmt_xp(x)] if x else []
    def run_quest(self, q, lst, pre_tins):
        """One quest's lines in its run step: the pickup, the objectives and the hand-in, one line each, each ticking
        itself. A line of its own, headed by the quest's name, only for what those lines cannot say (a condition of the
        NPC, a note, an objective the game does not name). No quest text: the quest log has it.
        Returns (wing, lines, [(NPC, verdict kind)]); the run step puts a quest's lines under its wing's line."""
        info = self.i
        nm = qname(q)
        def say(t): return ">>|cRXP_WARN_%s:|r %s" % (nm, t)
        lines, verdicts = [], []
        acc = next((a for a in lst if a.kind == "accept"), None)
        tin = next((a for a in lst if a.kind == "turnin"), None)
        objs = [a for a in lst if a.kind == "obj"]
        names = [x_.loc.name for x_ in [acc, tin] + pre_tins if x_] + [n_ for a in objs for o in a.part["objs"] for n_ in self.obj_names(o)]
        wing = self.wing(names)
        for pt in pre_tins:
            lines.append(".turnin %d >>Turn in %s first%s" % (pt.q, qname(pt.q), self.by_whom(pt.loc, pt, self.xp_word(pt.q))))
        if acc:
            loc = acc.loc
            if q in NOTES: lines.append(say(lua_safe(NOTES[q])))
            cn = CFG.CHAIN_NOTES.get(info["id"], {}).get(q)
            if cn: lines.append(say(lua_safe(cn)))
            lines += self.bring_line(q)
            req = D.Q[q].get("4") or 1
            if req > self.level0:
                lines.append(".xp %d >>|cRXP_WARN_%s:|r needs level %d%s" % (req, nm, req, " by the database (%s)" % lua_safe(CFG.LEVEL_NOTE[q]).rstrip(".") if q in CFG.LEVEL_NOTE else ""))
            if loc.kind == "item":
                srcs = drop_sources(loc.id, 2)[0] if loc.id else []
                if not srcs: info["gaps"].append((q, "starts from an item with no source on record; presumed to drop inside"))
                frm = " or ".join(SRC_COLOR[s_[0]] % s_[2] for s_ in srcs) or "a source not on record (presumed inside)"
                lines += [".collect %d,1,%d" % (loc.id, q), ".accept %d >>Accept %s (use the item; from %s)" % (q, nm, frm), ".use %d" % loc.id]
            elif loc.note == "nostart":
                info["gaps"].append((q, "no starting place on record; presumed to start inside"))
                lines.append(".accept %d >>Accept %s (starting place not on record: presumed inside)" % (q, nm))
            else:
                r = npc_rule(loc)
                if r:
                    lines += [say(l_[2:]) for l_ in self.verdict_lines(r, [q], inside=True)]
                    verdicts.append((loc.name, r["kind"]))
                lines.append(".accept %d >>Accept %s%s" % (q, nm, self.by_whom(loc, acc)))
                if loc.kind == "npc" and loc.name and "," not in loc.name: lines.append(".target " + loc.name)
        if q in CFG.OBJ_NOTES and (objs or not info["parts"].get(q)): lines.append(say(lua_safe(CFG.OBJ_NOTES[q])))
        for a in objs:
            for o in a.part["objs"]:
                if o["kind"] == "unknown": info["gaps"].append((q, "no objectives on record; the step says to see the quest log"))
                elif not o.get("ds") and o["kind"] in ("creature", "killcredit", "object", "item"):
                    info["gaps"].append((q, "objective \"%s\" has no location on record; presumed inside" % o["name"]))
            lines += self.objective_lines(q, a.part, inside=True) + self.mob_lines(a.part)
        if tin:
            loc = tin.loc
            for e, part in info["elsewhere"].get(q, []):
                ds = [d_ for d_ in (describe(o, True) for o in part["objs"]) if d_]
                lines.append(say("also needs, from %s: %s" % (dname(e), "; ".join(ds) or "part of its objectives")))
            if info["bring"].get(q) and not info["parts"].get(q):
                lines += self.bring_line(q) + [".complete %d,%d" % (q, o["idx"]) for o in info["bring"][q]]
            if loc.note == "noend":
                info["gaps"].append((q, "no hand-in place on record; presumed to be handed in inside"))
                lines.append(".turnin %d >>Turn in %s (%s)" % (q, nm, "; ".join(self.xp_word(q) + ["hand-in place not on record: presumed inside"])))
            else:
                r = npc_rule(loc)
                if r and not (acc and acc.loc.kind == "npc" and acc.loc.id == loc.id):
                    lines += [say(l_[2:]) for l_ in self.verdict_lines(r, [q], inside=True)]
                    verdicts.append((loc.name, r["kind"]))
                lines.append(".turnin %d >>Turn in %s%s" % (q, nm, self.by_whom(loc, tin, self.xp_word(q))))
                if loc.kind == "npc" and loc.name and "," not in loc.name: lines.append(".target " + loc.name)
            if q in CFG.CONTINUES: lines.append(say(lua_safe(CFG.CONTINUES[q])))
        return wing, lines, verdicts
    def run_segment(self, seg):
        """A run: one step with everything inside, one line per pickup, objective and hand-in (each ticks itself), and a
        step to tick when the group is finished inside, which closes it. A race or class quest has its lines in a step
        of its own beside it, shown only to those characters. So a character sees at most three steps in a run: the
        run's step, the one for their race or class, and the tick. Side steps still open are closed before it."""
        info, did, name = self.i, self.i["id"], self.display
        n = seg["n"]
        label = "%s_run%d" % (self.abbr, n)
        if self.pending: self.flush()
        gl = []
        for (a, x, y) in info["entrance"][:2]:
            m = D.AREA2MAP.get(a)
            if m: gl.append(".goto %d,%.1f,%.1f%s" % (m, x, y, "" if not gl else ",0"))
        header = gl + [">>|cRXP_WARN_The run: %s|r" % name]
        byq = collections.OrderedDict()
        for a in seg["acts"]: byq.setdefault(a.q, []).append(a)
        # a lead-in handed in to the NPC that gives its follow-up in this run: hand-in first, with the follow-up's lines
        pre_tin = collections.defaultdict(list)
        for q, lst in list(byq.items()):
            t_ = D.Q[q].get("27")
            if [a.kind for a in lst] == ["turnin"] and t_ in byq:
                acc_t = next((a for a in byq[t_] if a.kind == "accept"), None)
                if acc_t and acc_t.loc.kind == lst[0].loc.kind and acc_t.loc.id == lst[0].loc.id and self.wq(q) == self.wq(t_):
                    pre_tin[t_].append(lst[0]); del byq[q]
        # per race or class filter, per wing (quests with no wing first, then the wings in the order the run meets them)
        # The order inside a step does not matter in play (every line is on screen and ticks itself), but a quest's lines
        # never come before those of a quest of the run it needs (a prerequisite, its parent, the lead-in to it).
        # Within that, a quest without a wing first, then the wings in the order the run meets them.
        built = collections.OrderedDict((q, self.run_quest(q, lst, pre_tin.get(q, []))) for q, lst in byq.items())
        wrank = {}
        for q, (wg_, _l, _v) in built.items():
            if wg_: wrank.setdefault(wg_, len(wrank) + 1)
        qs_ = list(built)
        def needs_(q):
            a_, g_, p_ = M.prereqs(q)
            lead_ = [x_ for x_ in qs_ if D.Q[x_].get("27") == q]
            return {x_ for x_ in list(a_) + list(g_) + [p_] + lead_ if x_ in built and qs_.index(x_) < qs_.index(q)}
        order_, left_ = [], list(qs_)
        while left_:
            q = min((x_ for x_ in left_ if needs_(x_) <= set(order_)), key=lambda x_: (wrank.get(built[x_][0], 0), qs_.index(x_)))
            order_.append(q); left_.remove(q)
        groups = collections.OrderedDict()
        for q in order_:
            wg_, l_, v_ = built[q]
            g_ = groups.setdefault(self.wq(q), ([], []))
            g_[0].append((wg_, l_)); g_[1].extend(v_)
        whos = sorted(groups, key=lambda w_: w_ != "")
        run_who = "" if "" in groups else "/".join(sorted({p_ for w_ in whos for p_ in w_.split("/")}))
        for c in sorted(VALID):
            k_ = [w_ for w_ in whos if w_ and c in W.covers(w_)]
            if len(k_) > 1: RUN_NOTES.append("%s run %d: one character sees %d race or class steps (%s)" % (name, n, len(k_), ", ".join(k_)))
        for i_, w_ in enumerate(whos or [run_who]):
            parts_, verdicts = groups.get(w_, ([], []))
            seen_, body, at_ = set(), [], self.wing_tag       # (a wing's own guide: no line for its own wing)
            for wg_, lines in parts_:
                if wg_ and wg_ != at_ and lines: body.append(">>" + wg_.strip()); at_ = wg_
                for l_ in lines:
                    # one NPC for several quests; a note two quests share (the same NPC's condition) once
                    k_ = re.sub(r"^>>\|cRXP_WARN_[^|]*:\|r ", ">>", l_) if l_.startswith(">>") else l_
                    if k_ in seen_ and (l_.startswith((".target ", ".mob ")) or k_ != l_): continue
                    seen_.add(k_); body.append(l_)
            for nm_, kind_ in verdicts: self.verdict_steps.append((self.steps + 1, nm_, kind_))
            self.step(["#completewith " + label] + (header if i_ == 0 or "" not in groups else []) + body, w_)
        self.step(["#label " + label,
                   "+Tick this when you are finished inside %s; what is not done stays in your quest log" % name], run_who)
        self.zone, self.where_who, self.dirty = None, {}, False
        self.hinted = False
        self.after_run = True

def standing_lines(info, segs):
    """One overview line per standing the guide's quest givers and takers need (NPC verdicts, faction_rules.json):
    who needs it, which quests, how far short the leveling guides leave a character, and where sources disagree."""
    by = collections.OrderedDict()
    for seg in segs:
        for a in seg["acts"]:
            if a.kind not in ("accept", "turnin"): continue
            r = npc_rule(a.loc)
            if r and r["kind"] == "reputation":
                e = by.setdefault((r["faction_id"], r["faction"], r["standing"]), {"npcs": [], "quests": []})
                if a.loc.name not in e["npcs"]: e["npcs"].append(a.loc.name)
                if a.q not in e["quests"]: e["quests"].append(a.q)
    out = []
    for (fid, fac, standing), e in by.items():
        npcs = e["npcs"][0] if len(e["npcs"]) == 1 else ", ".join(e["npcs"][:-1]) + " and " + e["npcs"][-1]
        t = "%s talk%s to you only from %s with %s; a new character starts below it. Quests given or taken there: %s." % (
            npcs, "s" if len(e["npcs"]) == 1 else "", standing, fac, "; ".join(qname(q) for q in e["quests"]))
        if V.short_of.get(fid): t += " The leveling guides leave a character %s short of %s." % (V.short_of[fid], standing)
        t += " Their steps are side steps: below %s, go on without them." % standing
        if any(V.disputed.get(q) == fid for q in e["quests"]):
            t += " Sources disagree on these dungeon quests: two guides say %s, unverified player reports say Friendly." % standing
        out.append(">>|cRXP_WARN_Needs %s with %s:|r %s" % (standing, fac, lua_safe(t)))
    return out

# reasons for leaving a quest out that the overview names (the rest are listed in DUNGEON-GUIDES.md)
SHOWN_REJECTS = ("class quest", "needs a profession", "needs reputation", "Dungeon Set 2", "needs level 60")

def plan_units(did):
    """A dungeon's plan and its guides: one guide, or one per run (and per wing) where it has more (split_units)."""
    info = plan_dungeon(did)
    if len(split_units(info)) > 1:
        info = plan_dungeon(did, True)
    info["units"] = split_units(info)
    name, band = info["name"], info["band"]
    prev, prev_sort, n = None, None, 0
    for u in info["units"]:
        seen_ = set(a.q for s_ in u["segs"] for a in s_["acts"])
        u["quests"] = [q for q in info["quests"] if q in seen_]
        everyone = [q for q in u["quests"] if not W.tag(q)]
        reqs = [D.Q[q].get("4") or 1 for q in everyone]
        lv = min(band[0], max(reqs)) if reqs else (prev if prev is not None else band[0])
        u["level0"] = lv if prev is None else max(lv, prev)
        # its place in the menu: the level at which every quest it picks up can be taken (within the dungeon's band)
        acc = [D.Q[a.q].get("4") or 1 for s_ in u["segs"] for a in s_["acts"] if a.kind == "accept" and not W.tag(a.q)]
        srt = max([u["level0"]] + [min(band[1], x) for x in acc])
        u["sort"] = srt if prev_sort is None else max(srt, prev_sort)
        prev, prev_sort = u["level0"], u["sort"]
        u["display"] = dict(CFG.WING_GUIDES.get(did, [])).get(u["wing"], name)
        for s_ in u["segs"]:
            if s_["kind"] == "run": n += 1; s_["n"] = n                # run labels unique across the dungeon's guides
    info["level0"] = info["units"][0]["level0"]
    return info

def entrance_needed(u):
    """A guide that picks a quest up, does its work in the run and hands it in at the same spot, with no step in
    between that goes elsewhere (a later run's guide starts like that): it needs a step to the entrance, or nothing
    but side steps would stand between the pickup and the hand-in."""
    segs_ = u["segs"]
    ri = next((i for i, s in enumerate(segs_) if s["kind"] == "run"), None)
    if ri is None: return False
    before = [a for s in segs_[:ri] for a in s["acts"]]
    after = [a for s in segs_[ri + 1:] for a in s["acts"]]
    ran = {a.q for a in segs_[ri]["acts"] if a.kind == "obj"}
    for i, a in enumerate(before):
        if a.kind != "accept" or a.loc.cls != "world" or a.q not in ran or act_who(a): continue
        t = next((b for b in after if b.kind == "turnin" and b.q == a.q and b.loc.cls == "world"), None)
        pa, pt = act_pos(a), act_pos(t) if t else None
        if pa is None or pt is None or dist(pa, pt) > 100.0: continue
        between = before[i + 1:] + after[:after.index(t)]
        if not any(act_pos(b) is not None and not act_who(b) and dist(act_pos(b), pa) > 100.0 for b in between): return True
    return False

def write_unit(info, ui, nlab):
    """One guide of a dungeon (info["units"][ui]): overview, level step, its open-world work, its run, its hand-ins."""
    did, name, band = info["id"], info["name"], info["band"]
    units = info["units"]
    u = units[ui]
    first, last = ui == 0, ui == len(units) - 1
    quests = u["quests"]
    core = [q for q in info["core"] if q in quests]
    limited = [q for q in quests if W.tag(q)]                   # race- or class-limited: steps shown only to them
    everyone = [q for q in quests if not W.tag(q)]
    reqs = [D.Q[q].get("4") or 1 for q in everyone] or [band[0]]
    level0 = u["level0"]
    w = Writer(info, level0, u["display"], u["wing"], nlab)
    sub = "13-29" if band[0] < 28 else ("30-49" if band[0] < 48 else "50-60")
    # '#forever': LoadGuide (GuideLoader.lua:661-681) enables an embedded guide only when its header holds
    # '#' .. addon.game, which is "FOREVER" on the Forever client (RXPGuides.lua:204-207). Without it no guide loads.
    # '#zdxdungeon': the dungeon and its band, read by the zone guide generator (its dungeon parts); the addon keeps it
    # as an unused field of the guide. '#next': the dungeon's next guide, opened when this one is finished.
    # '#zdxrun': the run of the dungeon's plan this guide belongs to (a wing's guides of one run share it): the zone
    # guide build puts one run's guides together again as one run (their work outside first, then the wings)
    head = ["#forever", "#name " + u["title"], "#group " + GROUP, "#subgroup Dungeons %s" % sub,
            "#zdxdungeon %d-%d %s" % (band[0], band[1], name)] + (["#zdxrun %d" % (u["run"] + 1)] if len(units) > 1 else []) + \
           (["#next " + units[ui + 1]["title"]] if not last else []) + [""]
    fol = info.get("follow", {})
    known = [xp_of(q) for q in everyone if xp_of(q)]
    unknown = len(everyone) - len(known)
    core_e = [q for q in core if q in everyone and q not in fol]
    pre = [q for q in everyone if q not in info["coreset"] and q not in info["crumbs"]]
    fol_e = [q for q in everyone if q in fol]
    crumbs = [q for q in quests if q in info["crumbs"]]
    disp = u["display"]
    # ---- overview (needs one tick, so it is read once)
    def pl(n, one, many): return "%d %s" % (n, one if n == 1 else many)
    if not info["quests"]:
        lines = [">>|cRXP_WARN_%s (dungeon level %d-%d): the database has no quest here that an Alliance character of any class can do.|r" % (name, band[0], band[1])]
    else:
        if not everyone:
            lines = [">>|cRXP_WARN_%s quests (Alliance). Dungeon level %d-%d.|r No quest here that every Alliance character can take; "
                     "the quests below are for some races or classes only." % (disp, band[0], band[1])]
        else: lines = [">>|cRXP_WARN_%s quests (Alliance). Dungeon level %d-%d.|r %s%s%s%s. %s" % (
            disp, band[0], band[1], pl(len(core_e), "quest for the dungeon", "quests for the dungeon"),
            ", " + pl(len(pre), "quest that has to be done first", "quests that have to be done first") if pre else "",
            ", " + pl(len(fol_e), "follow-up after the dungeon", "follow-ups after the dungeon") if fol_e else "",
            ", " + pl(len(crumbs), "optional lead-in", "optional lead-ins") if crumbs else "",
            "Known quest XP: %s%s." % (fmt_xp(sum(known)), " (%s no XP on record)" % pl(unknown, "quest has", "quests have") if unknown else "") if known else "No XP on record for these quests.")]
    if not first:
        lines.append(">>|cRXP_WARN_Do %s first:|r this guide goes on from where it ends." % units[ui - 1]["title"])
    if info["quests"]: lines.append(">>|cRXP_WARN_Nothing in this guide skips itself.|r A step ends when you do it or tick it")
    if info["quests"] and did in CFG.ENTRANCE_NOTE: lines.append(">>|cRXP_WARN_Entrance:|r %s" % lua_safe(CFG.ENTRANCE_NOTE[did]))
    if limited:
        # class and race quests: their steps carry the addon's filter and show only to that character
        by = collections.OrderedDict()
        for q in limited: by.setdefault(W.tag(q), []).append(q)
        lines.append(">>|cRXP_WARN_For some races or classes only (their steps show only to them; not in the numbers above):|r " + "; ".join(
            "%s: %s" % (Who.words(t_), ", ".join("%s%s" % (qname(q), xp_note(q)) for q in qs)) for t_, qs in by.items()))
    bring = []
    for q in quests:
        for o in info["bring"].get(q, []):
            bring.append("%s{icon:%d}[|cRXP_LOOT_%s|r] (%s)" % ("%dx " % o["count"] if o.get("count") else "", o["ids"][0], lua_safe(o["name"]), qname(q)))
    if bring: lines.append(">>|cRXP_WARN_Bring with you (bought, crafted, gathered or from the auction house):|r " + "; ".join(bring[:10]))
    if first:
        # what the dungeon's guides leave out: in its first guide
        if info["blocked"]:
            lines.append(">>|cRXP_WARN_Cannot be done from this guide:|r " + "; ".join("%s (%s)" % (qname(q), lua_safe(why)) for q, why in info["blocked"][:6]) +
                         (" and %d more" % (len(info["blocked"]) - 6) if len(info["blocked"]) > 6 else ""))
        inq = set(info["quests"])
        cls = [(q, r) for q, r in info["rejected"] if q not in inq and (r.startswith(SHOWN_REJECTS) or q in CFG.DROP or q in CFG.MOVED.get(did, {}))]
        if cls:
            lines.append(">>|cRXP_WARN_Not in this guide:|r " + "; ".join("%s (%s)" % (qname(q), r.replace("class quest (", "").rstrip(")") if r.startswith("class quest") else r) for q, r in cls[:8]) +
                         (" and %d more" % (len(cls) - 8) if len(cls) > 8 else ""))
        if info["skipped"]:
            lines.append(">>|cRXP_WARN_Left out as out of the way:|r " + "; ".join("%s%s" % (qname(q), xp_note(q)) for q, _ in info["skipped"][:6]))
    lines += standing_lines(info, u["segs"])
    lines.append("+Tick this to start" if info["quests"] else "+Tick this to close the guide")
    w.step(lines)
    if not info["quests"]:
        return head, w
    mx = max(reqs)
    if mx <= band[0]:
        txt = "the lowest level at which every quest here can be taken%s" % ("" if level0 >= band[0] else " (the dungeon itself is meant for %d and up)" % band[0])
    else:
        # some quests need more than the dungeon's own level: they say so on their own steps
        high = [q for q in everyone if (D.Q[q].get("4") or 1) > band[0]]
        low = max([D.Q[q].get("4") or 1 for q in everyone if (D.Q[q].get("4") or 1) <= band[0]] or [band[0]])
        txt = "the dungeon's level. Its quests can be taken from %d; %s need%s a higher level and say%s so on %s step" % (
            low, ", ".join(qname(q) for q in high[:3]) + (" and %d more" % (len(high) - 3) if len(high) > 3 else ""),
            "s" if len(high) == 1 else "", "s" if len(high) == 1 else "", "its" if len(high) == 1 else "their")
    w.step([".xp %d >>Reach level %d: %s" % (level0, level0, txt)])
    seen_run = not first
    go_in = len(units) > 1 and bool(info["entrance"]) and D.AREA2MAP.get(info["entrance"][0][0]) and entrance_needed(u)
    for seg in u["segs"]:
        if seg["kind"] == "out": w.out_segment(seg, seen_run)
        elif seg["kind"] == "foreign": w.foreign_segment(seg)
        else:
            if go_in:
                # the run's own arrow is on a side step: a plain step to the entrance (it closes on arrival)
                a_, x_, y_ = info["entrance"][0]
                w.step([".goto %d,%.1f,%.1f,20 >>Go to the entrance of %s" % (D.AREA2MAP[a_], x_, y_, disp)])
            w.run_segment(seg); seen_run = True
    if last and info["stuck"]:
        qs = sorted({a.q for a in info["stuck"]})
        w.step([">>|cRXP_WARN_The guide could not place these (data missing):|r " + "; ".join(qname(q) for q in qs[:8]), "+Tick this to finish"])
    if w.pending:
        # side steps still open: the guide's last step cannot close them (the guide is never past its last step),
        # so one step before it does
        w.flush()
    if last: w.step([">>|cRXP_WARN_%s is finished.|r Anything you skipped is still in your quest log" % disp, "+Tick this to close the guide"])
    else: w.step([">>|cRXP_WARN_%s is finished.|r Anything you skipped is still in your quest log. Next: %s" % (disp, units[ui + 1]["title"]),
                  "+Tick this to close the guide"])
    return head, w

def write_report(guides, build_id):
    R = []
    R.append("# Dungeon quest guides (Alliance)\n")
    R.append("Built from the QuestieDB data for WoW Forever (source checkout at the commit named in the repository README).")
    R.append("The file is `CustomDungeonGuides.lua`, group **%s** in the guide menu. Build `%s`.\n" % (GROUP, build_id))
    R.append("## How a guide runs\n")
    R.append("Each guide is one run through its dungeon: a dungeon that takes more runs has a guide per run, and Blackrock Spire and Dire Maul have a guide per wing a run goes through. The menu lists them in play order, numbered (lowest level first within each of the three level groups); a dungeon's next guide opens when its guide is finished, and says which guide to do first.\n")
    R.append("1. An overview step (tick it once), then a level step: the lowest level at which every quest in the guide can be taken.")
    R.append("2. Open-world steps: every pickup, and every quest that has to be done first, in travel order. A quest that needs a higher level than the guide's level step has its own level line in its pickup step.")
    R.append("3. The run: one step with every pickup, objective and hand-in inside, one line each (each ticks itself; the objective lines show the game's own objective text), and a step to tick when you are finished inside, which closes it. A race or class quest of the run has a step of its own beside it, shown only to those characters. Side steps still open are closed by a step of their own before the run, and no more than two are open at once, so no more than three steps are on screen at any point. No step shows the quest text: the quest log has it.")
    R.append("4. Hand-ins of what the run finished, and whatever they unlock. If the dungeon's own chains need another run, the next guide prepares and makes it.\n")
    R.append("Nothing skips itself. The addon's own skip conditions (`.isOnQuest`, `.isQuestComplete`, negative quest ids, level skips) are not used anywhere, so a step ends only when you do it or tick it. A hand-in you could not finish waits for you; tick it to move on, and the quest stays in your log.\n")
    R.append("## Install\n")
    R.append("The file goes in `World of Warcraft\\_forever_\\Interface\\AddOns\\RXPGuides\\`, and each of the four `.toc` files there (`RXPGuides.toc`, `RXPGuides_Vanilla.toc`, `RXPGuides_TBC.toc`, `RXPGuides_Mists.toc`) needs this as its last line:\n")
    R.append("    CustomDungeonGuides.lua [AllowLoadGameType camelot]\n")
    R.append("- `Install.bat` in the release zip does both.")
    R.append("- Restart the game afterwards (a `/reload` does not pick up a new file in the `.toc`).")
    R.append("- An addon update replaces the `.toc` files, so the line has to be added again afterwards (run `Install.bat` again). The guide file itself survives.\n")
    R.append("## What was not done or could not be checked\n")
    R.append("- **Checked by script, not every quest played.** Every step comes from the database. The file is checked by a separate script (commands, labels, order of prerequisites, every pickup handed in, places, level lines) and compiles as Lua; it loads in the game. Not every quest was played: lines that rest on Classic behaviour or on public pages say \"not checked on Forever\" or \"not checked in play\".")
    R.append("- **Loading.** On the Forever client the addon loads an embedded guide only when its header has a `#forever` line (`GuideLoader.lua` 661-681, `addon.game` is FOREVER). Every guide has one.")
    R.append("- **Data source.** Public QuestieDB source at the commit named in the repository README, not the copy that ships inside the game addon, which can be older or newer. A quest changed between the two follows the source.")
    R.append("- **Inside the dungeon.** No map pins, no boss order, no route. The run steps list what to kill, use and loot and stay on screen together.")
    R.append("- **The nine new dungeons.** Many of their quests have no XP, no start or hand-in place, or no objectives on record. Those steps say so in game and point to the quest log. \"Presumed inside\" means exactly that: a guess from the missing data.")
    R.append("- **Left out on purpose** (listed per guide below): class quests, profession quests, quests behind reputation, repeatable quests, the Dungeon Set 2 chain, seasonal quests, Horde quests, quests Questie marks as not in the game. Raids are not covered.")
    R.append("- **Shadowfang Keep** has no quest every Alliance character can take: its guide holds race and class quests only (Paladin, Warlock, Rogue). **Ragefire Chasm** has no guide: all six of its quests are Horde only.")
    R.append("- **Routing.** Order is worked out from straight-line distances on the map, zone by zone, under the chain order. It does not know flight paths, boats, the tram, hearthstone or mage portals, so the long chains (Blackrock Spire, Blackrock Depths, Sunken Temple, Stratholme) cross continents more than a player with a hearthstone would.")
    R.append("- **Shared items.** Where two quests in a guide want the same item, the step warns that each hand-in takes its own. Whether the item keeps dropping after the first count is full was not checked.")
    R.append("- **RestedXP's own dungeon guide** was not read (it is encrypted) and is not changed. These guides sit beside it as a separate group.\n")
    R.append("## NPCs that need a standing or a condition\n")
    R.append("From the NPC verdicts in `confirm_data/` (`npc_confirmed.json`, `faction_rules.json`). Every talk step at such an NPC prints the requirement. Out in the world it is a side step that closes when you do the next step, so it cannot hold the guide; inside a dungeon it already was one. Steps of the same quests at other NPCs say whose quest it is.\n")
    R.append("| Guide | Step | NPC | Needs |")
    R.append("|---|---|---|---|")
    for i, u, h, w in guides:
        for n, nm, kind in w.verdict_steps:
            r = V.rule(next((a.loc.id for s_ in i["segs"] for a in s_["acts"] if a.loc.kind == "npc" and a.loc.name == nm), None))
            R.append("| %s | %d | %s | %s |" % (u["title"], n, nm, (r or {}).get("short", kind)))
    R.append("")
    R.append("## The guides\n")
    R.append("| Guide | Dungeon | Level | Dungeon quests | Done first | Lead-ins | Steps | Known quest XP | Quests with no XP on record |")
    R.append("|---|---|---|---|---|---|---|---|---|")
    for i, u, h, w in guides:
        qs = u["quests"]
        known = [xp_of(q) for q in qs if xp_of(q)]
        pre = [q for q in qs if q not in i["coreset"] and q not in i["crumbs"]]
        R.append("| %s | %d-%d %s | %d | %d | %d | %d | %d | %s | %d |" % (u["title"], i["band"][0], i["band"][1], i["name"], u["level0"],
                 len([q for q in i["core"] if q in qs]), len(pre), len([q for q in qs if q in i["crumbs"]]), w.steps, fmt_xp(sum(known)), len(qs) - len(known)))
    plans = []
    for i, u, h, w in guides:
        if i not in plans: plans.append(i)
    tq = sum(len(i["quests"]) for i in plans)
    R.append("\nTotal: %d guides for %d dungeons, %d quest entries (a quest shared by two dungeons counts in both), %d steps.\n" % (
        len(guides), len(plans), tq, sum(w.steps for i, u, h, w in guides)))
    R.append("## What each dungeon's guides cannot do\n")
    for i in plans:
        out = []
        if not i["quests"]: out.append("- No quest in the database that an Alliance character of any class can do here.")
        foreign = sorted({dname(s_["dungeon"]) for s_ in i["segs"] if s_["kind"] == "foreign"})
        if foreign: out.append("- Needs work inside another dungeon first: %s. The guide stops on a step that says so; use that dungeon's guide, then come back." % ", ".join(foreign))
        els = sorted({dname(e) for q, lst in i["elsewhere"].items() for e, _p in lst})
        if els: out.append("- Has a quest with parts in other dungeons (%s). Those parts are named on the hand-in step, not walked." % ", ".join(els))
        if i["blocked"]: out.append("- Left out, chain not available: " + "; ".join("%s (%s)" % (qname(q), clean(why)) for q, why in i["blocked"]) + ".")
        by = collections.defaultdict(list)
        inq = set(i["quests"])
        for q, r in i["rejected"]:
            if r == "Horde only" or q in inq: continue
            by[r.split(" (")[0] if r.startswith("class quest") else r].append((q, r))
        for r in sorted(by):
            names_ = sorted({"%s%s" % (clean(D.Q[q].get("1")), " [" + rr.split("(")[1].rstrip(")") + "]" if rr.startswith("class quest") else "") for q, rr in by[r]})
            out.append("- Not included, %s: %s." % (r, "; ".join(names_[:14]) + (" and %d more" % (len(names_) - 14) if len(names_) > 14 else "")))
        if i["skipped"]: out.append("- Optional lead-ins left out: " + "; ".join("%s (%s)" % (qname(q), clean(why).split("left out: ")[-1]) for q, why in i["skipped"]) + ".")
        gaps = collections.OrderedDict()
        for q, g_ in i["gaps"]: gaps.setdefault((q, g_), 1)
        if gaps: out.append("- Data gaps (the step says so in game): " + "; ".join("%s: %s" % (qname(q), g_) for (q, g_) in gaps) + ".")
        bring = sorted({"%s%s for %s" % ("%dx " % o["count"] if o.get("count") else "", clean(o["name"]), qname(q)) for q in i["quests"] for o in i["bring"].get(q, [])})
        if bring: out.append("- Items to bring (trade goods: bought, crafted, gathered or from the auction house; the guide does not send you to farm them): " + "; ".join(bring) + ".")
        sh = i.get("shared_items") or {}
        if sh: out.append("- Same item wanted by more than one quest (each hand-in takes its own): " + "; ".join(
            "%s for %s%s" % (clean((D.I.get(it) or {}).get("1")), " and ".join(sorted({qname(q) for q in qs})),
                             " (two quests of this name)" if len({qname(q) for q in qs}) == 1 else "") for it, qs in sorted(sh.items())) + ".")
        if i["stuck"]: out.append("- Could not be placed at all: " + "; ".join(sorted({qname(a.q) for a in i["stuck"]})) + ".")
        R.append("### %d-%d %s (%s)\n" % (i["band"][0], i["band"][1], i["name"], ", ".join(u["title"] for u in i["units"])))
        R += out or ["- Nothing noted."]
        R.append("")
    with open(os.path.join(OUT, "DUNGEON-GUIDES.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(R) + "\n")

def main():
    os.makedirs(OUT, exist_ok=True)
    plans = [plan_units(did) for did in DUNGEONS]
    # the menu's order: within each level group (subgroup), by the level at which a guide's quests can all be taken,
    # then the dungeon table's order; a dungeon's guides keep their own order
    def group_of(info): return 0 if info["band"][0] < 28 else (1 if info["band"][0] < 48 else 2)
    entries = sorted((group_of(info), u["sort"], di, ui) for di, info in enumerate(plans) for ui, u in enumerate(info["units"]))
    for n, (_g, _l, di, ui) in enumerate(entries, 1):
        u = plans[di]["units"][ui]
        u["number"], u["title"] = n, "%02d. %s" % (n, u["display"])
    guides = []
    for info in plans:
        nlab = 0
        for ui, u in enumerate(info["units"]):
            head, w = write_unit(info, ui, nlab)
            nlab = w.nlab
            guides.append((info, u, head, w))
    guides.sort(key=lambda g_: g_[1]["number"])
    body = []
    for info, u, head, w in guides:
        body.append("RXPGuides.RegisterGuide(WithIcons([[\n" + "\n".join(head + w.L) + "\n]]))\n")
    text = "\n".join(body)
    build_id = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
    header = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dungeon_header.lua"), encoding="utf-8").read()
    # a saved guide name (an older build's "52-60 Blackrock Depths", or this form without its number) -> the guide it
    # lands on: the dungeon's first guide, or the first guide of that wing
    names = collections.OrderedDict()
    for info in plans: names.setdefault(info["name"], info["units"][0]["title"])
    for info in plans:
        for u in info["units"]: names.setdefault(u["display"], u["title"])
    names = "{" + ", ".join('["%s"] = "%s"' % kv for kv in names.items()) + "}"
    every = "{" + ", ".join('["%s"] = true' % u["title"] for i, u, h, w in guides) + "}"
    header = header.replace("@BUILD@", build_id).replace("@GROUP@", GROUP).replace("@NAMES@", names).replace("@ALL@", every)
    # what the game checks before it offers each quest, for AdaptiveQuests.lua (the zone guides write the same table,
    # with the zone generator's plan_pre.py; without that file the dungeon file is written without the table)
    pre_lua = ""
    zones_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "zones")
    if os.path.exists(os.path.join(zones_dir, "plan_pre.py")):
        sys.path.insert(0, zones_dir)
        import plan_pre
        pre_lua, _ = plan_pre.block(body, D.Q, D.N, D.O, lambda a: D.AREA_NAME.get(a) or "")
        pre_lua += "\n"
    with open(os.path.join(OUT, "CustomDungeonGuides.lua"), "w", encoding="utf-8", newline="\n") as f:
        f.write(header + "\n" + pre_lua + text)
    steps_of = {u["title"]: w.steps for i, u, h, w in guides}
    json.dump([dict(id=i["id"], name=i["name"], band=i["band"], level0=i["level0"], core=i["core"], quests=i["quests"],
                    crumbs={str(k): v for k, v in i["crumbs"].items()}, runs=i["runs"], steps=sum(steps_of[u["title"]] for u in i["units"]),
                    blocked=i["blocked"], rejected=i["rejected"], skipped=i["skipped"],
                    stuck=sorted({a.q for a in i["stuck"]}),
                    guides=[dict(title=u["title"], run=u["run"] + 1, wing=u["wing"], level0=u["level0"], sort=u["sort"],
                                 steps=steps_of[u["title"]], quests=u["quests"]) for u in i["units"]],
                    segs=[dict(kind=s["kind"], dungeon=s.get("dungeon"), acts=[(a.kind, a.q, a.loc.cls, a.loc.note) for a in s["acts"]]) for s in i["segs"]],
                    xp={str(q): xp_of(q) for q in i["quests"]}, names={str(q): qname(q) for q in i["quests"]})
               for i in plans], open(os.path.join(OUT, "dungeon_plan.json"), "w", encoding="utf-8", newline="\n"), indent=1)
    write_report(guides, build_id)
    tot_q = sum(len(i["quests"]) for i in plans); tot_s = sum(w.steps for i, u, h, w in guides)
    print("guides %d (%d dungeons), quests %d, steps %d, build %s" % (len(guides), len(plans), tot_q, tot_s, build_id))
    for i, u, h, w in guides:
        print("  %-32s level %2d (sort %2d)  %-26s core %2d  quests %2d  steps %3d  blocked %d  stuck %d" % (
            u["title"], u["level0"], u["sort"], i["name"], len([q for q in i["core"] if q in u["quests"]]), len(u["quests"]), w.steps,
            len(i["blocked"]), len(i["stuck"])))
    for n_ in RUN_NOTES: print("  note: " + n_)

if __name__ == "__main__":
    main()
