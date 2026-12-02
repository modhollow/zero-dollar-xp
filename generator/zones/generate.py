"""Generate RXPGuides zone guides from decoded QuestieDB data.

usage: generate.py <data_dir> <questiedb_dir> <questie_dir> <out_dir>
Inputs are read-only data; nothing from them is executed.
"""
import sys, re, json, math, collections, heapq

DATA, QDB, QUESTIE, OUT = sys.argv[1:5]
FACTION = "Alliance"
RACE_MASK = 1 | 4 | 8 | 64           # human, dwarf, night elf, gnome
FRIENDLY = ("A", "AH")
LOG_CAP = 40                          # quest log size on WoW Forever (observed in play)
CARRY_CAP = 5                         # quests carried out of the zone at one time (was LOG_CAP // 4 with a log of 20)
import os as _os
import builtins as _bi
_open0, _READ_FILES = _bi.open, []
def open(file, mode="r", *args, **kwargs):
    """(build cache) the builtin open(), noting every file opened for reading: the cache key holds their contents."""
    if isinstance(file, str) and not any(c_ in mode for c_ in "wax+"): _READ_FILES.append(_os.path.abspath(file))
    return _open0(file, mode, *args, **kwargs)
BATCH = float(_os.environ.get("BATCH", "0"))
OPTIMIZE = _os.environ.get("OPTIMIZE", "1") == "1"
SERVICES = _os.environ.get("SERVICES", "1") == "1"
# A quest is inefficient when the time it adds to the route (extra running plus its own kills and clicks) earns
# less XP than spending that time killing mobs of your level, and no kept quest depends on it.
DROP_FRAC = float(_os.environ.get("DROP_FRAC", "1.0"))
DROP_LOW = _os.environ.get("DROP_LOW", "1") == "1"    # efficiency first: a quest slower than grinding is dropped
# The final build of each guide searches its route ROUTE_TRIES more times, each from a different start (the nearest-first
# choice reads every distance with up to SEED_SPREAD of random noise), and keeps the fastest route that ends every part at
# the same level and adds no problem to the guide. The searches are seeded: the guides are the same on every run.
ROUTE_TRIES = int(_os.environ.get("CZG_ROUTE_TRIES", "6"))
SEED_SPREAD = 0.5
# The planner's weight on pure grinding (CZG_GRIND_WEIGHT, default 1.25): a quest is kept while it is up to this many times
# slower than grinding, since the XP it gives would otherwise be ground with no quest at all.
DROP_GRIND_WEIGHT = float(_os.environ.get("CZG_GRIND_WEIGHT", "1.25"))
# The final build tries each unit the efficiency test puts under DROP_TEST times grinding (divided by the weight): it is
# built again without it and the drop is kept when the run gains at least DROP_MIN_SEC (the estimate alone is often wrong:
# taking a quest out changes the route, and a quest that looks slow can save walking elsewhere, or the other way round).
DROP_TEST, DROP_MIN_SEC = 1.4, 60

# Eastern Kingdoms outdoor zones and cities: areaId -> name
ZONES = {
    1: "Dun Morogh", 12: "Elwynn Forest", 38: "Loch Modan", 40: "Westfall", 44: "Redridge Mountains",
    10: "Duskwood", 11: "Wetlands", 267: "Hillsbrad Foothills", 36: "Alterac Mountains",
    45: "Arathi Highlands", 33: "Stranglethorn Vale", 3: "Badlands", 8: "Swamp of Sorrows",
    47: "The Hinterlands", 51: "Searing Gorge", 4: "Blasted Lands", 46: "Burning Steppes",
    28: "Western Plaguelands", 139: "Eastern Plaguelands", 41: "Deadwind Pass",
    16591: "Riverglades", 85: "Tirisfal Glades", 130: "Silverpine Forest",
}
# Cities are not questing zones: no guide, but their NPCs must not be counted as part of the zone around them.
# Zones routed together because their quests cross between them: name -> areas
GROUPS = {"Hillsbrad Foothills and Alterac Mountains": {267, 36},
          # one guide: the Darrowshire chain goes back and forth between the two zones
          "Western and Eastern Plaguelands": {28, 139}}
CITIES = {1519: "Stormwind", 1537: "Ironforge", 1497: "Undercity", 1657: "Darnassus"}
# One quest table for both continents. More zones are added from JSON files: kalimdor_all.json next to this script by
# default, or the files named in CZG_CONFIG (separated by the path separator; CZG_CONFIG="" builds the table above alone):
# {"continent": "Kalimdor", "zones": {"17": "The Barrens"}, "groups": {"name": [areas]}, "cities": {"1657": "Darnassus"},
#  "width": {"17": 10133}, "bind_area": {"Ratchet": 392}, "hard_exclude": [ids], "bad_givers": ["name"]}
# Every file adds to the tables; nothing is replaced, so a quest that starts on one continent and ends on the other
# (or in a city) is seen by both guides, and one process plans and writes all guides.
CONTINENT = "Eastern Kingdoms"
CONTINENT_OF = {n: CONTINENT for n in list(ZONES.values()) + list(GROUPS)}      # zone or group name -> continent
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_cfg_env = _os.environ.get("CZG_CONFIG")
CONFIG_FILES = ([f for f in _cfg_env.split(_os.pathsep) if f] if _cfg_env is not None else
                [f for f in [_os.path.join(_HERE, "kalimdor_all.json")] if _os.path.exists(f)])
_CFG = {}
for _f in CONFIG_FILES:
    _c = json.load(open(_f, encoding="utf-8"))
    _cont = _c.get("continent", CONTINENT)
    for _a, _n in _c.get("zones", {}).items(): ZONES[int(_a)] = _n; CONTINENT_OF[_n] = _cont
    for _n, _v in _c.get("groups", {}).items(): GROUPS[_n] = {int(x) for x in _v}; CONTINENT_OF[_n] = _cont
    for _a, _n in _c.get("cities", {}).items(): CITIES[int(_a)] = _n
    for _k, _v in _c.items():               # every other key: tables are joined (keys are quest, area or zone names)
        if _k in ("continent", "zones", "groups", "cities"): continue
        if isinstance(_v, dict): _CFG.setdefault(_k, {}).update(_v)
        elif isinstance(_v, list): _CFG.setdefault(_k, []).extend(x for x in _v if x not in _CFG[_k])
        else: _CFG.setdefault(_k, _v)
# Classic XP needed per level (level -> XP to next). Forever kept the classic curve.
XP_TO_NEXT = [0, 400, 900, 1400, 2100, 2800, 3600, 4500, 5400, 6500, 7600, 8800, 10100, 11400, 12900, 14400,
              16000, 17700, 19400, 21300, 23200, 25200, 27300, 29400, 31700, 34000, 36400, 38900, 41400,
              44300, 47400, 50800, 54500, 58600, 62800, 67100, 71600, 76100, 80800, 85700, 90700, 95800,
              101000, 106300, 111800, 117500, 123200, 129100, 135100, 141200, 147500, 153900, 160400,
              167100, 173900, 180800, 187900, 195000, 202300, 209800]

def load(name):
    return {int(k): v for k, v in json.load(open(f"{DATA}/{name}.json")).items()}
Q, NPC, OBJ, ITEM = load("quest"), load("npc"), load("object"), load("item")

def pairs(path):
    return {int(a): int(b) for a, b in re.findall(r"\[(\d+)\]\s*=\s*(-?\d+)", open(path, encoding="utf-8").read())}
AREA2MAP = pairs(f"{QDB}/support/Forever/Zones/areaIdToUiMapId.lua")
PARENT = pairs(f"{QDB}/support/Forever/Zones/subZoneToParentZone.lua")

XP = {}
for f in ("xpDB-classic.lua", "xpDB-traces.lua"):  # traces (recorded on Forever) override classic
    for qid, lvl, xp in re.findall(r"\[(\d+)\]\s*=\s*\{(-?\d+),\s*(\d+)\}", open(f"{QDB}/support/Forever/QuestXP/{f}").read()):
        qid, lvl, xp = int(qid), int(lvl), int(xp)
        old = XP.get(qid)
        # a trace at 50/60/80% of the classic value was recorded by an over-levelled character: keep classic
        if old and old[0] == lvl and old[1] > 0 and any(abs(xp / old[1] - r) < 0.035 for r in (0.5, 0.6, 0.8)): continue
        XP[qid] = (lvl, xp)

_bl = open(f"{QUESTIE}/Database/Corrections/QuestieQuestBlacklist.lua", encoding="utf-8").read()
_bl_main = _bl[:_bl.index("QuestieQuestBlacklist.AQWarEffortQuests")]
BLACKLIST = {int(i) for i in re.findall(r"^\s*\[(\d+)\]\s*=\s*true\s*,", _bl_main, re.M)}
BLACKLIST |= {int(i) for i, v in re.findall(r"^\s*\[(\d+)\]\s*=\s*([^,\n]*Questie\.IsForever[^,\n]*),", _bl_main, re.M)
              if "not Questie.IsForever" not in v and " and " not in v}
# Quests the open-world route cannot satisfy that the data does not mark (found by checking the guides)
DUNGEON_AREAS = {int(i) for i in re.findall(r"^\s*\[(\d+)\]\s*=\s*\{\"", open(f"{QDB}/support/Forever/Zones/dungeons.lua", encoding="utf-8").read(), re.M)}
NOTES = {int(k): str(v) for k, v in _CFG.get("notes", {}).items()}                 # quest id -> warning on its objective step
ACCEPT_NOTES = {int(k): str(v) for k, v in _CFG.get("accept_notes", {}).items()}   # quest id -> warning where it is accepted
HANDIN_USE = {int(k): (int(v[0]), str(v[1])) for k, v in _CFG.get("handin_use", {}).items()}   # quest id -> [item, what it does]: item button on its hand-in step
QUEST_USE = {int(k): int(v) for k, v in _CFG.get("quest_use", {}).items()}         # quest id -> item to use during its work (item button on its objective steps)
ARRIVE = {str(k): str(v) for k, v in _CFG.get("arrive", {}).items()}               # zone name -> how to get there (first step)
FP_WAY_IN = {str(k): dict(v) for k, v in _CFG.get("fp_on_way_in", {}).items()}     # zone name -> {fp, npc, from}: a flight point the way in passes
OBJECTIVE_AREAS = {n: frozenset(int(x) for x in v) for n, v in _CFG.get("objective_areas", {}).items()}
# items that drop beyond what one quest needs, so two quests wanting them are collected in one sweep
# (config "stack_items"; the step asks for the summed count with .collect). Every other shared quest item keeps the
# one-quest-at-a-time rule: a drop that stops once one quest's count is reached cannot be stacked.
STACK_ITEMS = {int(x) for x in _CFG.get("stack_items", [])}
HARD_EXCLUDE = {338, 5060} | {int(x) for x in _CFG.get("hard_exclude", [])} | {int(x) for x in _os.environ.get("CZG_EXCLUDE", "").split(",") if x}                        # needs the four chapter quests, whose pages are rare world drops
BAD_GIVERS = {"Franclorn Forgewright"} | set(_CFG.get("bad_givers", []))      # only visible as a ghost
BAD_GIVER_IDS = {12126}                     # event-only NPC at Hearthglen
fixes = open(f"{QDB}/src/corrections/Forever/foreverQuestFixes.lua", encoding="utf-8").read() + \
        open(f"{QDB}/src/corrections/Forever/legacy/classicQuestFixes.lua", encoding="utf-8").read()
ITEM_FIRST = {int(i) for i in re.findall(r"itemObjectiveFirst\[(\d+)\]", fixes)}
OBJECT_FIRST = {int(i) for i in re.findall(r"objectObjectiveFirst\[(\d+)\]", fixes)}

# Drop rates. The file holds two tables for the same (item, mob) pairs: percentages scraped from Wowhead and the
# server table (cmangos). Wowhead counts every player who looted the mob, with or without the quest, so for a quest
# drop it can only be too low; the larger of the two is used. Where the server table is more than ten times the Wowhead
# figure neither can be trusted: the geometric mean is used, the pair is marked unsure and the step says so.
# Questie's hand corrections (itemDropCorrections.lua) are applied last: a number replaces the rate, the key WOWHEAD
# means "use the Wowhead figure for this pair".
DROP, DROP_UNSURE = {}, {}             # item -> {npc: percent};  (item, npc) -> (low, high) for pairs that disagree
_tabs, _tab, _cur = {"wowheadData": {}, "cmangosData": {}}, None, None
for line in open(f"{QDB}/support/Forever/DropTables/classicItemDrops.lua", encoding="utf-8"):
    m = re.search(r"\.(wowheadData|cmangosData)\s*=", line)
    if m: _tab, _cur = _tabs[m.group(1)], None; continue
    m = re.match(r"\s*\[(\d+)\]\s*=\s*\{", line)
    if m and _tab is not None: _cur = _tab.setdefault(int(m.group(1)), {}); continue
    m = re.match(r"\s*\[(\d+)\]\s*=\s*([\d.]+)", line)
    if m and _cur is not None: _cur[int(m.group(1))] = float(m.group(2))
_W, _C = _tabs["wowheadData"], _tabs["cmangosData"]
for _i in sorted(set(_W) | set(_C)):
    for _n in sorted(set(_W.get(_i, {})) | set(_C.get(_i, {}))):
        _w, _c = _W.get(_i, {}).get(_n), _C.get(_i, {}).get(_n)
        if _w and _c and _c > 10 * _w:
            DROP.setdefault(_i, {})[_n] = math.sqrt(_w * _c); DROP_UNSURE[(_i, _n)] = (_w, _c)
        elif _w or _c: DROP.setdefault(_i, {})[_n] = max(_w or 0, _c or 0)
_cur = None
for line in open(f"{QDB}/support/Forever/DropTables/itemDropCorrections.lua", encoding="utf-8"):
    m = re.match(r"\s*\[(\d+)\]\s*=\s*\{", line)
    if m: _cur = int(m.group(1)); continue
    m = re.match(r"\s*\[(\d+)\]\s*=\s*(DropKeys\.WOWHEAD|[\d.]+)", line)
    if m and _cur is not None:
        _n = int(m.group(1))
        _v = _W.get(_cur, {}).get(_n) if m.group(2).startswith("Drop") else float(m.group(2))
        if _v: DROP.setdefault(_cur, {})[_n] = _v; DROP_UNSURE.pop((_cur, _n), None)

def gray_level(cl):
    if cl <= 5: return 0
    if cl <= 39: return cl - cl // 10 - 5
    if cl <= 59: return cl - cl // 5 - 1
    return cl - 9

def zero_diff(cl):
    for top, zd in ((7, 5), (9, 6), (11, 7), (15, 8), (19, 9), (29, 11), (39, 12), (44, 13), (49, 14), (54, 15), (59, 16)):
        if cl <= top: return zd
    return 17

def mob_xp(cl, ml):
    """XP for one normal open-world kill: the plain Classic formula, also for mobs below your level.
    Observed in play: 125 XP per Gordunni Brute (database level 42-43) at level 51, not rested. Plain Classic gives
    120-140 there; the earlier "Forever pays 4-20% less below your level" factor gave 102-121, below what the game
    paid, so that factor is gone. One data point: /rxpxp kills collects more."""
    if ml >= cl: return (45 + 5 * cl) * (1 + 0.05 * min(ml - cl, 4))
    if ml <= gray_level(cl): return 0
    return (45 + 5 * cl) * (1 - (cl - ml) / zero_diff(cl))

# ---- time model (estimates) ----
# Zone widths in yards (height is 2/3 of width), from the Classic world map. Riverglades is assumed.
# Checked against the graveyards' world coordinates (RXPGuides SpiritHealerDB) and the free guides'
# waypoints: every zone with two or more matched points agrees within 1%, except the Eastern Plaguelands, whose
# Forever map is wider than the Classic one: 4,264 yards measured from four graveyards (Classic 3,871).
WIDTH = {12: 3470, 1: 4925, 40: 3500, 38: 2758, 44: 2171, 10: 2700, 11: 4135, 267: 3200, 36: 2800, 45: 3600,
         33: 6381, 3: 2488, 8: 2294, 47: 3850, 51: 2231, 4: 3350, 46: 2929, 28: 4300, 139: 4264, 41: 2500,
         16591: 3500, 85: 4519, 130: 4200}
WIDTH.update({int(k): float(v) for k, v in _CFG.get("width", {}).items()})
RUN_YPS, MOUNT_LEVEL, MOUNT_FACTOR = 7.0, 40, 1.6
KILL_SEC, TALK_SEC, HS_CAST, HS_COOLDOWN = 30, 8, 15, 3600

WATER = {int(a): v for a, v in _CFG.get("water", {}).items()}     # {"area": [[x1,y1,x2,y2], ...]} = islands reached by swimming
if 38 in ZONES: WATER.setdefault(38, [[47.7, 29.1, 49.7, 31.1], [47.4, 19.5, 49.4, 21.5], [50.8, 23.1, 52.8, 25.1], [53.2, 25.6, 55.2, 27.6]])   # Loch Modan: the islets with Bingles' tools (object positions from the data)
def wreg(p):
    for n_, b_ in enumerate(WATER.get(p[2], ())):
        if b_[0] <= p[0] <= b_[2] and b_[1] <= p[1] <= b_[3]: return n_
    return -1
def swims(a, b): return a[2] == b[2] and a[2] in WATER and wreg(a) != wreg(b)
def yards0(a, b):
    if a[2] != b[2]:                         # crossing into another map: the real way inside a grouped zone, else a rough allowance
        y_ = cross_map_yards(a, b) if TRAVEL else None
        return 1500.0 if y_ is None else y_
    w = WIDTH.get(a[2], 3500)
    return math.hypot((a[0] - b[0]) * w / 100.0, (a[1] - b[1]) * w / 150.0)
_YC = {}
def yards(a, b):
    """(memoised; the route search asks for the same pairs millions of times)"""
    k = (a, b)
    d = _YC.get(k)
    if d is None:
        if len(_YC) > 3000000: _YC.clear()
        d = _YC[k] = _yards(a, b)
    return d
def _yards(a, b):
    """Distance used for routing and time. A leg onto or off an island counts its water part (up to 900 yd) 2.4 times:
    swimming is about 4.7 yd/s against 11.2 mounted."""
    d = yards0(a, b)
    return d + min(d, 900.0) * 1.4 if swims(a, b) else d
# ---- what an objective costs (estimates) ----
PICK_SEC = 12             # each further object of a kind you collect: walk up, click, loot
ELITE_KILL = 3.0          # an elite takes about three times as long as a normal mob of its level
ASSUMED_DROP = 35.0       # booked when the data has no drop rate; the step then says "drop rate not known"
LOW_DROP = 15.0           # booked for a quest item whose only figure is under 5%: such figures count players without the quest
WALK_YPS = 2.5            # an escorted NPC walks
USE_SEC = 15              # using the quest's own item on each mob before the kill
GRIND_WALK = 8            # walking from one mob to the next while grinding
# Kills on the way: the mobs of a kill or loot objective already in the log that stand within ONWAY_YD yards of the
# planned route (the leg to a stop, or the spawns walked at a kill step) are killed in passing, at least ONWAY_MIN of
# them, when that saves time (build_zone, "Kills on the way"). CZG_ONWAY_YD=0 turns it off.
ONWAY_YD = float(_os.environ.get("CZG_ONWAY_YD", "80"))
ONWAY_MIN = 2
ONWAY_PULL = 10.0         # a mob passed this close comes to you: its detour counts from there
UP_LEVEL = 0.2            # a mob above you takes this much longer per level
DOWN_LEVEL = 0.08         # and one below you this much less (never under 60% of the time)
# Whether a quest can be taken is the game's own gate: its required level (field 4), fields 33/34 and its
# prerequisites. The quest level only defers a pickup: one more than QUEST_ABOVE levels above the character waits until
# the character is within that (it is not dropped). Difficulty below that is a cost: a kill above your level takes
# UP_LEVEL longer per level, mobs more than 2 levels above you are done last (more than 4: not at all) and the step's
# level-band line says so. It was 3, which kept every Un'Goro, Azshara, Felwood and Blasted Lands quest (quest levels
# 53-58, required 45-50) closed below 52 and put a 468,853 XP grind before Blasted Lands.
QUEST_ABOVE = int(_os.environ.get("CZG_QUEST_ABOVE", "5"))
EFF_KEEP = 0.75           # a quest is dropped only when it pays under three quarters of grinding: the model's grind has
                          # no walk to a grind spot, no respawn wait and no rewards, so "about as good" means keep
BLIND_SEC = 240           # allowance for work the data cannot place (six minutes for an escort)
EVENT_SEC = 120           # a scripted event at the spot (quest special flag 2) that is not an escort
# Quest-class items that players do trade (the data has no "binds" field, so this is a hand list):
# the five Blasted Lands organs and the Encrypted Twilight Text.
ELITE_OPT_KILLS = 10      # a quest with up to this many expected elite kills is offered as an optional step, not counted
BUY_FROM = {}             # item id -> vendors outside the zone that sell it (filled while quests are read)
AH_QUEST_ITEMS = {8391, 8392, 8393, 8394, 8396, 20404} | {int(x) for x in _CFG.get("ah_quest_items", [])}
# Hand-set amounts for quests whose text is missing or wrong in the data: quest id -> {objective number: amount}
COUNTS = {5882: {1: 6}}
COUNTS.update({int(k): {int(a): int(b) for a, b in v.items()} for k, v in _CFG.get("counts", {}).items()})
TITLES = {"lord", "lady", "master", "captain", "chieftain", "chief", "overlord", "high", "king", "queen", "prince", "the", "elder"}

class _Later:
    """A list that is computed the first time it is looked at."""
    def __init__(self, fn): self._fn, self._v = fn, None
    def _get(self):
        if self._v is None: self._v = list(self._fn())
        return self._v
    def __iter__(self): return iter(self._get())
    def __len__(self): return len(self._get())
    def __bool__(self): return bool(self._get())
    def __contains__(self, x): return x in self._get()
    def __getitem__(self, i): return self._get()[i]
    def __add__(self, other): return self._get() + list(other)
    def __radd__(self, other): return list(other) + self._get()
    def __repr__(self): return repr(self._get())

def step_kills(o, qid, cond, log, since, at):
    """Kills an objective step still needs when the route reaches it; what it books is appended to `log`.
    Kills made since the quest was accepted on mobs this objective also wants count for it (kill and loot from one
    mob), in either order; a partly overlapping mob list counts in proportion. Two things do not carry over:
    - the same item for another quest: each hand-in takes its own copies, so the kill needs add up;
    - kills that only an optional quest asks for: a character without that quest does not make them."""
    total, each = 0, []
    for sub in (o.get("subs") or [o]):
        K, ks = sub.get("kills") or 0, set(sub.get("mobs") or ())
        if not ks: total += K; each.append(K); continue
        item = sub.get("eid") if sub.get("kind") == "item" else None
        have = claimed = 0.0
        for k2, n_, at2, c2, it2, q2, need2 in log:
            inter = ks.intersection(k2)
            if not inter: continue
            part = len(inter) / len(k2)
            if item is not None and it2 == item and q2 != qid: claimed += need2 * part
            if at2 >= since and n_ and not (c2 and not cond): have += n_ * part
        new = max(0, K - max(0, int(have - claimed)))
        log.append((tuple(sorted(ks)), new, at, cond, item, qid, K))
        total += new; each.append(new)
    return total, each
def kills_left(sub, qid, log, since):
    """Kills one objective (`sub`, of a quest the plan's character holds) still needs, by step_kills' count; books nothing."""
    K, ks = sub.get("kills") or 0, set(sub.get("mobs") or ())
    if not ks: return 0
    item = sub.get("eid") if sub.get("kind") == "item" else None
    have = claimed = 0.0
    for k2, n_, at2, c2, it2, q2, need2 in log:
        inter = ks.intersection(k2)
        if not inter: continue
        part = len(inter) / len(k2)
        if item is not None and it2 == item and q2 != qid: claimed += need2 * part
        if at2 >= since and n_ and not c2: have += n_ * part
    return max(0, K - max(0, int(have - claimed)))
def kill_xp(o, kills, each, lvl):
    """XP of an objective step's kills at level lvl: in a step covering several objectives, each objective's kills (`each`,
    from step_kills) at its own mobs' level, not every kill at the highest level of the step."""
    subs = o.get("subs")
    if subs and each and len(each) == len(subs):
        return sum(k * mob_xp(lvl, round(x.get("moblvl") or o["moblvl"])) for x, k in zip(subs, each))
    return kills * mob_xp(lvl, round(o["moblvl"]))
_HUB = {}
def in_hub(pts, area, yd=60.0):
    """Does any of these spawn records stand within `yd` yards of an NPC marked Alliance in the same area?"""
    if area not in _HUB:
        _HUB[area] = [p_ for n_ in NPC.values() if n_.get("13") == "A" for p_ in (area_map(n_.get("7")).get(str(area)) or []) if len(p_) >= 2]
    w = WIDTH.get(area, 3500); fx, fy = w / 100.0, w / 150.0
    return any(math.hypot((a_[0] - p_[0]) * fx, (a_[1] - p_[1]) * fy) <= yd for p_ in pts if len(p_) >= 2 for a_ in _HUB[area])
_DANGER = {}
NEW_NPC_ID = 200000        # NPC ids from here up are new in Forever (QuestieDB Forever data)
def danger_index(area):
    """Horde-only NPCs and hostile elites with a spawn in this area: (x, y, name, level)."""
    if area not in _DANGER:
        H, E = [], []
        for nid_, n in NPC.items():            # (the data's own order, as before: deterministic)
            pts = area_map(n.get("7")).get(str(area))
            if not pts or not n.get("1"): continue
            lv = n.get("5") or n.get("4") or 0
            if lv > 63: continue                  # placeholder level: an NPC you talk to
            # not warned about: the placeholder name "Unknown", and NPCs with spawn records in a capital city (event
            # spawns such as the Infernals of an invasion). A crowd of more than 60 elite records of a plain name
            # that reaches into an Alliance hub gets no elite warning either (Undying Laborer at Northshire). The Horde
            # warning is kept for crowds: Rog'mar Grunts and Tarren Mill Elites look alike in the data.
            if clean(n["1"]) == "Unknown" or any(str(c_) in area_map(n.get("7")) for c_ in CITIES): continue
            crowd_ = len(pts) > 60 and " the " not in clean(n["1"]) and in_hub(pts, area)
            if n.get("13") == "H" and crowd_:
                # records of a Horde town's guards near the town are "town" (its own warning), and a quest
                # target patrolling from a Horde town (Komuk) gets the ordinary Horde line: never the battle-event wording.
                # Records far from the town keep the old reading (Tarren Mill Elites inside Southshore).
                tw_ = [t_ for t_ in horde_towns(area) if any(clean(n["1"]) == g_ for g_, _ in t_[3])]
                if tw_:
                    w_ = WIDTH.get(area, 3500)
                    H += [(p_[0], p_[1], n["1"], lv, "town" if any(math.hypot((p_[0] - t_[0]) * w_ / 100.0, (p_[1] - t_[1]) * w_ / 150.0) <= 400 for t_ in tw_)
                           else crowd_) for p_ in pts]
                    continue
                if any(town_records(pts, t_, area, 500.0) for t_ in horde_towns(area)): crowd_ = False
            if n.get("13") == "H": H += [(p_[0], p_[1], n["1"], lv, crowd_) for p_ in pts]
            if crowd_: continue
            # not: a Forever record with no faction template and no mark (placeholder records named like
            # items, Electrostatic Discharge Shielding), nor a titled Horde-marked NPC of a scene (Muln Earthfury, Earthen Ring)
            if not n.get("13") and not n.get("12") and nid_ >= NEW_NPC_ID: continue
            if n.get("13") == "H" and n.get("14"): continue
            if (n.get("6") or 0) in (1, 2, 3) and n.get("13") not in ("A", "AH"):
                E += [(p_[0], p_[1], n["1"], lv, len(pts), bool(n.get("14"))) for p_ in pts]     # Horde-marked elites too
        _DANGER[area] = (H, E)
    return _DANGER[area]
_HTOWN = {}
def _horde_fp():
    """Names of the Horde flight points in the addon's flight data."""
    try:
        t_ = open(f"{RXP_DIR}/DB/forever/flightData.lua", encoding="utf-8").read()
        a_, h_ = t_.index('["Alliance"]'), t_.index('["Horde"]')
        return re.findall(r'\["name"\]\s*=\s*"([^"]+)"', t_[h_:a_] if h_ < a_ else t_[h_:])
    except Exception: return []
H_SERVICE_WORDS = ("Innkeeper", "Wind Rider Master", "Flight Master", "Bat Handler")
def horde_towns(area):
    """Horde towns in an area: a Horde innkeeper or flight master marks one (Rog'mar in the Riverglades:
    Innkeeper Toka and its flight master). -> [(x, y, name or None, [(guard name, level)], [(x, y) guard records])]. Guards
    are Horde NPCs with more than 60 records in the area whose records centre within 400 yards of the town; their
    records within 400 yards are the town's. The name is the place of the zone's only Horde flight point (addon flight
    data), else None."""
    if area in _HTOWN: return _HTOWN[area]
    w = WIDTH.get(area, 3500); fx, fy = w / 100.0, w / 150.0
    def yd(a, b): return math.hypot((a[0] - b[0]) * fx, (a[1] - b[1]) * fy)
    pts_ = sorted({(p_[0], p_[1]) for n in NPC.values() if n.get("13") == "H" and any(w_ in (n.get("14") or "") for w_ in H_SERVICE_WORDS)
                   for p_ in (area_map(n.get("7")).get(str(area)) or []) if len(p_) >= 2 and p_[0] is not None and p_[0] >= 0})
    towns = []
    for p_ in pts_:
        if not any(yd(p_, t_) <= 200 for t_ in towns): towns.append(p_)
    # a town with an Alliance innkeeper or flight master too is shared (Light's Hope Chapel), not a Horde town
    a_pts = [p_ for n in NPC.values() if n.get("13") in ("A", "AH") and any(w_ in (n.get("14") or "") for w_ in H_SERVICE_WORDS + FLIGHT_WORDS)
             for p_ in (area_map(n.get("7")).get(str(area)) or []) if len(p_) >= 2 and p_[0] is not None]
    towns = [t_ for t_ in towns if not any(yd(t_, a_) <= 200 for a_ in a_pts)]
    zn_ = ZONES.get(zone_of(area)) or ""
    fp_ = [nm.partition(", ")[0] for nm in _horde_fp() if zn_ and nm.partition(", ")[2] and zn_.startswith(nm.partition(", ")[2])]
    qk_ = quest_kill_npcs()                     # a quest's own targets (Rog'mar Poachers) are not the town's guards
    out = []
    for t_ in towns:
        guards, recs = [], []
        for nid in sorted(NPC):
            n = NPC[nid]
            if n.get("13") != "H" or not n.get("1") or " the " in clean(n["1"]) or nid in qk_: continue
            gp = [p_ for p_ in (area_map(n.get("7")).get(str(area)) or []) if len(p_) >= 2 and p_[0] is not None]
            if len(gp) <= 60: continue
            cx, cy = sorted(p_[0] for p_ in gp)[len(gp) // 2], sorted(p_[1] for p_ in gp)[len(gp) // 2]
            if yd((cx, cy), t_) > 400: continue
            guards.append((clean(n["1"]), n.get("5") or n.get("4") or 0))
            recs += [(p_[0], p_[1]) for p_ in gp if yd(p_, t_) <= 400]
        out.append((t_[0], t_[1], fp_[0] if len(fp_) == 1 and len(towns) == 1 else None, sorted(set(guards)), recs))
    _HTOWN[area] = out
    return out
def town_records(pts, t_, area, yd_=400.0):
    """Do these spawn records centre (median point) within yd_ yards of the Horde town t_?"""
    gp = [p_ for p_ in pts if len(p_) >= 2 and p_[0] is not None]
    if not gp: return False
    w = WIDTH.get(area, 3500)
    cx, cy = sorted(p_[0] for p_ in gp)[len(gp) // 2], sorted(p_[1] for p_ in gp)[len(gp) // 2]
    return math.hypot((cx - t_[0]) * w / 100.0, (cy - t_[1]) * w / 150.0) <= yd_
_ATOWN = {}
def in_ally_town(p, area, yd=60.0):
    """Does this point stand within yd yards of an Alliance-marked NPC with service flags (vendor, trainer...)?"""
    if area not in _ATOWN:
        _ATOWN[area] = [p_ for n_ in NPC.values() if n_.get("13") == "A" and (n_.get("15") or 0) != 0
                        for p_ in (area_map(n_.get("7")).get(str(area)) or []) if len(p_) >= 2 and p_[0] is not None]
    w = WIDTH.get(area, 3500); fx, fy = w / 100.0, w / 150.0
    return any(math.hypot((a_[0] - p[0]) * fx, (a_[1] - p[1]) * fy) <= yd for a_ in _ATOWN[area])
def in_horde_town(p, yd_town=250.0, yd_guard=60.0):
    """The Horde town this map point is in or next to (within yd_town of its innkeeper or flight master, or
    within yd_guard of a guard record), else None."""
    w = WIDTH.get(p[2], 3500); fx, fy = w / 100.0, w / 150.0
    for t_ in horde_towns(p[2]):
        if math.hypot((t_[0] - p[0]) * fx, (t_[1] - p[1]) * fy) <= yd_town or \
                any(math.hypot((gx - p[0]) * fx, (gy - p[1]) * fy) <= yd_guard for gx, gy in t_[4]): return t_
    return None
def horde_town_line(t_):
    nm_ = f"{t_[2]}, around {t_[0]:.0f},{t_[1]:.0f}, is" if t_[2] else f"Around {t_[0]:.0f},{t_[1]:.0f} is"
    g_ = join_and([f"{g} (level {l})" for g, l in t_[3][:2]]) if t_[3] else ""
    return (f"    >>|cRXP_WARN_{nm_} a Horde town (Horde innkeeper and flight master)" +
            (f" guarded by {g_}" if g_ else "") + ". Stay out of it and go round it.|r")
def seg_yards(pt, a, b, area):
    w = WIDTH.get(area, 3500); fx, fy = w / 100.0, w / 150.0
    ax, ay, bx, by, px, py = a[0] * fx, a[1] * fy, b[0] * fx, b[1] * fy, pt[0] * fx, pt[1] * fy
    dx, dy = bx - ax, by - ay
    t = 0 if not (dx or dy) else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)
STAGED = re.compile(r"\b(?:fill|place|summon|sit|ring|pour|mix|plant|light|raise|call(?:s|ed)? (?:\w+ ){0,3}out|capture|nullify|throw|"
                    r"bandage|administer|absorb|lure|bait|trap|apply|show \w+(?: \w+)? the way)\b|"
                    r"\buse (?:the|your|an?|\w+'s)\b|\busing (?:the|your|an?|\w+'s)\b", re.I)
# Time limits. The database has no timer field, so the limit is read from the quest text and the completion text;
# quests whose text says nothing are listed by hand (source given) or in the config key "timed" {quest id: minutes}.
TIMED_RE = re.compile(r"\b(?:with)?in (?:under )?\w+ (?:minutes?|hours?)\b|\byou (?:only )?have \w+ (?:minutes?|hours?)\b|\btime limit\b|"
                      r"\btimer?\b[^.!?]{0,20}\bruns? out\b|"
                      r"\bbefore [^.!?]{0,60}?\b(?:runs? out|expires?|gets? cold|spoils?|melts?|burns? to ash|dies|wears off)\b", re.I)
TIMED_MIN = {647: 15,      # MacKreel's Moonshine: 15 minutes (classicdb.ch quest 647)
             3522: 5}      # Iverron's Antidote part 2: 5 minutes (Classic quest text)
ESCORT_RE = re.compile(r"\b(?:escort|protect|defend|rescue|break out|go with|follow me|escape|accompany|"
                       r"lead \w+(?: \w+)? (?:back |safely )?to|show \w+(?: \w+)? the way|walk \w+(?: \w+)? (?:back |safely )?to|"
                       r"help \w+(?: \w+)? (?:escape|break out|get (?:back|home|out)))\b", re.I)
LEAVE_YD = 200.0           # how far the route must have gone from an NPC before a return counts as a new stop there
ESCORT_SLACK_YD = 600.0    # an escort is taken on the first stop at its giver when that walks at most this much more
NEW_QUEST_ID = 10000       # quests from this id up are not in the Classic data set: a missing objective list means "not recorded"
GUIDE_RACE = {str(k): str(v) for k, v in _CFG.get("guide_race", {}).items()}     # zone name -> race the whole guide is planned for
TAIL = {str(k): list(v) for k, v in _CFG.get("tail", {}).items()}                # zone name -> raw closing step lines
# Hand-written notes for Eastern Kingdoms quests (Kalimdor's are in the config file). Each says where its fact comes from.
if CONTINENT == "Eastern Kingdoms":
    for _k, _v in {
        310: "From RestedXP's free guide: buy a Thunder Ale from Innkeeper Belm, give it to Jarven Thunderbrew in the cellar (that hands in "
             "Distracting Jarven), then click the Unguarded Thunder Ale Barrel he leaves behind.",
        658: "Classic behaviour (not checked on Forever): the Forsaken Courier travels the road with four bodyguards.",
        732: "Classic behaviour (not checked on Forever): Boss Tho'grun walks with an escort of ogres.",
        721: "Classic behaviour (not checked on Forever): Hammertoe Grez is inside the Uldaman entrance tunnels, before the instance portal.",
        5781: "Classic behaviour (not checked on Forever): search the false grave first; Mercutio Filthgorger and three Crypt Robbers then attack. The hammer drops from Mercutio.",
        5845: "Classic behaviour (not checked on Forever): the Symbol of Lost Honor lies on the bed of the lake.",
        7727: "The quest text places this inside the Slag Pit, a cave entered from the Cauldron: the pins are map positions above its tunnels.",
        7729: "Part of this is inside the Slag Pit, a cave entered from the Cauldron: the pins are map positions above its tunnels.",
        6025: "The data lists 37 elite Scarlet Paladins and Cavaliers (level 55-58) in Hearthglen. Keep to the wall on the way to the tower, or bring a group.",
        312: "Old Icebeard (level 11 elite in the data) guards the locker. Classic behaviour (not checked on Forever): lure him out of the cave, or loot while he walks away.",
        2994: "The quest text sends you up Jintha'Alor to Vile Priestess Hexx; the data marks her (level 51) and the Vilebranch trolls there as elite. A group quest.",
    }.items(): NOTES.setdefault(_k, _v)
TIMED_MIN.update({int(k): (int(v) if v else None) for k, v in _CFG.get("timed", {}).items()})   # quest id -> minutes (null = timed, length unknown)
ESCORT_IDS = {int(x) for x in _CFG.get("escort", [])}                             # quests to treat as escorts whatever their text says
QUEST_SPOT = {int(k): v for k, v in _CFG.get("quest_spot", {}).items()}           # quest id -> [x, y, area]: checked place of work the data lacks

def speed(level): return RUN_YPS * (MOUNT_FACTOR if level >= MOUNT_LEVEL else 1.0)

def compass(a, b):
    dx, dy = b[0] - a[0], (a[1] - b[1]) / 1.5          # map y grows southward
    ang = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    return ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][int((ang + 22.5) // 45) % 8]

RXP_DIR = _os.environ.get("RXP_DIR", "RXPGuides")
FP_NAMES = []
try:
    _t = open(f"{RXP_DIR}/DB/forever/flightData.lua", encoding="utf-8").read()
    _a, _h = _t.index('["Alliance"]'), _t.index('["Horde"]')
    FP_NAMES = re.findall(r'\["name"\] = "([^"]+)"', _t[_a:] if _a > _h else _t[_a:_h])
except Exception: pass

# flight times between Alliance flight points (seconds, the addon's own table): city detours are measured with them
FP_TIME = {}
try:
    _sec = _t[_a:] if _a > _h else _t[_a:_h]
    for _m in re.finditer(r'\[(\d+)\]\s*=\s*\{(.*?)\n\s*\},', _sec, re.S):
        _nm = re.search(r'\["name"\]\s*=\s*"([^"]+)"', _m.group(2))
        if _nm: FP_TIME[_nm.group(1)] = (int(_m.group(1)), {int(x): int(y) for x, y in re.findall(r'\[(\d+)\]\s*=\s*(\d+)', _m.group(2))})
except Exception: pass
def fp_hub(zname):
    """the flight point named after the zone (as services() names the hub), or None"""
    hub = None
    for nm in FP_NAMES:
        place, _, where = nm.partition(", ")
        if where and any(w.startswith(where) or where in w for w in zname.replace(" and ", "|").split("|")) and place not in ("Stormwind", "Ironforge"):
            hub = nm
    return hub
def fly_secs(a, b):
    """flight seconds between two flight points given by full name, or None"""
    if a == b: return 0
    ia, ib = FP_TIME.get(a), FP_TIME.get(b)
    return ia[1].get(ib[0]) if ia and ib else None

# ---- Travel between guides, and between the maps of one grouped zone ----
# travel.json (written by travel_data.py) places each zone map in world coordinates and names the Alliance flight points,
# the boats and the two gateways (Riverglades from Lakeshire, Mount Hyjal from Everlook). A way from one map point to
# another is the shortest over: riding (a straight line between two world positions, or within one map, times the
# detour), flights between flight points the character knows (the addon's flight times plus FLY_EXTRA for talking,
# take-off and landing), boats (BOAT_SEC: waiting half a round, then the crossing) and the gateways. A point in Stormwind
# or Ironforge counts as the city's flight master. Without travel.json the chain falls back to TRAVEL_SAME_MIN /
# TRAVEL_SEA_MIN per guide change and grouped maps to 1,500 yards.
_TRAVEL_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "travel.json")
TRAVEL = json.load(open(_TRAVEL_FILE, encoding="utf-8")) if _os.path.exists(_TRAVEL_FILE) else {}
RIDE_DETOUR = float(TRAVEL.get("ride_detour", 1.3))
FLY_EXTRA = float(TRAVEL.get("flight_extra_sec", 45))
BOAT_SEC = 60.0 * float(TRAVEL.get("boat_min", 6.5))
WORLD_AT = {int(a): (float(v[0]), float(v[1]), int(v[2])) for a, v in TRAVEL.get("world", {}).items()}
TRAVEL_FP = {nm: v for nm, v in TRAVEL.get("flight_points", {}).items() if nm in FP_TIME}
CITY_WORLD = {int(v[0]): (float(v[3]), float(v[4]), 0) for v in TRAVEL_FP.values() if len(v) >= 5}
def world_pos(p):
    """(world x, world y, continent 0/1) of a map point (x, y, area), or None where the map has no world placement."""
    a = p[2]
    if a in CITY_WORLD: return CITY_WORLD[a]
    if a not in WORLD_AT:
        a = zone_of(a) if "zone_of" in globals() else a            # (flight points are placed while the module loads)
        if a in CITY_WORLD: return CITY_WORLD[a]
        if a not in WORLD_AT: return None
    X0, Y0, c = WORLD_AT[a]
    W = WIDTH.get(a, 3500)
    return (X0 - p[1] * W * 2 / 3 / 100.0, Y0 - p[0] * W / 100.0, c)
def _tnode(p): return (p[0], p[1], p[2], world_pos(p))
_TFP = {nm: _tnode((v[1], v[2], int(v[0]))) if v[1] is not None else (None, None, int(v[0]), CITY_WORLD[int(v[0])]) for nm, v in TRAVEL_FP.items()}
_TBOAT = [(a, b) for a, b in TRAVEL.get("boats", []) if a in _TFP and b in _TFP]
_TGATE = [g for g in TRAVEL.get("gateways", []) if g.get("from") in _TFP and g.get("to") in _TFP]
def _ride_yd(u, v, detour):
    if u[3] and v[3]:
        return math.hypot(u[3][0] - v[3][0], u[3][1] - v[3][1]) * detour if u[3][2] == v[3][2] else None
    if u[2] == v[2] and u[0] is not None and v[0] is not None:
        W = WIDTH.get(u[2], 3500)
        return math.hypot((u[0] - v[0]) * W / 100.0, (u[1] - v[1]) * W / 150.0) * detour
    return None
_TMEMO = {}
def travel_secs(p, q, known=None, level=60, detour=None):
    """Seconds from map point p to map point q (x, y, area) for a character of this level: the shortest way over rides,
    flights between the flight points in `known` (a frozenset of names; None = all), boats and gateways. None when there
    is no way (no world placement and no flight)."""
    if not TRAVEL: return None
    detour = RIDE_DETOUR if detour is None else detour
    key = (p, q, known, level >= MOUNT_LEVEL, detour)
    if key in _TMEMO: return _TMEMO[key]
    yps = speed(level)
    nodes = dict(_TFP); nodes["<from>"] = _tnode(p); nodes["<to>"] = _tnode(q)
    kn = set(TRAVEL_FP) if known is None else set(known)
    def edges(u):
        nu = nodes[u]
        for v, nv in nodes.items():
            if v == u or v == "<from>": continue
            d = _ride_yd(nu, nv, detour)
            if d is not None: yield v, d / yps
        if u in TRAVEL_FP:
            if u in kn:
                for v in kn:
                    if v != u and v in TRAVEL_FP:
                        t = fly_secs(u, v)
                        if t: yield v, t + FLY_EXTRA
            for a, b in _TBOAT:
                if u == a: yield b, BOAT_SEC
                elif u == b: yield a, BOAT_SEC
            for g in _TGATE:
                if u in (g["from"], g["to"]):
                    yield (g["to"] if u == g["from"] else g["from"]), (g["sec"] + FLY_EXTRA if "sec" in g else g.get("yards", 1500) * detour / yps)
    dist, pq = {"<from>": 0.0}, [(0.0, "<from>")]
    res = None
    while pq:
        d, u = heapq.heappop(pq)
        if u == "<to>": res = d; break
        if d > dist.get(u, 1e18): continue
        for v, w in edges(u):
            if d + w < dist.get(v, 1e18): dist[v] = d + w; heapq.heappush(pq, (d + w, v))
    if len(_TMEMO) > 200000: _TMEMO.clear()
    _TMEMO[key] = res
    return res
GROUP_OF_AREA = {a_: g_ for g_, as_ in GROUPS.items() for a_ in as_}      # area -> the grouped zone it belongs to
def cross_map_yards(a, b):
    """Between two maps of one grouped zone (Hillsbrad and Alterac): the real way, as yards at the mounted riding
    speed (a flight second counts as that many yards), instead of a flat allowance. None if there is no way."""
    ga = GROUP_OF_AREA.get(a[2], GROUP_OF_AREA.get(zone_of(a[2])))
    if ga is None or ga != GROUP_OF_AREA.get(b[2], GROUP_OF_AREA.get(zone_of(b[2]))): return None
    s = travel_secs(a, b, None, MOUNT_LEVEL, 1.0)
    return None if s is None else s * RUN_YPS * MOUNT_FACTOR
def city_way(town, zname, next_title):
    """how the closing city errand is labelled: "on the way" only when flying through the city
    costs at most a minute more than flying straight on to the next guide's hub (the addon's flight times); otherwise
    an optional detour, with the extra flying time when the times are known."""
    nz_ = re.sub(r"^[\d-]+ ", "", next_title or "").split(" (")[0]
    a_ = fp_hub(zname)
    b_ = fp_hub(nz_) if nz_ and CONTINENT_OF.get(nz_, CONTINENT) == CONTINENT_OF.get(zname, CONTINENT) else \
         ("Menethil Harbor, Wetlands" if nz_ and CONTINENT_OF.get(zname, CONTINENT) == "Eastern Kingdoms" else None)
    c_ = next((n_ for n_ in FP_TIME if n_.startswith(town + ",")), None)
    t1, t2, t0 = (fly_secs(a_, c_), fly_secs(c_, b_), fly_secs(a_, b_)) if a_ and b_ and c_ else (None, None, None)
    if None not in (t1, t2, t0):
        extra = t1 + t2 - t0
        if extra <= 60: return f"On the way to the next guide, in {town}:"
        return f"Optional detour to {town}: about {max(1, round(extra / 60))} min more flying than going straight on to the next guide, plus the walk in the city."
    return f"Optional detour to {town} (not on the direct way to the next guide unless you pass {town} anyway):"

FLIGHT_WORDS = ("Gryphon Master", "Hippogryph Master", "Flight Master", "Flight Mistress")

# ---- Class trainers, class teleports and side trips at guide ends ----
# trainers.json (written by trainer_data.py) lists the Alliance class trainers of the database, the walk inside the
# capitals (their map widths), the Darnassus portal and the class teleports. Side trips (a hand-in in a city at the end of
# a guide, a lead-in picked up in a city before one, a trainer) are priced with the travel model between guides: from the
# last stop of a part through the trip to the first stop of the part after it, against going straight there.
_TRAINER_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "trainers.json")
TRAINER_DATA = json.load(open(_TRAINER_FILE, encoding="utf-8")) if _os.path.exists(_TRAINER_FILE) else {}
CITY_WIDTH = {int(a): float(w) for a, w in TRAINER_DATA.get("city_width", {}).items()}
PORTALS = {int(a): v for a, v in TRAINER_DATA.get("portals", {}).items()}
TRAIN_SEC = float(TRAINER_DATA.get("train_sec", 30))
TRAIN_BEHIND = int(TRAINER_DATA.get("max_levels_behind", 4))
_CITY_FM = {}
def city_fm(a):
    """The flight master's map point in a capital (Stormwind, Ironforge), or None."""
    if a not in _CITY_FM:
        pts = sorted((p_[0], p_[1]) for n_ in NPC.values() if n_.get("13") in FRIENDLY and any(w_ in (n_.get("14") or "") for w_ in FLIGHT_WORDS)
                     for p_ in (area_map(n_.get("7")).get(str(a)) or []) if len(p_) >= 2 and p_[0] is not None)
        _CITY_FM[a] = (pts[0][0], pts[0][1], a) if pts else None
    return _CITY_FM[a]
def city_yards(p, q):
    w = CITY_WIDTH.get(p[2], 1000.0)
    return math.hypot((p[0] - q[0]) * w / 100.0, (p[1] - q[1]) * w / 150.0)
def trip_secs(pts, known=None, level=60):
    """Seconds along a list of map points: the travel model between them; a point in Stormwind or Ironforge is walked to
    from the city's flight master, a point in Darnassus is reached through the portal (config "portals"), two points in
    one city are walked between. None when the model has no way."""
    def hop(p):
        if p[2] in PORTALS:
            v_ = TRAVEL_FP.get(PORTALS[p[2]]["via"])
            return ((v_[1], v_[2], int(v_[0])), float(PORTALS[p[2]]["sec"])) if v_ and v_[1] is not None else (None, 0.0)
        fm_ = city_fm(p[2]) if p[2] in CITY_WIDTH else None
        return (p, city_yards(fm_, p) / speed(level) if fm_ else 0.0)
    t = 0.0
    for a, b in zip(pts, pts[1:]):
        a, b = tuple(a), tuple(b)
        if a[2] == b[2] and a[2] in CITY_WIDTH:
            t += city_yards(a, b) / speed(level); continue
        (ha, wa), (hb, wb) = hop(a), hop(b)
        if ha is None or hb is None: return None
        s = travel_secs(ha, hb, known, level)
        if s is None: return None
        t += s + wa + wb
    return t
def mins_text(secs): return f"about {max(1, round(secs / 60))} min"
ERRAND_TRIP = {}        # (zone, part number) -> {town: extra seconds its hand-ins add to the way to the next guide}
LEAD_TRIP = {}          # zone -> {town: (extra seconds of picking up its lead-ins on the way in, the starts it pays from)}
CLASS_STOPS = {}        # (zone, part number) -> [(class, trainer npc id, name, point, extra seconds, teleport text)] at its end
CLASS_NOTES = {}        # (zone, part number) -> [(class, text)]: class teleports on the way to the next guide
def services(zone, zname):
    """Innkeepers and the flight master in the zone, and the name of the hub they are in."""
    inns, fms = [], []
    for nid, n in NPC.items():
        if n.get("13") not in FRIENDLY: continue
        sub = n.get("14") or ""
        pts = spawns_in(n, "7", zone) if (sub == "Innkeeper" or any(w in sub for w in FLIGHT_WORDS)) else None
        if not pts: continue
        (inns if sub == "Innkeeper" else fms).append((clean(n.get("1")), pts[0]))
    hub = None
    for nm in FP_NAMES:
        place, _, where = nm.partition(", ")
        if where and any(w.startswith(where) or where in w for w in zname.replace(" and ", "|").split("|")) \
                and place not in ("Stormwind", "Ironforge"):
            hub = place
    # each flight master's own flight-point name: from the config, else the zone's single name
    named = _CFG.get("flight", {})
    fms = [(nm_, pt_, named.get(nm_) or (hub if len(fms) == 1 or not named else None)) for nm_, pt_ in fms]
    fms = [f_ for f_ in fms if f_[2]] or fms
    if not hub and fms and fms[0][2]: hub = fms[0][2]
    return inns, fms, hub

def is_service(n):
    """A friendly NPC you talk to (vendor, quest giver, innkeeper...), as opposed to a neutral beast,
    which the data also marks as not hostile."""
    return bool(n) and n.get("13") in FRIENDLY and (n.get("15") or 0) != 0

KILL_VERB = re.compile(r"\b(kill|slay|slain|destroy|defeat|eliminate|exterminate|dispatch|execute|assassinate|slaughter|take down|cull|"
                       r"cleanse|hunt|purge|fight|vanquish|put .{0,40} to rest|free the spirits?)", re.I)

def spawn_count(n): return sum(len(v) for v in area_map(n.get("7")).values())

_OBJ_ITEMS = collections.Counter(o_ for it_ in ITEM.values() for o_ in (it_.get("3") or []))
def generic_container(oid, quest_item):
    """A chest, vein or crate that holds many different things is not where a quest sends you for one of them."""
    return _OBJ_ITEMS[oid] >= (15 if quest_item else 4)

def individual(nid, qtext="", item_name=""):
    """One named mob, as opposed to a kind of mob. The data stores a patrolling mob that was recorded on Forever as
    many spawn points, so the number of points alone does not tell. A mob with a single level that the quest text
    names in the singular without "a" or a number ("Kill Chieftain Deeproar"), or whose name is in the item's name
    ("Lord Sarthiss' Head"), is one mob."""
    n = NPC.get(nid)
    if not n: return False
    if spawn_count(n) <= 1: return True
    if (n.get("4") or 0) != (n.get("5") or n.get("4") or 0): return False       # a level range: a kind of mob
    toks = re.findall(r"[A-Za-z']+", clean(n.get("1")))
    if not toks: return False
    words = re.findall(r"[A-Za-z']+|\d+", qtext or "")
    for i in range(len(words) - len(toks) + 1):
        seg = [w.lower() for w in words[i:i + len(toks)]]
        if all(seg[k_] in (toks[k_].lower(), toks[k_].lower() + "'s", toks[k_].lower() + "'") for k_ in range(len(toks))):
            prev = words[i - 1].lower() if i else ""
            return not (prev in ("a", "an", "any", "some", "each", "every") or prev.isdigit() or NUMWORD.get(prev))
        if all(stems(seg[k_]) & stems(toks[k_]) for k_ in range(len(toks))): return False      # plural in the text
    return any(len(t_) >= 4 and t_.lower() not in TITLES and re.search(r"\b" + re.escape(t_) + r"('s|s'|')?(\s|$)", item_name or "", re.I)
               for t_ in toks)

_HOSTILE = {}
_FT = pairs(f"{QDB}/support/Forever/FactionTemplates/factionTemplateClassic.lua")     # faction template -> enemy groups (1 players, 2 Alliance)
def hostile_index(area):
    """Mobs that attack you, with a spawn in this area: (x, y, npc id, name, top level, rank). Decided by the faction
    template (an enemy of players or of the Alliance). An NPC recorded on Forever has no template and is left out:
    those records also hold pets, tents and event bosses. Horde NPCs are left out too (the Horde warning covers
    them), and so is everything marked friendly or neutral."""
    if area not in _HOSTILE:
        out = []
        for nid, n in NPC.items():
            pts = area_map(n.get("7")).get(str(area))
            if not pts or not n.get("1") or n.get("13") or (n.get("15") or 0) != 0: continue
            if not (n.get("12") and _FT.get(n["12"], 0) & 3): continue
            lv = n.get("5") or n.get("4") or 0
            if not 0 < lv <= 63: continue
            out += [(p_[0], p_[1], nid, clean(n["1"]), lv, n.get("6") or 0) for p_ in pts if len(p_) >= 2]
        _HOSTILE[area] = out
    return _HOSTILE[area]
def hostiles_near(p, yd, floor=0, skip=(), top=99):
    """Hostile spawn points within `yd` yards of a map point, from level `floor` to `top`, not counting `skip` names."""
    w = WIDTH.get(p[2], 3500); fx, fy = w / 100.0, w / 150.0
    return [h for h in hostile_index(p[2]) if floor <= h[4] <= top and h[3] not in skip
            and math.hypot((h[0] - p[0]) * fx, (h[1] - p[1]) * fy) <= yd]

def is_talk(n, text="", icon=None):
    """Whether a creature objective is someone to visit or use something on, not to kill. Decided from the objective
    (its own marker: 3 an event at the NPC, 5 talk, 17 use an item on it; then the quest's wording) and from which
    side the NPC is on, never from its name. An Alliance NPC is never a kill target for an Alliance character."""
    if not n: return False
    if icon in (3, 5, 17): return True
    flag = n.get("13")
    if flag == "A": return True
    if flag == "H": return False
    if flag == "AH":                       # neutral: towns folk you talk to, and beasts that are killed only when the quest says so
        if (n.get("15") or 0) != 0 or n.get("10") or n.get("11") or n.get("12") == 35: return True
        return not KILL_VERB.search(text or "")
    # no mark: hostile, or not recorded. A single named thing the text does not tell you to kill is not a kill.
    return spawn_count(n) <= 3 and not KILL_VERB.search(text or "")

def not_a_mob(n):
    """An NPC that must never be listed as something to kill: marked Alliance, or one you interact with (a neutral
    vendor or trainer; anyone who starts or ends a quest). Interaction flags alone are not enough: the data sets
    them on a few plain mobs."""
    return bool(n) and (n.get("13") == "A" or ((n.get("15") or 0) != 0 and bool(n.get("13") == "AH" or n.get("10") or n.get("11"))))

def read_fix(q, objs, zone):
    """How each objective reads, settled from the objective data after objectives() has located it.
    Creature objectives carry a marker (third value: 0 kill, 3 event, 5 talk, 17 use an item on it); item
    objectives must not name Alliance NPCs or vendors as drop sources."""
    icons = {e[0]: e[2] for e in (pos(q.get("10"), 0) or []) if isinstance(e, list) and len(e) > 2 and not isinstance(e[0], list)}
    # the "how" hints of a quest: one sentence each, joined so they read apart; a two-word hint ("Use it") says nothing
    hints = [clean(h[2]) for h in (q.get("29") or []) if h and len(h) > 2 and h[2]]
    hint = "; ".join(h for h in dict.fromkeys(hints) if len(h.split()) > 2)
    for o in objs:
        if "hint" in o: o["hint"] = hint
        if o["kind"] == "creature" and o.get("eid") in icons and o.get("pts") and "per_kill" not in o:   # not when a hidden objective booked the kills
            icon, n = icons[o["eid"]], NPC.get(o["eid"])
            if is_talk(n, o.get("qtext") or "", icon) and not o.get("talk"):
                nm = clean((n or {}).get("1"))
                o["talk"], o["kills"], o["elite"], o["act"] = [nm], 0, False, {3: "event", 5: "talk", 17: "use"}.get(icon, "event")
                if icon != 17: o["mobs"], o["src"], o["moblvl"] = [], [], 0      # 17: you still have to face it; keep its name and level
        elif o["kind"] == "item" and o.get("src"):
            bad = [nid for nid, _ in o["src"] if not_a_mob(NPC.get(nid))]
            if not bad: continue
            gone = {clean(NPC[nid].get("1")) for nid in bad}
            keep = [(nid, lv) for nid, lv in o["src"] if nid not in bad]
            pts = [p_ for nid, _ in keep for p_ in spawns_in(NPC[nid], "7", zone)]
            for oid in ((ITEM.get(o.get("eid")) or {}).get("3") or [])[:6]:
                pts += spawns_in(OBJ.get(oid) or {}, "4", zone)
            if not pts:
                # every known source is on your side: the item is not a drop to fight for
                who = join_and([f"|cRXP_FRIENDLY_{P_(m)}|r" for m in o["mobs"] if m in gone] or ["them"])
                o["say"] = (f"Get {item_tag(o)} from {who}. They are friendly to the Alliance, so this is not a kill; "
                            "the data does not say how (talk to them or click them)")
                o["src"], o["mobs"], o["kills"], o["elite"], o["moblvl"] = [], [], 0, False, 0
                continue
            o["src"], o["pts"] = keep, pts
            o["mobs"] = [m for m in o["mobs"] if m not in gone]
            o["names"] = [m for m in o["names"] if m not in gone] or [o.get("item") or o.get("label") or ""]
            lv = [l for _, l in keep if l <= 63]
            o["moblvl"] = sum(lv) / len(lv) if lv else 0
            if not keep: o["kills"], o["elite"] = 0, False
    return objs

def time_limit(qid, q):
    """(timed, minutes). minutes is None when the quest is timed but nothing says for how long."""
    text = " ".join(x for x in (q.get("8") or []) if x) + " " + str(pos(q.get("9"), 0) or "")
    if qid in TIMED_MIN: return True, TIMED_MIN[qid]
    if not TIMED_RE.search(text): return False, None
    m = re.search(r"\b(\w+) (minute|hour)s?\b", text, re.I)
    n = None
    if m:
        w = m.group(1).lower()
        n = int(w) if w.isdigit() else NUMWORD.get(w)
        if n and m.group(2).lower() == "hour": n *= 60
    return True, n or None

def is_escort(qid, q):
    text = " ".join(x for x in (q.get("8") or []) if x)
    return qid in ESCORT_IDS or bool(ESCORT_RE.search(text)) or \
        bool(re.search(r"\b(escort|escape|safely|protect)\b", str(pos(q.get("9"), 0) or ""), re.I))

WORK_VERB = re.compile(r"\b(?:kill|slay|defeat|destroy|collect|gather|absorb|plant|rescue|throw|place|light|fill|empty|jump|cast|raise|"
                       r"maintain|capture|use|using|turn|touch|connect|reactivate|release|protect|escort|climb|catch|fish|free|save|help|"
                       r"make|allow|bandage|administer|nullify|execute|slaughter|hunt|eliminate|win|convince|summon|"
                       r"two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty)\b", re.I)
TALK_ONLY = re.compile(r"\s*(?:speak|talk|listen|wait|ask)\b", re.I)

_ZONE_NAMES = {}
def zone_names(zone):
    """NPCs and objects with a spawn in the zone, indexed by every word of their name:
    word -> [(name words, position of the word, kind, id)]."""
    key = frozenset(zone)
    if key not in _ZONE_NAMES:
        idx = collections.defaultdict(list)
        for kind, table, sk in (("npc", NPC, "7"), ("object", OBJ, "4")):
            for eid in sorted(table):
                e = table[eid]; nm = clean(e.get("1"))
                if not nm or nm.startswith("<") or "DNT" in nm or "CREDIT" in nm.upper() or "Doodad" in nm: continue
                words = tuple(w.lower() for w in re.findall(r"[A-Za-z']+", nm))
                if not words or not spawns_in(e, sk, zone): continue
                for k_, w in enumerate(words):
                    for s_ in sorted(stems(w)): idx[s_].append((words, k_, kind, eid))
        _ZONE_NAMES[key] = idx
    return _ZONE_NAMES[key]

def named_in_text(text, zone, skip=()):
    """NPCs and objects of this zone that the quest text names: [(kind, id)], in text order.
    A match is a full name ("Spitelash Battlemasters"), the end of a name of two words or more ("Keldara Sunblade"
    for Sentinel Keldara Sunblade), or, for hostile mobs only, the first two words or more of a family of names
    ("Lost Ones" for Lost One Hunter, Lost One Seer...). The first word must be capitalised in the text."""
    idx, out = zone_names(zone), []
    toks = [(m.group(0), m.start()) for m in re.finditer(r"[A-Za-z']+", text)]
    def starts_sentence(i): return i == 0 or text[:toks[i][1]].rstrip()[-1:] in ".!?:"
    def same(tok, w): return bool(stems(tok) & stems(w))
    def cands(tok):
        seen_, res = set(), []
        for s_ in sorted(stems(tok)):
            for c in idx.get(s_, ()):
                if (c[0], c[1], c[2], c[3]) not in seen_: seen_.add((c[0], c[1], c[2], c[3])); res.append(c)
        return res
    i = 0
    while i < len(toks):
        tok = toks[i][0]
        if not tok[0].isupper(): i += 1; continue
        best_len, hits = 0, []
        for words, k_, kind, eid in cands(tok):
            n_ = len(words) - k_                                    # words of the name from this one to its end
            if i + n_ <= len(toks) and all(same(toks[i + j][0], words[k_ + j]) for j in range(n_)) and (k_ == 0 or n_ >= 2):
                if n_ > best_len: best_len, hits = n_, []
                if n_ == best_len: hits.append((kind, eid))
        if not hits:
            run = 1                                                 # a family of hostile mobs sharing their first words
            while i + run < len(toks) and toks[i + run][0][0].isupper(): run += 1
            for n_ in range(run, 1, -1):
                fam = [(kind, eid) for words, k_, kind, eid in cands(tok)
                       if k_ == 0 and kind == "npc" and len(words) > n_ and all(same(toks[i + j][0], words[j]) for j in range(n_))
                       and NPC[eid].get("13") not in ("A", "AH") and (NPC[eid].get("15") or 0) == 0]
                if fam: best_len, hits = n_, fam; break
        prev_ = [t_[0].lower() for t_ in toks[max(0, i - 2):i]]
        if prev_ and prev_[-1] == "the": prev_ = prev_[:-1]
        if prev_ and prev_[-1] in ("in", "at", "to", "of", "near", "within", "inside", "outside", "into", "toward", "towards"):
            hits = [h for h in hits if h[0] != "object"]            # "out of Dun Modr": a place (the zone's signposts carry such names)
        # an object or NPC named like a zone (a signpost "Hillsbrad Foothills") is the place, not a target
        zn_ = {x_.lower() for x_ in list(ZONES.values()) + list(GROUPS)}
        hits = [h for h in hits if clean(((NPC if h[0] == "npc" else OBJ).get(h[1]) or {}).get("1")).lower() not in zn_]
        if hits and not (best_len == 1 and starts_sentence(i)):
            out += [h for h in hits if h not in skip and h not in out]
        i += max(1, best_len)
    return out

def unknown_work(qid, q, text, starts, ends, zone, escort):
    """For a quest whose objective list is empty in the data. Returns None when handing it in is all there is to do
    (a talk or delivery quest), else an objective that says so plainly: with a place when the quest text names an
    NPC or object of the zone, when a checked spot is configured, or when the work starts at its giver (escorts);
    otherwise without a place. Such a quest is never treated as done, and never blocks the guide."""
    same_npc = bool(starts and ends and any(a.kind == b.kind and a.id == b.id for a in starts for b in ends))
    if qid < NEW_QUEST_ID and not ((q.get("24") or 0) & 2): return None     # the Classic data is complete: no objectives means none
    # "Bring the Rough Quartz to Teo Hammerstorm": the quest hands you the item it asks you to deliver (field 11), so
    # there is nothing to do before the hand-in (Call of Earth, A Friend of the Family)
    given_ = clean((ITEM.get(q.get("11")) or {}).get("1")) if q.get("11") else ""
    if given_ and not q.get("10") and re.match(r"\s*(?:bring|take|deliver|carry|return)\s+(?:the\s+|this\s+|your\s+)?" + re.escape(given_) + r"\s+(?:back\s+)?to\b", text, re.I):
        return None
    if not escort and not ends and _elsewhere_end(q, zone): return None     # a delivery to the zone its text names
    if not escort:
        # handed in to someone else: reaching that NPC or object is the quest, unless the text asks for countable work;
        # a text that names the thing it is handed in to ("throw the bones onto the bone pile") describes the hand-in itself
        named_end = any(g_.name and g_.name.lower() in text.lower() for g_ in ends)
        if not same_npc and ends and not re.search(r"\b\d+\b", text) and (named_end or DELIVERY.match(text) or not WORK_VERB.search(text)): return None
        if not same_npc and ends and DELIVERY.match(text): return None
        if same_npc and TALK_ONLY.match(text): return None                  # "Speak with X again": nothing to do in between
    spot = (starts or ends)[0]
    o = dict(idx=1, kind="blind", names=[], pts=list(spot.pts), elite=False, exists=True, mobs=[], src=[], eid=None, label="",
             talk=[], item=None, count=1, kills=0, moblvl=0, text=text, noobj=True, located=None, where=[])
    skip = [(g_.kind, g_.id) for g_ in ends if g_.kind in ("npc", "object")]
    found = named_in_text(text, zone, skip)
    own = {(g_.kind, g_.id) for g_ in starts}
    own_names = {g_.name for g_ in starts} | {g_.name for g_ in ends}
    found = [(k_, e_) for k_, e_ in found if clean((NPC[e_] if k_ == "npc" else OBJ[e_]).get("1")) not in {g_.name for g_ in ends}]
    own |= {(k_, e_) for k_, e_ in found if clean((NPC[e_] if k_ == "npc" else OBJ[e_]).get("1")) in own_names}
    pts, names, lv = [], [], []
    for kind, eid in found:
        e = NPC[eid] if kind == "npc" else OBJ[eid]
        pp = spawns_in(e, "7" if kind == "npc" else "4", zone)
        if not pp or (kind, eid) in own: continue
        pts += pp; names.append(clean(e.get("1")))
        if kind == "npc" and e.get("13") not in ("A", "AH") and (e.get("15") or 0) == 0:
            o["mobs"].append(clean(e.get("1"))); lv.append(((e.get("4") or 1) + (e.get("5") or e.get("4") or 1)) / 2)
    if qid in QUEST_SPOT:
        x_, y_, a_ = QUEST_SPOT[qid][:3]
        o.update(pts=[(float(x_), float(y_), int(a_))], located="spot")
    elif starts and escort and any(k_ in own for k_ in found):
        o.update(pts=list(starts[0].pts), located="giver")           # "Escort <the giver> out of ...": it starts where it is picked up
    elif pts:
        lv = [l for l in lv if l <= 63]
        o.update(pts=pts, located="names", where=list(dict.fromkeys(names))[:4], mobs=list(dict.fromkeys(o["mobs"]))[:4],
                 moblvl=sum(lv) / len(lv) if lv else 0)
    elif starts and (escort or any(k_ in own for k_ in found)):
        o.update(pts=list(starts[0].pts), located="giver")
    return o

def stems(w):
    w = w.lower(); out = {w}
    if w.endswith("'s"): w = w[:-2]; out.add(w)
    if w.endswith("ies"): out.add(w[:-3] + "y")
    if w.endswith("ves"): out.add(w[:-3] + "f")
    if w.endswith("es"): out.add(w[:-2])
    if w.endswith("s"): out.add(w[:-1])
    if w.endswith("men"): out.add(w[:-3] + "man")
    return out
NUMWORD = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                       "fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUMWORD.update(thirty=30, forty=40, fifty=50)
FILLER = {"of", "the", "more", "fresh", "pieces", "piece", "whole", "intact", "some", "his", "her", "their", "its", "your", "my"}

def counts_from_text(q, names, kinds=None):
    """Required amount per objective, read from the quest text. Returns (counts, known): a number is accepted only
    when it stands directly before that objective's name ("Kill 10 Kobold Vermin"); a name that is in the text with no
    number is one ("and Gor'marok the Ravager"); a number that describes a group ("the three pieces of the key")
    counts the objectives, not each of them. known[i] is False when the text gives no number for a name it does not
    mention: the count is then 1 and the step says that the number is not known."""
    text = " ".join(q.get("8") or [])
    words = re.findall(r"[A-Za-z']+|\d+", text)
    low = [w.lower() for w in words]
    def num(i):
        if i < 0 or i >= len(words): return None
        w = low[i]
        if w.isdigit(): return int(w) if 0 < int(w) <= 60 else None
        return NUMWORD.get(w)
    def before(i):
        """the number that belongs to the phrase starting at word i: directly before it, before filler words
        ("5 more Bandanas"), or before a measure ("10 clumps of Yeti Fur")"""
        j = i - 1
        if j >= 1 and low[j] == "of":
            for back in (2, 3):                      # "8 loads of", "6 small pieces of"
                if num(i - back - 1) is not None and not any(num(x) is not None for x in range(i - back, j)):
                    return num(i - back - 1), i - back - 1
        while j >= 0 and low[j] in FILLER and i - j <= 3: j -= 1
        return num(j), j
    n = len(names)
    out, known, used, used_num = [None] * n, [True] * n, set(), set()
    order = sorted(range(n), key=lambda k: -len(re.findall(r"[A-Za-z']+", names[k] or "")))
    missing = []
    for ni in order:
        toks = re.findall(r"[A-Za-z']+", names[ni] or "")
        if re.search(r"\d", names[ni] or "") or not toks: out[ni] = 1; continue      # numbered items ("Page 25"): the digits are a name
        hit = None
        for i in range(len(words)):
            # the name's words in order, with at most one other word between two of them ("Firegut Ogre Brutes")
            at, k, idx = i, 0, []
            while k < len(toks) and at < len(words):
                if at not in used and stems(words[at]) & stems(toks[k]): idx.append(at); k += 1; at += 1
                elif idx and at - idx[-1] <= 1 and not low[at].isdigit(): at += 1
                else: break
            if k == len(toks) and idx[0] == i:
                c, j = before(i)
                if hit is None or (c is not None and hit[0] is None): hit = (c, idx, j)
                if c is not None: break
        if hit:
            used.update(hit[1])
            if hit[0] is not None: used_num.add(hit[2])
            out[ni] = hit[0] or 1
            # "Wake up 5 peons" after "use it on Lazy Peons": for something you kill or use (not an item you end up
            # holding) a later number that carries a word of the name is its count
            if hit[0] is None and kinds and kinds[ni] != "item": missing.append(ni)
        else: missing.append(ni)
    # names the text does not spell out: a number followed by words of the name
    claims = {}
    for ni in missing:
        want = set()
        for t in re.findall(r"[A-Za-z']+", names[ni]):
            if t.lower() not in ("the", "of", "a", "an", "and"): want |= stems(t)
        best = None
        for i in range(len(words)):
            c = num(i)
            if c is None or i in used_num: continue
            k0 = i + 1
            if k0 + 1 < len(words) and low[k0 + 1] == "of": k0 += 2          # "three pieces of ..."
            nxt = []
            for k in range(k0, min(len(words), k0 + 3)):
                if num(k) is not None: break
                nxt.append(k)
            hits = [k - k0 for k in nxt if k not in used and stems(words[k]) & want]
            if hits and (best is None or len(hits) > best[0]): best = (len(hits), i, c, hits[0], "each" in low[i + 1:i + 7])
        if best: claims.setdefault(best[1], []).append((ni, best[2], best[3], best[4]))
        elif out[ni] is None: out[ni], known[ni] = 1, False
    for i, lst in sorted(claims.items()):
        c = lst[0][1]
        if len(lst) == 1:
            ni, _, at, _e = lst[0]
            if at <= 1: out[ni] = c                # the name's word is one of the first two after the number
            elif out[ni] is None: out[ni], known[ni] = 1, False
        elif lst[0][3]:                           # "7 Power Crystals of each colour"
            for ni, _, _a, _e in lst: out[ni] = c
        elif len(lst) == c:                       # "the three pieces of the key": the number counts the objectives
            for ni, _, _a, _e in lst: out[ni] = out[ni] or 1
        else:
            for ni, _, _a, _e in lst:
                if out[ni] is None: out[ni], known[ni] = 1, False
    return [c or 1 for c in out], known

_AXP = {}
def adjusted_xp(qid, char_level):
    """(memoised: the route search asks for the same quest and level many times; XP is read-only after loading)"""
    k_ = (qid, char_level)
    r_ = _AXP.get(k_)
    if r_ is None: r_ = _AXP[k_] = _adjusted_xp(qid, char_level)
    return r_
def _adjusted_xp(qid, char_level):
    """Quest XP at a character level, using the Forever rule in Questie's QuestieXP.lua (floor of 50%)."""
    if qid not in XP: return 0
    qlvl, xp = XP[qid]
    if qlvl <= 0 or xp <= 0: return 0
    mult = max(5, min(10, 2 * (qlvl - char_level) + 20))
    xp = xp * mult / 10
    if xp <= 100: xp = 5 * math.floor((xp + 2) / 5)
    elif xp <= 500: xp = 10 * math.floor((xp + 5) / 10)
    elif xp <= 1000: xp = 25 * math.floor((xp + 12) / 25)
    else: xp = 50 * math.floor((xp + 25) / 50)
    return int(xp)

def pos(t, i):
    """Positional read from a CBOR array that may have been stored sparse (as a map)."""
    if t is None: return None
    if isinstance(t, list): return t[i] if i < len(t) else None
    return t.get(str(i + 1))

def zone_of(area):
    seen = 0
    while area not in ZONES and area not in CITIES and area in PARENT and PARENT[area] != area and seen < 5:
        area = PARENT[area]; seen += 1
    return area

def area_map(t):
    """Spawn tables keyed by area id; a table whose keys start at 1 was stored as an array."""
    if isinstance(t, list): return {str(i + 1): v for i, v in enumerate(t) if v}
    return t or {}

def spawns_in(entity, spawn_key, zone):
    out = []
    for area, pts in area_map(entity.get(spawn_key)).items():
        za = zone_of(int(area))
        if za in zone:
            out += [(p[0], p[1], za) for p in pts if len(p) >= 2 and p[0] >= 0 and p[1] >= 0]
    return out

def has_spawns(entity, spawn_key):
    return bool(area_map(entity.get(spawn_key)))

def clusters(points, cell=6.0, every=False):
    """Grid clusters -> [(x, y, count)], biggest first; keeps the ones worth walking to (the six biggest that hold at least
    12% of the points). every=True: every cell with two points or more (the final choice of a kill step's spot weighs the
    walk inside the camp itself, so a smaller group beside the route may win)."""
    if not points: return []
    grid = collections.defaultdict(list)
    for x, y, a in points: grid[(a, int(x // cell), int(y // cell))].append((x, y, a))
    cl = sorted(((sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps), ps[0][2], len(ps)) for ps in grid.values()),
                key=lambda c: -c[3])
    if every: return [c for c in cl if c[3] >= 2] or cl[:1]
    keep = [c for c in cl if c[3] >= max(2, 0.12 * len(points))] or cl[:1]
    return keep[:6]

CAMP_PCT = 14.0           # how far (map percent) from a kill step's spot its spawns count as one camp (as in tour())
def outside_camp(pts, c, r=CAMP_PCT):
    """An objective whose spawns all stand outside the camp around spot c: (yards to its nearest spawn and back, that
    spawn, where its own work starts); (0, c) when it has a spawn in the camp."""
    pp = [q for q in pts if q[2] == c[2]]
    if not pp or any(math.hypot(q[0] - c[0], q[1] - c[1]) <= r for q in pp): return 0.0, c
    q = min(pp, key=lambda q: yards0(c, q))
    return 2 * yards0(c, q), (q[0], q[1], q[2])

def one_camp(objs, r=CAMP_PCT):
    """Do the objectives share a camp: a spawn group of the first with a spawn of every other one within r map percent?"""
    return any(all(any(q[2] == c[2] and math.hypot(q[0] - c[0], q[1] - c[1]) <= r for q in o2["pts"]) for o2 in objs[1:])
               for c in clusters(objs[0]["pts"], every=True))

def dist(a, b):
    """Map-percent distance; crossing into another zone's map costs a fixed 70."""
    return math.hypot(a[0] - b[0], a[1] - b[1]) + (70 if a[2] != b[2] else 0)

def clean(s): return (s or "").replace("--", "-").replace("|", "").replace(">>", "").replace("<<", "").strip()

# ---- who you may talk to, and when the game will give a quest -------------------------------------------------
# NPC field 13 is "A", "H", "AH" or missing; missing means hostile to both factions OR simply not recorded. Only an
# NPC positively marked friendly is an ordinary talk step. For an unmarked NPC the generator looks for evidence
# (npc_trust) and writes its steps so that they cannot stop the guide (emit_part, "try" steps):
#   note     who_and_when.json says how to approach it (disguise, fight first...): counted, note printed
#   ally     a quest it gives or takes is Alliance-only by race requirement, or pays Alliance-city reputation:
#            the NPC must talk to Alliance characters. Counted in the plan
#   rep      a quest it gives or takes rewards reputation with a faction that starts hostile (Timbermaw Hold, the
#            centaur clans, Barkskin Burrow), or the file gates it behind a quest: optional branch, not counted
#   unknown  nothing known: optional, not counted
# Facts that are not in the quest database (seen in play, or Classic knowledge) live in who_and_when.json.
_S1F = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "who_and_when.json")
_S1 = json.load(open(_S1F, encoding="utf-8")) if _os.path.exists(_S1F) else {}
HOSTILE_START = {int(k): str(v) for k, v in _S1.get("hostile_factions", {}).items()}   # faction id -> name
ALLY_FACTIONS = {int(x) for x in _S1.get("alliance_factions", [])}
NPC_NOTES = {int(k): str(v) for k, v in _S1.get("npc_notes", {}).items()}      # npc id -> how to approach it
NPC_SEEN = {int(k): str(v) for k, v in _S1.get("npc_seen", {}).items()}        # npc id -> what was seen in play
NPC_OK = {int(x) for x in _S1.get("npc_ok", [])}                               # npc ids seen friendly in play
NPC_GATE = {int(k): int(v) for k, v in _S1.get("npc_gate", {}).items()}        # npc id -> quest to hand in before it is tried
EXTRA_PRE = {int(k): [int(x) for x in v] for k, v in _S1.get("extra_pre", {}).items()}   # quest id -> quests handed in first
QUEST_SEEN = {int(k): str(v) for k, v in _S1.get("quest_seen", {}).items()}    # quest id -> what was seen in play
GROUP_QUESTS = {int(k): int(v) for k, v in _S1.get("group_quests", {}).items()}   # quest id -> group size it needs
PVP_QUESTS = {int(k): str(v) for k, v in _S1.get("pvp_quests", {}).items()}    # quest id -> why it is a PvP quest
UNCOUNTED = ("rep", "unknown", "pvp", "group", "repgoal", "disputed")       # classes whose XP the plan does not rely on
# NPCs checked one by one (faction tables, Classic pages, play), all kept in who_and_when.json:
NPC_COND = {int(x) for x in _S1.get("npc_condition", [])}                      # hostile until a confirmed condition is met (npc_notes says which): ordinary steps, note on every step of the quest
NPC_USE = {int(k): int(v) for k, v in _S1.get("npc_use", {}).items()}          # condition NPC -> item to use beside him first (Krolg: Dartol's Rod): item button on his steps
NPC_REQ = {int(k): str(v) for k, v in _S1.get("npc_req", {}).items()}          # npc id -> the reputation it needs, in words for the step
NPC_OPEN = {int(k): str(v) for k, v in _S1.get("npc_unconfirmed", {}).items()} # npc id -> what to look at; still a safe side step
NPC_DROP = {int(k): str(v) for k, v in _S1.get("npc_drop", {}).items()}        # npc id -> why its quests are not for a leveling character
QUEST_DROP = {int(k): str(v) for k, v in _S1.get("quest_drop", {}).items()}    # quest id -> why no zone guide can offer it
QUEST_DISPUTED = {int(k): str(v) for k, v in _S1.get("quest_disputed", {}).items()}   # quest id -> why the game may not offer it (sources disagree)
for _k, _v in _S1.get("npc_name", {}).items():                                 # npc id -> its name in the current game data
    if int(_k) in NPC: NPC[int(_k)] = dict(NPC[int(_k)], **{"1": str(_v)})
_TRUST, _NPCQ = {}, {}
def npc_quests(nid):
    if not _NPCQ:
        for q_ in Q.values():
            for n_ in (pos(q_.get("2"), 0) or []) + (pos(q_.get("3"), 0) or []): _NPCQ.setdefault(n_, []).append(q_)
    return _NPCQ.get(nid, [])
def npc_trust(nid):
    """(class, evidence) for an NPC the guide wants to talk to: "ok" (marked friendly to the Alliance), "horde",
    or one of the classes above with a few words saying what the evidence is."""
    if nid not in _TRUST:
        n = NPC.get(nid) or {}
        if n.get("13") in FRIENDLY or nid in NPC_OK or nid in NPC_COND: r = ("ok", "")
        elif n.get("13"): r = ("horde", "")
        else:
            mine = [q_ for q_ in npc_quests(nid) if not (q_.get("6") or 0) or ((q_.get("6") or 0) & RACE_MASK)]
            reps = sorted({f for q_ in mine for f, a in (q_.get("26") or []) if f in HOSTILE_START and a > 0})
            if nid in NPC_NOTES: r = ("note", NPC_NOTES[nid])
            elif reps or nid in NPC_GATE:
                r = ("rep", f"the quests here pay {HOSTILE_START[reps[0]]} reputation, a faction that starts hostile" if reps else "")
            elif any((q_.get("6") or 0) and not ((q_.get("6") or 0) & ~RACE_MASK) for q_ in mine):
                r = ("ally", "the quest here is for Alliance characters only")
            elif any(f in ALLY_FACTIONS and a > 0 for q_ in mine for f, a in (q_.get("26") or [])):
                r = ("ally", "the quest here pays Alliance reputation")
            else: r = ("unknown", "")
        _TRUST[nid] = r
    return _TRUST[nid]

class Giver:
    trust, why = "ok", ""
    rare, droppers = False, frozenset()      # item starter: a chance drop, and the NPCs it drops from
    def __init__(self, kind, eid, name, pts):
        self.kind, self.id, self.name, self.pts = kind, eid, name, pts

_STRAY = {}
def stray_record(nid, p):
    """A spawn record of a quest NPC that is a recording artefact: the NPC also has records in another zone, and this
    one sits on top of a different quest NPC (Ketharas, Mount Hyjal, has a second record two yards from Greta Mosshoof
    in Felwood; Nami of Everlook has one on Kaylaena's own spot in Hyjal). Only NPCs new in Forever (id
    200000 and up), within 2.5 yards. Such a record is not a place to send the player."""
    if nid not in _STRAY:
        recs_ = [(x_[0], x_[1], zone_of(int(a_))) for a_, ps_ in area_map((NPC.get(nid) or {}).get("7")).items() for x_ in ps_ if len(x_) >= 2]
        flag_ = set()
        if nid >= 200000 and len({r_[2] for r_ in recs_}) > 1:          # new in Forever, recorded in more than one zone
            for r_ in recs_:
                if r_[2] in CITIES: continue                                 # a city is too crowded to tell
                w_ = WIDTH.get(r_[2], 3500); fx_, fy_ = w_ / 100.0, w_ / 150.0
                if any(math.hypot((x_[0] - r_[0]) * fx_, (x_[1] - r_[1]) * fy_) <= 2.5
                       for other in _quest_npcs() if other != nid
                       for a_, ps_ in area_map((NPC.get(other) or {}).get("7")).items() if zone_of(int(a_)) == r_[2]
                       for x_ in ps_ if len(x_) >= 2): flag_.add(r_)
            if len(flag_) == len(recs_): flag_ = set()                   # every record sits on someone: no way to tell, keep all
        _STRAY[nid] = flag_
    return (p[0], p[1], p[2]) in _STRAY[nid]
_COPIED, _QENT = {}, {}
COPY_YD, COPY_WORLD_YD = 2.5, 300.0
SPAWN_DROP = {(k_, int(i_)): [(zone_of(int(r_[0])), float(r_[1]), float(r_[2])) for r_ in v_]
              for k_ in ("npc", "object") for i_, v_ in _S1.get(k_ + "_spawn_drop", {}).items()}   # records wrong by hand
def _records(kind, eid):
    e_ = (NPC if kind == "npc" else OBJ).get(eid) or {}
    return [(x_[0], x_[1], zone_of(int(a_))) for a_, ps_ in area_map(e_.get("7" if kind == "npc" else "4")).items()
            for x_ in ps_ if len(x_) >= 2 and x_[0] >= 0 and x_[1] >= 0]
def _apart(p, q):
    """Yards between two spawn records: on one map from the zone width, across maps from travel.json's world placement
    (off by up to about 130 yards at a zone border); None when a map has no placement."""
    if p[2] == q[2]:
        w_ = WIDTH.get(p[2], 3500)
        return math.hypot((p[0] - q[0]) * w_ / 100.0, (p[1] - q[1]) * w_ / 150.0)
    a_, b_ = world_pos(p), world_pos(q)
    return math.hypot(a_[0] - b_[0], a_[1] - b_[1]) if a_ and b_ and a_[2] == b_[2] else None
def copied_record(kind, eid, p):
    """A spawn record of a quest NPC or object that is another quest NPC's or object's spot: it is the entity's only
    record in its zone, it lies more than COPY_WORLD_YD yards from each of the entity's records in other zones, and it is
    within COPY_YD yards of a record of a differently named quest NPC or object whose own records all agree with each
    other. (The Argent Wayfinder has a Western Plaguelands record on Fallen Skyborne's spot; the Wayfinder stands in
    the Eastern Plaguelands.) Such a record is not a place to send the player. Cities are too crowded to tell. Records
    found wrong by hand are listed in who_and_when.json (npc_spawn_drop, object_spawn_drop)."""
    key_ = (kind, eid, p[0], p[1], p[2])
    if key_ not in _COPIED:
        rs_ = _records(kind, eid)
        hit_ = any(a_ == p[2] and abs(x_ - p[0]) < 0.05 and abs(y_ - p[1]) < 0.05 for a_, x_, y_ in SPAWN_DROP.get((kind, eid), ()))
        if not hit_ and p[2] not in CITIES and sum(1 for r_ in rs_ if r_[2] == p[2]) == 1:
            far_ = [_apart(p, r_) for r_ in rs_ if r_[2] != p[2]]
            if far_ and all(d_ is not None and d_ > COPY_WORLD_YD for d_ in far_):
                if not _QENT:
                    ids_ = {(k2_, i2_) for q_ in Q.values() for f_ in ("2", "3") for j_, k2_ in ((0, "npc"), (1, "object"))
                            for i2_ in (pos(q_.get(f_), j_) or [])}
                    for k2_, i2_ in sorted(ids_):
                        for r_ in _records(k2_, i2_): _QENT.setdefault(r_[2], []).append((k2_, i2_, r_))
                name_ = clean(((NPC if kind == "npc" else OBJ).get(eid) or {}).get("1")).lower()
                for k2_, i2_, r_ in _QENT.get(p[2], ()):
                    if (k2_, i2_) == (kind, eid) or _apart(p, r_) > COPY_YD: continue
                    if clean(((NPC if k2_ == "npc" else OBJ).get(i2_) or {}).get("1")).lower() == name_: continue
                    rs2_ = _records(k2_, i2_)
                    if all(d_ is not None and d_ <= COPY_WORLD_YD for d_ in (_apart(a_, b_) for a_ in rs2_ for b_ in rs2_)):
                        hit_ = True
                        break
        _COPIED[key_] = hit_
    return _COPIED[key_]
_QNPC = []
def _quest_npcs():
    if not _QNPC:
        _QNPC.extend(sorted({n_ for q_ in Q.values() for f_ in ("2", "3") for n_ in (pos(q_.get(f_), 0) or [])}))
    return _QNPC
_QKILL = set()
def quest_kill_npcs():
    """NPCs some quest sends you to kill or loot: a creature objective, or the dropper of an item objective."""
    if not _QKILL:
        for q_ in Q.values():
            ob_ = q_.get("10")
            for e_ in pos(ob_, 0) or []: _QKILL.add(e_[0])
            for e_ in pos(ob_, 2) or []: _QKILL.update((ITEM.get(e_[0]) or {}).get("2") or [])
        _QKILL.add(-1)
    return _QKILL

def kill_src(o):
    """NPC ids an objective sends you to kill or loot."""
    return {nid for o2 in (o.get("subs") or [o]) if o2["kind"] in ("creature", "killcredit", "item") for nid, _ in (o2.get("src") or [])}

_ITEM_BY_NAME = {}
def carried_item(qid, q):
    """An event-only quest whose text names an item that drops from a mob and that the quest does not hand you
    ("Enter the Well of Eternity and observe its effects on the Venom-dripping Heart"): the event counts only
    while you carry that item. -> (item id, dropper ids) or None."""
    if not q.get("9") or any(pos(q.get("10"), k_) for k_ in range(6)): return None
    if not _ITEM_BY_NAME:
        for k_ in sorted(ITEM):
            nm_ = clean(ITEM[k_].get("1"))
            if nm_ and len(nm_) > 6 and ITEM[k_].get("2"): _ITEM_BY_NAME.setdefault(nm_, k_)
    txt_ = " ".join(x for x in (q.get("8") or []) if x)
    for nm_ in sorted(_ITEM_BY_NAME, key=lambda n_: (-len(n_), n_)):
        k_ = _ITEM_BY_NAME[nm_]
        if nm_ in txt_ and q.get("11") != k_: return k_, frozenset(n_ for n_ in ITEM[k_]["2"] if NPC.get(n_))
    return None

def givers(q, field, zone):
    """Quest starters/finishers located in `zone`. Returns (list_in_zone, exists_anywhere, item_started)."""
    t = q.get(field)
    res, anywhere, by_item = [], False, False
    for nid in pos(t, 0) or []:
        n = NPC.get(nid)
        if not n: continue
        tr_ = npc_trust(nid)
        if tr_[0] == "horde": continue
        if field == "2" and (nid in BAD_GIVER_IDS or clean(n.get("1")) in BAD_GIVERS): continue
        anywhere = True
        pts = [p_ for p_ in spawns_in(n, "7", zone) if not stray_record(nid, p_) and not copied_record("npc", nid, p_)]
        if pts:
            res.append(Giver("npc", nid, clean(n.get("1")), pts)); res[-1].trust, res[-1].why = tr_
    for oid in pos(t, 1) or []:
        o = OBJ.get(oid)
        if not o: continue
        anywhere = True
        pts = [p_ for p_ in spawns_in(o, "4", zone) if not copied_record("object", oid, p_)]
        if pts: res.append(Giver("object", oid, clean(o.get("1")), pts))
    for iid in pos(t, 2) or []:
        by_item = True
        if field != "2": continue
        it = ITEM.get(iid) or {}
        # a dropper marked friendly to both factions counts when a quest sends you to kill it (Commander Haalien)
        drops = [n for n in (it.get("2") or []) if NPC.get(n) and (NPC[n].get("13") not in FRIENDLY or (n in quest_kill_npcs() and not not_a_mob(NPC[n])))]
        rates = [r for r in (DROP.get(iid, {}).get(n) for n in drops) if r]
        named = bool(drops) and all(spawn_count(NPC[n]) <= 1 for n in drops)
        # A dependable drop is an ordinary pickup. Any other drop is a chance find: the pickup is an optional step
        # gated on carrying the item, placed after a step that kills the droppers, and the quest counts no XP.
        rare = not ((rates and sum(rates) / len(rates) >= 15) or (not rates and named and len(drops) <= 3) or it.get("3"))
        if rare and not drops: continue
        pts, who = [], []
        for n in sorted(drops, key=lambda n: -len(spawns_in(NPC[n], "7", zone)))[:3]:
            pp = spawns_in(NPC[n], "7", zone)
            if pp: pts += pp; who.append(clean(NPC[n].get("1")))
        objs_ = []
        for o in (it.get("3") or [])[:3]:
            pp = spawns_in(OBJ.get(o) or {}, "4", zone)
            if pp: pts += pp; objs_.append(clean((OBJ.get(o) or {}).get("1")))
        if pts:
            g = Giver("item", iid, clean(it.get("1")), pts); g.mobs, g.objs = who, objs_
            g.rare, g.droppers = rare, frozenset(drops)
            res.append(g); anywhere = True
    if any(g.trust == "ok" for g in res): res = [g for g in res if g.trust == "ok"]    # prefer who is known to be friendly
    return res, anywhere, by_item

def chain_gives(qid, iid, depth=0, seen=None):
    """Does a quest this one needs first (fields 13 and 12, followed back) hand over item iid, as its source
    item (field 11) or as a reward (the item's field 6)?"""
    seen = set() if seen is None else seen
    q = Q.get(qid) or {}
    for p_ in sorted(set((q.get("13") or []) + [abs(g) for g in (q.get("12") or [])])):
        if p_ in seen or depth > 8: continue
        seen.add(p_)
        if (Q.get(p_) or {}).get("11") == iid or p_ in ((ITEM.get(iid) or {}).get("6") or []): return True
        if chain_gives(p_, iid, depth + 1, seen): return True
    return False
def _end_zones(q):
    """Zones where a quest is handed in: where its finishing NPCs and objects stand."""
    out = set()
    for nid in pos(q.get("3"), 0) or []:
        out |= {zone_of(int(a)) for a in area_map((NPC.get(nid) or {}).get("7"))}
    for oid in pos(q.get("3"), 1) or []:
        out |= {zone_of(int(a)) for a in area_map((OBJ.get(oid) or {}).get("4"))}
    return out
def _third_zone_work(qid, q, zone, outside):
    """True when a quest picked up in `zone` and handed in elsewhere has work (objectives in `outside`) that is neither in
    `zone` nor in the zone it is handed in: no guide does that part, so carrying it would leave it in the log."""
    ends_ = _end_zones(q) - set(zone)
    if not ends_: return False                      # hand-in place not on record: as before
    there = {o["idx"] for o in objectives(qid, q, frozenset(ends_)) if o["pts"]}
    return any(o["idx"] not in there for o in outside)
def objectives(qid, q, zone):
    """-> list of dicts {idx, kind, names, pts, elite, exists}; pts are spawn points inside `zone`."""
    t = q.get("10")
    groups = []
    qtext = " ".join(q.get("8") or [])
    creatures = [("creature", e) for e in (pos(t, 0) or [])]
    kills = [("killcredit", e) for e in (pos(t, 4) or [])]
    objs = [("object", e) for e in (pos(t, 1) or [])]
    items = [("item", e) for e in (pos(t, 2) or [])]
    if qid in ITEM_FIRST: order = items + creatures + kills + objs
    elif qid in OBJECT_FIRST: order = objs + creatures + kills + items
    else: order = creatures + kills + objs + items
    # Amounts. The database has no count in its objective records (only the id, a text and an icon), so the quest
    # text is the only source; a hand list (COUNTS) covers quests whose text is empty or wrong.
    def _lab(kind, e):
        if kind == "item": return clean((ITEM.get(e[0]) or {}).get("1"))
        if kind == "creature": return clean((NPC.get(e[0]) or {}).get("1"))
        if kind == "object": return clean((OBJ.get(e[0]) or {}).get("1"))
        ids = [n for n in (e[0] if isinstance(e[0], list) else [e[0]]) if NPC.get(n)]
        return clean(NPC[next((n for n in ids if spawns_in(NPC[n], "7", zone)), ids[0])].get("1")) if ids else ""
    need, known = counts_from_text(q, [_lab(k_, e_) for k_, e_ in order], [k_ for k_, e_ in order])
    for i_, c_ in COUNTS.get(qid, {}).items():
        if 0 < i_ <= len(need): need[i_ - 1], known[i_ - 1] = c_, True
    for idx, (kind, e) in enumerate(order, 1):
        names, pts, elite, exists, mobs, src, talk = [], [], True, False, [], [], []
        as_talk, extra, cnt = kind != "item", {}, need[idx - 1]
        def add_npc(nid):
            nonlocal elite, exists
            n = NPC.get(nid)
            if not n: return
            if has_spawns(n, "7"): exists = True
            p = spawns_in(n, "7", zone)
            if p:
                nm = clean(n.get("1"))
                pts.extend(p)
                if (as_talk and is_talk(n, qtext)) or nm.startswith("<TXT>") or "Quest Doodad" in nm:
                    # someone to talk to or a spot to reach, not something to kill
                    talk.append("the marked spot" if nm.startswith("<TXT>") or "Doodad" in nm else nm)
                    names.append(talk[-1]); elite = False
                    return
                else:
                    names.append(nm); mobs.append(nm)
                    src.append((nid, ((n.get("4") or 1) + (n.get("5") or n.get("4") or 1)) / 2))
                if (n.get("6") or 0) not in (1, 2, 3): elite = False
        def add_obj(oid):
            nonlocal elite, exists
            o = OBJ.get(oid)
            if not o: return
            if has_spawns(o, "4"): exists = True
            p = spawns_in(o, "4", zone)
            if p: pts.extend(p); names.append(clean(o.get("1"))); elite = False
        if kind == "creature": add_npc(e[0])
        elif kind == "killcredit":
            ids = e[0] if isinstance(e[0], list) else [e[0]]
            for nid in ids: add_npc(nid)
        elif kind == "object": add_obj(e[0])
        else:
            it = ITEM.get(e[0]) or {}
            is_q = it.get("12") == 12
            src_item = e[0]
            all_src = [n for n in (it.get("2") or []) if NPC.get(n)]
            all_obj = [o for o in (it.get("3") or []) if OBJ.get(o) and not generic_container(o, is_q)]
            if not all_src and not all_obj and not it.get("14"):
                # the item is inside another item ("contained in"): go where that one comes from
                for c in sorted(it.get("4") or []):
                    ci = ITEM.get(c) or {}
                    cs = [n for n in (ci.get("2") or []) if NPC.get(n)]
                    co = [o for o in (ci.get("3") or []) if OBJ.get(o) and not generic_container(o, True)]
                    if cs or co:
                        src_item, all_src, all_obj = c, cs, co
                        extra["via"], extra["src_item"] = clean(ci.get("1")), c
                        break
            # only hostile mobs count as drop sources; an Alliance NPC or a service NPC listed here sells or hands over the item
            friendly_src = [n for n in all_src if NPC[n].get("13") == "A" or is_service(NPC[n])]
            # tradeable goods only: not quest-class (unless on the hand list), and not a quest drop (item level 1 with the quest-drop flag)
            tradeable = bool(it.get("1")) and (e[0] in AH_QUEST_ITEMS or
                                               (not is_q and not ((it.get("7") or 0) & 2048) and (it.get("9") or 0) > 1))
            if tradeable: extra["tradeable"] = e[0]
            hostile = [n for n in all_src if n not in friendly_src]
            in_zone = [n for n in hostile if spawns_in(NPC[n], "7", zone)]
            _norm = [n for n in in_zone if (NPC[n].get("6") or 0) == 0]
            known_r = [r for r in (DROP.get(src_item, {}).get(n) for n in (_norm or in_zone)) if r]
            if len(all_src) >= 25 and (not known_r or max(known_r) < 2): extra["worlddrop"] = True
            # ordinary mobs drop it: do not send the player after elites; rares are not there when you need them
            cand = _norm or [n for n in in_zone if (NPC[n].get("6") or 0) not in (2, 4)] or in_zone
            # prefer mobs a character on this quest can fight: not more than 2 levels above the quest
            qlv_ = q.get("5") or 0
            fair = [n for n in cand if (NPC[n].get("5") or 0) <= qlv_ + 2]
            if fair and qlv_ > 0: cand = fair
            # The best droppers only: every mob with at least half the best rate. The others are not named and not planned.
            def rate_of(n): return DROP.get(src_item, {}).get(n) or 0
            def nsp(n): return len(spawns_in(NPC[n], "7", zone))
            rated = [n for n in cand if rate_of(n)]
            if rated:
                top = max(rate_of(n) for n in rated)
                keep = [n for n in rated if rate_of(n) >= 0.5 * top]
                # too few of them to farm that many: take every mob with at least a quarter of the best rate
                if sum(nsp(n) for n in keep) * 3 < cnt / (top / 100.0): keep = [n for n in rated if rate_of(n) >= 0.25 * top]
            else: keep = cand
            keep = sorted(keep, key=lambda n: (-round(rate_of(n) / 10.0), -nsp(n), n))      # equal droppers: the most common first
            for nid in keep[:8]: add_npc(nid)                   # pins cover up to eight kinds; the step names three
            if len(keep) > 3: extra["more_mobs"] = len(keep) - 3
            for nid in all_src:                                 # (a friendly NPC that hands it over somewhere else counts too)
                if has_spawns(NPC[nid], "7"): exists = True
            obj_pts, obj_names = [], []
            for oid in all_obj[:6]:
                o = OBJ[oid]
                if has_spawns(o, "4"): exists = True
                p = spawns_in(o, "4", zone)
                if p: obj_pts.extend(p); obj_names.append(clean(o.get("1")))
            obj_names = list(dict.fromkeys(obj_names))
            if obj_pts and len(obj_pts) <= 2 and not mobs:
                # a named elite (one spawn) standing on the only place the item lies: it is that elite's, and the kill
                # comes first. An ordinary elite mob next to it is a guard: the time model fights it, the quest stays.
                g_ = [h for p_ in obj_pts for h in hostiles_near(p_, 6) if h[5] in (1, 2, 3) and spawn_count(NPC[h[2]]) <= 1]
                if g_ and all(any(h[2] == g_[0][2] for h in hostiles_near(p_, 6)) for p_ in obj_pts):
                    extra["guard"] = (g_[0][3], g_[0][4]); extra["guard_obj"] = obj_names[0]
                    add_npc(g_[0][2]); obj_pts = []
            if obj_pts and mobs:
                # Two ways to get it. Time both, send the player to the cheaper, name the other in the step.
                _r = [rate_of(n) for n, _ in src if rate_of(n)]
                _kills = cnt / ((sum(_r) / len(_r) if _r else ASSUMED_DROP) / 100.0)
                if cnt * PICK_SEC * 2 <= _kills * KILL_SEC * (ELITE_KILL if elite else 1.0):
                    extra["alt_mobs"], extra["alt_elite"] = list(dict.fromkeys(mobs))[:3], elite
                    names, pts, mobs, src = list(obj_names), list(obj_pts), [], []
                    elite = False
                else: extra["alt_objs"] = obj_names[:2]
            elif obj_pts: pts.extend(obj_pts); names.extend(obj_names); elite = False
            vend_ = set(it.get("14") or [])
            if not pts:
                # a vendor is on the item's vendor list or has service flags: a creature the data only marks
                # friendly does not sell anything. Vendors outside a capital city first (Dolanaar before Darnassus).
                cand_v = [x for x in (friendly_src + (it.get("14") or [])) if spawns_in(NPC.get(x) or {}, "7", zone)
                          and (x in vend_ or is_service(NPC.get(x)))]
                cand_v = sorted(dict.fromkeys(cand_v), key=lambda x: (any(str(c_) in area_map(NPC[x].get("7")) for c_ in CITIES), cand_v.index(x)))
                for nid in cand_v[:4]:
                    n = NPC.get(nid)
                    if n and npc_trust(nid)[0] == "ok":          # an unmarked NPC is not taken for a vendor
                        p = spawns_in(n, "7", zone)
                        if has_spawns(n, "7"): exists = True
                        if p: pts.extend(p); names.append("vendor " + clean(n.get("1"))); elite = False
            if not pts:
                # its only droppers are creatures the data marks friendly (no vendor list, no service flags):
                # the step says where it drops and never "buy"; no kill line (an Alliance-marked NPC is never a kill target)
                fd_ = [x for x in friendly_src if x not in vend_ and not is_service(NPC[x]) and spawns_in(NPC[x], "7", zone)]
                for nid in fd_[:4]:
                    pts.extend(spawns_in(NPC[nid], "7", zone)); names.append(clean(NPC[nid].get("1"))); exists = True; elite = False
                if fd_: extra["friendly_drop"] = list(dict.fromkeys(clean(NPC[x].get("1")) for x in fd_[:4]))
            if not pts and not all_src and not all_obj and not it.get("14"):
                # Nothing drops, holds or sells it. The quest's own source items (field 21) may be its parts:
                # "Pamela's Doll" is put together from three pieces that lie in Darrowshire.
                parts = []
                for pi in (q.get("21") or []):
                    pit, pp, pn = ITEM.get(pi) or {}, [], []
                    for oid in (pit.get("3") or [])[:4]:
                        sp_ = spawns_in(OBJ.get(oid) or {}, "4", zone)
                        if sp_: pp += sp_; pn.append(clean(OBJ[oid].get("1")))
                    for nid in (pit.get("2") or [])[:4]:
                        sp_ = spawns_in(NPC.get(nid) or {}, "7", zone)
                        if sp_ and NPC[nid].get("13") not in FRIENDLY: pp += sp_; pn.append(clean(NPC[nid].get("1")))
                    if pp: parts.append((pi, clean(pit.get("1")), pp, pn))
                mob_part_ = len(parts) == 1 and len(q.get("21") or []) == 1 and not any(spawns_in(OBJ.get(o_) or {}, "4", zone) for o_ in ((ITEM.get(parts[0][0]) or {}).get("3") or []))
                if parts and mob_part_:
                    # one part, and only mobs drop it (Intact Elemental Bracers from Befouled Water Elementals):
                    # a kill-and-loot objective for the part, with its count from the quest text and its drop rate
                    pi, pnm_ = parts[0][0], parts[0][1]
                    pd_ = [nid for nid in sorted((ITEM.get(pi) or {}).get("2") or []) if NPC.get(nid) and NPC[nid].get("13") not in FRIENDLY and spawns_in(NPC[nid], "7", zone)]
                    for nid in ([x for x in pd_ if (NPC[x].get("6") or 0) == 0 and len(spawns_in(NPC[x], "7", zone)) > 1] or pd_): add_npc(nid)     # ordinary mobs before named ones
                    m_ = re.search(r"\b(\d+|" + "|".join(NUMWORD) + r")\s+(?:\w+\s+){0,2}?" + re.escape(pnm_.split()[-1].rstrip("s")) + r"s?\b", qtext, re.I)
                    if m_: cnt = int(m_.group(1)) if m_.group(1).isdigit() else NUMWORD[m_.group(1).lower()]
                    extra["src_item"], extra["part_of"] = pi, pnm_
                    exists = True
                elif parts and len(parts) == len(q.get("21") or []):
                    extra["parts"] = [(pi, nm_) for pi, nm_, _, _ in parts]
                    extra["subpts"] = [pp for _, _, pp, _ in parts]
                    pts = [p_ for _, _, pp, _ in parts for p_ in pp]
                    names = [nm_ for _, nm_, _, _ in parts]; elite, exists = False, True
            if not pts and it.get("1") and q.get("11") != e[0] and chain_gives(qid, e[0]):
                # an earlier quest of its chain hands the item over (source item or reward: Dartol's Rod for
                # Raene's Cleansing 1046): it is in the bags already, nothing to do on the map
                extra["carried"] = True; exists = True
            elif not pts and it.get("1") and q.get("11") != e[0]:
                vend_out = sorted(clean(NPC[x].get("1")) + " (" + (ZONES.get(zone_of(int(a_))) or CITIES.get(zone_of(int(a_))) or "another zone") + ")"
                                  for x in (it.get("14") or []) if NPC.get(x)
                                  for a_ in sorted(area_map(NPC[x].get("7")))[:1])
                if tradeable:
                    extra["nosource"] = True; extra["buy"] = e[0]          # crafted, traded, or a drop of another zone: buy it
                elif vend_out and not exists:
                    # sold only outside the zone: the quest is offered to a character who brings the goods
                    extra["nosource"] = True; extra["buy"] = e[0]; extra["vendors"] = vend_out[:3]
                elif not exists:
                    extra["unknown_src"] = True                            # no source anywhere in the data
            names = names[:3]
            if not names: names = [clean(it.get("1"))]
        if kind in ("creature", "killcredit") and not pts:
            ids_ = e[0] if isinstance(e[0], list) else [e[0]]
            ranks_ = [((NPC.get(n) or {}).get("6") or 0) for n in ids_ if NPC.get(n)]
            if ranks_ and all(r in (1, 2, 3) for r in ranks_): extra["elite_elsewhere"] = True
        if not pts: elite = False
        groups.append(dict(extra, qtext=clean(qtext), hint=" ".join(clean(h[2]) for h in (q.get("29") or []) if h and len(h) > 2 and h[2]),
                           idx=idx, kind=kind, names=list(dict.fromkeys(names))[:3], pts=pts, elite=elite, exists=exists,
                           mobs=list(dict.fromkeys(mobs))[:3], src=src, eid=e[0] if kind != "killcredit" else None,
                           talk=list(dict.fromkeys(talk)) if kind in ("creature", "killcredit") and not src else [],
                           label=(clean((ITEM.get(e[0]) or {}).get("1")) if kind == "item" else
                                  clean((NPC.get(e[0]) or {}).get("1")) if kind == "creature" else
                                  clean((OBJ.get(e[0]) or {}).get("1")) if kind == "object" else
                                  (mobs[0] if mobs else names[0] if names else "")),
                           item=clean((ITEM.get(e[0]) or {}).get("1")) if kind == "item" else None,
                           count=cnt, count_known=known[idx - 1]))
    trig = q.get("9")
    if trig and not order:
        pts = []
        for area, ps in area_map(pos(trig, 1)).items():
            if zone_of(int(area)) in zone: pts += [(p[0], p[1], zone_of(int(area))) for p in ps]
        groups.append(dict(idx=1, kind="event", names=[clean(pos(trig, 0))], pts=pts, elite=False, exists=True, item=None, mobs=[], src=[], eid=None, label="", talk=[],
                           count=1, count_known=True))
    # Spells the quest asks you to cast (objective field 6: The Goddess Provides, Falling With Style). The game counts
    # them like any objective; they are cast where the quest is given (build_zone puts the pin there).
    for n_, e in enumerate(pos(t, 5) or [], len(order) + 1):
        groups.append(dict(idx=n_, kind="event", spell=True, say=clip(clean(qtext), 220) or "Cast the spell the quest asks for", names=["the spell"],
                           pts=[], elite=False, exists=True, item=None, mobs=[], src=[], eid=None, label="", talk=[], count=1, count_known=True))
    # Hidden objectives (field 29): "Slay ghouls to free Darrowshire spirits", "Use the Draco-Incarcinatrix 900 and
    # defeat the dragonkin". The objective itself is a friendly spirit or an object that only appears after a kill, so
    # the kills are booked on the mobs the hidden objective names, and the pins go where those mobs are.
    for h in (q.get("29") or []):
        refs = h[4] if h and len(h) > 4 and h[4] else []
        mons = [r[1] for r in refs if r and r[0] == "monster" and NPC.get(r[1]) and NPC[r[1]].get("13") not in FRIENDLY
                and spawns_in(NPC[r[1]], "7", zone)]
        if not mons or not KILL_VERB.search(h[2] or ""): continue
        at = h[3] if len(h) > 3 and h[3] else 0
        tgt = [g for g in groups if (g["idx"] == at if at else True) and not g["src"] and g["pts"]
               and (g["talk"] or (g["kind"] in ("item", "object") and not any(nm.startswith("vendor ") for nm in g["names"])))]
        if len(tgt) != 1: continue
        g = tgt[0]
        mons = sorted(mons, key=lambda n: (-len(spawns_in(NPC[n], "7", zone)), n))[:3]
        g["src"] = [(n, ((NPC[n].get("4") or 1) + (NPC[n].get("5") or NPC[n].get("4") or 1)) / 2) for n in mons]
        g["mobs"] = [clean(NPC[n].get("1")) for n in mons]
        g["names"], g["talk"] = list(g["mobs"]), []
        g["pts"] = [p_ for n in mons for p_ in spawns_in(NPC[n], "7", zone)]
        g["elite"] = all((NPC[n].get("6") or 0) in (1, 2, 3) for n in mons)
        g["per_kill"] = None if re.search(r"\buntil\b", h[2] or "", re.I) else 100.0      # one for every kill, unless "slay them until..."
        if g["kind"] == "object": g["kind"] = "creature"
    for g in groups:
        n = g["count"]
        g["kills"], g["moblvl"], g["picks"] = 0, 0, 0
        one = [nid for nid, _ in g["src"] if individual(nid, qtext, g["item"] or "")]
        for nid in one: UNIQUE_NAMES.add(clean(NPC[nid].get("1")))
        g["named"] = bool(g["src"]) and len(one) == len(g["src"])
        if g["src"]:
            _lv = [l for _, l in g["src"] if l <= 63]            # level 9999 in the data = an NPC you talk to, not a mob
            g["moblvl"] = sum(_lv) / len(_lv) if _lv else 0
            if g["kind"] in ("creature", "killcredit"): g["kills"] = n
            elif g["kind"] == "item":
                ritem = g.get("src_item") or g["eid"]
                rated = [(nid, DROP[ritem][nid]) for nid, _ in g["src"] if DROP.get(ritem, {}).get(nid)]
                g["rate"], g["rate_note"] = None, None
                if g.get("guard") or g.get("per_kill"): rate = 100.0
                elif rated:
                    w_ = [max(1, len(spawns_in(NPC[nid], "7", zone))) for nid, _ in rated]
                    rate = g["rate"] = min(100.0, sum(r * x for (_, r), x in zip(rated, w_)) / sum(w_))
                    unsure = [DROP_UNSURE[(ritem, nid)] for nid, _ in rated if (ritem, nid) in DROP_UNSURE]
                    if unsure:
                        g["rate_note"] = f"drop rate not known: the data says anything from {min(u[0] for u in unsure):.0f}% to {max(u[1] for u in unsure):.0f}%"
                    elif rate < 5 and (ITEM.get(g["eid"]) or {}).get("12") == 12:
                        # under 5% for a quest item: the figure counts players without the quest
                        g["rate_note"] = f"drop rate not known: the data lists {rate:.0f}%, which counts players without the quest"
                        rate = LOW_DROP
                        # a chance drop from many kinds of mob (six or more): kept open as a side step for the
                        # rest of the guide instead of a step that waits on it; the quest is not counted in the plan
                        if (g.get("more_mobs") or 0) >= 3: g["chance_any"] = True
                elif g["named"]: rate = 100.0                    # a named mob carries its own item
                else: rate, g["rate_note"] = ASSUMED_DROP, "drop rate not known"
                # under 2% is a rare world drop, not something the quest expects you to farm
                g["kills"] = 0 if rate < 2 else int(min(200, max(n, math.ceil(n / (rate / 100.0)))))
        elif g["kind"] in ("item", "object") and g["pts"] and not any(nm.startswith("vendor ") for nm in g["names"]):
            g["picks"] = len(g["parts"]) if g.get("parts") else n          # objects to pick up or click
    return groups

# Quests of a dungeon often carry a second area id (Zul'Farrak quests use 978); the dungeon table lists those too.
DUNGEON_ALT = {int(x) for m in re.findall(r"^\s*\[\d+\]\s*=\s*\{\"[^\"]*\",\s*\{([\d,\s]+)\}",
                                           open(f"{QDB}/support/Forever/Zones/dungeons.lua", encoding="utf-8").read(), re.M)
               for x in m.split(",") if x.strip()}
_ACAN = {}
def alliance_can(qid, depth=0):
    """False when the quest, or a quest it cannot be had without, is for Horde races only."""
    if qid in _ACAN or depth > 8: return _ACAN.get(qid, True)
    q = Q.get(qid) or {}
    races = q.get("6") or 0
    ok = not (races and not (races & RACE_MASK))
    single = [p for p in (q.get("13") or []) if p in Q]
    if ok and single and not any(alliance_can(p, depth + 1) for p in single): ok = False
    if ok and any(not alliance_can(abs(p), depth + 1) for p in (q.get("12") or []) if abs(p) in Q): ok = False
    if ok and q.get("25") in Q and not alliance_can(q["25"], depth + 1): ok = False
    _ACAN[qid] = ok
    return ok

REP_GOAL = re.compile(r"\braise your reputation\b|\breputation\b.{0,60}\bto (neutral|friendly|honored|revered|exalted)\b", re.I)
def soft_class(v, shared=False):
    """Why the game may refuse this quest although the data lists it. -> dict(soft=class or None, soft_why=text,
    uncounted=bool). Classes: the npc_trust classes of its giver and taker, plus pvp, group and repgoal."""
    q, i = v["q"], v["id"]
    rank = {"ok": 0, "note": 1, "ally": 2, "unknown": 3, "rep": 4}
    worst = max([g for g in v["starts"] + v["ends"] if g.kind == "npc"], key=lambda g: (rank.get(g.trust, 0), g.id), default=None)
    cls, why = (worst.trust, worst.why) if worst is not None and worst.trust != "ok" else (None, "")
    src = [nid for o in v["objs"] for o2 in (o.get("subs") or [o]) if o2["kind"] in ("creature", "killcredit", "item")
           for nid, _ in (o2.get("src") or [])]
    # (not in a zone both factions share from level 1, config "shared_hubs": its faction marks do not mean enemy there)
    horde = [] if shared else sorted({clean(NPC[n].get("1")) for n in src if NPC[n].get("13") == "H"})
    if i in QUEST_DISPUTED: cls, why = "disputed", QUEST_DISPUTED[i]
    elif i in GROUP_QUESTS: cls, why = "group", f"needs a group of {GROUP_QUESTS[i]}"
    elif i in PVP_QUESTS: cls, why = "pvp", PVP_QUESTS[i]
    elif horde: cls, why = "pvp", "its targets (" + ", ".join(horde[:2]) + ") are marked as Horde NPCs in the data: attacking them can flag you for PvP and bring their guards"
    elif REP_GOAL.search(" ".join(q.get("8") or [])) or ((pos(q.get("10"), 3) or [0, 0])[1] or 0) > 0:
        cls, why = "repgoal", "it asks for a reputation standing the guide cannot promise"
    hrep = sorted({f for f, a in (q.get("26") or []) if f in HOSTILE_START and a > 0})
    if cls is None and hrep: cls, why = "repq", f"it pays {HOSTILE_START[hrep[0]]} reputation, a faction that starts hostile"
    # soft_pick: the pickup itself may be refused. A quest that is only handed in to an unmarked NPC with evidence
    # (ally, note) is picked up like any other; just its hand-in is written as a side step.
    pick = cls is not None and not (cls in ("ally", "note") and all(g.trust == "ok" for g in v["starts"]))
    return dict(soft=cls, soft_why=why, uncounted=cls in UNCOUNTED, soft_pick=pick,
                soft_end=any(g.kind == "npc" and g.trust != "ok" for g in v["ends"]))

def eligible(qid, q):
    if qid in BLACKLIST: return "blacklisted"
    if qid not in XP or XP[qid][1] <= 0: return "no_xp_data"   # never recorded on Forever (e.g. Season of Discovery leftovers)
    races = q.get("6") or 0
    if races and not (races & RACE_MASK): return "horde"
    if not alliance_can(qid): return "horde"                    # needs a quest that only Horde races can do
    if not (char_combos(qid) & VALID_COMBOS): return "class_none"   # no Alliance race x class can take it
    if q.get("18") or q.get("35") or q.get("31"): return "profession"
    if (q.get("24") or 0) & 1: return "repeatable"
    rep_ = q.get("19")
    if (rep_ and len(rep_) > 1 and (rep_[1] or 0) > 0) or q.get("20"): return "reputation"
    if qid in HARD_EXCLUDE: return "unsatisfiable"
    if (q.get("17") or 0) in DUNGEON_AREAS or (q.get("17") or 0) in DUNGEON_ALT: return "dungeon"
    npc_starts = pos(q.get("2"), 0) or []
    if npc_starts and all(nid in BAD_GIVER_IDS or clean((NPC.get(nid) or {}).get("1")) in BAD_GIVERS for nid in npc_starts):
        return "unsatisfiable"
    if (q.get("17") or 0) in (2597, 3277, 3358, 16606): return "seasonal"   # battleground quests
    if (q.get("17") or 0) in (-22, -284, -366, -369, -370, -374, -375, -376, -21, -41, -364, -365, -25, -1, -221, -344):
        return "seasonal"
    # a class quest that passes every test above: build_zone takes it when it sits in the guide's zone (start, work
    # and hand-in there), as a step shown only to that class; every other user of eligible() leaves it out
    if q.get("7"): return "class"
    return None

DELIVERY = re.compile(r"\s*(speak|talk|deliver|bring|take|report|return|travel|go to|find|seek|give|meet|visit|show|carry|"
                      r"deliver|venture|journey|wait|listen|inform|warn|tell|ask|consult|search for|look for|locate)\b", re.I)
RACE_NAMES = {1: "Human", 4: "Dwarf", 8: "NightElf", 64: "Gnome", 4294967296: "Skyborne"}
RACE_MASK |= 4294967296           # Forever's new Alliance race
for _b, _n in _CFG.get("extra_races", {}).items():
    RACE_NAMES[int(_b)] = _n; RACE_MASK |= int(_b)
# ---- Race and class. The addon reads a filter after "step <<" (and after any line inside a step) with
# addon.applies (GuideLoader.lua:36-102): "/" separates alternatives, a space joins conditions, "!" negates; a race
# is matched against the file token of UnitRace ("NightElf", "Skyborne"), a class against the upper-case file token
# of UnitClass ("WARRIOR"). So the guide adapts to the character in game; there is no setting.
# Class bits: QuestieDB classKeys (enums.json); the nine an Alliance character can have.
CLASS_NAMES = {1: "Warrior", 2: "Paladin", 4: "Hunter", 8: "Rogue", 16: "Priest", 64: "Shaman", 128: "Mage", 256: "Warlock", 1024: "Druid"}
ALL_CLASSES = sum(CLASS_NAMES)
# Which classes each Alliance race can be on Forever. Sources (not Classic's table):
#   Human    Warrior Paladin Rogue Priest Mage Warlock: class letters 3100-3105 (database, Northshire); Hunter: letter
#            92479 "A Scribbled Letter" (database: race Human, class Hunter) and "<< Human Hunter" in Alliance-1-13_Human.lua:234
#   Dwarf    Warrior Paladin Hunter Rogue Priest: letters 3106-3110; Shaman: letter 98581 "Archaic Rune" and Call of Earth
#            94373 (database: race Dwarf, class Shaman), "<< Dwarf Shaman" in Alliance-1-14_DwarfGnome.lua:156
#   Gnome    Warrior Rogue Mage Warlock: letters 3112-3115; Priest: letter 98574 "Hallowed Memorandum" (database),
#            Alliance-1-14_DwarfGnome.lua:155. Shaman: NOT possible on Forever (observed in play),
#            although the database gives Call of Earth 96243 to Dwarf and Gnome: no Gnome Shaman filter, line or plan entry.
#   NightElf Warrior Hunter Rogue Priest Druid: letters 3116-3120 (database), Alliance-1-10_NightElf.lua:117-121
#   Skyborne Warrior Hunter Rogue Mage Druid: the class quests Rorian the Dayseeker (251361) gives on Zephras Isle,
#            92532, 92482, 92483, 92481 (Mage: Alliance races only), 92485 (database), and the trainers of
#            RestedXP-Skyborne V2.lua:167-172; its Shaman quest 92484 is for Horde Skyborne only.
RACE_CLASSES = {1: 1 | 2 | 4 | 8 | 16 | 128 | 256, 4: 1 | 2 | 4 | 8 | 16 | 64, 64: 1 | 8 | 16 | 128 | 256,
                8: 1 | 4 | 8 | 16 | 1024, 4294967296: 1 | 4 | 8 | 128 | 1024}
for _n, _cl in _CFG.get("race_classes", {}).items():          # config: {"Gnome": ["Warrior", ...]} replaces a race's list
    _b = next(b for b, n in RACE_NAMES.items() if n == _n)
    RACE_CLASSES[_b] = sum(b for b, n in CLASS_NAMES.items() if n in _cl)
ALL_COMBOS = frozenset((r, c) for r in RACE_NAMES for c in CLASS_NAMES)            # every race x class, possible or not
VALID_COMBOS = frozenset((r, c) for r, c in ALL_COMBOS if c & RACE_CLASSES.get(r, 0))
# Starting guides are planned for the races that start there (the free guides' #defaultfor: Northshire Human,
# Coldridge Valley Dwarf/Gnome, Shadowglen NightElf, Zephras Isle Skyborne); every other guide for any Alliance race.
GUIDE_RACE = dict({"Elwynn Forest": "Human", "Dun Morogh": "Dwarf/Gnome", "Teldrassil": "NightElf", "Zephras Isle": "Skyborne"}, **GUIDE_RACE)
def start_combos(zname):
    names = (GUIDE_RACE.get(zname) or "").split("/")
    rs = [b for b, n in RACE_NAMES.items() if n in names] or list(RACE_NAMES)
    return frozenset((r, c) for r, c in ALL_COMBOS if r in rs)
_CHAR = {}
def char_combos(qid, depth=0):
    """The race x class combinations that can take the quest: its own race and class fields, and those of the quests it
    cannot be had without (one of the preQuestSingle list, all of preQuestGroup, its parent quest)."""
    if qid in _CHAR: return _CHAR[qid]
    q = Q.get(qid) or {}
    if depth > 10: return ALL_COMBOS
    _CHAR[qid] = ALL_COMBOS                     # (a cycle in the data: no limit from it)
    R = (q.get("6") or 0) & RACE_MASK if q.get("6") else RACE_MASK
    C = (q.get("7") or 0) & ALL_CLASSES if q.get("7") else ALL_CLASSES
    out = frozenset((r, c) for r, c in ALL_COMBOS if r & R and c & C)
    single = [p for p in (q.get("13") or []) if p in Q]
    if single: out &= frozenset().union(*[char_combos(p, depth + 1) for p in single])
    for p in [abs(g) for g in (q.get("12") or []) if abs(g) in Q]: out &= char_combos(p, depth + 1)
    if q.get("25") in Q: out &= char_combos(q["25"], depth + 1)
    _CHAR[qid] = out
    return out
def char_tag(combos):
    """The addon filter for the characters in `combos` ("" = every Alliance character)."""
    if combos >= ALL_COMBOS: return ""
    rs = sorted({r for r, c in combos}, key=lambda b: RACE_NAMES[b]); cs = sorted({c for r, c in combos}, key=lambda b: CLASS_NAMES[b])
    def neg(have, names):
        left = [names[b] for b in sorted(names, key=lambda b: names[b]) if b not in have]
        return "!" + left[0] if len(left) == 1 else "/".join(names[b] for b in have)
    if combos == frozenset((r, c) for r, c in ALL_COMBOS if r in rs): return neg(rs, RACE_NAMES)
    if combos == frozenset((r, c) for r, c in ALL_COMBOS if c in cs): return neg(cs, CLASS_NAMES)
    if all((r, c) in combos for r in rs for c in cs) and len(cs) == 1:     # one class, some races: "Human Paladin/Dwarf Paladin"
        return "/".join(f"{RACE_NAMES[r]} {CLASS_NAMES[cs[0]]}" for r in rs if (r, cs[0]) in VALID_COMBOS) or "/".join(f"{RACE_NAMES[r]} {CLASS_NAMES[cs[0]]}" for r in rs)
    # anything else: the combinations one by one (impossible ones left out; they cannot hide a step from anyone real)
    ok = sorted((x for x in combos if x in VALID_COMBOS), key=lambda x: (RACE_NAMES[x[0]], CLASS_NAMES[x[1]])) or sorted(combos)
    return "/".join(f"{RACE_NAMES[r]} {CLASS_NAMES[c]}" for r, c in ok)
def char_words(tag):
    """The filter in plain words for the step text: "Warrior", "Human or Dwarf", "Dwarf Paladin"."""
    if tag.startswith("!"): return "every class but " + tag[1:] if tag[1:] in CLASS_NAMES.values() else "every race but " + tag[1:]
    parts = [p.replace("NightElf", "Night Elf") for p in tag.split("/")]
    return ", ".join(parts[:-1]) + " or " + parts[-1] if len(parts) > 1 else parts[0]
EXCLUSIVE_TAKEN = {}      # quest id -> zone name that accepts it (filled between passes)
# Classic quests with no XP on record that an eligible quest names as its prerequisite: links of a chain, kept for the chain
NOXP_LINKS = set()
for _i, _q in Q.items():
    if eligible(_i, _q) is None:
        for _p in (_q.get("13") or []) + [abs(_g) for _g in (_q.get("12") or [])]:
            if _p < NEW_QUEST_ID and _p in Q and eligible(_p, Q[_p]) == "no_xp_data": NOXP_LINKS.add(_p)

# ---- Bookkeeping across guides -------------------------------------------------------------------------------------
# What each guide of this build picks up and hands in, and the level it is entered at. Filled by note_guide() after a
# zone's first build; the table of another build (the other continent) can be merged in from the file named in
# CZG_OTHER_INDEX. With it a guide knows whether a quest it would carry away is ever handed in by a later guide, and
# whether a quest it hands in was ever offered by an earlier one. Until a zone has been noted (first pass, or a build
# with no table) the old rules apply.
GUIDE_LEVEL, GUIDE_HANDS, GUIDE_TAKES = {}, collections.defaultdict(set), collections.defaultdict(set)
GUIDE_TAKES_SURE = collections.defaultdict(set)    # the same, counted pickups only: what a character following that guide always has
GUIDE_LAST = {}           # guide -> chain position of its last part (set by the planner for zones visited twice)
GUIDE_PARTS = {}          # guide -> {part number (1-based): chain position}, set with GUIDE_LAST
GUIDE_AREAS, EXTERNAL = {}, set()        # guide -> area ids of its zone; guides known only from another build's table
# A build of a few zones (CZG_ONLY, a testing aid) does not know the other guides, so the cross-guide rules stay off
# there unless CZG_INDEX=1 asks for them; a full build always uses them.
INDEX_ON = _os.environ.get("CZG_INDEX") == "1" or not _os.environ.get("CZG_ONLY")
def city_via(zname):
    """Cities a character passes between the guides of this zone's continent (config "cities_on_the_way"; by default
    Stormwind and Ironforge for the Eastern Kingdoms, none for Kalimdor). One process holds both continents now, so
    the continent is asked of the zone (CONTINENT_OF), not of the config."""
    if "cities_on_the_way" in _CFG: return set(_CFG["cities_on_the_way"])
    return {"Stormwind", "Ironforge"} if CONTINENT_OF.get(zname, CONTINENT) == "Eastern Kingdoms" else set()
def _merge_index(d):
    for name, e in d.items():
        GUIDE_LEVEL[name] = e["level"]; GUIDE_AREAS[name] = frozenset(e.get("areas", []))
        for i in e.get("hands", []): GUIDE_HANDS[int(i)].add(name)
        for i in e.get("takes", []): GUIDE_TAKES[int(i)].add(name)
        for i in e.get("takes_sure", []): GUIDE_TAKES_SURE[int(i)].add(name)
if _os.environ.get("CZG_OTHER_INDEX") and _os.path.exists(_os.environ["CZG_OTHER_INDEX"]):
    _other = json.load(open(_os.environ["CZG_OTHER_INDEX"], encoding="utf-8"))
    _merge_index(_other); EXTERNAL |= set(_other)
_OWN_INDEX = {}
def note_guide(zname, z):
    """Record what a built guide does (called once per zone after the first pass) and write the table to guide_index.json."""
    if not z: return
    e = dict(level=z["parts"][0]["arrive"], areas=sorted(z["zone"]),
             hands=sorted({st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "T"}),
             takes=sorted({st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "A"}),
             takes_sure=sorted({st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "A" and not z["quests"][st["q"]]["cond"]}))
    # the tables used while building stay those of the first pass; a guide the planner has already entered (the planner
    # fills the table from its first pass and then writes the chain position into GUIDE_LEVEL) is not entered again
    if zname not in _OWN_INDEX and zname not in GUIDE_LEVEL: _merge_index({zname: e})
    _OWN_INDEX[zname] = e                                        # the file carries the final guides (emit_part calls this again)
    json.dump(_OWN_INDEX, open(f"{OUT}/guide_index.json", "w", encoding="utf-8", newline="\n"), indent=0, sort_keys=True)
def _starters():
    """The starting zones, once the planner has named them (main block)."""
    return globals().get("STARTERS", ())
def guide_order(name):
    """Where a guide stands in the chain: by the level it is entered at, then by name (the planner may replace this)."""
    return (GUIDE_LEVEL.get(name, 99), name)
def in_city(q, field):
    """Name of the city in which one of the quest's starters (field "2") or finishers ("3") stands, else None."""
    for c in sorted(CITIES):
        if givers(q, field, {c})[0]: return CITIES[c]
    return None

def _elsewhere_end(q, zone):
    """A quest with no objective data whose text sends you to another zone by name ("Find the hermit
    Ketharas on Mount Hyjal") and whose finishers all stand in that zone too: the record of a finisher in this zone is not
    where it is handed in (Ketharas's Felwood record beside Greta Mosshoof)."""
    txt_ = " ".join(x for x in (q.get("8") or []) if x)
    named_ = {a for a, nm in ZONES.items() if a not in zone and nm not in CITIES.values()
              and re.search(r"\b(?:in|on|to|at|into)\s+(?:the\s+)?" + re.escape(nm) + r"\b", txt_)}
    if not named_: return False
    ids_ = pos(q.get("3"), 0) or []
    return bool(ids_) and all(any(zone_of(int(a)) in named_ for a in area_map((NPC.get(n) or {}).get("7"))) for n in ids_)
def build_zone(zone, zname, exclude=frozenset(), entry=0, entry2=0, seed=0, above=None):
    stats = collections.Counter()
    quests = {}
    CLASS_AWAY = []         # class quests that start here and leave the zone: (filter, id, name, where it is handed in)
    CITY_VIA = city_via(zname)
    ready, me = INDEX_ON and zname in GUIDE_LEVEL, guide_order(zname)       # the table of all guides is known from the second pass on
    def later_hand(i): return any(guide_order(b) > me for b in sorted(GUIDE_HANDS.get(i, ())) if b != zname)
    def earlier_take(i):
        if any(guide_order(b) < me for b in sorted(GUIDE_TAKES.get(i, ())) if b != zname): return True
        # a guide of the other build (the other continent): it picks the quest up once it knows this guide hands it in,
        # so "its zone has the quest's giver" has to do, or neither side would ever start
        q_ = Q.get(i)
        if bool(q_) and any(guide_order(b) < me and GUIDE_AREAS.get(b) and givers(q_, "2", GUIDE_AREAS[b])[0] for b in sorted(EXTERNAL)): return True
        # the same for a pure delivery (no objectives) inside one build: the earlier guide takes it only once this
        # guide is known to hand it in, and this guide keeps the hand-in only if an earlier guide can take it. Steps of a
        # quest that in the end nobody picks up are removed when the guides are written (never_picked_up).
        return bool(q_) and not q_.get("10") and any(b != zname and guide_order(b) < me and GUIDE_AREAS.get(b) and givers(q_, "2", GUIDE_AREAS[b])[0]
                                                    for b in sorted(GUIDE_AREAS))
    def earlier_hand(i): return any(guide_order(b) < me for b in sorted(GUIDE_HANDS.get(i, ())) if b != zname)
    def zone_take(i):
        """An earlier guide whose zone holds the quest's giver (it takes the quest along when it ends in a city on the way)."""
        q_ = Q.get(i)
        return bool(q_) and any(b != zname and guide_order(b) < me and GUIDE_AREAS[b] and givers(q_, "2", GUIDE_AREAS[b])[0] for b in sorted(GUIDE_AREAS))
    def had_before(i, depth=0):
        """Could a character following the guides have this quest in the log when he arrives? Picked up by an earlier
        guide, or offered in a city with every quest it needs done before (those are named as lead-ins)."""
        if earlier_take(i): return True
        q_ = Q.get(i)
        if not q_ or depth > 6 or eligible(i, q_) not in (None, "no_xp_data") or not in_city(q_, "2"): return False
        single_, group_ = q_.get("13") or [], [abs(g) for g in (q_.get("12") or [])]
        return (not single_ or any(done_before(p_, depth + 1) for p_ in single_)) and all(done_before(p_, depth + 1) for p_ in group_)
    def done_before(i, depth=0):
        q_ = Q.get(i)
        if earlier_hand(i): return True
        town_ = in_city(q_, "3") if q_ else None
        return bool(town_) and (had_before(i, depth) or (town_ in CITY_VIA and eligible(i, q_) in (None, "no_xp_data") and zone_take(i)))
    for qid, q in Q.items():
        why = eligible(qid, q)
        cls_ = why == "class"                                         # class quest: kept below only if it sits in this zone
        if cls_: why = None
        if why == "no_xp_data" and qid in NOXP_LINKS: why = None      # pays nothing, but a kept quest cannot be had without it
        if why is None and (qid in QUEST_DROP or any(n_ in NPC_DROP for n_ in (pos(q.get("2"), 0) or []) + (pos(q.get("3"), 0) or []))):
            why = "confirmed_out_of_reach"                            # checked NPC: needs a standing or a dungeon quest no leveling guide gives
        if qid in exclude: why = "not_worth_the_time"
        starts, start_any, by_item = givers(q, "2", zone)
        ends, end_any, _ = givers(q, "3", zone)
        if ends and not q.get("10") and _elsewhere_end(q, zone): ends = []       # handed in in the zone its text names
        if EXCLUSIVE_TAKEN.get(qid) not in (None, zname): starts = []
        if any(g_.rare for g_ in starts) and not all(g_.rare for g_ in starts): starts = [g_ for g_ in starts if not g_.rare]
        # a quest that starts from a dropped item belongs where the item drops, not at an NPC elsewhere
        if by_item and (q.get("17") or 0) > 0 and zone_of(q["17"]) not in zone:
            starts = [g_ for g_ in starts if g_.kind == "item"]
        if not starts and not ends: continue
        if why:
            if starts: stats["skip_" + why] += 1
            continue
        objs = objectives(qid, q, zone | OBJECTIVE_AREAS.get(zname, frozenset()))
        objs = read_fix(q, objs, zone | OBJECTIVE_AREAS.get(zname, frozenset()))
        carried_ = [o for o in objs if o.get("carried")]          # items an earlier quest of the chain handed over
        objs = [o for o in objs if not o.get("carried")]
        for o in objs:
            if o.get("spell") and not o["pts"] and (starts or ends): o.update(pts=list((starts or ends)[0].pts), located="giver")
        if any(o["kind"] in ("creature", "killcredit") and "Capture Quest Doodad" in clean((NPC.get(o.get("eid")) or {}).get("1")) for o in objs):
            if starts: stats["skip_world_pvp_capture"] += 1        # credit only while you capture a tower from the other side
            continue
        # an "event" whose completion text is word for word that of the quest that follows belongs to the follow-up
        # (Lost! and A Little Help From My Friends): this quest has no objective of its own
        if any(o["kind"] == "event" for o in objs):
            trig_ = pos(q.get("9"), 0)
            nxt_ = [Q[x] for x in [q.get("22")] + [k_ for k_, f_ in Q.items() if qid in (f_.get("13") or [])][:8] if x in Q]
            if trig_ and any(pos(f_.get("9"), 0) == trig_ and (f_.get("13") and qid in f_["13"]) for f_ in nxt_):
                objs = [o for o in objs if o["kind"] != "event"]; stats["event_belongs_to_follow_up"] += 1
        if any(o.get("elite_elsewhere") for o in objs) and starts:      # its target is a dungeon or elite mob in another zone
            stats["skip_elite"] += 1
            continue
        if any(o["elite"] for o in objs) and (q.get("5") or 1) > 12:     # starter-zone "elites" are meant to be soloed
            # A few elite kills: kept as an optional, labelled quest that the plan does not count. More: left out.
            if sum(o["kills"] or 1 for o in objs if o["elite"]) > ELITE_OPT_KILLS or not starts or not ends:
                if starts: stats["skip_elite"] += 1
                continue
            for o in objs:
                if o["elite"]: o["elite_opt"] = True
            stats["elite_optional"] += 1
        ah_items = []
        if any(o.get("nosource") for o in objs):
            # Needs goods you craft or buy (at the auction house, or from a vendor outside the zone). Kept as an
            # option: the quest shows only if you carry the items, and the first step of the guide lists them.
            if not starts or not ends or not all(o["kind"] == "item" for o in objs if o.get("nosource")):
                if starts: stats["skip_needs_crafted_or_bought_item"] += 1
                continue
            ah_items = [(o["buy"], o["item"] or o["label"], o["count"]) for o in objs if o.get("nosource")]
            for o in objs:
                if o.get("vendors"): BUY_FROM[o["buy"]] = o["vendors"]
            objs = [o for o in objs if not o.get("nosource")]
            stats["auction_house_option"] += 1
        for o in objs:
            # An item with no source anywhere in the data: the step shows the quest text as a side note and cannot block.
            if o.get("unknown_src") and (ends or starts):
                o.update(kind="blind", noobj=True, pts=list((starts or ends)[0].pts), mobs=[], src=[], kills=0, moblvl=0, talk=[], picks=0,
                         text=clean(" ".join(x for x in (q.get("8") or []) if x)))      # (the steps say which item has no source)
                stats["item_without_source"] += 1
        if any(o.get("worlddrop") for o in objs):
            if starts: stats["skip_rare_world_drop"] += 1
            continue
        race_variant = bool(q.get("6")) and ((q.get("6") or 0) & RACE_MASK) != RACE_MASK
        if not race_variant and any(other != qid and EXCLUSIVE_TAKEN.get(other) not in (None, zname)
                                    and not ((Q.get(other, {}).get("6") or 0) and ((Q[other].get("6") or 0) & RACE_MASK) != RACE_MASK)
                                    for other in (q.get("16") or [])):
            if starts: stats["skip_exclusive_with_other_guide"] += 1
            continue
        # Work the data cannot place on the map (no objective data at all, or an item with no known source):
        # still a step, shown with the quest's own text, so the hand-in is never asked for before the work.
        qtext_ = clean(" ".join(x for x in (q.get("8") or []) if x))
        spot = (ends or starts)
        timed_, tmin_ = time_limit(qid, q)
        escort_ = is_escort(qid, q)
        uncertain_, unplaced_, hand_text_ = False, False, None
        if spot:
            same_npc = bool(starts and ends and any(a.kind == b.kind and a.id == b.id for a in starts for b in ends))
            if not objs and qtext_ and (ah_items or carried_):
                # every objective is an item you bring along: nothing to do on the map, the hand-in follows the pickup
                hand_text_ = qtext_
            elif not objs and qtext_:
                work_ = unknown_work(qid, q, qtext_, starts, ends, zone | OBJECTIVE_AREAS.get(zname, frozenset()), escort_)
                if work_: objs, uncertain_ = [work_], True
                elif same_npc or not DELIVERY.match(qtext_): hand_text_ = qtext_       # shown on the hand-in step
            for o in objs:
                if o.get("chance_any"): uncertain_ = True                                 # hand-in only once complete, not counted
                if o.get("unknown_src") and o["kind"] == "blind": uncertain_ = True      # an item with no source anywhere: same rule
                if not o["pts"] and not o["exists"] and o["kind"] != "blind":
                    # an objective nothing in the data can place (an item with no source): shown from the pickup on as a
                    # side step that cannot block; the quest counts as uncertain (hand-in only when complete, no XP planned)
                    o.update(kind="blind", pts=list((starts or ends)[0].pts), mobs=[], src=[], kills=0, moblvl=0, talk=[],
                             text=(f"{o['label']}: " if o["label"] else "") + qtext_)
                    uncertain_ = True
            unplaced_ = uncertain_ and all(o["kind"] == "blind" and not o.get("located") for o in objs if o["pts"])
        in_zone_objs = [o for o in objs if o["pts"]]
        outside_objs = [o for o in objs if not o["pts"] and o["exists"]]
        kinds_ = [("kill" if o["kind"] in ("creature", "killcredit") else o["kind"]) for o in objs]
        # several objectives become one step only where one camp holds them all; an objective far from the others (a
        # single object or mob across the zone) keeps a step of its own, routed like any other, instead of a map pin
        # the step's loop would keep cycling to
        if (len(set(kinds_)) > 1 or (qid >= 90000 and len(kinds_) > len(set(kinds_)))) and len(in_zone_objs) > 1 \
                and not any(o["kind"] == "blind" for o in objs) and one_camp(in_zone_objs):
            m = dict(in_zone_objs[0])
            m.update(idx=0, kind="mixed", idxs=[o["idx"] for o in objs] if not outside_objs else [o["idx"] for o in in_zone_objs],
                     pts=[p for o in in_zone_objs for p in o["pts"]], subpts=[o["pts"] for o in in_zone_objs],
                     subs=[dict(o) for o in in_zone_objs],
                     names=list(dict.fromkeys(n for o in in_zone_objs for n in o["names"]))[:4],
                     mobs=list(dict.fromkeys(n for o in in_zone_objs for n in o["mobs"]))[:4],
                     kills=sum(o["kills"] for o in in_zone_objs), item=None,
                     moblvl=max(o["moblvl"] for o in in_zone_objs))
            in_zone_objs = [m]; stats["mixed_objective_quests"] += 1
        if not starts:
            if by_item or not start_any: continue
            if not (ends or in_zone_objs): continue
            if ready and not had_before(qid):            # nobody following the guides can have it: its steps could never open
                stats["skip_never_offered"] += 1; continue
        if timed_ and (not starts or not ends or outside_objs):
            if starts: stats["skip_timed_ends_elsewhere"] += 1     # the clock would run out between guides
            continue
        if starts and ends and outside_objs and ready:
            stats["skip_work_outside_zone"] += 1          # handed in here, done in another guide's zone: it would sit in the log
            continue
        if starts and not ends and outside_objs and _third_zone_work(qid, q, zone, outside_objs):
            # carried out to the zone that hands it in, but part of its work is in a third zone no step goes to
            # (Ledger from Tanaris: picked up in the Searing Gorge, two of its items are in the Swamp of Sorrows)
            stats["skip_work_in_third_zone"] += 1
            continue
        if cls_ and (not starts or not ends or outside_objs):
            # a class quest that leaves the zone (a chain to a city or another zone) is not routed; the guide's first
            # step for that class names it, with where it goes
            if starts:
                stats["skip_class_leaves_zone"] += 1
                away_ = sorted({zone_of(int(a)) for nid_ in (pos(q.get("3"), 0) or []) for a in area_map((NPC.get(nid_) or {}).get("7"))})
                where_ = next((CITIES[a_] for a_ in away_ if a_ in CITIES), None) or next((ZONES[a_] for a_ in away_ if a_ in ZONES), None)
                CLASS_AWAY.append((char_tag(char_combos(qid)), qid, clean(q.get("1")),
                                   "its work is outside the zone" if ends else (f"to {where_}" if where_ else "to another zone")))
            continue
        city_end_ = None
        if starts and not ends and not outside_objs and CITY_VIA:
            city_end_ = next(((CITIES[c], g_[0]) for c in sorted(CITIES) if CITIES[c] in CITY_VIA
                              for g_ in [givers(q, "3", {c})[0]] if g_), None)
        quests[qid] = dict(id=qid, city_end=city_end_, name=clean(q.get("1")), req=q.get("4") or 1, lvl=q.get("5") or 1,
                           starts=starts, ends=ends, objs=in_zone_objs, outside=bool(outside_objs),
                           inbound=not starts, q=q, finishable=bool(ends) and not outside_objs, ah_items=ah_items,
                           out_ok=any(zone_of(int(a)) in ZONES for nid_ in (pos(q.get("3"), 0) or [])
                                      for a in area_map((NPC.get(nid_) or {}).get("7"))),
                           # who: the step filter for the race x class combinations that can take it; charq: the
                           # guide's planned character (any class of the races that start here, or any Alliance character)
                           # may not take it, so it is extra and not counted in the header's plan
                           who=char_tag(char_combos(qid)), charq=not (char_combos(qid) >= start_combos(zname)),
                           races=[RACE_NAMES[b] for b in RACE_NAMES if any(r_ == b for r_, _ in char_combos(qid))] if char_tag(char_combos(qid)) else [],
                           timed=timed_, tmin=tmin_, escort=escort_, uncertain=uncertain_, unplaced=unplaced_, hand_text=hand_text_,
                           # work the data does not list but the guide can place (an escort or event at the giver, places the
                           # quest text names, a spot checked by hand) and no chance or sourceless item: counted like any quest
                           unc_plain=uncertain_ and all(o.get("located") for o in objs if o["kind"] == "blind")
                                     and not any(o.get("chance_any") or o.get("unknown_src") for o in objs),
                           rare_item=(starts[0].id, starts[0].droppers) if starts and starts[0].rare else carried_item(qid, q) if starts else None,
                           city=next((CITIES[c] for c in CITIES if givers(q, "2", {c})[0]), None) if not starts else None)
    home = {i: v for i, v in quests.items() if not v["inbound"]}
    if len(home) < 5: return None, stats
    # can the game refuse this quest? Class per quest (soft_class), and the lead-ins who_and_when.json adds:
    # a quest it names in "extra_pre", and the gate quest of an NPC it lists in "npc_gate".
    for i, v in quests.items():
        v.update(soft_class(v, zname in _CFG.get("shared_hubs", [])))
        xp_ = EXTRA_PRE.get(i, []) + [NPC_GATE[g_.id] for g_ in v["starts"] + v["ends"] if g_.kind == "npc" and g_.id in NPC_GATE]
        xp_ = [p for p in dict.fromkeys(xp_) if p != i]
        if xp_: v["q"] = dict(v["q"]); v["q"]["12"] = list(dict.fromkeys((v["q"].get("12") or []) + xp_))
    lv = sorted(v["lvl"] for v in home.values() if v["lvl"] > 0)
    # The zone's level range is the 14-level window holding the most quests. Quests outside it are
    # unrelated ones that happen to be handed out here (battleground, dungeon and end-game quests).
    WINDOW = 14
    w = max(range(1, 61), key=lambda a: (sum(1 for l in lv if a <= l < a + WINDOW), -a))
    band_ = next((_CFG.get("band", {}).get(str(k_)) for k_ in list(zone) + [zname] if _CFG.get("band", {}).get(str(k_))), None)
    if band_: lv = [l for l in lv if band_[0] <= l <= band_[1]]
    else: lv = [l for l in lv if w <= l < w + WINDOW]
    if len(lv) < 6: return None, stats
    lo, hi = lv[0], lv[-1]
    # drop outliers: follow-ups far above the zone, and inbound quests outside the zone's band
    def carried_delivery(i, v):
        """A quest with nothing to do in this zone that a later guide hands in: neither the zone's level band nor the
        "not more than QUEST_ABOVE levels above you" rule applies to carrying it (its required level still does)."""
        return bool(ready and v["starts"] and not v["ends"] and not v["objs"] and not v["outside"] and later_hand(i))
    def chance_delivery(i, v):
        """A quest started by a chance drop that is only a delivery: like a carried one, it is not held back by the
        level band or by "not more than QUEST_ABOVE levels above you" (Underground Map); its required level still counts."""
        return bool(v["rare_item"] and not v["objs"] and not v["outside"])
    for i in list(quests):
        v = quests[i]
        if v["lvl"] > hi and (carried_delivery(i, v) or chance_delivery(i, v)): continue
        if v["lvl"] > hi or v["lvl"] < lo - 2 or v["lvl"] <= 0 or (v["inbound"] and not (lo - 3 <= v["lvl"] <= hi + 3)):
            stats["skip_out_of_band"] += 1; del quests[i]
    # a quest that is completed through child quests the guide does not contain cannot be finished
    for _ in range(3):
        for i in list(quests):
            kids = quests[i]["q"].get("14") or []
            if kids and any(k not in quests for k in kids) and not quests[i]["inbound"] and i not in NOTES:   # a hand note says how its child quests go
                stats["skip_needs_child_quest"] += 1; del quests[i]
    # exclusive groups: keep the lowest id
    for i in sorted(quests):
        if i not in quests: continue
        for other in quests[i]["q"].get("16") or []:
            if other in quests and other != i:
                stats["skip_exclusive"] += 1; del quests[other]

    # A quest started by a chance drop is offered only after a step of another quest that kills the droppers:
    # the pickup is gated on carrying the item, and the game checks that once, when the step comes up.
    rare_kill = {}
    for i in sorted(quests):
        if quests[i]["rare_item"] is None: continue
        dn_ = sorted({clean(NPC[n_].get("1")) for n_ in quests[i]["rare_item"][1]})
        rare_kill[i] = {(j, o["idx"]) for j in sorted(quests) if j != i for o in quests[j]["objs"]
                        if kill_src(o) & quests[i]["rare_item"][1] or (o["kind"] == "blind" and any(re.search(KILL_VERB.pattern + r".{0,40}\b" + re.escape(n_), " ".join(quests[j]["q"].get("8") or []), re.I) for n_ in dn_))}
        if not rare_kill[i]: stats["skip_chance_drop_nobody_kills"] += 1; del quests[i]; del rare_kill[i]
    # A quest that needs a hand-in nobody following the guides can have made is dead weight: its steps would never open.
    if ready:
        for _ in range(6):
            gone = []
            for i in sorted(quests):
                single_, group_ = quests[i]["q"].get("13") or [], [abs(g) for g in (quests[i]["q"].get("12") or [])]
                def can(p_): return p_ in quests or done_before(p_)
                if (single_ and not any(can(p_) for p_ in single_)) or not all(can(p_) for p_ in group_): gone.append(i)
            for i in gone: stats["skip_lead_in_never_offered"] += 1; del quests[i]
            if not gone: break
    # Quest database fields 34 (availableStartingWith) and 33 (availableUntilCompleted). A quest with
    # field 34 = Y is offered only while Y is in the log or handed in: without Y in this guide it is left out, and its
    # pickup never comes before Y's (pre_ok). A quest with field 33 = Y stops being offered once Y is handed in: left out
    # when an earlier guide hands Y in, and never picked up after this guide's hand-in of Y (pre_ok).
    for _ in range(6):
        gone = []
        for i in sorted(quests):
            if quests[i]["inbound"]: continue
            y34_, y33_ = quests[i]["q"].get("34"), quests[i]["q"].get("33")
            if (y34_ and y34_ not in quests) or (y33_ and ready and earlier_hand(y33_)): gone.append(i)
        for i in gone: stats["skip_offered_only_with_other_quest"] += 1; del quests[i]
        if not gone: break
    # A quest is "conditional" when a character who does only what this guide says may not have it:
    # it starts elsewhere, is limited to some races, or follows a quest this guide does not contain.
    # Its steps are all gated, and it counts for no XP in the plan.
    _PRE = {}
    def pre_lists(q):
        """(memoised per quest record: no caller changes the lists, and the record is kept so that its id stays its own)"""
        r_ = _PRE.get(id(q))
        if r_ is None or r_[0] is not q:
            r_ = _PRE[id(q)] = (q, ((q.get("13") or []), [abs(g) for g in (q.get("12") or [])], q.get("25")))
        return r_[1]
    def carried_sure(i):
        """A quest picked up elsewhere that the planned character always has: a guide earlier in the chain picks it up as a
        counted step (not a starting zone: a character plays only one of them). Its steps stay gated on having it."""
        return any(b not in _starters() and guide_order(b) < me for b in sorted(GUIDE_TAKES_SURE.get(i, ())) if b != zname)
    for i, v in quests.items(): v["carried_sure"] = bool(v["inbound"] and carried_sure(i))
    cond = {i: bool((v["inbound"] and not v["carried_sure"]) or v["charq"] or v["ah_items"] or v["uncounted"] or (v["uncertain"] and not v["unc_plain"])
                    or v["rare_item"]) for i, v in quests.items()}
    for i, v in quests.items():                 # an optional elite quest is not counted either (see the elite rule)
        if any(o.get("elite_opt") or any(x.get("elite_opt") for x in o.get("subs", ())) for o in v["objs"]): v["elite_opt"] = cond[i] = True
    changed = True
    while changed:
        changed = False
        for i, v in quests.items():
            if cond[i] or v["carried_sure"]: continue          # (its lead-ins were done where it was picked up)
            single, group, parent = pre_lists(v["q"])
            # a lead-in whose work the data does not list is handed in only once the game marks it complete (that step
            # never waits), so what follows it stays optional even when the lead-in itself is counted
            wk = lambda p: cond[p] or quests[p]["uncertain"]
            if (single and not any(p in quests and not wk(p) for p in single)) or \
               any(p not in quests or wk(p) for p in group) or (parent and (parent not in quests or wk(parent))) or \
               (v["q"].get("34") in quests and wk(v["q"]["34"])):          # field 34: optional with its quest
                cond[i] = True; changed = True
    for i, v in quests.items(): v["cond"] = cond[i]
    # the same without the race and class reason: a quest that is conditional only because of who can take it is
    # "extra" for the characters who can (their XP is exported per race and class), not optional for everyone
    cond_o = {i: bool((v["inbound"] and not v["carried_sure"]) or v["ah_items"] or v["uncounted"] or (v["uncertain"] and not v["unc_plain"])
                      or v["rare_item"] or v.get("elite_opt")) for i, v in quests.items()}
    changed = True
    while changed:
        changed = False
        for i, v in quests.items():
            if cond_o[i] or v["carried_sure"]: continue
            single, group, parent = pre_lists(v["q"])
            wk = lambda p: cond_o[p] or quests[p]["uncertain"]
            if (single and not any(p in quests and not wk(p) for p in single)) or \
               any(p not in quests or wk(p) for p in group) or (parent and (parent not in quests or wk(parent))) or \
               (v["q"].get("34") in quests and wk(v["q"]["34"])):
                cond_o[i] = True; changed = True
    for i, v in quests.items(): v["extra"] = v["charq"] and not cond_o[i]
    stats["conditional_quests"] = sum(1 for i, v in quests.items() if cond[i] and not v["inbound"])

    def pre_ok(v, tur, acc, dobj=None):
        if v["id"] in rare_kill and not (dobj is not None and rare_kill[v["id"]] & dobj): return False   # after the droppers' kill step
        single, group, parent = pre_lists(v["q"])
        inside = [p for p in single if p in quests]
        if v["cond"]:
            if inside and not any(p in tur for p in inside): return False
        elif single and not any(p in tur and not cond[p] for p in inside): return False
        if any((p in quests) and (p not in tur) for p in group): return False
        if parent and parent in quests and parent not in acc: return False
        for b in v["q"].get("28") or []:   # breadcrumbs picked up in this zone must come first
            if b in quests and not quests[b]["inbound"] and not cond[b] and b not in tur and b not in acc: return False
            # a breadcrumb brought from elsewhere is handed in before its quest is taken: once the quest
            # is accepted the game may close the breadcrumb (Stoley's Debt before Stoley's Shipment, same NPC)
            # (only where the breadcrumb ends at the follow-up's giver. A breadcrumb picked up here is not held to it: that
            # cost Elwynn 4 minutes; the guide's steps at one NPC still put its hand-in first, see emit_part)
            if b in quests and quests[b]["inbound"] and quests[b]["ends"] and not quests[b]["objs"] and b not in tur \
                    and any(e_.kind == g_.kind and e_.id == g_.id for e_ in quests[b]["ends"] for g_ in v["starts"]): return False
        y_ = v["q"].get("34")              # offered only once Y is in the log or handed in
        if y_ and y_ in quests and y_ not in acc: return False
        y_ = v["q"].get("33")              # no longer offered once Y is handed in
        if y_ and y_ in tur: return False
        return True

    accepted, turned, steps = set(), set(), []
    done_objs = set()
    # seed > 0: another route search for the final build (see full()). The nearest-first choice of the next step reads
    # each distance with up to SEED_SPREAD of random noise, so the route starts out differently; seed 0 is the plain search.
    import random as _random
    _seed_rng = _random.Random(seed * 1000003 + len(quests)) if seed else None
    # Quests whose work has no objective list and no place: never handed in before the route has been somewhere else.
    unl = {i for i, v in quests.items() if v["unplaced"]}
    away = {i for i in unl if quests[i]["inbound"]}
    unl_end = {i: quests[i]["ends"][0].pts[0] for i in unl if quests[i]["ends"]}       # where each of them is handed in
    def far_from(p_, e_): return e_[2] != p_[2] or yards0(p_, e_) > LEAVE_YD
    if not any(not v["inbound"] for v in quests.values()): return None, stats        # every quest of its own was left out
    level = min(max(1, min(v["req"] for v in quests.values() if not v["inbound"]), lo), hi)
    level = max(level, entry)
    xp_bank, pool, olog, acc_seq = 0, collections.Counter(), [], {}
    hub = collections.Counter()
    for v in quests.values():
        if not v["inbound"] and v["lvl"] <= lo + 2:
            p = v["starts"][0].pts[0]; hub[(round(p[0] / 4), round(p[1] / 4), p[2])] += 1
    hx, hy, ha = hub.most_common(1)[0][0] if hub else (12, 12, sorted(zone)[0])
    cur = (hx * 4.0, hy * 4.0, ha)
    START_PT = None
    for key_ in ("start", "entry_point"):
        sp_ = next((_CFG.get(key_, {}).get(str(k_)) for k_ in list(zone) + [zname] if _CFG.get(key_, {}).get(str(k_))), None)
        if sp_ and (len(sp_) < 3 or int(sp_[2]) in zone): cur = START_PT = (float(sp_[0]), float(sp_[1]), int(sp_[2]) if len(sp_) > 2 else sorted(zone)[0])
    # where the player arrives: part 1 at the start point the config gives (the hub of the first quests is
    # only the greedy pass's guess: the way in depends on the guide before, so it does not anchor the search); a later
    # part at the zone's hub flight master, learned on the first visit (the chain flies him back). The route search counts
    # the leg from there to the first stop, so a part no longer starts at the far side of the zone for free; the part
    # break's position is that arrival point (the timing pass counts its leg).
    _fmsA, _hubA = services(zone, zname)[1:]
    _exA = [f_ for f_ in _fmsA if f_[2] and f_[2] == _hubA] or [f_ for f_ in _fmsA if f_[2]]
    ARR_PT = _exA[0][1] if _exA and _exA[0][1][2] in zone else None

    # mobs the zone's quests already send you to: used for grind steps
    zone_mobs = {}
    for v in quests.values():
        for o in v["objs"]:
            for nid, ml in o["src"]:
                n = NPC[nid]
                if (n.get("6") or 0) == 0 and n.get("13") not in FRIENDLY and len(spawns_in(n, "7", zone)) >= 8:
                    zone_mobs[nid] = (clean(n.get("1")), ml, spawns_in(n, "7", zone))

    def prereq_ok(v): return pre_ok(v, turned, accepted, done_objs)
    # Two quests in the log that want the same item (Secret Communication and True Believers): both
    # objectives read complete from one set of items, and the first hand-in takes them. So once one quest's work for
    # the item is done, the other quest's objective for it waits until that quest is handed in.
    obj_items = {i: {o["idx"]: {x["eid"] for x in (o.get("subs") or [o]) if x["kind"] == "item" and x.get("eid")} for o in v["objs"]} for i, v in quests.items()}
    item_users = collections.defaultdict(set)
    for i in sorted(obj_items):
        for its_ in obj_items[i].values():
            for x in its_: item_users[x].add(i)
    def item_wait(i, o, acc, tur, dobj):
        for x in sorted(obj_items[i].get(o["idx"], ())):
            for j in sorted(item_users[x] - {i}):
                if x in STACK_ITEMS and not cond[i] and not cond[j]: continue       # one sweep; the step asks for the sum
                if j in acc and j not in tur and any(x in its_ and (j, idx_) in dobj for idx_, its_ in obj_items[j].items()): return True
        return False

    def gates(v):
        """Conditions written on the accept step of a conditional quest."""
        if not v["cond"] or v["inbound"]: return []
        single, group, parent = pre_lists(v["q"])
        g = [("I", (iid, cnt)) for iid, _, cnt in v["ah_items"]] + ([("I", (v["rare_item"][0], 1))] if v["rare_item"] else [])
        inside = [p for p in single if p in quests]
        if single and not any(not cond[p] for p in inside): g.append(("T", (inside or single)[0]))
        g += [("T", p) for p in group if p not in quests or cond[p]]
        if parent and (parent not in quests or cond[parent]): g.append(("O", parent))
        return g

    def gain_xp(amount):
        nonlocal level, xp_bank
        xp_bank += amount
        while level < 60 and xp_bank >= XP_TO_NEXT[level]:
            xp_bank -= XP_TO_NEXT[level]; level += 1

    def top_mob(v):  # the highest mob level its work needs: work more than 4 levels above you is never done (see `hard`)
        return int(math.ceil(max([o.get("moblvl") or 0 for o in v["objs"]] + [0])))
    def soft_need(v):  # the level from which the soft rules let you take it
        return max(v["lvl"] - QUEST_ABOVE, top_mob(v) - 4)
    def usable(v):   # hard rule: the quest's required level; soft rule: not more than QUEST_ABOVE levels above you, and work
        # you could do before leaving (a pickup whose mobs stay more than 4 levels above you waits: The Coastal Menace at 15)
        return v["req"] <= level and (soft_need(v) <= level or carried_delivery(v["id"], v) or chance_delivery(v["id"], v))

    # quests whose hand-in opens another quest in this zone: never delayed
    unlocks = set()
    for v in quests.values():
        for p in (v["q"].get("13") or []) + [abs(g) for g in (v["q"].get("12") or [])]: unlocks.add(p)
    part, parts = 1, [dict(arrive=level)]
    first, guard = True, 0
    # a race- or class-limited quest ("extra": charq) is routed
    # like an optional one: it does not steer the route (the cursor stays where the main route is) and it does not use
    # up the log room the planned character needs (the 40-quest cap counts the planned character's quests)
    def limited(i): return bool(quests[i].get("charq"))          # (absent when there are no race and class quests: no effect)
    while guard < 6000:
        guard += 1
        cands, hard = [], []
        for i, v in quests.items():
            if i in turned: continue
            if v["inbound"] and i not in accepted:
                if not usable(v): continue
                accepted.add(i)  # assumed in the log; steps are gated with .isOnQuest
            if i not in accepted:
                held = [a for a in accepted if a not in turned and not quests[a]["inbound"] and not limited(a)]
                if usable(v) and len(held) < LOG_CAP and prereq_ok(v):
                    g = min(v["starts"], key=lambda s: min(dist(cur, p) for p in s.pts))
                    p = min(g.pts, key=lambda p: dist(cur, p))
                    if not v["finishable"]:
                        if dist(cur, p) > 1.5 or len([a for a in held if not quests[a]["finishable"]]) >= CARRY_CAP: continue
                        # carried out of the zone: only if a later guide hands it in, or it ends in a city on the way
                        if (not (later_hand(i) or v["city_end"])) if ready else (not v["out_ok"]): continue
                    cands.append((dist(cur, p), 1, "A", i, p, g, None))
                continue
            pend = [o for o in v["objs"] if (i, o["idx"]) not in done_objs]
            for o in pend:
                if item_wait(i, o, accepted, turned, done_objs): continue
                if o["moblvl"] > level + 2 or (o["elite"] and o["moblvl"] > level):    # too far above you (elites: not below their level)
                    hard.append((i, o)); continue
                c = min(clusters(o["pts"]), key=lambda c: dist(cur, c))
                cands.append((dist(cur, c), 2, "O", i, (c[0], c[1], c[2]), None, o))
            if not pend and v["ends"] and (v["finishable"] or v["inbound"]):
                if i in unl and i not in away: continue
                g = min(v["ends"], key=lambda s: min(dist(cur, p) for p in s.pts))
                p = min(g.pts, key=lambda p: dist(cur, p))
                d = dist(cur, p)
                if BATCH and d > 3 and i not in unlocks:
                    # other quests handed in to the same NPC are still in progress: wait and hand in together
                    same = [a for a in accepted if a != i and a not in turned and quests[a]["ends"]
                            and any(e.id == g.id and e.kind == g.kind for e in quests[a]["ends"])
                            and any((a, o["idx"]) not in done_objs for o in quests[a]["objs"])]
                    if same: d += BATCH
                cands.append((d, 0, "T", i, p, g, None))
        if not cands and hard:                # nothing else left: do them anyway, unless they are hopelessly high
            for i, o in hard:
                if o["moblvl"] > level + 4: continue
                c = min(clusters(o["pts"]), key=lambda c: dist(cur, c))
                cands.append((dist(cur, c), 2, "O", i, (c[0], c[1], c[2]), None, o))
                o["relaxed"] = True
        if not cands:
            # Nothing can be done at this level. Which quests are only waiting on your level?
            waiting = [v for i, v in quests.items() if i not in accepted and v["finishable"] and not v["cond"] and not usable(v)
                       and not v.get("too_high")]
            if not waiting: break
            need = min(max(v["req"], soft_need(v)) for v in waiting)
            blocker = min(waiting, key=lambda v: max(v["req"], soft_need(v)))
            if need <= level: break
            if first:                      # the guide simply starts at this level
                level, xp_bank = max(need, entry), 0
                parts[0]["arrive"] = level
                continue
            short = XP_TO_NEXT[level] - xp_bank + sum(XP_TO_NEXT[l] for l in range(level + 1, need))
            mobs = [(nm, ml, pts) for nm, ml, pts in zone_mobs.values() if pts and level - 3 <= ml <= level + 2 and mob_xp(level, round(ml)) > 0]
            worth = sum(XP.get(v["id"], (0, 0))[1] for v in waiting if max(v["req"], soft_need(v)) <= need)
            if short <= 0.35 * XP_TO_NEXT[level] and mobs and (len(waiting) > 3 or short <= worth):
                # small gap: grind it out on quest mobs nearby
                nm, ml, pts = min(mobs, key=lambda m: min(dist(cur, c) for c in clusters(m[2])))
                c = min(clusters(pts), key=lambda c: dist(cur, c))
                per = mob_xp(level, round(ml))
                kills = math.ceil(short / per)
                steps.append(dict(kind="G", q=None, p=(c[0], c[1], c[2]), g=None, o=None, level=level, gate=[], inbound=False,
                                  xp=0, kills=kills, kxp=short, need=need, mob=nm, moblvl=round(ml), part=part,
                                  why=blocker["name"], why_req=blocker["req"], why_lvl=blocker["lvl"], why_mob=top_mob(blocker)))
                gain_xp(short); cur = (c[0], c[1], c[2])
                continue
            if len(waiting) <= 3:          # not worth grinding or coming back for
                for v in waiting: v["too_high"] = True
                stats["skip_needs_higher_level"] += len(waiting)
                continue
            # large gap: this zone cannot carry you there. End this part; the rest is a separate guide.
            # Come back at the level where a worthwhile batch (8 quests, or all that is left) opens up.
            needs = sorted(max(v["req"], soft_need(v)) for v in waiting)
            need = max(need, needs[min(len(needs) - 1, 7)])
            if part == 1: need = max(need, entry2)     # the chain of guides brings the character back at this level (or later)
            short = XP_TO_NEXT[level] - xp_bank + sum(XP_TO_NEXT[l] for l in range(level + 1, need))
            if ARR_PT is not None: cur = ARR_PT                # the next part starts where the player lands
            steps.append(dict(kind="B", q=None, p=cur, g=None, o=None, level=level, gate=[], inbound=False, xp=0, kills=0, kxp=0,
                              need=need, short=short, pct=xp_bank / XP_TO_NEXT[level], part=part,
                              why=blocker["name"], why_req=blocker["req"], why_lvl=blocker["lvl"], why_mob=top_mob(blocker), waiting=len(waiting)))
            parts[-1].update(end=level, pct=xp_bank / XP_TO_NEXT[level])
            level, xp_bank = need, 0
            part += 1; parts.append(dict(arrive=level))
            continue
        first = False
        if _seed_rng is None: d, _, kind, i, p, g, o = min(cands, key=lambda c: (round(c[0], 1), c[1], c[3]))
        else: d, _, kind, i, p, g, o = min(cands, key=lambda c: (round(c[0] * (1 + SEED_SPREAD * _seed_rng.random()), 1), c[1], c[3]))
        v = quests[i]
        gain, kills, at = 0, 0, level
        if kind == "A": accepted.add(i); v["accept_level"] = level; acc_seq[i] = len(steps)
        elif kind == "O":
            done_objs.add((i, o["idx"]))
            kills, subk_ = step_kills(o, i, v["cond"], olog, acc_seq.get(i, 0), len(steps))
            gain = int(kill_xp(o, kills, subk_, level)) if kills and not v["cond"] else 0
            gain_xp(gain)
        else:
            turned.add(i)
            gain = 0 if v["cond"] else adjusted_xp(i, level); v["turnin_level"] = level; v["got_xp"] = gain
            gain_xp(gain)
        steps.append(dict(kind=kind, q=i, p=p, g=g, o=o, level=at, gate=gates(v) if kind == "A" else [], inbound=v["inbound"],
                          xp=gain if kind == "T" else 0, kills=kills, kxp=gain if kind == "O" else 0, part=part, cond=v["cond"]))
        if not limited(i): cur = p
        for j in sorted(unl - away):
            if j in accepted and (j not in unl_end or far_from(p, unl_end[j])): away.add(j)
    if steps and steps[-1]["kind"] == "B": steps.pop()   # nothing came after the last break
    arrive0 = parts[0]["arrive"]
    greedy_travel = sum(dist(a["p"], b["p"]) for a, b in zip(steps, steps[1:]))

    ONW = {}            # kills on the way: id(step) -> [entry]; empty while the route is searched (see "Kills on the way")
    def replay(seq, commit=False):
        """Re-run a step order from scratch. Returns None if it breaks a rule (quest order, prerequisites,
        required level, log size); otherwise the list of per-step results. This is the single source of
        truth for every level and XP figure in the guide."""
        acc, tur, dobj, pool2, olog2, acc2 = set(), set(), set(), collections.Counter(), [], {}
        lvl, bank, part_no, out, near = arrive0, 0, 1, [], []      # near: unplaced quests picked up that the route has not left behind yet
        held_n = 0                                                 # quests in the log that count toward LOG_CAP, kept as a count
        def add(x):
            nonlocal lvl, bank
            bank += x
            while lvl < 60 and bank >= XP_TO_NEXT[lvl]: bank -= XP_TO_NEXT[lvl]; lvl += 1
        def ok_level(v): return v["req"] <= lvl and v["lvl"] <= lvl + QUEST_ABOVE
        # kills on the way (ONW, filled only for the finished route): where each objective step stands in this order,
        # and the objectives that got kills that way
        at_ = {id(x): n for n, x in enumerate(seq)} if ONW else None
        ow_hit, last_v = set(), None       # last_v: the last step the plan's character went to (a leg starts there)
        def on_way(r, where):
            for e in ONW.get(id(seq[len(out)]), ()):
                if e["where"] != where or (where == "leg" and e["frm"] != last_v): continue
                t2 = e["t"]; i2, o2 = t2["q"], t2["o"]
                if at_.get(id(t2), -1) <= len(out) or i2 not in acc or i2 in tur or (i2, o2["idx"]) in dobj: continue
                if item_wait(i2, o2, acc, tur, dobj): continue
                sub = (o2.get("subs") or [o2])[e["j"]]
                if sub["moblvl"] > lvl + 2: continue
                n_ = min(kills_left(sub, i2, olog2, acc2.get(i2, 0)), len(e["d"]))
                if n_ <= 0: continue
                olog2.append((tuple(sorted(sub.get("mobs") or ())), n_, len(out), False, None, i2, 0))
                xp_ = int(n_ * mob_xp(lvl, round(sub.get("moblvl") or o2["moblvl"])))
                r["owk"] += n_; r["owxp"] += xp_
                r["ows"] += n_ * KILL_SEC * lvl_factor(sub["moblvl"] - lvl) + e["ext"][n_] / speed(lvl)
                r.setdefault("ow", []).append((i2, o2["idx"], e["j"], n_, where, xp_))
                ow_hit.add((i2, o2["idx"]))
                add(xp_)
        for s in seq:
            k, r = s["kind"], dict(level=lvl, xp=0, kxp=0, kills=0, part=part_no, drop=False, dxp=0, owk=0, owxp=0, ows=0.0)
            if ONW and id(s) in ONW: on_way(r, "leg")
            if k == "G":
                short = 0 if lvl >= s["need"] else XP_TO_NEXT[lvl] - bank + sum(XP_TO_NEXT[l] for l in range(lvl + 1, s["need"]))
                per = mob_xp(lvl, s["moblvl"])
                if short <= 0: r["drop"] = True
                elif per <= 0: return None
                else: r["kxp"], r["kills"] = short, math.ceil(short / per); add(short)
            elif k in ("H", "F", "S"):
                pass                                   # hearth bind, flight path, hearth use: no XP, no rules
            elif k == "B":
                if lvl >= s["need"]: r["drop"] = True
                else:
                    r["pct"] = bank / XP_TO_NEXT[lvl]
                    r["short"] = XP_TO_NEXT[lvl] - bank + sum(XP_TO_NEXT[l] for l in range(lvl + 1, s["need"]))
                    r["end"] = lvl
                    lvl, bank = s["need"], 0; part_no += 1
            else:
                i = s["q"]; v = quests[i]
                if v["inbound"] and i not in acc:
                    if not ok_level(v): return None
                    acc.add(i)
                if k == "A":
                    if i in acc or v["req"] > lvl: return None       # a quest can be picked up once you meet its required level;
                    if not pre_ok(v, tur, acc, dobj): return None    # the "not far above you" rule applies to doing its objectives
                    if held_n >= LOG_CAP: return None
                    acc.add(i); acc2[i] = len(out)
                    if not v["inbound"] and not limited(i): held_n += 1
                    if commit: v["accept_level"] = lvl
                elif k == "O":
                    o = s["o"]
                    if i not in acc or i in tur or (i, o["idx"]) in dobj: return None
                    if item_wait(i, o, acc, tur, dobj): return None
                    if (o["moblvl"] > lvl + 2 or (o["elite"] and o["moblvl"] > lvl)) and not o.get("relaxed"): return None
                    dobj.add((i, o["idx"]))
                    kills, r["subk"] = step_kills(o, i, v["cond"], olog2, acc2.get(i, 0), len(out))
                    r["kills"] = kills
                    r["dxp"] = int(kill_xp(o, kills, r["subk"], lvl)) if kills else 0   # what the kills pay
                    r["kxp"] = 0 if v["cond"] else r["dxp"]                                   # what the plan counts
                    add(r["kxp"])
                    if (i, o["idx"]) in ow_hit:
                        r["owcut"] = True
                        # every kill was made on the way: the step closes by itself before the player gets there (and
                        # so it carries no kills of its own on the way: the leg to it is not walked)
                        if not kills and not r["owk"] and not v["cond"] and not any(x.get("picks") or x["kind"] in ("event", "object") or x.get("talk")
                                                                                   for x in (o.get("subs") or [o])):
                            r["gone"] = True
                    if ONW and id(s) in ONW and not r.get("gone"): on_way(r, "camp")
                else:
                    if i not in acc or i in tur: return None
                    if any((i, o["idx"]) not in dobj for o in v["objs"]): return None
                    if i in near: return None                             # work nobody can place: never handed in before the route has left
                    if not v["inbound"] and not limited(i): held_n -= 1      # (accepted here: inbound quests never count)
                    tur.add(i)
                    r["dxp"] = adjusted_xp(i, lvl)
                    r["xp"] = 0 if v["cond"] else r["dxp"]
                    if commit: v["turnin_level"], v["got_xp"] = lvl, r["xp"]
                    add(r["xp"])
            out.append(r)
            if k == "B": last_v = None
            elif not (s.get("cond") or r["drop"] or r.get("gone")): last_v = id(s)
            if k == "A" and s["q"] in unl_end: near.append(s["q"])
            if near and k not in "HFS": near = [j for j in near if not far_from(s["p"], unl_end[j])]
        replay.final = (lvl, bank / XP_TO_NEXT[lvl] if lvl < 60 else 0)
        return out

    # Shorten the route: try moving each step to a nearby position, keep the move if the walk gets
    # shorter and the whole guide still replays cleanly.
    best = list(steps)
    HUB_YD = float(_os.environ.get("HUB_YD", "200"))
    FREE_YD = float(_os.environ.get("FREE_YD", "100"))
    # where the guide is left from: the flight master of the zone's hub. The route's last leg is counted to it, so
    # the search does not end the guide on the far side of the zone (the closing ride was free before)
    _fms0, _hub0 = services(zone, zname)[1:]
    _ex = [f_ for f_ in _fms0 if f_[2] and f_[2] == _hub0] or [f_ for f_ in _fms0 if f_[2]]
    _EXIT = _ex[0][1] if _ex and _ex[0][1][2] in zone else None
    _EXS = _EXIT if _os.environ.get("CZG_EXIT", "1") == "1" else None       # (testing aid: CZG_EXIT=0 searches without it)
    def _tail(seq): return yards(seq[-1]["p"], _EXS) if _EXS is not None and seq and seq[-1]["kind"] != "B" else 0.0
    _HEAD = START_PT if _os.environ.get("CZG_HEAD", "1") == "1" else None     # testing aid: CZG_HEAD=0 leaves the first leg free
    def _head(seq): return yards(_HEAD, seq[0]["p"]) if _HEAD is not None and seq and seq[0]["kind"] not in "GB" else 0.0
    def _Lp(seq):
        """the walk of the planned character, who skips optional steps (as the timing pass does)"""
        ps_ = [t["p"] for t in seq if not t.get("cond")]
        return sum(map(yards, ps_, ps_[1:])) + (yards(ps_[-1], _EXS) if _EXS is not None and ps_ and seq[-1]["kind"] != "B" else 0.0) + \
               (yards(_HEAD, ps_[0]) if _HEAD is not None and ps_ else 0.0)
    def _obj(seq):
        """what the route search minimises: the planned character's walk plus the walk of a player who also does the
        optional steps. With the full walk alone, a move could lengthen the planned walk (the one the guide's minutes
        count) while an optional step got cheaper; with the planned walk alone, optional steps would cost nothing and be
        scattered between ordinary steps. Plus the far ordinary trips that split an optional branch (_breaks)."""
        return _L(seq) + _Lp(seq) + _breaks(seq)
    def consolidate(seq, limit=None):
        """Accept every quest the first time the route stands at its giver, and hand every quest in the first time
        the route stands at its finisher with the work done. Costs no travel; it frees later visits.
 `limit` = FREE_YD: only moves whose detour is at most that many yards (the route is standing at the NPC);
        each is kept on its own, one pickup or hand-in at a time. Without a limit, moves up to 2 * HUB_YD."""
        moved = 0
        cap = 2 * HUB_YD if limit is None else limit
        for kind in "AT":
            for t in [t for t in seq if t["kind"] == kind and t["q"] is not None]:
                v_ = quests[t["q"]]
                if kind == "A" and (v_["escort"] or v_["timed"]): continue
                if kind == "T" and any(o.get("noobj") for o in v_["objs"]): continue
                i = next(n for n, x in enumerate(seq) if x is t)
                rest = seq[:i] + seq[i + 1:]
                lo_b = max([n for n in range(i) if seq[n]["kind"] in "GB"], default=-1) + 1
                for j in range(lo_b, i):
                    near = any(0 <= m < len(rest) and rest[m]["kind"] not in "GB" and rest[m]["p"][2] == t["p"][2]
                               and yards0(rest[m]["p"], t["p"]) < HUB_YD for m in (j - 1, j))
                    if not near: continue
                    a_ = rest[j - 1]["p"] if j > 0 else None; b_ = rest[j]["p"] if j < len(rest) else None
                    if (yards(a_, t["p"]) if a_ else 0) + (yards(t["p"], b_) if b_ else 0) - (yards(a_, b_) if a_ and b_ else 0) > cap: continue
                    cand = rest[:j] + [t] + rest[j:]
                    if replay(cand) is not None:
                        seq = cand; moved += 1
                        if limit is not None: t["pin"] = True      # first pass: the search may not move it later again
                        break
        return seq, moved
    VISIT_YD = float(_os.environ.get("VISIT_YD", "250"))
    def _breaks(seq):
        """yards of the far ordinary trips that stand inside an optional branch (an optional step before and after
        them). In the guide the steps that follow an optional pickup wait for the next ordinary step, so such a trip
        splits the branch in two visits. (One pass: `pend` is the leg into an ordinary run that followed an optional step.)"""
        out_, prev_, pend = 0.0, None, None
        for t in seq:
            k_ = t["kind"]
            if k_ in "GB": prev_, pend = None, None; continue
            if t.get("cond"):
                if pend is not None: out_ += pend; pend = None
                prev_ = t
                continue
            if prev_ is not None and prev_.get("cond") and k_ not in "HFS":
                a_, b_ = prev_["p"], t["p"]
                pend = yards(a_, b_) if a_[2] == b_[2] and yards0(a_, b_) > 300 else None
            prev_ = t
        return out_
    def unbreak_branches(seq):
        """Optional branches as one block: an ordinary run that interrupts one far away goes after the branch's next
        optional run (or the optional run that follows it comes in front of it), when the walk plus the split it removes
        gets shorter and the order replays cleanly."""
        def val(s_): return _obj(s_)          # (_obj counts the splits)
        moved = 0
        for _round in range(20):
            base_, found = val(seq), None
            for k_ in range(1, len(seq)):
                if seq[k_].get("cond") or not seq[k_ - 1].get("cond") or seq[k_]["kind"] in "GBHFS": continue
                if seq[k_ - 1]["p"][2] == seq[k_]["p"][2] and yards0(seq[k_ - 1]["p"], seq[k_]["p"]) <= 300: continue
                m_ = k_
                while m_ < len(seq) and not seq[m_].get("cond") and seq[m_]["kind"] not in "GB": m_ += 1
                if m_ >= len(seq) or not seq[m_].get("cond"): continue
                run_, rest_ = seq[k_:m_], seq[:k_] + seq[m_:]
                spots_, j_ = [], k_ - 1                # in front of the optional runs before it, or after the ones that follow
                while j_ >= 0 and len(spots_) < 6 and seq[j_]["kind"] not in "GB":
                    if seq[j_].get("cond") and (j_ == 0 or not seq[j_ - 1].get("cond")): spots_.append(j_)
                    j_ -= 1
                j_ = k_
                while j_ < len(rest_) and len(spots_) < 12 and rest_[j_]["kind"] not in "GB":
                    if rest_[j_].get("cond") and (j_ + 1 >= len(rest_) or not rest_[j_ + 1].get("cond")): spots_.append(j_ + 1)
                    j_ += 1
                for at_ in spots_:
                    cand_ = rest_[:at_] + run_ + rest_[at_:]
                    if _os.environ.get("CZG_DEBUG_MV"): print("UB", run_[0]["q"], at_, round(val(cand_) - base_), replay(cand_) is not None, file=sys.stderr)
                    if val(cand_) < base_ - 1 and replay(cand_) is not None: found = cand_; break
                if found: break
            if not found: break
            seq = found; moved += 1
        return seq, moved
    def merge_visits(seq):
        """One trip to a place instead of two. A visit is a run of steps that stand within VISIT_YD of its first
        step. When the route comes back to a place it has already visited (with other places in between), the later
        visit is moved into the earlier one, or the earlier into the later; if not all of its steps can go (a quest not
        yet accepted, a level not yet reached), the ones that can. Kept when the whole walk gets shorter and the order
        still replays cleanly. This removes the second clear of a camp that single-step moves cannot (moving one step
        of a visit saves nothing while the others still bring the route back)."""
        def runs_of(s_):
            out_, k_ = [], 0
            while k_ < len(s_):
                if s_[k_]["kind"] in "GBHFS": k_ += 1; continue
                a_ = k_
                while k_ + 1 < len(s_) and s_[k_ + 1]["kind"] not in "GBHFS" and s_[k_ + 1]["p"][2] == s_[a_]["p"][2] \
                        and yards0(s_[k_ + 1]["p"], s_[a_]["p"]) < VISIT_YD: k_ += 1
                out_.append((a_, k_ + 1)); k_ += 1
            return out_
        def pos_(s_, t): return next(k_ for k_, x in enumerate(s_) if x is t)
        def at_spot(t, p_, yd=60.0): return t["kind"] not in "GBHFS" and t.get("p") is not None and t["p"][2] == p_[2] and yards0(t["p"], p_) < yd
        def try_move(s_, src, dst_after, before):
            """steps s_[src[0]:src[1]] go next to the run ending at dst_after (or starting at it, if `before`)"""
            blk = s_[src[0]:src[1]]
            for keep_all in (True, False):
                if keep_all: mov = blk
                else:
                    mov = []
                    for t in blk:                       # the steps that can go, in order
                        trial = mov + [t]
                        ids_ = {id(x) for x in trial}
                        rest_ = [x for x in s_ if id(x) not in ids_]
                        at_ = pos_(rest_, s_[dst_after]) + (0 if before else 1)
                        if replay(rest_[:at_] + trial + rest_[at_:]) is not None: mov = trial
                    if not mov or len(mov) == len(blk): return None
                ids_ = {id(x) for x in mov}
                rest_ = [x for x in s_ if id(x) not in ids_]
                at_ = pos_(rest_, s_[dst_after]) + (0 if before else 1)
                cand_ = rest_[:at_] + mov + rest_[at_:]
                if before and replay(cand_) is None:
                    # moved later: a hand-in of a moved quest that now stands in front of its work goes with it, to the next
                    # stop the route makes at that NPC after the work
                    qs_ = {t["q"] for t in mov if t["q"] is not None}
                    lead_ = [t for t in cand_[:at_] if t["kind"] == "T" and t["q"] in qs_]
                    for T_ in lead_:
                        c2 = [x for x in cand_ if x is not T_]
                        e_ = pos_(c2, mov[-1])
                        k2 = next((k_ for k_ in range(e_ + 1, len(c2)) if at_spot(c2[k_], T_["p"])), None)
                        if k2 is None: break
                        cand_ = c2[:k2 + 1] + [T_] + c2[k2 + 1:]
                        # and so do the pickups that need that hand-in first (same NPC, right after it)
                        kt_ = pos_(cand_, T_)
                        deps_ = [t for t in cand_[:kt_] if t["kind"] == "A" and T_["q"] in sum(map(list, pre_lists(quests[t["q"]]["q"])[:2]), [])]
                        if deps_:
                            cand_ = [x for x in cand_ if not any(x is d_ for d_ in deps_)]
                            kt_ = pos_(cand_, T_)
                            cand_ = cand_[:kt_ + 1] + deps_ + cand_[kt_ + 1:]
                if _obj(cand_) < _obj(s_) - 1 and replay(cand_) is not None: return cand_
            return None
        moved = 0
        for _round in range(30):
            rs, found = runs_of(seq), None
            for x_, (a0, a1) in enumerate(rs):
                for (b0, b1) in rs[x_ + 2:]:
                    if any(seq[k_]["kind"] in "GB" for k_ in range(a1, b0)): break      # never across a grind step or a part break
                    pa, pb = seq[a0]["p"], seq[b0]["p"]
                    if pa[2] != pb[2] or yards0(pa, pb) >= VISIT_YD: continue
                    found = try_move(seq, (b0, b1), a1 - 1, False) or try_move(seq, (a0, a1), b0, True)
                    if _os.environ.get("CZG_DEBUG_MV"):
                        print("MV", [(t["kind"], t["q"]) for t in seq[a0:a1]], [(t["kind"], t["q"]) for t in seq[b0:b1]], bool(found), file=sys.stderr)
                    if found: break
                if found: break
            if not found: break
            seq = found; moved += 1
        return seq, moved
    def shorten(best):
        def length(seq): return sum(yards(a["p"], b["p"]) for a, b in zip(seq, seq[1:]))
        _ob_last = [None, 0.0]
        def obj_best(seq):
            """_obj of the current order, worked out again only when the order is another list: best is replaced, never
            edited in place, and the reference held here keeps the identity of the list it was worked out for."""
            if _ob_last[0] is not seq: _ob_last[0], _ob_last[1] = seq, _obj(seq)
            return _ob_last[1]
        for _ in range(12):
            improved = False
            i = 0
            while i < len(best):
                if best[i]["kind"] in "GB": i += 1; continue
                s0 = best[i]
                prev_p = best[i - 1]["p"] if i > 0 else _HEAD
                next_p = best[i + 1]["p"] if i + 1 < len(best) else _EXS
                removed = (yards(prev_p, s0["p"]) if prev_p else 0) + (yards(s0["p"], next_p) if next_p else 0) - \
                          (yards(prev_p, next_p) if prev_p and next_p else 0)
                best_gain, best_j = 0.5, None
                ob_ = obj_best(best)
                rest = best[:i] + best[i + 1:]
                # stay inside the same stretch: never move a step across a grind step or a part break,
                # which would change how much grinding the guide asks for
                lo_b = max([k for k in range(i) if best[k]["kind"] in "GB"], default=-1) + 1
                hi_b = min([k for k in range(i + 1, len(best)) if best[k]["kind"] in "GB"], default=len(best)) - 1
                for j in range(max(lo_b, i - 80), min(hi_b, i + 80) + 1):
                    if j == i or (j > i and s0.get("pin")): continue        # a first-pass pickup or hand-in stays early
                    a = rest[j - 1]["p"] if j > 0 else _HEAD
                    b = rest[j]["p"] if j < len(rest) else _EXS
                    added = (yards(a, s0["p"]) if a else 0) + (yards(s0["p"], b) if b else 0) - (yards(a, b) if a and b else 0)
                    if removed - added > best_gain:
                        cand = rest[:j] + [s0] + rest[j:]
                        if _obj(cand) < ob_ - 0.5 and replay(cand) is not None: best_gain, best_j = removed - added, j
                if best_j is not None:
                    best = rest[:best_j] + [s0] + rest[best_j:]; improved = True
                else: i += 1
            if not improved: break
        # Second pass: move runs of 2-4 steps (either way round) and reverse stretches in place.
        def d(a, b): return yards(a, b) if a and b else 0
        def is_stop(t): return t["kind"] in "GB"
        for _ in range(6):
            improved = False
            for Ln in (2, 3, 4):
                i = 0
                while i + Ln <= len(best):
                    seg = best[i:i + Ln]
                    if any(is_stop(t) for t in seg): i += 1; continue
                    rest = best[:i] + best[i + Ln:]
                    prev_p = best[i - 1]["p"] if i > 0 else _HEAD
                    next_p = best[i + Ln]["p"] if i + Ln < len(best) else _EXS
                    removed = d(prev_p, seg[0]["p"]) + d(seg[-1]["p"], next_p) - d(prev_p, next_p)
                    lo_b = max([k for k in range(min(i, len(rest))) if is_stop(rest[k])], default=-1) + 1
                    hi_b = min([k for k in range(i, len(rest)) if is_stop(rest[k])], default=len(rest))
                    best_gain, choice = 0.5, None
                    ob_ = obj_best(best)
                    pinned_ = any(t.get("pin") for t in seg)
                    for j in range(max(lo_b, i - 60), min(hi_b, i + 60) + 1):
                        if j == i or (j > i and pinned_): continue
                        a = rest[j - 1]["p"] if j > 0 else _HEAD
                        b = rest[j]["p"] if j < len(rest) else _EXS
                        for sg in (seg, seg[::-1]):
                            gain = removed - (d(a, sg[0]["p"]) + d(sg[-1]["p"], b) - d(a, b))
                            if gain > best_gain:
                                cand = rest[:j] + sg + rest[j:]
                                if _obj(cand) < ob_ - 0.5 and replay(cand) is not None: best_gain, choice = gain, cand
                    if choice is not None: best = choice; improved = True
                    else: i += 1
            for Ln in range(2, 13):
                for i in range(0, len(best) - Ln + 1):
                    seg = best[i:i + Ln]
                    if any(is_stop(t) for t in seg): continue
                    if any(t.get("pin") and any(x["p"][2] != t["p"][2] or yards0(x["p"], t["p"]) > HUB_YD for x in seg) for t in seg): continue
                    prev_p = best[i - 1]["p"] if i > 0 else _HEAD
                    next_p = best[i + Ln]["p"] if i + Ln < len(best) else _EXS
                    gain = d(prev_p, seg[0]["p"]) + d(seg[-1]["p"], next_p) - d(prev_p, seg[-1]["p"]) - d(seg[0]["p"], next_p)
                    if gain > 0.5:
                        cand = best[:i] + seg[::-1] + best[i + Ln:]
                        if _obj(cand) < obj_best(best) - 0.5 and replay(cand) is not None: best = cand; improved = True
            if not improved: break
        return best
    def _L(seq):
        ps_ = [t["p"] for t in seq]
        return sum(map(yards, ps_, ps_[1:])) + _tail(seq) + _head(seq)          # (the same legs summed in the same order as before)
    if replay(best) is not None and OPTIMIZE:
        _start = _L(best)
        best = shorten(best)
        _mid = _L(best)
        for _ in range(3):
            # pick up and hand in wherever the route already stands at the NPC, each move on its own (it costs at most
            # FREE_YD yards); then fold repeated visits of one place into one; search again
            best, _m1 = consolidate(best, FREE_YD)
            best, _m2 = merge_visits(best)
            best, _m3 = unbreak_branches(best)
            stats["branch_moves"] = stats.get("branch_moves", 0) + _m3
            _m2 += _m3
            stats["first_pass_moves"] = stats.get("first_pass_moves", 0) + _m1
            stats["merged_visits"] = stats.get("merged_visits", 0) + _m2
            if not (_m1 or _m2): break
            best = shorten(best)
        for _ in range(2):
            # pick up / hand in at the first pass of each hub, then search again; keep it only if the walk got shorter
            _c, _m = consolidate(best)
            if not _m: break
            _c = shorten(_c)
            if _obj(_c) < _obj(best) - 1: best = _c
            else: break
        stats["hub_saved_yards"] = int(_mid - _L(best))
    def at_spot(t, p_, yd=60.0):
        return t["kind"] not in "GBHFS" and t.get("p") is not None and t["p"][2] == p_[2] and yards0(t["p"], p_) < yd
    def visits(seq, p_, own, start=0, yd=60.0):
        """Where each stop of the route at p_ ends (index of its last step), looking at other quests' steps from `start` on."""
        out, k_ = [], max(0, start)
        while k_ < len(seq):
            if at_spot(seq[k_], p_, yd) and seq[k_]["q"] != own:
                while k_ + 1 < len(seq) and at_spot(seq[k_ + 1], p_, yd): k_ += 1
                out.append(k_)
            k_ += 1
        return out
    def where(seq, t): return next(k_ for k_, x in enumerate(seq) if x is t)
    def glued(seq):
        """Timed quests and escorts whose own steps stand together in `seq` (pickup first, nothing else in
        between). The combine pass may not break one of these blocks."""
        at_ = collections.defaultdict(list)
        for k_, t in enumerate(seq):
            if t.get("q") in quests and (quests[t["q"]]["escort"] or quests[t["q"]]["timed"]): at_[t["q"]].append(k_)
        out = set()
        for i_, ks in at_.items():
            v_ = quests[i_]
            tight_ = v_["timed"] and (v_["tmin"] is None or v_["tmin"] <= 30)
            ks = [k_ for k_ in ks if seq[k_]["kind"] in ("AOT" if tight_ else "AO")]
            if len(ks) > 1 and seq[ks[0]]["kind"] == "A" and ks[-1] - ks[0] + 1 == len(ks): out.add(i_)
        return out
    # Timed quests: accept, do and hand in with nothing in between (a limit of an hour or more leaves room for other work).
    # Escorts: the walk starts when you accept, so the pickup is the last thing done at the giver and the walk comes first.
    for i, v in quests.items():
        if not (v["escort"] or v["timed"]): continue
        mine = [t for t in best if t["q"] == i and t["kind"] in "AOT"]
        acc_, objs_, tur_ = [t for t in mine if t["kind"] == "A"], [t for t in mine if t["kind"] == "O"], [t for t in mine if t["kind"] == "T"]
        if not acc_: continue
        glue = v["timed"] and (v["tmin"] is None or v["tmin"] <= 30)
        if not objs_:
            if glue and tur_:                 # nothing to do but carry it: the hand-in follows the pickup directly
                rest = [t for t in best if t is not tur_[0]]
                k0 = where(rest, acc_[0])
                cand = rest[:k0 + 1] + tur_ + rest[k0 + 1:]
                if replay(cand) is None:
                    rest = [t for t in best if t is not acc_[0]]
                    k0 = where(rest, tur_[0])
                    cand = rest[:k0] + acc_ + rest[k0:]
                if replay(cand) is not None: best = cand
            continue
        block = acc_ + objs_ + (tur_ if glue else [])
        ids = {id(t) for t in block}
        rest = [t for t in best if id(t) not in ids]
        at = len([t for t in best[:where(best, objs_[0])] if id(t) not in ids])
        if objs_[0]["o"].get("noobj"): spots = [at] + [k_ + 1 for k_ in visits(rest, acc_[0]["p"], i)]
        else: spots = [at] + [k_ for k_ in range(len(rest) + 1) if k_ != at]        # anywhere: the shortest walk wins
        opts = []
        for k_ in dict.fromkeys(spots):
            cand = rest[:k_] + block + rest[k_:]
            if replay(cand) is not None: opts.append((round(_L(cand)), k_, cand))
        if opts:
            # work the data cannot place starts at the giver: take it on the first stop there; otherwise the shortest walk
            best = min(opts, key=(lambda x: x[1]) if objs_[0]["o"].get("noobj") else (lambda x: x[:2]))[2]
            if v["escort"] and not objs_[0]["o"].get("noobj"):
                # standing beside the giver, leaving and coming back for the escort reads as a mistake: the first stop at
                # the giver where the escort can start wins when its walk is at most ESCORT_SLACK_YD longer
                vis_ = {k_ + 1 for k_ in visits(rest, acc_[0]["p"], i)}
                first_ = min((o for o in opts if o[1] in vis_), key=lambda x: x[1], default=None)
                if first_ is not None and first_[0] <= min(o[0] for o in opts) + ESCORT_SLACK_YD: best = first_[2]
            if v["escort"]:                   # anything else to do at the giver comes before the pickup
                for _n in range(12):
                    b0 = where(best, acc_[0]); nx = b0 + len(block)
                    if nx >= len(best) or not at_spot(best[nx], acc_[0]["p"]) or best[nx]["kind"] not in "AT": break
                    cand = best[:b0] + [best[nx]] + best[b0:nx] + best[nx + 1:]
                    if replay(cand) is None: break
                    best = cand
                if tur_ and not glue and at_spot(objs_[-1], tur_[0]["p"], LEAVE_YD):     # the walk ends at the NPC who takes the quest
                    rest = [t for t in best if t is not tur_[0]]
                    k0 = where(rest, objs_[-1])
                    cand = rest[:k0 + 1] + tur_ + rest[k0 + 1:]
                    if replay(cand) is not None: best = cand
        elif v["timed"]:                      # at least accept right before the work
            alt = [t for t in best if t is not acc_[0]]
            k0 = where(alt, objs_[0])
            alt = alt[:k0] + acc_ + alt[k0:]
            if replay(alt) is not None: best = alt
    # ---- what a step costs: the time model (used by the combine pass here and by the timing pass below) ----
    _tour = {}
    _targets = set()          # mobs the route kills for a quest anyway: not counted a second time as guards (filled before the timing pass)
    def tour(pts, centre, visits):
        """Walking inside a step: from one spawn point to the next while making `visits` kills or pick-ups around
        `centre`, nearest point first. With fewer points than visits the round is walked again (respawns).
        At most 80 yards a visit. Returns (yards, the points visited)."""
        if visits <= 0 or not pts: return 0.0, []
        key = (id(pts), round(centre[0], 1), round(centre[1], 1), centre[2], visits)
        if key not in _tour:
            w = WIDTH.get(centre[2], 3500); fx, fy = w / 100.0, w / 150.0
            left = sorted({(p[0], p[1]) for p in pts if p[2] == centre[2] and math.hypot(p[0] - centre[0], p[1] - centre[1]) <= 14})
            cur, tot, seen = (centre[0], centre[1]), 0.0, []
            while left and len(seen) < visits:
                nxt = min(left, key=lambda p: ((p[0] - cur[0]) * fx) ** 2 + ((p[1] - cur[1]) * fy) ** 2)
                tot += math.hypot((nxt[0] - cur[0]) * fx, (nxt[1] - cur[1]) * fy)
                left.remove(nxt); seen.append((nxt[0], nxt[1], centre[2])); cur = nxt
            if seen and len(seen) < visits: tot *= visits / len(seen)
            _tour[key] = (min(tot, 80.0 * visits), seen)
        return _tour[key]
    def lvl_factor(d): return 1 + UP_LEVEL * d if d > 0 else max(0.6, 1 + DOWN_LEVEL * d)
    def camp(points, lvl, skip, yd, cap, elite_yd=12):
        """Hostile mobs standing around the points a step must reach: one per point (two for a single point) and
        `cap` in all. Elites are walked round unless they stand right on the spot (within `elite_yd` yards; two at
        most). Returns (how many, seconds to fight them, (name, level) of the first)."""
        floor, seen = gray_level(lvl) + 1, {}
        for p in points:
            near = sorted(hostiles_near(p, yd, floor, skip, lvl + 5), key=lambda h: (h[0], h[1], h[2]))
            for h in [h for h in near if h[5] not in (1, 2, 3)][:2 if len(points) == 1 else 1]: seen[(h[0], h[1], h[2])] = h
            for h in near:
                if h[5] in (1, 2, 3) and h in hostiles_near(p, elite_yd, floor, skip, lvl + 5): seen[(h[0], h[1], h[2])] = h
        hs = sorted(seen.values(), key=lambda h: (h[3], h[0], h[1]))
        take = [h for h in hs if h[5] in (1, 2, 3)][:2] + [h for h in hs if h[5] not in (1, 2, 3)][:cap]
        secs = sum(KILL_SEC * lvl_factor(h[4] - lvl) * (ELITE_KILL if h[5] in (1, 2, 3) else 1.0) for h in take)
        return len(take), secs, ((take[0][3], take[0][4]) if take else None)
    def blind_secs(v, o):
        """Work the data cannot place. A talk costs a talk; kills and pick-ups that the quest text numbers are booked at
        the usual rates; everything else is an allowance of four minutes (six for an escort)."""
        text = clean(" ".join(x for x in (v["q"].get("8") or []) if x))
        if v["escort"]: return BLIND_SEC * 1.5
        talk_ = re.match(r"\s*(speak|talk|listen|hear|check in|explain)\b", text, re.I) or \
                (re.search(r"\b(speak|talk) (with|to)\b", text, re.I) and not re.search(r"\b(bring|collect|gather|retrieve|obtain|use|find|search|\d+)\b", text, re.I))
        if not o.get("unknown_src") and talk_ and not KILL_VERB.search(text): return 2 * TALK_SEC
        nums = [n_ for n_ in ((int(x) if x.isdigit() else NUMWORD.get(x.lower())) for x in re.findall(r"[A-Za-z]+|\d+", text)) if n_ and n_ <= 60]
        if nums: return max(BLIND_SEC, sum(nums) * ((KILL_SEC + GRIND_WALK) if KILL_VERB.search(text) else 2 * PICK_SEC))
        return BLIND_SEC
    def _step_secs(prev, s0, r, note=None):
        """(travel seconds, work seconds) of one step for the plan's character; `prev` is the last step that
        character did. Kills take longer on mobs above you and on elites; every kill and every pick-up includes the
        walk to the next one; mobs standing around a spot you must reach are fought; an escort moves at walking speed."""
        k, lvl, tr = s0["kind"], r["level"], 0.0
        if prev is not None and k != "B":
            if k == "S": tr = HS_CAST
            elif prev["kind"] != "S" or prev.get("partial"): tr = yards(prev["p"], s0["p"]) / speed(lvl)   # (after a hearth you are already there, or run on from the inn)
        if k in "AT":
            if prev is not None and prev["kind"] in "ATO" and prev["p"][2] == s0["p"][2] and yards0(prev["p"], s0["p"]) < 40:
                return tr, TALK_SEC                                   # same spot as the step before: already cleared
            n_, gs, who = camp([s0["p"]], lvl, (), 20, 0, 20)             # only elites standing on top of the NPC
            if note is not None and n_: note["guards"] = (n_, who[0], who[1])
            if note is not None: note["t_guard"] = gs
            return tr, TALK_SEC + gs
        if k == "G": return tr, r["kills"] * (KILL_SEC + GRIND_WALK)
        if k in "HF": return tr, 10.0
        if k != "O": return tr, 0.0
        o, v = s0["o"], quests[s0["q"]]
        if o.get("noobj"): return tr, blind_secs(v, o)
        act, gn, gwho, tw, tg = 10.0, 0, None, 0.0, 0.0
        subs = o.get("subs") or [o]
        subk = r.get("subk") or [r["kills"]]
        uses = bool(v["q"].get("11")) and bool(STAGED.search(" ".join(x for x in (v["q"].get("8") or []) if x)))
        own = {m_ for x in subs for m_ in (x.get("mobs") or ())} | {x["guard"][0] for x in subs if x.get("guard")}
        for sub, kills in zip(subs, subk + [0] * len(subs)):
            reach, cen_ = [], s0["p"]
            if len(subs) > 1 and (kills or sub.get("picks")):
                # an objective with no spawn in the step's camp: the walk to its nearest spawn and back (the step's map
                # pins send the player there), and its own work from there
                fr_, cen_ = outside_camp(sub["pts"], s0["p"])
                act += fr_ / RUN_YPS; tw += fr_ / RUN_YPS
            if kills:
                act += kills * (KILL_SEC * lvl_factor(sub["moblvl"] - lvl) * (ELITE_KILL if sub.get("elite") else 1.0) + (USE_SEC if uses else 0))
                act += tour(sub["pts"], cen_, kills)[0] / RUN_YPS; tw += tour(sub["pts"], cen_, kills)[0] / RUN_YPS
                if sub.get("named") and kills <= 1: reach = [s0["p"]]            # one named mob: its neighbours come with it
            if sub.get("picks"):
                yd_, seen = tour(sub["pts"], cen_, sub["picks"])
                act += sub["picks"] * PICK_SEC + yd_ / RUN_YPS; tw += yd_ / RUN_YPS
                reach = seen or [cen_]
            if sub["kind"] == "event" or sub.get("talk"): reach = [s0["p"]]
            if reach:
                n_, gs, who = camp(reach, lvl, _targets | own, 25, max(0, 6 - gn))
                act += gs; gn += n_; gwho = gwho or who; tg += gs
        if v["escort"] and prev is not None and prev.get("q") == s0["q"] and prev["kind"] == "A":
            # an escort: the way is walked at the escorted NPC's pace (at least 3 minutes), with ambushes. The part of it
            # beyond the ordinary ride is work, not travel (same total; the guide's travel line still shows the whole walk)
            esc_ = max(yards(prev["p"], s0["p"]) / WALK_YPS, 180.0)
            act += esc_ - tr + 3 * KILL_SEC
            if note is not None: note["escort_s"] = esc_ - tr
        elif (v["q"].get("24") or 0) & 2 and not r["kills"] and not any(x.get("picks") for x in subs):
            act += EVENT_SEC             # the data flags a scripted event (wait, defend or follow): not a click
        if note is not None and gn: note["guards"] = (gn, gwho[0], gwho[1])
        if note is not None: note["t_walk"], note["t_guard"] = tw, tg
        return tr, act
    def step_secs(prev, s0, r, note=None):
        """_step_secs plus the kills made on the way at this step (replay's "ows": the fights and the detour to each mob)"""
        tr, act = _step_secs(prev, s0, r, note)
        return tr, act + r.get("ows", 0.0)
    def plan_cost(seq):
        """(seconds, XP) of a step order for the plan's character, or None if the order breaks a rule."""
        res_ = replay(seq)
        if res_ is None: return None
        secs, xp, prev = 0.0, 0, None
        for s0, r in zip(seq, res_):
            if r["drop"]: continue
            xp += r["xp"] + r["kxp"] + r["owxp"]
            if s0.get("cond") or r.get("gone"): continue     # (a step whose kills were all made on the way: no trip)
            tr, act = step_secs(prev, s0, r)
            secs += tr + act; prev = s0
        return secs, xp
    # Combine pass: kills are shared between two quests only while both are held, so when the route makes kills on
    # mobs that a quest picked up later also wants, either the pick-up is moved in front of those kills or the kill
    # step is moved behind the pick-up. A move is kept only if the whole plan then pays more XP per hour.
    def combine(seq):
        def mobs_of(t): return {m_ for x in (t["o"].get("subs") or [t["o"]]) for m_ in (x.get("mobs") or ())}
        def spots(rest, pt, lo, hi):
            """the two cheapest places to put a step at `pt` back into `rest`, between positions lo and hi"""
            def add(j):
                a_ = rest[j - 1]["p"] if j > 0 else None; b_ = rest[j]["p"] if j < len(rest) else None
                return (yards(a_, pt) if a_ else 0) + (yards(pt, b_) if b_ else 0) - (yards(a_, b_) if a_ and b_ else 0)
            return sorted(range(max(lo, 0), min(hi, len(rest)) + 1), key=lambda j: (round(add(j)), j))[:2]
        base = plan_cost(seq)
        moved = 0
        for _ in range(8):
            if base is None: break
            res_ = replay(seq)
            acc_at = {t["q"]: n for n, t in enumerate(seq) if t["kind"] == "A"}
            O_ = [(n, t, mobs_of(t)) for n, t in enumerate(seq) if t["kind"] == "O" and not t.get("cond") and not t["o"].get("noobj")]
            O_ = [x for x in O_ if x[2]]
            pairs_ = []
            for n, t, mt in O_:
                if not res_[n]["kills"] or quests[t["q"]]["escort"] or quests[t["q"]]["timed"]: continue
                for m, u, mu in O_:
                    ia = acc_at.get(u["q"])
                    if u["q"] == t["q"] or ia is None or ia < n or not (mt & mu) or quests[u["q"]]["escort"] or quests[u["q"]]["timed"]: continue
                    pairs_.append((-res_[n]["kills"], n, ia))
            found, whole_ = None, glued(seq)
            for _k, n, ia in sorted(set(pairs_))[:25]:
                if any(x["kind"] in "GB" for x in seq[n:ia + 1]): continue          # never across a grind step or a part break
                t, A = seq[n], seq[ia]
                cands = []
                rest = seq[:ia] + seq[ia + 1:]
                js = spots(rest, A["p"], max([k_ for k_ in range(n) if seq[k_]["kind"] in "GB"], default=-1) + 1, n)
                cands += [rest[:j] + [A] + rest[j:] for j in dict.fromkeys(js + [n])]             # ... or right before the kills
                rest = seq[:n] + seq[n + 1:]
                js = spots(rest, t["p"], ia, min([k_ for k_ in range(ia, len(rest)) if rest[k_]["kind"] in "GB"], default=len(rest)))
                cands += [rest[:j] + [t] + rest[j:] for j in dict.fromkeys(js + [ia])]            # ... or right after the pick-up
                for c in cands:
                    if not whole_ <= glued(c): continue          # nothing foreign inside a timed quest or an escort
                    cost = plan_cost(c)
                    if _os.environ.get("CZG_DEBUG"):
                        print("COMB", quests[t["q"]]["name"], "/", quests[A["q"]]["name"], "kills", -_k, "base", round(base[0]), base[1],
                              "cand", cost and (round(cost[0]), cost[1]), file=sys.stderr)
                    if cost and cost[0] > 0 and cost[1] / cost[0] > 1.002 * base[1] / base[0] and (found is None or cost[1] / cost[0] > found[0][1] / found[0][0]):
                        found = (cost, c)
                if found: break
            if not found: break
            base, seq = found; moved += 1
        return seq, moved
    if replay(best) is not None and OPTIMIZE:
        best, stats["combined_moves"] = combine(best)
    # A quest with no objective list and no place for its work: its hand-in waits for the last stop the route makes at
    # its NPC after the pickup (earlier stops get a hand-in too, see the end of this function). Never next to the pickup.
    for i, v in quests.items():
        if not v["unplaced"]: continue
        T_ = next((t for t in best if t["kind"] == "T" and t["q"] == i), None)
        if T_ is None: continue
        rest_ = [t for t in best if t is not T_]
        own_ = max([k_ for k_, t in enumerate(rest_) if t["q"] == i], default=-1)
        k_ = own_ + 1
        if own_ >= 0 and at_spot(rest_[own_], T_["p"]):          # same NPC: the route must have left it first
            while k_ < len(rest_) and (at_spot(rest_[k_], T_["p"]) or rest_[k_]["kind"] in "HFS"): k_ += 1
        stops = visits(rest_, T_["p"], i, start=k_) or visits(rest_, T_["p"], i, start=k_, yd=HUB_YD)
        for j_ in ([stops[-1] + 1] if stops else []) + [len(rest_)]:
            cand = rest_[:j_] + [T_] + rest_[j_:]
            if replay(cand) is not None: best = cand; break
    # Each objective step goes to whichever of its spawn groups costs least: the travel from the step before to the step
    # after (the planned character's, who skips optional steps) plus the walk inside the camp for its kills and pick-ups
    # (an objective with no spawn in that camp: the walk to it and back). Every group of two spawns or more is a candidate,
    # not only the biggest: a dense group a little off the route can save more walking between mobs than it costs to
    # reach. A spot that would break the order (an unplaced quest's hand-in waits until the route has left) is not taken.
    def camp_walk(t, c):
        subs_ = t["o"].get("subs") or [t["o"]]; tot_ = 0.0
        for sub in subs_:
            fr_, cen_ = outside_camp(sub["pts"], c) if len(subs_) > 1 else (0.0, c)
            tot_ += fr_
            if sub.get("kills"): tot_ += tour(sub["pts"], cen_, sub["kills"])[0]
            if sub.get("picks"): tot_ += tour(sub["pts"], cen_, sub["picks"])[0]
        return tot_
    for _ in range(2):
        for k, t in enumerate(best):
            if t["kind"] != "O": continue
            if t.get("cond"): ka_, kb_ = k - 1, k + 1
            else:
                ka_ = next((m for m in range(k - 1, -1, -1) if not best[m].get("cond")), -1)
                kb_ = next((m for m in range(k + 1, len(best)) if not best[m].get("cond")), len(best))
            pa = best[ka_]["p"] if ka_ >= 0 else _HEAD
            pb = best[kb_]["p"] if kb_ < len(best) and best[kb_]["kind"] != "B" else None
            sp_ = speed(t.get("level") or 1)
            def cost(c):
                c = (c[0], c[1], c[2])
                return ((yards(pa, c) if pa else 0) + (yards(c, pb) if pb else 0)) / sp_ + \
                       (0.0 if t["o"].get("noobj") else camp_walk(t, c) / RUN_YPS)
            c = min(clusters(t["o"]["pts"], every=True), key=cost)
            old_ = t["p"]; t["p"] = (c[0], c[1], c[2])
            if t["p"] != old_ and replay(best) is None: t["p"] = old_
    def blank(kind, p, **kw):
        d = dict(kind=kind, q=None, p=p, g=None, o=None, gate=[], inbound=False)
        d.update(kw); return d

    inns, fms, hub = services(zone, zname)
    res0 = replay(best)
    if res0 is not None and best and SERVICES:
        # Where does each part start and end in the step list?
        ranges, start = [], 0
        for idx, s0 in enumerate(best):
            if s0["kind"] == "B": ranges.append((start, idx)); start = idx + 1
        ranges.append((start, len(best)))
        inserts = []
        HS_MIN = float(_os.environ.get("HS_MIN", "30"))       # a hearth is planned when it saves at least this many seconds (and a bind when its hearths do)
        HS_MARGIN = 900.0                                     # a smaller hearth stands an hour and a quarter before a larger one
        def clock_of(seq, res):
            """seconds from the start of seq to each step (and to its end), by the time model; optional steps cost nothing"""
            out_, c_, prev_ = [], 0.0, None
            for s0, r0 in zip(seq, res):
                out_.append(c_)
                if s0.get("cond") or r0["drop"] or r0.get("gone"): continue
                tr_, act_ = step_secs(prev_, s0, r0)
                c_ += tr_ + act_; prev_ = s0
            return out_ + [c_]
        def hearth_plan(seg, res, jb, inn_p, exit_p):
            """where to hearth back to the inn bound before seg[jb]: [(k, saved, partial)], a hearth before seg[k]; k == len(seg)
            is after the last step, to leave from the flight master by the inn. Every return to the inn that saves at least
            HS_MIN seconds is a candidate, and so is every stop that lies nearer to the inn than to the step before it
            (partial: the hearth takes the player to the inn and the run goes on from there); the largest savings are
            taken first, at least an hour apart on the plan's clock."""
            clk, cands, prev_, lvl_ = clock_of(seg, res), [], None, None
            for k, (s0, r0) in enumerate(zip(seg, res)):
                if s0.get("cond") or r0["drop"] or s0["kind"] == "B": continue
                if k > jb and prev_ is not None and s0["kind"] not in "HFS" and s0["p"][2] == inn_p[2] and yards0(s0["p"], inn_p) < 300:
                    run_ = yards(prev_["p"], s0["p"]) / speed(r0["level"])
                    if run_ - HS_CAST >= HS_MIN: cands.append((run_ - HS_CAST, k, clk[k], False))
                elif k > jb and prev_ is not None and s0["kind"] not in "HFSBG" and prev_["kind"] not in "HFS" and s0["p"][2] == inn_p[2]:
                    run_ = (yards(prev_["p"], s0["p"]) - yards(inn_p, s0["p"])) / speed(r0["level"])
                    if run_ - HS_CAST >= HS_MIN: cands.append((run_ - HS_CAST, k, clk[k], True))
                prev_, lvl_ = s0, r0["level"]
            if exit_p is not None and prev_ is not None and where(seg, prev_) >= jb and prev_["p"][2] == exit_p[2] \
                    and not any(f_[1][2] == prev_["p"][2] and yards0(f_[1], prev_["p"]) < 300 for f_ in fms):    # not beside another flight master
                run_ = yards(prev_["p"], exit_p) / speed(lvl_)
                if run_ - HS_CAST >= HS_MIN: cands.append((run_ - HS_CAST, len(seg), clk[-1], False))
            picked = []
            for sv_, k, c_, pa_ in sorted(cands, key=lambda x: (-x[0], x[1])):
                trial, ok_, last_, shift_, lsv_ = sorted(picked + [(k, sv_, c_, pa_)]), True, None, 0.0, 0.0
                for kk_, sv2, c2, _pa in trial:                    # an earlier hearth makes the later ones come sooner
                    c2 -= shift_
                    if last_ is not None and c2 - last_ < HS_COOLDOWN: ok_ = False; break
                    # a smaller hearth less than an hour and a quarter before a larger one: a faster player would
                    # find the stone on cooldown for the larger saving
                    if last_ is not None and c2 - last_ < HS_COOLDOWN + HS_MARGIN and lsv_ < sv2: ok_ = False; break
                    last_, shift_, lsv_ = c2, shift_ + sv2, sv2
                if ok_: picked = trial
            return [(k, sv_, pa_) for k, sv_, c_, pa_ in picked]
        for pn, (a, b) in enumerate(ranges):
            if b - a < 6: continue
            seg = best[a:b]
            if inns:
                # bind where it pays: for each inn, the bind goes on the first stop beside it (a detour of at most
                # 150 yards), else on the cheapest spot in the first third of the part; it is kept for the inn whose
                # hearths save the most, counting the end of the part (hearth back and leave from the flight master by
                # the inn), and only if they save more than the bind costs
                lim = max(1, (b - a) // 3)
                choice = None
                for inn in inns:
                    def added(j):
                        pa = seg[j - 1]["p"] if j > 0 else None
                        pb = seg[j]["p"] if j < len(seg) else None
                        return (yards(pa, inn[1]) if pa else 0) + (yards(inn[1], pb) if pb else 0) - (yards(pa, pb) if pa and pb else 0)
                    near_j = [j for j in range(len(seg)) if not seg[j].get("cond") and seg[j]["kind"] not in "GB"
                              and seg[j]["p"][2] == inn[1][2] and yards0(seg[j]["p"], inn[1]) < 300 and added(j) <= 150]
                    jb = near_j[0] if near_j else min(range(0, lim + 1), key=added)
                    near_fm = min(fms, key=lambda f_: yards(inn[1], f_[1])) if fms else None
                    near_hub = bool(near_fm and near_fm[2] and yards(inn[1], near_fm[1]) < 400)
                    uses = hearth_plan(seg, res0[a:b], jb, inn[1], near_fm[1] if near_hub else None)
                    net = sum(sv_ for _, sv_, _p in uses) - (added(jb) / speed(res0[a + min(jb, len(seg) - 1)]["level"]) + TALK_SEC)
                    if _os.environ.get("CZG_DEBUG"): print("BIND", inn[0], "at", jb, "uses", [(k, round(sv_), p_) for k, sv_, p_ in uses], "net", round(net), file=sys.stderr)
                    if uses and net >= HS_MIN and (choice is None or net > choice[0]):
                        choice = (net, inn, jb, uses, near_fm[2] if near_hub else None)
                if choice is not None:
                    _, inn, jb, uses, hub_ = choice
                    inserts.append((a + jb, 0, blank("H", inn[1], npc=inn[0], hub=hub_)))
                    for k, sv_, pa_ in uses:
                        tgt = seg[k]["p"] if (k < len(seg) and not pa_) else inn[1]
                        # optional steps right before the stop at the inn that stand beside it come after the
                        # hearth (McManus 130 yards from the Southshore inn, Kreldig in Nijel's Point): hearthing after them saves nothing
                        k2 = k
                        while k2 > jb + 1 and seg[k2 - 1].get("cond") and seg[k2 - 1]["kind"] not in "GBHFS" and \
                                seg[k2 - 1]["p"][2] == inn[1][2] and yards0(seg[k2 - 1]["p"], inn[1]) < 300: k2 -= 1
                        inserts.append((a + k2, 1, blank("S", tgt, saved=sv_, hub=hub_ or f"{inn[0]}'s inn", last=k == len(seg), partial=pa_)))   # no town name: the inn, as on the .home step
            for fi_, fm in enumerate(fms if (hub and pn == 0) else []):
                if not fm[2]: continue
                def added2(j):
                    pa = seg[j - 1]["p"] if j > 0 else None
                    pb = seg[j]["p"] if j < len(seg) else None
                    return (yards(pa, fm[1]) if pa else 0) + (yards(fm[1], pb) if pb else 0) - (yards(pa, pb) if pa and pb else 0)
                first_visit = next((j for j, t in enumerate(seg) if yards(t["p"], fm[1]) < 300), None)
                # a second flight master the route never passes is left out, unless it stands on another map of a grouped
                # guide that the route visits (Nighthaven in Moonglade, for the Mount Hyjal guide)
                other_map_ = fm[1][2] != fms[0][1][2] and any(not t.get("cond") and t["p"][2] == fm[1][2] for t in seg)
                if first_visit is None and fi_ > 0 and not other_map_: continue
                j = first_visit if first_visit is not None else min(range(0, len(seg) + 1), key=added2)
                inserts.append((a + j, 0, blank("F", fm[1], npc=fm[0], hub=fm[2])))
        # back to front, so that the positions stay right; at one position a bind or flight path comes before a hearth
        for at, _o, st in sorted(inserts, key=lambda x: (-x[0], -x[1])): best.insert(at, st)
    # Nothing foreign inside a timed quest or an escort: a bind or flight-path stop moves behind it, and a hearth in the
    # middle of an escort (the escorted NPC would be left standing) is taken out.
    for i in sorted(quests):
        v = quests[i]
        tight = v["timed"] and (v["tmin"] is None or v["tmin"] <= 30)
        if not (tight or v["escort"]): continue
        ka_ = next((k_ for k_, t in enumerate(best) if t["kind"] == "A" and t["q"] == i), None)
        kz_ = max([k_ for k_, t in enumerate(best) if t["q"] == i and t["kind"] in ("OT" if tight else "O")], default=None)
        if ka_ is None or kz_ is None or kz_ <= ka_ + 1: continue
        if v["escort"] and any(t["kind"] == "S" for t in best[ka_ + 1:kz_]):
            cand = best[:ka_ + 1] + [t for t in best[ka_ + 1:kz_] if t["kind"] != "S"] + best[kz_:]
            if replay(cand) is not None:
                best = cand
                kz_ = max(k_ for k_, t in enumerate(best) if t["q"] == i and t["kind"] in ("OT" if tight else "O"))
        inside = [t for t in best[ka_ + 1:kz_] if t["kind"] in "HF"]
        if not inside: continue
        block = [t for t in best[ka_:kz_ + 1] if t["kind"] not in "HF"]
        cand = best[:ka_] + block + inside + best[kz_ + 1:]
        if replay(cand) is None: cand = best[:ka_] + inside + block + best[kz_ + 1:]
        if replay(cand) is not None: best = cand
    # Kills on the way. Questie marks the mobs of every kill and loot objective in the log, and the route often walks past
    # them (on the leg to a stop, or among the spawns walked at another kill step) before the objective's own step comes.
    # Where at least ONWAY_MIN of an objective's spawns stand within ONWAY_YD yards of that walk, the guide has them killed
    # in passing: replay books the kills, their XP and the detour to each mob ("on_way"), and a step whose kills were all
    # made that way closes before the player gets there, so the plan counts neither its trip nor its work. An objective is
    # kept only if the whole plan then pays more XP per second (plan_cost); the route itself does not change.
    def kills_on_the_way(seq):
        """fill ONW for the step order seq (see above)"""
        _r0 = replay(seq)
        if _r0 is None: return
        def _foot(q, a, b):
            """(share of the way from a to b, yards off it, the nearest point of it in yards, q in yards) for spawn q (one map)"""
            w = WIDTH.get(a[2], 3500); fx, fy = w / 100.0, w / 150.0
            dx, dy, px, py = (b[0] - a[0]) * fx, (b[1] - a[1]) * fy, (q[0] - a[0]) * fx, (q[1] - a[1]) * fy
            l2 = dx * dx + dy * dy
            u = 0.0 if l2 <= 0 else max(0.0, min(1.0, (px * dx + py * dy) / l2))
            return u, math.hypot(px - u * dx, py - u * dy), (u * dx, u * dy), (px, py)
        def _seg_yd(q, a, b): return _foot(q, a, b)[1]
        def _ext_leg(a, b, qs):
            """yards walking from a to b past the spawns qs adds, in their order along the way: each mob is pulled from
            ONWAY_PULL yards (it comes to you), and the walk goes on from there toward b, not back to the line"""
            if not qs: return 0.0
            path = [(0.0, 0.0)]
            for u, d, (fx_, fy_), (px, py) in sorted(_foot(q, a, b) for q in qs):
                k = 0.0 if d <= ONWAY_PULL else (d - ONWAY_PULL) / d
                path.append((fx_ + (px - fx_) * k, fy_ + (py - fy_) * k))
            _u, _d, _f, end = _foot(b, a, b)
            path.append(end)
            return sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(path, path[1:])) - math.hypot(*end)
        part_at, pn_, acc_at = [], 0, {}
        for n, t in enumerate(seq):
            part_at.append(pn_)
            if t["kind"] == "B": pn_ += 1
            if t["kind"] == "A": acc_at.setdefault(t["q"], n)
        tgts = []                                # objectives of later ordinary kill steps that a pass-by kill can serve
        for m, t in enumerate(seq):
            if t["kind"] != "O" or t.get("cond"): continue
            v, o = quests[t["q"]], t["o"]
            if v["cond"] or v["escort"] or v["timed"] or v["uncertain"] or v["who"] or o.get("noobj") or o.get("relaxed"): continue
            if v["q"].get("11") and STAGED.search(" ".join(x for x in (v["q"].get("8") or []) if x)): continue   # an item used on the mob
            for j, sub in enumerate(o.get("subs") or [o]):
                if not sub.get("mobs") or not sub.get("kills") or sub.get("elite") or sub.get("named") or sub.get("picks") \
                        or sub["kind"] in ("event", "object") or sub.get("talk"): continue
                pts_ = sorted({(q[0], q[1], q[2]) for q in (sub.get("pts") or ())})
                if len(pts_) >= ONWAY_MIN: tgts.append((m, t, j, sub, pts_))
        cand = collections.defaultdict(list)     # (position of the objective's step, its objective) -> [(carrying step, entry)]
        prev_ = None
        for n, s in enumerate(seq):
            if s["kind"] == "B": prev_ = None; continue
            if s.get("cond"): continue
            paths, frm_ = {"leg": [], "camp": []}, id(prev_)
            if prev_ is not None and s["kind"] not in "SG" and (prev_["kind"] != "S" or prev_.get("partial")) and prev_["p"][2] == s["p"][2]:
                paths["leg"].append((prev_["p"], s["p"]))
            if s["kind"] == "O" and _r0[n]["kills"] and not s["o"].get("noobj"):
                subs = s["o"].get("subs") or [s["o"]]
                for sub, k_ in zip(subs, (_r0[n].get("subk") or [_r0[n]["kills"]]) + [0] * len(subs)):
                    if not k_ or not sub.get("pts"): continue
                    cen_ = outside_camp(sub["pts"], s["p"])[1] if len(subs) > 1 else s["p"]
                    walk_ = [cen_] + list(tour(sub["pts"], cen_, k_)[1])
                    paths["camp"] += list(zip(walk_, walk_[1:])) or [(cen_, cen_)]
            prev_ = s
            if not (paths["leg"] or paths["camp"]): continue
            own = {m_ for x in (s["o"].get("subs") or [s["o"]]) for m_ in (x.get("mobs") or ())} if s["kind"] == "O" else set()
            for m, t, j, sub, pts_ in tgts:
                if m <= n or part_at[m] != part_at[n] or own & set(sub["mobs"]): continue
                if not quests[t["q"]]["inbound"] and acc_at.get(t["q"], len(seq)) >= n: continue
                used = set()
                for wh in ("leg", "camp"):
                    near_ = []
                    for q in pts_:
                        if q in used: continue
                        dd = min((_seg_yd(q, a, b) for a, b in paths[wh] if a[2] == q[2]), default=None)
                        if dd is not None and dd <= ONWAY_YD: near_.append((dd, q)); used.add(q)
                    if len(near_) < ONWAY_MIN: continue
                    near_.sort()
                    # ext[k]: the walk the k nearest of them add (on a leg: the way through them; in a camp: there and back)
                    if wh == "leg":
                        a, b = paths["leg"][0]
                        ext = [_ext_leg(a, b, [q for _d, q in near_[:k]]) for k in range(len(near_) + 1)]
                    else:
                        ext = [0.0]
                        for dd, _q in near_: ext.append(ext[-1] + 2 * max(0.0, dd - ONWAY_PULL))
                    cand[(m, j)].append((id(s), dict(where=wh, frm=frm_, t=t, j=j, d=[dd for dd, _q in near_], ext=ext)))
        base_ = plan_cost(seq) if cand else None
        for key in sorted(cand):
            # one walk past the spawns at a time, the nearest first (an early walk that passes them farther off takes
            # the kills that a nearer one later on makes cheaper)
            kept_ = 0
            for sid, e in sorted(cand[key], key=lambda x: sum(x[1]["d"]) / len(x[1]["d"])):
                if base_ is None or base_[0] <= 0: break
                ONW.setdefault(sid, []).append(e)
                c_ = plan_cost(seq)
                if c_ is not None and c_[0] > 0 and c_[1] / c_[0] > base_[1] / base_[0]:
                    base_ = c_; kept_ += 1
                else:
                    ONW[sid] = [x for x in ONW[sid] if x is not e]
                    if not ONW[sid]: del ONW[sid]
            stats["onway_objectives"] += bool(kept_)
            if _os.environ.get("CZG_DEBUG"):
                print("ONWAY", zname, seq[key[0]]["q"], quests[seq[key[0]]["q"]]["name"], key[1], "kept", kept_,
                      [(e["where"], len(e["d"]), round(e["d"][0])) for sid, e in cand[key]], "rate", round(base_[1] / base_[0], 4), file=sys.stderr)
        if _os.environ.get("CZG_DEBUG"): print("ONWAY", zname, "targets", len(tgts), "candidates", len(cand), file=sys.stderr)
    if ONWAY_YD > 0: kills_on_the_way(best)
    res = replay(best, commit=True)
    if res is None:                      # should not happen; fall back to the greedy order
        best = list(steps); res = replay(best, commit=True)
    steps = []
    ends = {}
    for s, r in zip(best, res):
        if r["drop"]: continue
        s.update({k: v for k, v in r.items() if k != "drop"})
        if s["kind"] == "B": s["level"] = r["end"]; ends[r["part"]] = (r["end"], r["pct"])
        steps.append(s)
    n_parts = max([s["part"] for s in steps] + [1]) + (1 if steps and steps[-1]["kind"] == "B" else 0)
    arrives = {1: arrive0}
    for s in steps:
        if s["kind"] == "B": arrives[s["part"] + 1] = s["need"]
    last_part = max(s["part"] for s in steps)
    ends[last_part] = replay.final if steps[-1]["kind"] != "B" else ends[last_part]
    parts = [dict(arrive=arrives[n], end=ends[n][0], pct=ends[n][1]) for n in sorted(arrives) if n in ends]
    accepted = {s["q"] for s in steps if s["kind"] == "A"} | {s["q"] for s in steps if s["q"] and quests[s["q"]]["inbound"]}
    turned = {s["q"] for s in steps if s["kind"] == "T"}
    # Timing pass: seconds of travel and of work for every step (estimates).
    _targets.clear()
    _targets.update(m_ for t in steps if t["kind"] == "O" and not t.get("cond") for x in (t["o"].get("subs") or [t["o"]]) for m_ in (x.get("mobs") or ()))
    prev = None
    for s0 in steps:
        s0["yards"], s0["dir"], s0["travel_s"] = 0, None, 0
        s0.pop("guards", None); s0.pop("escort_s", None)
        if s0.get("cond") or s0.get("gone"):
            # optional steps: a character without the quest skips them, so they cost the plan no time (nor does a
            # step whose kills were all made on the way: it closes before the player gets there)
            s0["act_s"] = 0
            if s0["kind"] == "O" and not s0["o"].get("noobj"): step_secs(None, s0, s0, s0)       # (only for the "guarded" note)
            continue
        s0["travel_s"], s0["act_s"] = step_secs(prev, s0, s0, s0)
        if prev is not None and s0["kind"] not in "BS" and (prev["kind"] != "S" or prev.get("partial")):
            s0["yards"] = yards(prev["p"], s0["p"])
            s0["yards_geo"], s0["swim"] = yards0(prev["p"], s0["p"]), swims(prev["p"], s0["p"])
            s0["dir"] = compass(prev["p"], s0["p"]) if prev["p"][2] == s0["p"][2] else "zone"
        prev = s0
    if _os.environ.get("CZG_DEBUG"):
        for t in steps:
            if t.get("t_guard", 0) > 60 or t.get("t_walk", 0) > 120 or (t["q"] and quests[t["q"]]["escort"] and t["kind"] == "O") or (t["kind"] == "O" and t["o"].get("noobj")):
                print("DBG", t["kind"], t["q"], quests[t["q"]]["name"] if t["q"] else "", "guard", round(t.get("t_guard", 0)), t.get("guards"), "walk", round(t.get("t_walk", 0)), "kills", t.get("kills"), "act", round(t["act_s"]), "travel", round(t["travel_s"]), "cond", t.get("cond"), file=sys.stderr)
    if _os.environ.get("CZG_ROUTE"):         # debug aid: the route as planned, one line a step; changes no output
        for n_, t in enumerate(steps, 1):
            print("ROUTE", n_, t["kind"], t["q"] or "", (quests[t["q"]]["name"][:34] if t["q"] else t.get("npc") or t.get("mob") or ""),
                  "%.1f,%.1f,%s" % t["p"], "opt" if t.get("cond") else "", "yd", int(t["yards"]), "s", int(t["travel_s"] + t["act_s"]),
                  "L", t["level"], "k", t.get("kills", 0), "kxp", t.get("kxp", 0), "ow", t.get("owk", 0), t.get("owxp", 0), "gone" if t.get("gone") else "", file=sys.stderr)
    for k_ in ("t_walk", "t_guard"): stats["min_" + k_[2:] + "_x10"] = int(sum(t.get(k_, 0) for t in steps if not t.get("cond")) / 6)
    stats["min_travel_x10"] = int(sum(t["travel_s"] for t in steps) / 6)
    # the ride from the guide's last step to the flight master it is left from (not in the guide's minutes; 0 after
    # a closing hearth): a measure for the route search's closing leg
    _lst = [t for t in steps if not t.get("cond") and t["kind"] not in "B"]
    stats["min_close_x10"] = 0 if (not _lst or _EXIT is None or _lst[-1]["kind"] == "S") else int(yards(_lst[-1]["p"], _EXIT) / speed(_lst[-1]["level"]) / 6)
    stats["min_work_x10"] = int(sum(t["act_s"] for t in steps) / 6)
    # Race and class quests are extra: the plan's character may not have them, so the plan counts neither their time
    # nor their XP. They are judged here by what they cost the character who does them: the walk they add to the plan's
    # route plus their own work, against the XP they pay, with the test below (under three quarters of grinding: out).
    # A quest goes together with the extra quests that cannot be had without it.
    def _walk(seq): return sum(yards(a["p"], b["p"]) for a, b in zip(seq, seq[1:]) if "S" not in (a["kind"], b["kind"]) and b["kind"] != "B")
    _ext = {i for i, v in quests.items() if v["charq"] and not v["inbound"]}
    _after = collections.defaultdict(set)
    for i in _ext:
        qq_ = quests[i]["q"]
        for p_ in (qq_.get("13") or []) + [abs(g) for g in (qq_.get("12") or [])] + ([qq_["25"]] if qq_.get("25") else []):
            if p_ in _ext: _after[p_].add(i)
    _gone, _base = set(), [t for t in steps if not t.get("cond")]
    for i in sorted(_ext):
        if i in _gone or not any(t["q"] == i and t["kind"] == "T" for t in steps): continue
        u, todo = {i}, [i]
        while todo:
            for j in sorted(_after.get(todo.pop(), ())):
                if j not in u: u.add(j); todo.append(j)
        mine = [t for t in steps if t["q"] in u]
        if any(quests[j]["uncertain"] for j in u): continue          # work of unknown length is not judged (as below)
        lvl_ = max([t["level"] for t in mine] or [1])
        secs = sum(step_secs(None, t, t)[1] for t in mine if t["kind"] in "AOT") + \
               max(0.0, _walk([t for t in steps if not t.get("cond") or t["q"] in u]) - _walk(_base)) / speed(lvl_)
        xp = sum(t.get("dxp", 0) for t in mine)
        if secs < 90: continue
        ratio = (xp / secs) / (mob_xp(lvl_, lvl_) / (KILL_SEC + GRIND_WALK))
        if ratio < DROP_FRAC * EFF_KEEP:
            _gone |= u; stats["skip_extra_race_class_slow"] += len(u)
            for j in sorted(u):
                if any(g_.kind != "item" for g_ in quests[j]["starts"]):
                    CLASS_AWAY.append((quests[j]["who"], j, quests[j]["name"], "slower than grinding"))
            if _os.environ.get("CZG_DEBUG"): print("RC drop", sorted(u), round(ratio, 2), round(secs), xp, file=sys.stderr)
    if _gone:
        steps = [t for t in steps if t["q"] not in _gone]
        for i in _gone: del quests[i]
        accepted = {s["q"] for s in steps if s["kind"] == "A"} | {s["q"] for s in steps if s["q"] and quests[s["q"]]["inbound"]}
        turned = {s["q"] for s in steps if s["kind"] == "T"}
    # Quests that pay less XP per hour than simply killing mobs of your level: candidates to drop.
    # The test is the plan with the quest against the plan without it: the route is walked again without the quest's
    # stops and the kills are counted again, so a quest is charged only the walking and the kills it adds. A quest
    # that others need is tested together with them, as one unit: the unit goes or stays as a whole.
    after = collections.defaultdict(set)                  # quest -> quests that need it handed in first
    for i in turned:
        qq_ = quests[i]["q"]
        for p_ in (qq_.get("13") or []) + [abs(g) for g in (qq_.get("12") or [])] + ([qq_["25"]] if qq_.get("25") else []) + (qq_.get("28") or []):
            if p_ in quests: after[p_].add(i)
    def unit(i):
        u, todo = {i}, [i]
        while todo:
            for j in after.get(todo.pop(), ()):
                if j not in u and not quests[j]["cond"]: u.add(j); todo.append(j)
        return u
    def find_low():
        """Take out the worst unit, look again, until every unit left pays its way (one removal changes what the
        others cost: kills and trips they shared now fall to them)."""
        plan, gone = [t for t in steps], set()
        full = plan_cost(plan)
        cands = [i for i in sorted(turned) if not quests[i]["cond"] and quests[i]["lvl"] >= 6       # starter-area quests stay: quick, and they introduce the zone
                 and not any(o.get("noobj") and blind_secs(quests[j], o) >= BLIND_SEC                 # work of unknown length is not judged
                             for j in unit(i) for o in quests[j]["objs"])]                           # (a plain talk has a known cost and is)
        if _os.environ.get("CZG_DEBUG"):
            for i in sorted(turned):
                if i not in cands and not quests[i]["cond"]:
                    print("NOTJUDGED", i, quests[i]["name"], "lvl", quests[i]["lvl"], "unit", sorted(unit(i)),
                          [(j, o.get("text", "")[:40]) for j in unit(i) for o in quests[j]["objs"] if o.get("noobj")], file=sys.stderr)
        for _ in range(40):
            if full is None: break
            worst = None
            for i in cands:
                if i in gone: continue
                u = unit(i) - gone
                rest = plan_cost([t for t in plan if t["q"] not in u])
                if rest is None:
                    # Without the unit the plan breaks a rule further on (usually a required level that its XP paid
                    # for). Judge it by its own steps then: their work, plus the walking the route saves without them.
                    mine = [t for t in plan if t["q"] in u and not t.get("cond")]
                    walk = lambda seq: sum(yards(a["p"], b["p"]) for a, b in zip(seq, seq[1:]) if "S" not in (a["kind"], b["kind"]) and b["kind"] != "B")
                    base_ = [t for t in plan if not t.get("cond")]
                    secs = sum(t["act_s"] for t in mine) + max(0.0, walk(base_) - walk([t for t in base_ if t["q"] not in u])) / speed(max([t["level"] for t in mine] or [1]))
                    xp = sum(t["xp"] + t["kxp"] for t in mine)
                    rest = (full[0] - secs, full[1] - xp)
                else: secs, xp = full[0] - rest[0], full[1] - rest[1]
                if _os.environ.get("CZG_DEBUG"):
                    print("UNIT", i, quests[i]["name"], sorted(u), "secs", round(secs), "xp", xp, file=sys.stderr)
                if secs < 90: continue                    # costs next to nothing: a talk on the route is never dropped
                lvl = max([t["level"] for t in steps if t["q"] in u] or [1])
                ratio = (xp / secs) / (mob_xp(lvl, lvl) / (KILL_SEC + GRIND_WALK))
                if _os.environ.get("CZG_DEBUG"): print("     ratio", round(ratio, 2), file=sys.stderr)
                if ratio < DROP_FRAC * EFF_KEEP / DROP_GRIND_WEIGHT and (worst is None or ratio < worst[0]): worst = (ratio, u, rest)
            if worst is None: break
            gone |= worst[1]; full = worst[2]
            plan = [t for t in plan if t["q"] not in worst[1]]
            if _os.environ.get("CZG_DEBUG"): print("UNIT drop", sorted(worst[1]), round(worst[0], 2), file=sys.stderr)
        return sorted(gone)
    low = _Later(find_low)          # worked out only when the drop rounds ask for it (the arrival-level sweep never does)
    def unit_list():
        """Every unit find_low judges, with its ratio to grinding by the same estimate (its first round): the final build
        tries them one at a time, slowest first. [(ratio, frozenset of quest ids)]"""
        plan = [t for t in steps]; full = plan_cost(plan); out, seen = [], set()
        if full is None: return out
        for i in sorted(turned):
            if quests[i]["cond"] or quests[i]["lvl"] < 6 or any(o.get("noobj") and blind_secs(quests[j], o) >= BLIND_SEC
                                                                 for j in unit(i) for o in quests[j]["objs"]): continue
            u = frozenset(unit(i))
            if u in seen: continue
            seen.add(u)
            rest = plan_cost([t for t in plan if t["q"] not in u])
            if rest is None:
                mine = [t for t in plan if t["q"] in u and not t.get("cond")]
                walk = lambda seq: sum(yards(a["p"], b["p"]) for a, b in zip(seq, seq[1:]) if "S" not in (a["kind"], b["kind"]) and b["kind"] != "B")
                base_ = [t for t in plan if not t.get("cond")]
                secs = sum(t["act_s"] for t in mine) + max(0.0, walk(base_) - walk([t for t in base_ if t["q"] not in u])) / speed(max([t["level"] for t in mine] or [1]))
                xp = sum(t["xp"] + t["kxp"] for t in mine)
            else: secs, xp = full[0] - rest[0], full[1] - rest[1]
            if secs < 90: continue
            lvl = max([t["level"] for t in steps if t["q"] in u] or [1])
            out.append((round((xp / secs) / (mob_xp(lvl, lvl) / (KILL_SEC + GRIND_WALK)), 4), u))
        return sorted(out, key=lambda x: (x[0], sorted(x[1])))
    # Auction-house option: what buying a tradeable objective item really saves. The plan is counted again without
    # that objective's kills; kills that another objective needs anyway are still there and are not "saved".
    _k0 = sum(t["kills"] for t in steps if t["kind"] == "O" and not t.get("cond"))
    for t in steps:
        if t["kind"] != "O" or t.get("cond"): continue
        for x in (t["o"].get("subs") or [t["o"]]):
            if not x.get("tradeable") or not x.get("kills"): continue
            keep_, x["kills"] = x["kills"], 0
            r_ = replay(steps)
            x["kills"] = keep_
            x["ah_saved"] = 0 if r_ is None else _k0 - sum(rr["kills"] for tt, rr in zip(steps, r_) if tt["kind"] == "O" and not tt.get("cond"))
    skipped = [v for i, v in quests.items() if i not in accepted and v["finishable"] and not v.get("too_high")]
    stats["skip_unreachable"] += len(skipped)
    stats["skip_leads_out_of_zone"] += len([v for i, v in quests.items() if i not in accepted and not v["finishable"]])
    carried = [quests[i] for i in accepted if i not in turned and not quests[i]["inbound"]]
    for n, P in enumerate(parts, 1):
        S = [s for s in steps if s["part"] == n]
        P["steps"] = S
        P["turned"] = [s["q"] for s in S if s["kind"] == "T"]
        P["home"] = [i for i in P["turned"] if not quests[i]["cond"]]
        P["optional"] = [i for i in P["turned"] if quests[i]["cond"]]
        P["xp"] = sum(s["xp"] for s in S)
        P["kill_xp"] = sum(s["kxp"] for s in S if s["kind"] == "O") + sum(s.get("owxp", 0) for s in S)   # (with kills on the way)
        P["kills"] = sum(s["kills"] for s in S if s["kind"] == "O" and not s.get("cond")) + sum(s.get("owk", 0) for s in S)   # counted steps only
        P["opt_kills"] = sum(s["kills"] for s in S if s["kind"] == "O" and s.get("cond"))
        P["grind_xp"] = sum(s["kxp"] for s in S if s["kind"] == "G")
        P["grind_kills"] = sum(s["kills"] for s in S if s["kind"] == "G")
        P["secs"] = sum(s["travel_s"] + s["act_s"] for s in S)
        P["travel_secs"] = sum(s["travel_s"] for s in S)
        P["hearths"] = sum(1 for s in S if s["kind"] == "S")
        P["hearth_saved"] = sum(s.get("saved", 0) for s in S if s["kind"] == "S")
        # the walk the optional steps add for a player who has their quests (every race and class step left out): the
        # legs through the optional steps as well, minus the planned character's legs. Not in the guide's hours.
        def _walk_s(ss):
            t_, prev_ = 0.0, None
            for s in ss:
                if s["kind"] in "BG": prev_ = None if s["kind"] == "B" else prev_; continue
                if prev_ is not None and s["kind"] != "S" and prev_["kind"] != "S": t_ += yards(prev_["p"], s["p"]) / speed(s["level"])
                prev_ = s
            return t_
        P["cond_travel_secs"] = max(0.0, _walk_s([s for s in S if not (s.get("q") and quests[s["q"]].get("charq"))]) -
                                         _walk_s([s for s in S if not s.get("cond")]))
        lv = [quests[i]["lvl"] for i in P["home"]] or [P["arrive"]]
        P["qlo"], P["qhi"] = min(lv), max(lv)
        P["gained"] = P["end"] + P.get("pct", 0) - P["arrive"]
    parts = [P for P in parts if P["steps"]]
    for n, P in enumerate(parts, 1):
        top = P["end"] + (1 if P.get("pct", 0) >= 0.5 and P["end"] < 60 else 0)
        P["title"] = (f"{P['arrive']}-{top} {zname}" if top > P["arrive"] else f"{P['arrive']} {zname}") + \
                     (f" (part {n} of {len(parts)})" if len(parts) > 1 else "")
    # which quests need gates in the guide text. A quest is "gated" when a character who does everything the
    # guide says may still not hold it: optional quests, pickups the game may refuse (soft), and what follows them.
    # Pickups get their level class here, where the level at the accept is final:
    #   crumb  a lead-in quest (field 27): not offered once its target quest is started
    #   lvl    new in Forever and no required level recorded
    #   new    new in Forever and above the character at the pickup: the recorded requirement is unverified
    acc_part = {s["q"]: s["part"] for s in steps if s["kind"] == "A"}
    tur_part = {s["q"]: s["part"] for s in steps if s["kind"] == "T"}
    # "Above the character": at this pickup, or at the plain route search's pickup of the quest (`above`, the quests the
    # plain search reached below their level, see final_build). A route search that reaches the pickup later than the plain
    # one does not turn the unverified requirement into a step that waits.
    above_ = set()
    for s in steps:
        v = quests[s["q"]] if s["kind"] == "A" else None
        if v is None or s["g"].kind == "item": continue
        up_ = v["lvl"] > s["level"] or (above is not None and v["id"] in above)
        if up_: above_.add(v["id"])
        if v["soft"]:       # already classed by its NPCs; an unverified level still makes the pickup itself uncertain
            v["soft_pick"] = v["soft_pick"] or (v["id"] >= 10000 and (not v["q"].get("4") or up_))
            continue
        if v["q"].get("27"): v["soft"], v["soft_why"] = "crumb", clean((Q.get(v["q"]["27"]) or {}).get("1"))
        elif v["id"] >= 10000 and not v["q"].get("4"): v["soft"] = "lvl"
        elif v["id"] >= 10000 and up_: v["soft"] = "new"
        v["soft_pick"] = bool(v["soft"])
    gated = {i: bool(v["cond"] or v["soft_pick"] or v["inbound"]) for i, v in quests.items()}
    def lead_open(i, p):      # is prerequisite p something the character may not have done when quest i is offered?
        # or p is carried over a part break: its hand-in in the later part is shown only to a character who has it
        # (Scaring Shaky picked up in Stranglethorn part 1 now that quests 5 levels above you open, Return to MacKinley in part 2)
        # (a counted lead-in whose work the data does not list is handed in only once the game marks it complete)
        return p not in quests or gated[p] or quests[p]["soft_end"] or quests[p]["uncertain"] or tur_part.get(p, 99) < acc_part.get(i, 0) or \
            acc_part.get(p, 0) < tur_part.get(p, 0)
    changed = True
    while changed:
        changed = False
        for i, v in quests.items():
            if gated[i]: continue
            single, group, parent = pre_lists(v["q"])
            inside = [p for p in single if p in quests]
            if (inside and all(lead_open(i, p) for p in inside)) or any(p in quests and lead_open(i, p) for p in group) \
                    or (parent in quests and gated[parent]) or (v["q"].get("34") in quests and gated[v["q"]["34"]]):
                gated[i] = changed = True
    for i, v in quests.items(): v["gated"] = gated[i]
    for s in steps:
        if s["kind"] != "A" or quests[s["q"]]["inbound"]: continue
        v = quests[s["q"]]
        single, group, parent = pre_lists(v["q"])
        g_ = [("I", (iid, cnt)) for iid, _, cnt in v["ah_items"]] + ([("I", (v["rare_item"][0], 1))] if v["rare_item"] else [])
        inside = [p for p in single if p in quests]
        if single and (not inside or all(lead_open(s["q"], p) for p in inside)) and (gated[s["q"]] or inside):
            g_.append(("T", tuple(inside or single[:1])))
        g_ += [("T", (p,)) for p in group if lead_open(s["q"], p) and (gated[s["q"]] or p in quests)]
        if parent and (parent not in quests or gated[parent]) and gated[s["q"]]: g_.append(("O", parent))
        y34_ = v["q"].get("34")             # field 34: shown with the quest it needs, in the log or handed in by then
        if y34_ in quests and gated[y34_] and gated[s["q"]]:
            g_.append(("T", (y34_,)) if any(t_["kind"] == "T" and t_["q"] == y34_ for t_ in steps[:next(n_ for n_, x_ in enumerate(steps) if x_ is s)]) else ("O", y34_))
        s["gate"] = g_
    for P in parts: P["grind_mobs"] = sorted(zone_mobs.values(), key=lambda m: (m[0], m[1]))
    # Each part is a guide of its own: a player may load part 2 without having done all of part 1. A pickup that needs a
    # hand-in made in an earlier part is gated on it, and every step of a quest picked up in an earlier part is gated on
    # having the quest; such steps stand alone so the gate covers nothing else.
    took_, gave_ = {}, {}
    for n, P in enumerate(parts, 1):
        for t in P["steps"]:
            if t["kind"] == "A": took_.setdefault(t["q"], n)
            elif t["kind"] == "T": gave_.setdefault(t["q"], n)
    for n, P in enumerate(parts, 1):
        maybe = set()                 # quests of this part whose pickup hangs on an earlier part
        for t in P["steps"] if n > 1 else []:
            if t["q"] is None or t["kind"] not in "AOT": continue
            if t["kind"] == "A":
                single_, group_ = pre_lists(quests[t["q"]]["q"])[:2]
                def unsure(p_): return gave_.get(p_, n) < n or p_ in maybe
                need = [p_ for p_ in group_ if unsure(p_)]
                if single_ and not any(gave_.get(p_) == n and p_ not in maybe for p_ in single_): need += [p_ for p_ in single_ if unsure(p_)][:1]
                if need:
                    # the gate form: ("T", (ids,)); a prerequisite already gated on is not written twice
                    t["gate"], t["cond"] = t["gate"] + [("T", (p_,)) for p_ in need if not any(gk_ == "T" and p_ in gv_ for gk_, gv_ in t["gate"])], True
                    maybe.add(t["q"])
            elif (took_.get(t["q"], n) < n and not quests[t["q"]]["inbound"]) or t["q"] in maybe:
                t["gate"], t["cond"] = t["gate"] + ([("O", t["q"])] if ("O", t["q"]) not in t["gate"] else []), True
    # A quest whose objectives the data does not list is handed in when the game says it is complete, whichever stop at
    # its NPC that turns out to be: every such stop after the work (or after the route has left the pickup) gets an extra
    # hand-in step (kind "E"), shown only if the quest is complete. Costs the plan nothing; counts no XP.
    flat_ = [t for P in parts for t in P["steps"]]
    for i in sorted(quests):
        v = quests[i]
        if not v["uncertain"]: continue
        T_ = next((t for t in flat_ if t["kind"] == "T" and t["q"] == i), None)
        if T_ is None: continue
        own_ = max([k_ for k_, t in enumerate(flat_) if t["q"] == i and t["kind"] in "AO"], default=-1)
        def far(t): return t["kind"] in "AOTG" and t.get("p") is not None and (t["p"][2] != T_["p"][2] or yards0(t["p"], T_["p"]) > LEAVE_YD)
        left = own_ < 0 or far(flat_[own_])
        after_, last, has_T = [], None, False         # last = last step of the current stop at the NPC ("after" is the costing pass's table, read later)
        for t in flat_[own_ + 1:] + [None]:
            if t is not None and (t["kind"] in "HFSE" or (t["q"] == i and t is not T_)): continue
            if t is not None and at_spot(t, T_["p"], LEAVE_YD if last is not None else 60.0):
                if t is T_: has_T = True
                elif t["kind"] in "AT" and at_spot(t, T_["p"]): last = t
                continue
            if last is not None and left and not has_T: after_.append(last)
            if last is not None or has_T: left = False
            last, has_T = None, False
            if t is not None and far(t): left = True
        for t in after_:
            P = next(P for P in parts if any(x is t for x in P["steps"]))
            P["steps"].insert(where(P["steps"], t) + 1,
                              dict(kind="E", q=i, p=T_["p"], g=T_["g"], o=None, gate=[], inbound=T_["inbound"], cond=True, level=t["level"],
                                   xp=0, kxp=0, kills=0, dxp=T_.get("dxp", 0), part=t["part"], yards=0, dir=None, travel_s=0, act_s=0))
        flat_ = [t for P in parts for t in P["steps"]]
    travel = sum(dist(a["p"], b["p"]) for a, b in zip(steps, steps[1:]))
    return dict(zone=zone, name=zname, lo=lo, hi=hi, parts=parts, quests=quests, carried=carried, unreachable=skipped,
                travel=travel, greedy_travel=greedy_travel, low=low, units=_Later(unit_list), above=sorted(above_),
                class_away=sorted(CLASS_AWAY)), stats

TALK_ICON = "|Tinterface/worldmap/chatbubble_64grey.blp:20|t"

IRREG = {"man": "men", "Man": "Men", "Wolf": "Wolves", "wolf": "wolves", "fish": "fish", "Fish": "Fish", "Thief": "Thieves",
         "Dwarf": "Dwarves", "Elf": "Elves", "Wolfman": "Wolfmen", "Mouse": "Mice", "Sheep": "Sheep", "Deer": "Deer", "Fungus": "Fungi"}
def plural(name, unique=False):
    """Plural of a mob name. Named individuals (one spawn, or a name in quotes) stay as they are."""
    if unique or name.endswith("s") or name.startswith("the ") or '"' in name or "'s " in name or " of " in name or " the " in name:
        return name
    if name.endswith("Shaman"): return name + "s"
    for a, b in IRREG.items():
        if name.endswith(a) and (len(name) == len(a) or not name[-len(a) - 1].isalpha() or a in ("man", "fish")):
            return name[:-len(a)] + b
    if re.search(r"[^aeiou]y$", name): return name[:-1] + "ies"
    if re.search(r"(ch|sh|x|z)$", name): return name + "es"
    return name + "s"
UNIQUE_NAMES = set()
_seen = collections.Counter()
for _n in NPC.values():
    _seen[clean(_n.get("1"))] += spawn_count(_n)
UNIQUE_NAMES = {k for k, c in _seen.items() if c <= 3}
def P_(n): return plural(n, n in UNIQUE_NAMES)
BIND_AREA_EXTRA = {k: int(v) for k, v in _CFG.get("bind_area", {}).items()}
# Area ids of the places a hearthstone can be bound to (checked against the zone table)
BIND_AREA = {"Darkshire": 42, "Lakeshire": 69, "Southshore": 271, "Booty Bay": 35, "Menethil Harbor": 150, "Sentinel Hill": 108,
             "Thelsamar": 144, "Aerie Peak": 348, "Light's Hope Chapel": 2268, "Kharanos": 131, "Goldshire": 87,
             "Farhold Keep": 16724, "Refuge Pointe": 320, "Nethergarde Keep": 1438, "Morgan's Vigil": 2418, "Thorium Point": 1444}

def clip(text, n):
    """Text shortened to about n characters at the end of a sentence if one ends in the last third, else at a word, with "..."."""
    text = (text or "").strip()
    if len(text) <= n: return text
    cut = text[:n]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if stop >= n * 2 // 3: return cut[:stop + 1]
    return cut[:cut.rfind(" ")].rstrip(",;: ") + "..."

def join_and(parts):
    parts = list(dict.fromkeys(parts))
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]

def item_tag(o):
    return f"{{icon:{o['eid']}}}[|cRXP_LOOT_{o['item']}|r]" if o.get("eid") else f"|cRXP_LOOT_{o['item']}|r"

LOOP_CAP_YD = 600         # the farthest a loop pin may be from the loop's main pin (a pin farther away belongs to another area)
def pins_for(grp, entry):
    """Map markers for an objective step: the real spawn concentrations near the chosen spot,
    each pin sitting on an actual spawn point, ordered as a short tour from where you arrive."""
    pins, firsts_ = [], []
    for t in grp:
        centre, pts = t["p"], [p for p in t["o"]["pts"] if p[2] == t["p"][2]]
        if t["o"].get("subpts"):
            # a step covering several objectives: one pin on the nearest spawn group of each
            for sub in t["o"]["subpts"]:
                sub = [p for p in sub if p[2] == centre[2]]
                if not sub: continue
                c = min(clusters(sub), key=lambda c: math.hypot(c[0] - centre[0], c[1] - centre[1]))
                snap = min(sub, key=lambda p: math.hypot(p[0] - c[0], p[1] - c[1]))
                if all(math.hypot(snap[0] - q[0], snap[1] - q[1]) >= 2.5 for q in pins): pins.append(snap)
            continue
        grid = collections.defaultdict(list)
        for p in pts:
            if math.hypot(p[0] - centre[0], p[1] - centre[1]) <= 14: grid[(int(p[0] // 3), int(p[1] // 3))].append(p)
        # densest 3x3-percent cells first; one pin per cell, placed on the spawn nearest the cell's middle
        for cell in sorted(grid.values(), key=lambda c: -len(c)):
            cx, cy = sum(p[0] for p in cell) / len(cell), sum(p[1] for p in cell) / len(cell)
            snap = min(cell, key=lambda p: math.hypot(p[0] - cx, p[1] - cy))
            # one loop for one area: a pin more than LOOP_CAP_YD from the densest cell's pin, or
            # across water from it (config "water"), is left out, so the arrow does not cycle between two far places
            if pins and t is grp[0] and not grp[0]["o"].get("subpts") and (yards0(pins[0], snap) > LOOP_CAP_YD or swims(pins[0], snap)): continue
            if all(math.hypot(snap[0] - q[0], snap[1] - q[1]) >= 2.5 for q in pins):
                pins.append(snap)
                if t is not grp[0] and not any(f_ is t for f_, _ in firsts_): firsts_.append((t, snap))
            if len(pins) >= 8: break
    if not pins: return [grp[0]["p"]]
    # every objective of the step keeps at least one pin (the Secret Plans beside Overseer Maltorius were cut
    # by the eight-pin limit when a kill objective came first)
    keep_ = [p_ for _, p_ in firsts_]
    pins = (pins[:max(0, 8 - len([p_ for p_ in keep_ if p_ not in pins[:8]]))] + [p_ for p_ in keep_ if p_ not in pins[:8]])[:8] if keep_ else pins[:8]
    pins = [p for p in pins if not in_horde_town(p, 0.0, 100.0)] or pins       # no loop pin inside a Horde town's guards
    tour, cur = [], entry if entry and entry[2] == pins[0][2] else grp[0]["p"]
    while pins:
        nxt = min(pins, key=lambda p: math.hypot(p[0] - cur[0], p[1] - cur[1]))
        tour.append(nxt); pins.remove(nxt); cur = nxt
    return tour

ABILITY_RE = re.compile(r"\busing (?:your )?(?:fire|frost|arcane|shadow|holy|nature) (?:abilit|spell|magic)", re.I)

def short_title(title):
    """A guide title without its level range and mob note: "45 Stranglethorn Vale (part 2 of 2, mobs 39-48)" ->
    "Stranglethorn Vale part 2"."""
    m_ = re.search(r"\(part (\d+) of \d+", title)
    return re.sub(r" \(.*$", "", re.sub(r"^[\d-]+ ", "", title)) + (f" part {m_.group(1)}" if m_ else "")

# The addon shows, next to the step the player is on, every side step (#completewith) written before it whose closing
# step he has not passed. Without a limit a guide shows ten boxes and more at once. At most MAX_SIDE side steps stand
# next to an ordinary step (three boxes in all): notes that hold no work of their own close at the ordinary step after
# them, and where more would still show, the side steps carried over from earlier close at the ordinary step before
# (the least needed first; a city errand never). A run of side steps written together for one stop is left as it is.
MAX_SIDE = 2
_SHORT_SIDE = ("blind", "onway", "vendor")
_EARLY_ORDER = ("blind", "chance", "onway", "vendor", "hearth", "ah", "fp", "side", "level", "class", "try")
_SAME_ABOVE = re.compile(r"^    >>\|cRXP_WARN_Optional as well: same as the step above \((.+)\)\.\|r$")
def side_kind(body, cw, filt):
    txt = "\n".join(body)
    if re.search(r"^\s*#czgtry\b", txt, re.M): return "try"
    if re.search(r"^\s*#czgnote level\b", txt, re.M): return "level"
    if cw and cw.startswith("czgcity"): return "errand"
    if "On the way from" in txt: return "fp"
    if "On the way:" in txt: return "onway"
    if "the data does not" in txt or "the data has no source" in txt: return "blind"
    if "A chance drop from many kinds of mob" in txt: return "chance"
    if "Sell and repair" in txt or "Sell your loot" in txt: return "vendor"
    if re.search(r"^\s*\.hs\b", txt, re.M): return "hearth"
    if re.search(r"^\s*#optional\b", txt, re.M): return "ah"
    if filt: return "class"
    return "side"
def few_boxes(text, k):
    """Close side steps earlier so that no ordinary step of the part stands with more than MAX_SIDE of them on screen
    (see above). Only #completewith targets change, and labels are added; no step is added, moved or dropped."""
    lines = text.split("\n")
    starts = [i for i, l in enumerate(lines) if l == "step" or l.startswith("step <<")]
    if not starts: return text
    head, steps = lines[:starts[0]], []
    for j, a in enumerate(starts):
        b = starts[j + 1] if j + 1 < len(starts) else len(lines)
        body = lines[a + 1:b]
        filt = lines[a].split("<<", 1)[1].strip() if "<<" in lines[a] else None
        cw = next((l.split(None, 1)[1].strip() for l in body if l.startswith("    #completewith ")), None)
        lab = next((l.split(None, 1)[1].strip() for l in body if l.startswith("    #label ")), None)
        steps.append(dict(line=lines[a], body=body, filt=filt, cw=cw, label=lab, kind=side_kind(body, cw, filt) if cw else None,
                          side=bool(cw), dun=any(l.startswith("    #dungeon ") for l in body)))
    last = len(steps) - 1
    def ordinary(i, filt):
        """Step i is an ordinary step every character who sees a step with filter `filt` sees too."""
        s_ = steps[i]
        return not s_["side"] and not s_["dun"] and (s_["filt"] is None or s_["filt"] == filt)
    def label_of(i):
        if not steps[i]["label"]:
            steps[i]["label"] = f"czgsb{k}x{i}"
            steps[i]["body"].insert(0, f"    #label {steps[i]['label']}")
        return steps[i]["label"]
    def retarget(s, i):
        lab_ = label_of(i)
        steps[s]["body"] = [f"    #completewith {lab_}" if l.startswith("    #completewith ") else l for l in steps[s]["body"]]
        steps[s]["cw"] = lab_
    def close(s):
        cw_ = steps[s]["cw"]
        if cw_ == "next": return s + 1
        return next((i for i, x in enumerate(steps) if x["label"] == cw_), None)
    def full_note(s):
        """Step s comes right after a tick step and says "same as the step above (X)", but the step above is now the
        tick step, and the one that carried the note is closed by it: that note comes back in full on step s."""
        body = steps[s]["body"]
        at = next((n_ for n_, l in enumerate(body) if _SAME_ABOVE.match(l)), None)
        if at is None: return
        who = _SAME_ABOVE.match(body[at]).group(1)
        r = s - 1
        while r >= 0 and steps[r]["side"] and any((m_ := _SAME_ABOVE.match(l)) and m_.group(1) == who for l in steps[r]["body"]): r -= 1
        nm_ = who[4:] if who.startswith("the ") else who            # an object: "the Legashi Cauldron"
        if r < 0 or not steps[r]["side"] or not any(f"_{nm_}|r" in l for l in steps[r]["body"]): return
        pos = sum(1 for l in body[:at] if l.startswith("    >>"))
        notes = [l for l in steps[r]["body"] if l.startswith("    >>")]
        if pos < len(notes) and notes[pos].startswith("    >>|cRXP_WARN_") and not _SAME_ABOVE.match(notes[pos]):
            body[at] = notes[pos]
    # notes with no work of their own: shown with the next ordinary step only
    for s, st in enumerate(steps):
        if not st["side"] or st["dun"] or st["kind"] not in _SHORT_SIDE: continue
        o = next((i for i in range(s + 1, len(steps)) if ordinary(i, st["filt"])), None)
        c = close(s)
        if o is not None and o < last and c is not None and c > o: retarget(s, o)
    # then the cap, for every character (no filter) and for each race or class filter of the part
    views = [None] + sorted({x["filt"] for x in steps if x["filt"]})
    for n, st in enumerate(steps):
        if st["side"] or st["dun"]: continue
        for v in views:
            if st["filt"] not in (None, v): continue
            seen = lambda s_: steps[s_]["filt"] in (None, v)
            open_ = [s for s in range(n) if steps[s]["side"] and not steps[s]["dun"] and seen(s) and (close(s) or -1) >= n]
            extra = len(open_) - MAX_SIDE
            if extra <= 0: continue
            cands = sorted((s for s in open_ if steps[s]["kind"] in _EARLY_ORDER), key=lambda s: (_EARLY_ORDER.index(steps[s]["kind"]), s))
            for s in cands:
                if extra <= 0: break
                m = max((i for i in range(s + 1, n) if ordinary(i, steps[s]["filt"])), default=None)
                if m is None: continue           # written with this stop: it stays
                retarget(s, m); extra -= 1
    # a run of side steps written together for one stop (optional pickups of a hub): after every MAX_SIDE of them that
    # a character sees, a tick step closes those before the next ones show
    out_steps, i, nb = [], 0, 0
    while i < len(steps):
        if not steps[i]["side"] or steps[i]["dun"]:
            out_steps.append(steps[i]); i += 1; continue
        # the run goes on to the next ordinary step every character sees (steps of one race or class stay inside it)
        j = i
        while j < len(steps) and not steps[j]["dun"] and (steps[j]["side"] or steps[j]["filt"] is not None): j += 1
        n = j
        if n >= len(steps) or steps[n]["dun"]:
            out_steps += steps[i:j]; i = j; continue
        carried = {v: sum(1 for s in range(i) if steps[s]["side"] and not steps[s]["dun"] and steps[s]["filt"] in (None, v)
                          and (close(s) or -1) >= n) for v in views}
        cnt, since = dict(carried), []
        for s in range(i, j):
            if not steps[s]["side"]:
                out_steps.append(steps[s]); continue          # an ordinary step of one race or class inside the run
            sees = [v for v in views if steps[s]["filt"] in (None, v) and carried[v] < MAX_SIDE]
            if since and any(cnt[v] + 1 > MAX_SIDE for v in sees):
                nb += 1
                lab_ = f"czgsb{k}y{nb}"
                for s2 in since:
                    if steps[s2]["cw"] != "next" and (close(s2) or -1) >= s:     # (also one closing further inside the run)
                        steps[s2]["body"] = [f"    #completewith {lab_}" if l.startswith("    #completewith ") else l for l in steps[s2]["body"]]
                        steps[s2]["cw"] = lab_
                out_steps.append(dict(line="step", body=[f"    #label {lab_}", "    #czgnote bridge",
                                                         "    +|cRXP_WARN_Done with the optional steps above? Tick this box.|r"],
                                      filt=None, cw=None, label=lab_, kind=None, side=False, dun=False))
                full_note(s)
                cnt, since = dict(carried), []
            out_steps.append(steps[s]); since.append(s)
            for v in sees: cnt[v] += 1
        i = j
    out = list(head)
    for st in out_steps: out += [st["line"]] + st["body"]
    return "\n".join(out)

_ELITE_NAME = {}           # NPC name -> True when every NPC of that name is an elite (rank 1-3)
def objective_lines(grp):
    if not _ELITE_NAME:
        for n_ in NPC.values():
            nm_ = clean(n_.get("1"))
            if nm_: _ELITE_NAME[nm_] = _ELITE_NAME.get(nm_, True) and (n_.get("6") or 0) in (1, 2, 3)
    """Sentences for an objective step. Every sentence names only the mobs that belong to that objective:
    plain kills in one sentence, and one loot sentence per group of mobs with exactly the items they drop.
    What the plan does not know (a drop rate, an amount) is said in plain words."""
    kill, lines, notes, loot_sets, nonum_ = [], [], [], collections.OrderedDict(), []
    flat = []
    for t in grp:
        o = t["o"]
        flat += o["subs"] if o.get("subs") else [o]
    for o in flat:
        if o.get("say"): lines.append(o["say"]); continue        # wording settled by read_fix()
        if o["kind"] in ("creature", "killcredit"):
            if o.get("talk"):
                qt = o.get("qtext") or ""
                if o["talk"][0] == "the marked spot" or not OKNAME(o["talk"][0]):     # a hidden credit NPC is a place, not someone to talk to
                    lines.append("Go to the marked spot" + ("s" if len(flat) > 1 else "") + (f": {clip(qt, 220)}" if qt else ""))
                elif re.search(r"\b(speak|talk)", qt, re.I) or not qt: lines.append(f"{TALK_ICON}Speak with |cRXP_FRIENDLY_{o['talk'][0]}|r")
                else: lines.append(f"At |cRXP_FRIENDLY_{o['talk'][0]}|r: {clip(qt, 220)}")
            else:
                real = [n for n in (o["mobs"] or [o["label"]]) if n and "DNT" not in n and "CREDIT" not in n.upper()]
                if real: kill += [f"|cRXP_ENEMY_{P_(n)}|r" for n in real]
                elif o.get("qtext"): lines.append(clip(o["qtext"], 220))
                if real and o.get("src") and not o.get("count_known", True) and not o.get("named"):
                    nonum_ += [P_(n) for n in real]
        elif o["kind"] == "item":
            tag = item_tag(o)
            vendors = [n[7:] for n in o["names"] if n.startswith("vendor ")]
            if vendors: lines.append(f"{TALK_ICON}Buy {tag} from |cRXP_FRIENDLY_{vendors[0]}|r. If the vendor is sold out, the auction house may have it")   # the data has no stock limits
            elif o.get("friendly_drop"):
                lines.append(f"Get {tag} from " + join_and([f"|cRXP_ENEMY_{P_(n)}|r" for n in o["friendly_drop"]]) +
                             ": the data lists them as its only source (no vendor sells it) but marks them friendly. Kill them if the game lets you, otherwise loot or gather it from them")
            elif o.get("parts"):
                lines.append("Collect the parts of " + tag + ": " + join_and([f"|cRXP_PICK_{nm}|r" for _, nm in o["parts"]]) +
                             " (one pin each). With all of them in your bags, use one to make it")
            elif o.get("guard"):
                lines.append(f"Kill |cRXP_ENEMY_{o['guard'][0]}|r (elite, level {o['guard'][1]}): it stands on " +
                             ("" if "'s " in o["guard_obj"] else "the ") + f"|cRXP_PICK_{o['guard_obj']}|r. Then take {tag} from there")
            elif o["mobs"]:
                what = tag if not o.get("via") else f"the |cRXP_LOOT_{o['via']}|r, then open it for {tag}"
                if o.get("part_of"):       # the mobs drop a part of the item
                    what = f"{o.get('count') or ''} |cRXP_LOOT_{o['part_of']}|r".strip() + f" (with them you make {tag})"
                key_ = next((k_ for k_ in loot_sets if sorted(k_) == sorted(o["mobs"])), tuple(o["mobs"]))   # same mobs in another order: one sentence
                loot_sets.setdefault(key_, [])
                if what not in loot_sets[key_]: loot_sets[key_].append(what)
                if o.get("alt_objs"):
                    notes.append(f"{o['item']} can also be picked up: " + join_and([re.sub(r"^(A|An|The) ", "", n) for n in o["alt_objs"]]) + ".")
                if o.get("rate_note"): notes.append(f"{o['item']}: {o['rate_note']}, so the kill count is a guess.")
                elif o.get("rate") and o["rate"] < 20 and o.get("kills"):
                    notes.append(f"{o['item']} drops about {o['rate']:.0f}% of the time: {o['kills']} kills is the average, it can take more.")
            else:
                objs = [re.sub(r"^(A|An|The) ", "", n) for n in o["names"] if n and n != o["item"]][:2]
                lines.append((f"Open the |cRXP_PICK_{join_and(objs)}|r for " if objs else "Collect ") + tag)
                if o.get("alt_mobs"):
                    notes.append(f"{o['item']} also drops from " + join_and([P_(n) for n in o["alt_mobs"]]) +
                                 (" (elite)" if o.get("alt_elite") else "") + "; picking it up is quicker.")
        elif o["kind"] == "object" and re.search(r"\bsit (?:near|beside|by|next to|at)\b", o.get("qtext") or "", re.I):
            # "Sit near ... Basic Campfire": the objective is the /sit emote there, not a click
            nm_ = "|cRXP_PICK_" + re.sub(r"^(A|An|The) ", "", o["label"] or o["names"][0]) + "|r"
            if not any(ln_.startswith("Type /sit") for ln_ in lines):
                lines.append(f"Type /sit in chat beside the {nm_} and sit still for about a minute, until you get the Boosted Rest buff")
                notes.append("If sitting gives no quest credit, abandon the quest and pick it up again (RestedXP's free guides).")
        elif o["kind"] == "object": lines.append("Click the |cRXP_PICK_" + re.sub(r"^(A|An|The) ", "", o["label"] or o["names"][0]) + "|r")
        elif o["kind"] == "event": lines.append(f"{o['names'][0]} (at the marked spot)")
        elif o["kind"] == "blind":
            lines.append("|cRXP_WARN_Do this before handing in. The data has no map location for it, so there is no pin:|r")
            lines.append(clip(o["text"], 300))
    if nonum_:      # one sentence for every objective whose count the quest text does not give
        notes.append("The quest text gives no number for " + join_and(nonum_) + ": kill them until the quest tracker is done.")
    out = []
    kill = list(dict.fromkeys(kill))
    for o in flat:
        if o.get("hint"): lines.append("|cRXP_WARN_How:|r " + o["hint"])
    # named mobs of the step (one or two spawn points each) that stand within 15 yards of each other are one pull
    one_ = sorted({nid for o in flat for nid, _ in (o.get("src") or []) if NPC.get(nid) and 1 <= spawn_count(NPC[nid]) <= 2})
    pack_ = set()
    for a_ in one_:
        for b_ in one_:
            if a_ < b_ and any(yards0(p_, q_) <= 15 for p_ in [x for v_ in area_map(NPC[a_].get("7")).items() for x in [(pp[0], pp[1], int(v_[0])) for pp in v_[1] if len(pp) >= 2]]
                                for q_ in [x for v_ in area_map(NPC[b_].get("7")).items() for x in [(pp[0], pp[1], int(v_[0])) for pp in v_[1] if len(pp) >= 2]]):
                pack_ |= {a_, b_}
    if len(pack_) >= 2:
        nms_ = sorted({clean(NPC[n_].get("1")) for n_ in pack_})
        notes.append(join_and(nms_) + f" stand together: expect to fight them as one pull of {len(pack_)}.")
    for o in flat:
        if o.get("hint") and ABILITY_RE.search(o["hint"]):
            notes.append("This needs a spell of that school. A character without one cannot finish it: skip this step by hand; the hand-in shows only if the quest is complete.")
    # the kill objective's mobs are exactly the mobs of a loot sentence: that sentence says it all
    if kill and any(sorted(f"|cRXP_ENEMY_{P_(n)}|r" for n in mobs) == sorted(kill) for mobs in loot_sets): kill = []
    if kill: out.append("Kill " + join_and(kill))
    for mobs, items in loot_sets.items():
        more = max([o.get("more_mobs") or 0 for o in flat if o["kind"] == "item" and sorted(o["mobs"]) == sorted(mobs)] or [0])
        out.append("Kill " + join_and([f"|cRXP_ENEMY_{P_(n)}|r" for n in mobs]) + ". Loot " +
                   ("it" if len(mobs) == 1 and mobs[0] in UNIQUE_NAMES else "them") + " for " + join_and(items) +
                   (f" ({more} more kind{'s' if more != 1 else ''} of mob here drop{'s' if more == 1 else ''} it just as often)" if more else ""))
    gs_ = [t["guards"] for t in grp if t.get("guards")]
    if gs_:
        n_ = min(8, sum(g_[0] for g_ in gs_))
        el_g = _ELITE_NAME.get(gs_[0][1]) if _ELITE_NAME else None      # an elite guard is called one
        notes.append(f"Guarded: about {n_} more mob{'s' if n_ != 1 else ''} to fight on the way in ({gs_[0][1]}, " + ("elite, " if el_g else "") + f"level {gs_[0][2]})." +
                     (" Elites hit far harder than ordinary mobs: pull them one at a time or bring help." if el_g else ""))
    for t in grp:
        if (t.get("kills") or 0) >= 60 and not t.get("cond"):
            notes.append(f"A long farm: about {t['kills']} kills, {t.get('act_s', 0) / 60:.0f} minutes. The quest stays in the plan because it still beats grinding; skip it if you would rather not.")
    return list(dict.fromkeys(out + lines + [f"|cRXP_WARN_{x}|r" for x in notes]))

_END_NEEDED = set()       # (guide, part) whose optional elite steps close with the closing steps (label czgend<k>)
def elite_opt_lines(z, k, groups, gi, labels):
    """Extra header lines for a step of an optional elite quest. Its pick-up and its kill step are side steps that
    complete with the next counted step, so they can never block; its hand-in shows only when the quest is complete."""
    s = groups[gi][0]
    quests = z["quests"]; v = quests[s["q"]]
    if s["kind"] == "T": return [f"    .isQuestComplete {s['q']}"]
    gj = next((j for j in range(gi + 1, len(groups)) if not groups[j][0].get("cond") and groups[j][0]["kind"] not in "SB"
               and not (groups[j][0]["kind"] == "O" and groups[j][0]["o"].get("noobj"))
               and not quests.get(groups[j][0]["q"], {}).get("who")), None)          # a step every character sees
    out = []
    if gj is not None:
        labels.setdefault(gj, f"czgel{k}x{gj}"); out.append("    #completewith " + labels[gj])
    elif s["kind"] != "T":
        # nothing every character does follows: the step closes with the guide's closing steps
        _END_NEEDED.add((z["name"], k)); out.append(f"    #completewith czgend{k}")
    el = [x for o in v["objs"] for x in (o.get("subs") or [o]) if x.get("elite_opt")]
    if s["kind"] == "A":
        after, grow = {s["q"]}, True
        while grow:                                   # the quests this one opens
            grow = False
            for i, w in quests.items():
                pre = (w["q"].get("13") or []) + [abs(g) for g in (w["q"].get("12") or [])] + ([w["q"]["25"]] if w["q"].get("25") else [])
                if i not in after and any(p_ in after for p_ in pre): after.add(i); grow = True
        more = sum(XP.get(i, (0, 0))[1] for i in after if i != s["q"])
        what = join_and([f"about {x['kills'] or 1} kill{'s' if (x['kills'] or 1) != 1 else ''} of {P_((x.get('mobs') or [x['label']])[0])} (elite, level {round(x['moblvl'])})" for x in el]) if el else "an elite kill"
        out.append(f"    >>|cRXP_WARN_Optional, elite: {v['name']} needs {what}. Take it only if you can kill elites or have help. "
                   f"The plan does not count it" + (f"; it opens {len(after) - 1} more quest{'s' if len(after) != 2 else ''} worth {more:,} XP" if more else "") + ".|r")
    else:
        out.append("    >>|cRXP_WARN_Optional, elite: skip this if you cannot kill it. The step goes away by itself when you move on.|r")
    return out

FRAME_FIX = r"""
-- Display fix for the step list. The addon reuses the list's frames when another guide loads, and a frame
-- whose text was hidden by the previous guide (a hidden step) is never shown again, leaving a blank step.
do
    local _, addon = ...
    local RF = type(addon) == "table" and addon.RXPFrame
    local BF = RF and RF.BottomFrame
    if BF and type(BF.UpdateFrame) == "function" and not BF.czgTextFix then
        BF.czgTextFix = true
        local orig = BF.UpdateFrame
        BF.UpdateFrame = function(self, stepn, ...)
            local a, b = orig(self, stepn, ...)
            local pool = RF.ScrollChild and RF.ScrollChild.framePool
            if (self or not stepn) and type(pool) == "table" then
                local level = UnitLevel("player") or 0
                for _, f in ipairs(pool) do
                    local st = f.step
                    if f.text and st and not (st.hidewindow or st.hidetip or st.optional)
                        and (tonumber(st.level) or 0) <= level and not f.text:IsShown() then
                        f.text:Show()
                    end
                end
            end
            return a, b
        end
    end
end
"""

NEXT_GUIDE = {}
def OKNAME(n): return bool(n) and "," not in n and '"' not in n and not n.startswith("the ") and "DNT" not in n and "CREDIT" not in n.upper()
def OKTARGET(n): return OKNAME((n or "").replace('"', ""))      # .target takes quoted nicknames (free guides: .target Remy "Two Times")
def SUBGROUP(P):
    c = P.get("continent") or CONTINENT
    return f"{c} (to level 30)" if P["arrive"] <= 30 else f"{c} (level 31 and up)"

def step_notes(v, t, kind, noted):
    """Lines every step of a quest must carry (kind: A pickup, O objective, T hand-in): the note written for the quest
    in the config, its time limit, and what is not known about it. `noted` keeps the long texts to one printing."""
    out, i = [], v["id"]
    if kind == "O" and v.get("soft") == "pvp" and v.get("soft_why"):       # the kill step itself says it
        out.append(f"    >>|cRXP_WARN_PvP risk: {v['soft_why']}.|r")
    if i in NOTES: out.append(f"    >>|cRXP_WARN_{v['name']}: {NOTES[i]}|r" if kind != "O" else f"    >>|cRXP_WARN_{NOTES[i]}|r")
    else:
        # checked NPCs: an NPC who talks only under a condition has it printed on every step of the quest
        # (the talk step at the NPC itself prints it with the NPC's name line)
        here_ = t.get("g").id if kind in "AT" and t.get("g") is not None and t["g"].kind == "npc" else None
        # a hand-in at another NPC is past the pickup: only the condition of the NPC it is handed in to applies;
        # an objective step only carries it when the objective is that NPC (killing Bloodtooth Guards needs no word on Krolg)
        own_ = {s_[0] for o_ in ((t.get("o") or {}).get("subs") or [t.get("o") or {}]) for s_ in (o_.get("src") or [])} if kind == "O" else None
        for n_ in dict.fromkeys(g_.id for g_ in (v["ends"] if kind == "T" else v["starts"] + v["ends"]) if g_.kind == "npc" and g_.id in NPC_COND and g_.id in NPC_NOTES
                                and (own_ is None or g_.id in own_)):
            if n_ != here_: out.append(f"    >>|cRXP_WARN_{NPC_NOTES[n_]}|r")
    if kind == "A":
        g_ = t.get("g")
        if g_ is not None and g_.kind == "item" and len(getattr(g_, "mobs", [])) == 1 and not getattr(g_, "objs", []):
            one_ = [n for n in ((ITEM.get(g_.id) or {}).get("2") or []) if NPC.get(n) and clean(NPC[n].get("1")) == g_.mobs[0]]
            if one_ and all(spawn_count(NPC[n]) <= 1 for n in one_):
                out.append(f"    >>|cRXP_WARN_{g_.mobs[0]} has a single spawn point. If it is not there, it was killed a moment ago: wait, or skip this step by hand and come back.|r")
        if v.get("timed"):
            limit = f"{v['tmin']} minutes" if v.get("tmin") and v["tmin"] < 60 else f"{v['tmin'] // 60} hour{'s' if v['tmin'] >= 120 else ''}" + \
                    (f" {v['tmin'] % 60} minutes" if v["tmin"] % 60 else "") if v.get("tmin") else "a time limit (the data does not say how long)"
            tight = not v.get("tmin") or v["tmin"] <= 30
            out.append(f"    >>|cRXP_WARN_{v['name']} is timed: {limit} from the moment you accept." +
                       (" The next steps are this quest only: go straight through them, no detours, no breaks.|r" if tight else
                        " Do not leave the zone or log out before it is handed in.|r"))
        if v.get("uncertain"):
            o = v["objs"][0] if v["objs"] else {}
            if v.get("escort") and o.get("located") == "giver":
                out.append(f"    >>|cRXP_WARN_{v['name']} is an escort and starts the moment you accept: finish everything else here first.|r " + ESCORT_FAIL)
            elif v.get("unplaced") and ("u", i) not in noted:
                noted.add(("u", i))
                nos_ = [x.get("item") or x.get("label") for x in v["objs"] if x.get("unknown_src") and (x.get("item") or x.get("label"))]
                out.append(f"    >>|cRXP_WARN_{v['name']}: the data " + ("has no source for " + join_and(nos_) if nos_ else
                                                                        "does not list what this quest asks for" if o.get("noobj") else "does not say where its objective is found") +
                           (f". Quest text:|r {clip(o.get('text', ''), 300)}" if o.get("text") else ".|r"))
        elif v.get("escort") and v["objs"]:
            out.append(f"    >>|cRXP_WARN_{v['name']} is an escort and starts the moment you accept: finish everything else here first.|r " + ESCORT_FAIL)
        txt_ = clean(" ".join(x for x in (v["q"].get("8") or []) if x))
        if v["q"].get("11") and STAGED.search(txt_) and v["objs"] and not v.get("uncertain") and i not in NOTES and ("s", i) not in noted:
            noted.add(("s", i))
            out.append(f"    >>|cRXP_WARN_{v['name']} has several stages, and some may come before you leave here. Quest text:|r {clip(txt_, 360)}")
    return out

_FINAL = {}
def never_picked_up(z):
    """Quests this guide expects the character to bring along that, in the guides as finally built, no earlier guide
    picks up (the table used while building is the first pass's; a route can change after it), with every quest of
    this guide that hangs on them. Their steps are left out. Needs main's list of finished guides; without it, nothing."""
    built_ = globals().get("built")
    if not built_ or not INDEX_ON or z["name"] not in GUIDE_LEVEL: return set()
    if "takes" not in _FINAL:
        _FINAL["takes"] = collections.defaultdict(set)
        for z_, _s in built_:
            for part_ in z_["parts"]:
                for st in part_["steps"]:
                    if st["kind"] == "A": _FINAL["takes"][st["q"]].add(z_["name"])
    me, quests = guide_order(z["name"]), z["quests"]
    def brought(i):
        if any(guide_order(a) < me for a in sorted(_FINAL["takes"].get(i, ())) if a != z["name"]): return True
        return any(guide_order(b) < me and GUIDE_AREAS.get(b) and givers(quests[i]["q"], "2", GUIDE_AREAS[b])[0] for b in sorted(EXTERNAL))
    dead = {i for i, v in quests.items() if v["inbound"] and not v["city"] and not brought(i)}
    for _ in range(6):
        more = set()
        for i, v in quests.items():
            if i in dead: continue
            single_, group_ = [p_ for p_ in (v["q"].get("13") or []) if p_ in quests], [abs(g) for g in (v["q"].get("12") or []) if abs(g) in quests]
            if (single_ and len(single_) == len(v["q"].get("13") or []) and all(p_ in dead for p_ in single_)) or any(p_ in dead for p_ in group_): more.add(i)
        if not more: break
        dead |= more
    return dead

def char_extra(z, P):
    """XP that a race and class quest of this guide part pays the character who can take it: {quest: (combos,
    hand-in XP at the plan level, kill XP its steps pay at the plan level)}. These quests are not in the plan's numbers."""
    out = {}
    for t in P["steps"]:
        v = z["quests"].get(t["q"]) if t.get("q") else None
        if not v or not v.get("extra") or t["kind"] not in "OT": continue
        c_, h_, k_ = out.get(v["id"], (char_combos(v["id"]), 0, 0))
        out[v["id"]] = (c_, h_ + (t.get("dxp", 0) if t["kind"] == "T" else 0), k_ + (t.get("dxp", 0) if t["kind"] == "O" else 0))
    return {i: x for i, x in out.items() if any(t["kind"] == "T" and t["q"] == i for t in P["steps"])}

def char_lines(z, P, k):
    """Lines for the guide's first step: who the numbers are for, what each race and class gets on top (each line
    shown only to that character), and the class quests that start here but leave the zone."""
    out, name = [], z["name"]
    if GUIDE_RACE.get(name):
        out.append(f"    >>|cRXP_WARN_This guide is planned for a {char_words(GUIDE_RACE[name])} character of any class: its numbers "
                   "count the quests every such character gets.|r")
    ex = char_extra(z, P)
    per = {}
    for c in sorted(VALID_COMBOS, key=lambda x: (RACE_NAMES[x[0]], CLASS_NAMES[x[1]])):
        mine = [i for i, (cs, _, _) in sorted(ex.items()) if c in cs]
        if mine: per.setdefault((len(mine), sum(ex[i][1] + ex[i][2] for i in mine)), []).append(c)
    for (n_, x_), cs in sorted(per.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        tag = char_tag(frozenset(cs))
        if not tag: continue
        out.append(f"    >>|cRXP_WARN_For your race and class: {n_} more quest{'s' if n_ != 1 else ''} here, about {x_:,} XP on top of "
                   f"the numbers above (shown only to you).|r << {tag}")
    if k == 1:
        by = collections.defaultdict(list)
        for tag, i, nm, where in z.get("class_away", ()):
            if tag: by[tag].append(nm + (f" ({where})" if where else ""))
        for tag in sorted(by):
            out.append(f"    >>|cRXP_WARN_Quests for your class or race that start in {name} but are not in this guide (they lead "
                       f"out of the zone, or pay less than grinding): {'; '.join(list(dict.fromkeys(by[tag]))[:6])}.|r << {tag}")
    return out

_NPC_BY_NAME = {}
_BAND_SAID = [re.compile(p_, re.I) for p_ in (r"The mobs here are level \d+", r"These mobs are \d+ levels? above the plan level",
                                               r"\b\d+ levels? above (?:you|your level|the plan)", r"\((?:rare )?elite, level \d+\)|\blevel \d+ (?:rare )?elite\b",
                                               r"is for level \d+\. The plan has you at level \d+")]
def band_lines(L, z, P):
    """Every step with '.mob' lines whose mobs are more than 2 levels above the plan's
    level there says so, side steps ("on the way", optional, follow) and steps of quests with no objective data
    included. Mob levels: the database's level range of the NPCs of that name (those with a spawn in the zone when
    there are any). Plan level: a step with a counted objective takes the plan's level for it; a side step (it is
    shown earlier than its work) and any other step take the level the guide's text implies at that point: the
    arrival level plus the counted XP stated on the steps before (XP of race- or class-filtered steps is left
    out, which can only make the statement appear more often)."""
    if not _NPC_BY_NAME:
        for nid_ in sorted(NPC):
            nm_ = clean(NPC[nid_].get("1"))
            if nm_: _NPC_BY_NAME.setdefault(nm_, []).append(nid_)
    key_lv = {}
    for st in P["steps"]:
        if st["kind"] == "O" and st.get("q") and st.get("o"):
            for ix in (st["o"].get("idxs") or [st["o"]["idx"]]): key_lv.setdefault((st["q"], ix), st["level"])
    m2a_ = {AREA2MAP[a_]: a_ for a_ in sorted(z["zone"]) if a_ in AREA2MAP}
    def rng(nm, gp=()):
        ids = _NPC_BY_NAME.get(nm) or []
        here = [i for i in ids if spawns_in(NPC[i], "7", z["zone"])]
        # of those, the ones whose spawns come nearest the step's pins (within 150 yd of the nearest): a Forever namesake elsewhere
        # in the zone (Redridge Brute 37-38, Red Whelp 60) does not set the level line
        d_ = {i: min([yards0(sp_, g_) for g_ in gp for sp_ in spawns_in(NPC[i], "7", {g_[2]})] or [1e9]) for i in here} if gp else {}
        near_ = [i for i in here if d_ and d_[i] < 1e9 and d_[i] <= min(d_.values()) + 150.0]
        here = near_ or here
        lv = [((NPC[i].get("4") or NPC[i].get("5") or 0), (NPC[i].get("5") or NPC[i].get("4") or 0)) for i in (here or ids)]
        lv = [(a, b) for a, b in lv if a > 0 and b <= 63]
        return (min(a for a, _ in lv), max(b for _, b in lv)) if lv else None
    starts = [n_ for n_, ln in enumerate(L) if ln.startswith("step")] + [len(L)]
    lvl, into, out, added = P["arrive"], 0, L[:starts[0]], 0
    last_gp = []
    floor_ = 0          # the level of the last 'reach level' step shown to everyone: the player is at least that

    for a_, b_ in zip(starts, starts[1:]):
        blk = L[a_:b_]
        mobs = [ln.strip()[5:].strip() for ln in blk if ln.startswith("    .mob ")]
        if mobs and not any(r_.search(ln) for ln in blk for r_ in _BAND_SAID):
            sticky = any(ln.startswith("    #completewith") for ln in blk)
            ck = [(int(m_.group(1)), int(m_.group(2))) for ln in blk for m_ in [re.match(r"    \.complete -?(\d+),(\d+)", ln)] if m_]
            kl = next((key_lv[c_] for c_ in ck if c_ in key_lv), None)
            here = min(lvl, kl) if (kl is not None and not sticky) else lvl
            gp_ = [(float(m_.group(2)), float(m_.group(3)), m2a_[int(m_.group(1))]) for ln in blk
                   for m_ in [re.match(r"    \.goto (\d+),([\d.]+),([\d.]+)", ln)] if m_ and int(m_.group(1)) in m2a_]
            rs = [r_ for r_ in (rng(m_, gp_ or last_gp) for m_ in mobs) if r_]      # (a level step has no pin: the one before it)
            if rs:
                lo, hi = min(r_[0] for r_ in rs), max(r_[1] for r_ in rs)
                if hi > here + 2:
                    here = max(here, min(floor_, hi - 1))      # not 'the plan's level 3' just after '.xp 4'
                    at = next((n_ for n_, ln in enumerate(blk) if re.match(r"    \.(complete|mob) ", ln) or ln.startswith("    +")), len(blk))
                    blk = blk[:at] + [f"    >>|cRXP_WARN_The mobs here are level {lo}-{hi}: up to {hi - here} levels above the plan's level {here} "
                                      f"at this step. Pull one at a time.|r"] + blk[at:]
                    added += 1
        out += blk
        if not (blk and "<<" in blk[0]):       # a race- or class-only step does not lend its pins to the next step
            last_gp = [(float(m_.group(2)), float(m_.group(3)), m2a_[int(m_.group(1))]) for ln in blk
                       for m_ in [re.match(r"    \.goto (\d+),([\d.]+),([\d.]+)", ln)] if m_ and int(m_.group(1)) in m2a_] or last_gp
        if blk and "<<" not in blk[0] and "    #czgnote level" in blk and not any(ln.startswith("    #completewith") for ln in blk):
            m_ = next((re.match(r"    \.xp (\d+) ", ln) for ln in blk if re.match(r"    \.xp (\d+) ", ln)), None)
            if m_: floor_ = max(floor_, int(m_.group(1)))
        if not (blk and "<<" in blk[0]):
            gained = 0
            for ln in blk:
                if "not counted in the plan" in ln: continue
                if re.match(r"    \.turnin ", ln):
                    m_ = re.search(r"\(\+([\d,]+) XP", ln)
                    if m_ and "extra" not in ln: gained += int(m_.group(1).replace(",", ""))
                for m_ in re.finditer(r"[Aa]bout ([\d,]+) kills?, \+([\d,]+) XP", ln):
                    gained += int(m_.group(2).replace(",", ""))
            into += gained
            while lvl < 60 and into >= XP_TO_NEXT[lvl]: into -= XP_TO_NEXT[lvl]; lvl += 1
    P.setdefault("band_lines_added", added)
    return out

# what to do when an escort fails (the game's own rule: the quest fails when the escorted NPC dies)
ESCORT_FAIL = ("If the one you escort dies, the quest fails: abandon it in your quest log, accept it again where you got it "
               "once the NPC is back, or skip it.")

def USE_LINE(g):
    """The item button for a condition NPC's own condition (Krolg's steps are ordinary waiting steps because
    the step supplies the condition: use Dartol's Rod beside him, then talk)."""
    iid = NPC_USE[g.id]; nm = clean((ITEM.get(iid) or {}).get("1")) or f"item {iid}"
    return f"    .use {iid} >>|cRXP_WARN_Use|r {{icon:{iid}}}[|cRXP_LOOT_{nm}|r] |cRXP_WARN_beside {g.name} first, then talk to him|r"

def stack_needs(z, P):
    """For each objective step that collects a stackable item (STACK_ITEMS) while another ordinary quest in
    the log wants it too: {id(step): [(item id, item name, total, other quest names)]}. The total is what the bags must
    hold: this quest's count plus the counts of the other quests whose work for the item is done and not yet handed in
    (each hand-in takes its own copies). Optional quests are left out: they keep the one-quest-at-a-time rule."""
    quests, out, held = z["quests"], {}, {}
    for P_ in z["parts"]:
        for t in P_["steps"]:
            if t["kind"] == "T": held = {k_: v_ for k_, v_ in held.items() if k_[0] != t["q"]}
            elif t["kind"] == "O" and not t.get("cond"):
                xs = [(x["eid"], x.get("item") or x.get("label"), x.get("count") or 1) for x in (t["o"].get("subs") or [t["o"]])
                      if x.get("kind") == "item" and x.get("eid") in STACK_ITEMS]
                for e_, nm_, c_ in xs: held[(t["q"], e_)] = (c_, nm_)
                need = []
                for e_, nm_, c_ in xs:
                    oth = sorted((q_, v_[0]) for (q_, x_), v_ in held.items() if x_ == e_ and q_ != t["q"])
                    if oth: need.append((e_, nm_, c_ + sum(c2 for _, c2 in oth), [quests[q_]["name"] for q_, _ in sorted(oth + [(t["q"], c_)])]))
                if need: out[id(t)] = need
        if P_ is P or P_.get("title") == P.get("title"): break
    return out

def part_errands(z, P, k):
    """The city errands at the end of part k (1-based) of a built zone: quests it carries away that end in Stormwind or
    Ironforge on the way to the next guide. A quest picked up in an earlier part leaves the zone with that part."""
    parts = z["parts"]
    acc_here_ = {t["q"] for t in P["steps"] if t["kind"] == "A"}
    return sorted((v for v in z["carried"] if v.get("city_end") and not v["ends"] and v["city_end"][1].pts[0][2] in AREA2MAP
                   and (v["id"] in acc_here_ or (k == len(parts) and not any(v["id"] in {t["q"] for t in P_["steps"] if t["kind"] == "A"} for P_ in parts)))),
                  key=lambda v: (v["city_end"][0], v["city_end"][1].name, v["id"]))
def errand_way(zname, k, town, next_title):
    """How a city errand at the end of a guide part is labelled: with the minutes its town adds to the way to the next
    guide (the travel model, the walk in the city included), else the flight-time estimate of city_way()."""
    x_ = (ERRAND_TRIP.get((zname, k)) or {}).get(town)
    if x_ is None: return city_way(town, zname, next_title)
    if x_ <= 60: return f"On the way to the next guide, in {town}:"
    return f"Side trip to {town}: {mins_text(x_)} more than going straight on to the next guide, the walk in the city included:"
def lead_ins(z, P):
    """Lead-ins of a guide part: quests handed in here that no earlier guide picks up but a city offers.
    -> ({city: [names with giver and what they need]}, [ids that can be taken with nothing done before], {id: giver point})"""
    quests = z["quests"]
    city, lead_ids, at = collections.defaultdict(list), [], {}
    for i in sorted(set(P["turned"])):
        qq_ = quests[i]["q"]
        if not (quests[i]["inbound"] and quests[i]["city"]): continue
        if any(guide_order(b) < guide_order(z["name"]) for b in sorted(GUIDE_TAKES.get(i, ())) if b != z["name"]): continue
        g_all_ = [g_ for c in sorted(CITIES) if CITIES[c] == quests[i]["city"] for g_ in givers(qq_, "2", {c})[0]]
        who_ = g_all_[0].name if g_all_ else ""
        pre_ = [clean((Q.get(p_) or {}).get("1")) for p_ in (qq_.get("13") or [])[:1] + [abs(g_) for g_ in (qq_.get("12") or [])]]
        pre_ = [n_ for n_ in dict.fromkeys(pre_) if n_ and n_ != quests[i]["name"]]
        city[quests[i]["city"]].append(quests[i]["name"] + (f" (from {who_}" if who_ else " (") +
                                       (("; needs " + join_and(pre_[:2]) + " first") if pre_ else "") + ")")
        if not pre_ and not qq_.get("25"):
            lead_ids.append(i)
            if g_all_ and g_all_[0].pts: at[i] = tuple(g_all_[0].pts[0][:3])
    return city, lead_ids, at
def trainer_lines(name, pt, extra, where, via=""):
    """The lines of a class training side step: where the trainer stands, what the stop costs, and what is not checked."""
    town_ = CITIES.get(pt[2])
    unsure_ = "" if town_ else " A trainer outside a capital is taken to teach every rank, as in Classic (not checked on Forever)."
    cost_ = (f"{via}; " if via else "") + ("on the way" if extra <= 60 else f"{mins_text(extra)} {where}")
    return [f"    .goto {AREA2MAP[pt[2]]},{pt[0]:.1f},{pt[1]:.1f}",
            f"    >>|cRXP_WARN_Class training:|r train your new spells with |cRXP_FRIENDLY_{name}|r" + (f" in {town_}" if town_ else "") +
            f" |cRXP_WARN_({cost_}). Training stops come every few levels, never more than {TRAIN_BEHIND} apart; train more often if you like.{unsure_}|r",
            f"    .trainer >>Train your class spells"] + ([f"    .target {name}"] if OKTARGET(name) else [])
VENDOR_GAP_MIN = 60        # a stretch of a guide this many minutes long with no vendor gets a "sell here" note before it
_VEND = {}
def _vendors(area):
    """Alliance vendors (and whether each repairs) with a spawn in this area: [(x, y, name, repairs)]."""
    if area not in _VEND:
        _VEND[area] = [(p_[0], p_[1], clean(n_.get("1")), bool((n_.get("15") or 0) & 16384)) for n_ in NPC.values()
                       if n_.get("13") in FRIENDLY and (n_.get("15") or 0) & (4 | 16384)
                       for p_ in (area_map(n_.get("7")).get(str(area)) or []) if len(p_) >= 2 and p_[0] is not None]
    return _VEND[area]
def vendor_notes(P):
    """{id(step): (vendor name, its point, minutes, repairs)}: a stop within 60 yards of a vendor after which the part runs
    VENDOR_GAP_MIN minutes or more (travel and work of the planned steps) before it passes another one."""
    passes, t = [], 0.0
    for st in P["steps"]:
        if st.get("cond"): continue
        t += st.get("travel_s", 0) + st.get("act_s", 0)
        if not st.get("p") or st["kind"] in "SB": continue
        near_ = [(yards0(st["p"], (x_, y_, st["p"][2])), nm_, (x_, y_, st["p"][2]), r_) for x_, y_, nm_, r_ in _vendors(st["p"][2])]
        near_ = [x_ for x_ in near_ if x_[0] <= 60]
        if near_: passes.append((t, st, min(near_, key=lambda x_: (not x_[3], x_[0]))))
    out = {}
    for j, (t0, st, v) in enumerate(passes):
        t1 = passes[j + 1][0] if j + 1 < len(passes) else t
        if t1 - t0 >= VENDOR_GAP_MIN * 60 and v[1] and AREA2MAP.get(v[2][2]):
            out[id(st)] = (v[1], v[2], int((t1 - t0) // 60), v[3])
    return out
def emit_part(z, P, k, suggestions):
    quests, parts = z["quests"], z["parts"]
    _END_NEEDED.discard((z["name"], k))           # set again below if an optional elite step needs the closing label
    if k == 1: note_guide(z["name"], z)          # guide_index.json describes the guides as written
    stack_needs_ = stack_needs(z, P)
    gone_ = never_picked_up(z)
    if gone_: P = dict(P, steps=[t for t in P["steps"] if t["q"] not in gone_], turned=[i for i in P["turned"] if i not in gone_],
                       optional=[i for i in P["optional"] if i not in gone_])
    L = ["RXPGuides.RegisterGuide(WithIcons([[", "#forever", "#version 3", f"<< {FACTION}", f"#name {P['title']}",
         "#group Zero Dollar XP Zone Guides (A)", "#subgroup " + SUBGROUP(P)]
    if NEXT_GUIDE.get(P["title"]): L.append(f"#next {NEXT_GUIDE[P['title']]}")      # the chain of guides, both continents
    elif k < len(parts): L.append(f"#next {parts[k]['title']}")
    L.append("")
    total = P["xp"] + P["kill_xp"] + P["grind_xp"]
    grind = f", plus {P['grind_kills']:,} grind kills = {P['grind_xp']:,} XP" if P["grind_kills"] else ""
    _opt = [i for i in P["optional"] if not quests[i].get("extra")]        # race and class quests are named in their own line
    opt = f" {len(_opt)} more hand-ins are optional, unconfirmed or cannot be followed by the guide: they appear only if you have the quest or its lead-in, and are not counted." if _opt else ""
    if P.get("opt_kills"): opt += f" Optional steps hold about {P['opt_kills']:,} more kills, also not counted."
    if P.get("cond_travel_secs", 0) >= 90:
        opt += f" Doing the optional steps adds about {round(P['cond_travel_secs'] / 60)} min of walking, not in the hours above."
    summary = (f">>|cRXP_WARN_{z['name']}: arrive at level {P['arrive']}, leave at about level {P['end']} ({P.get('pct', 0) * 100:.0f}% into it). "
               f"Quests here are level {P['qlo']}-{P['qhi']}. {len(P['home'])} quests = {P['xp']:,} XP, about {P['kills']:,} quest kills = "
               f"{P['kill_xp']:,} XP{grind}. Total about {total:,} XP in roughly {P['secs'] / 3600:.1f} hours.{opt}|r")
    has_hs = any(t["kind"] == "S" for t in P["steps"])
    # Lead-ins: quests handed in here that no earlier guide picks up but a city offers. Named with the NPC and what they
    # need, on the first step and (part 1) in an optional step shown before the trip.
    city, lead_ids, _ = lead_ins(z, P)
    # part 1 of a chain guide: only the cities whose lead-ins pay for the trip (the minutes it adds to the way in)
    lt_ = LEAD_TRIP.get(z["name"]) if k == 1 else None
    if lt_ is not None:
        for c in [c for c in city if c not in lt_]: del city[c]
        lead_ids = [i for i in lead_ids if quests[i]["city"] in lt_]
    def _lead_cost(c):
        if lt_ is None or c not in lt_: return ""
        x_, from_ = lt_[c]
        return (" (on the way" if x_ <= 60 else f" ({mins_text(x_)} more than going straight there") + (f" from {join_and(from_)})" if from_ else ")")
    city_lines = [f"    >>|cRXP_WARN_Optional lead-ins to pick up in {c} before you come{_lead_cost(c)}: {'; '.join(n[:6])}|r" for c, n in sorted(city.items())]
    lead_step = k == 1 and bool(city_lines and lead_ids)
    groups, i, S = [], 0, list(P["steps"])
    # A pickup step "Kill X until one drops <item that starts the quest>" also kills X for a quest already
    # in the log that must kill that one NPC (Felwood: Xavaric for Further Corruption and for the Flute of Xavaric). The
    # kill objective is written on the pickup step and not again later, so the NPC is killed once.
    credit_ = collections.defaultdict(list)
    for n_, t in enumerate(list(S)):
        if t not in S or t["kind"] != "A" or t.get("g") is None or t["g"].kind != "item" or t["g"].rare or not t["g"].droppers: continue
        if quests[t["q"]]["gated"] or t.get("cond"): continue
        pos_t = S.index(t)
        open_ = set()
        for x in S[:pos_t]:
            if x["kind"] == "A": open_.add(x["q"])
            elif x["kind"] in "TE": open_.discard(x["q"])
        for x in list(S[pos_t + 1:]):
            if x["kind"] != "O" or x["q"] not in open_ or x["q"] == t["q"] or x["o"]["kind"] != "creature" or x["o"].get("count") != 1: continue
            ks_ = kill_src(x["o"])
            if not ks_ or not ks_ <= t["g"].droppers or quests[x["q"]]["gated"] or x.get("cond"): continue
            if quests[t["q"]]["who"] and quests[t["q"]]["who"] != quests[x["q"]]["who"]: continue
            credit_[id(t)].append(x); S.remove(x)
    # a hearth after the part's last step (back to the hub, to leave from its flight master) is written after every
    # other step of the part, including the hand-ins and side steps that the passes below put at the end
    end_hs = [t for t in S if t["kind"] == "S" and t.get("last")]
    S = [t for t in S if not (t["kind"] == "S" and t.get("last"))]
    def end_hs_lines(t):
        if t.get("kept_area"):                 # the stone kept on the other continent: this hearth crosses the sea
            return ["step", f"    .hs >>Hearth to {t['hub']}: your hearthstone is still set there from {t['kept_from']}, on the continent of the "
                            f"next guide (saves about {max(1, round(t['saved'] / 60))} min of travel)",
                    f"    >>|cRXP_WARN_Not checked on Forever yet: this step should only show while your hearthstone is set to {t['hub']}. "
                    f"If it shows although it is set elsewhere, skip it and travel on as the closing step says.|r",
                    f"    .bindlocation {t['kept_area']},1", "    .cooldown item,6948,>0,1"]
        return ["step", f"    .hs >>Hearth to {t['hub']} and leave from the flight master there (saves about {max(1, round(t['saved'] / 60))} min of running)"] + \
               ([f"    .bindlocation {t['skip_area']}"] if t.get("skip_area") else []) + ["    .cooldown item,6948,>0,1"]
    END_HS = [ln for t in end_hs for ln in end_hs_lines(t)]
    def GATED(t): return bool(t.get("q")) and bool(quests[t["q"]]["gated"] or t.get("cond"))     # quest-level or step-level (later parts)
    def WHO(t): return quests[t["q"]]["who"] if t.get("q") and t["q"] in quests else ""    # the step filter of its quest
    def NOTE(t): return t["kind"] == "O" and t["o"]["kind"] == "blind" and not t["o"].get("located")   # the side note for work with no place
    # a counted hand-in whose work the data does not list: its step shows only once the quest is complete
    # (.isQuestComplete), so it stands alone and no other hand-in or pickup at that NPC waits on it
    def UNC_T(t): return t["kind"] == "T" and bool(quests[t["q"]].get("uncertain"))
    while i < len(S):       # at one NPC, what every character does comes first; what the game may refuse follows
        j = i + 1
        if S[i]["kind"] in "AT":
            while j < len(S) and S[j]["kind"] in "AT" and S[j]["g"].id == S[i]["g"].id and S[j]["g"].kind == S[i]["g"].kind: j += 1
            S[i:j] = [t for t in S[i:j] if not GATED(t)] + [t for t in S[i:j] if GATED(t)]
            run_ = S[i:j]               # but a breadcrumb's hand-in stays in front of the quest it leads to
            for t in [t for t in run_ if t["kind"] == "T"]:
                a_ = next((x for x in run_ if x["kind"] == "A" and (t["q"] in (quests[x["q"]]["q"].get("28") or []) or
                                                                     t["q"] in (quests[x["q"]]["q"].get("13") or []) + [abs(g_) for g_ in (quests[x["q"]]["q"].get("12") or [])])), None)   # or needs it handed in
                if a_ is not None and run_.index(t) > run_.index(a_): run_.remove(t); run_.insert(run_.index(a_), t)
            S[i:j] = run_
        i = j
    i = 0
    while i < len(S):
        s = S[i]; grp = [s]; j = i + 1
        if s["kind"] in "AT":
            while j < len(S) and S[j]["kind"] in "AT" and S[j]["g"].id == s["g"].id and S[j]["g"].kind == s["g"].kind \
                    and not GATED(S[j]) and not GATED(s) and WHO(S[j]) == WHO(s) \
                    and not UNC_T(S[j]) and not UNC_T(s):       # one filter per step; a hand-in that waits for "complete" alone
                grp.append(S[j]); j += 1
        elif s["kind"] == "O":
            while j < len(S) and S[j]["kind"] == "O" and dist(S[j]["p"], s["p"]) < 4.5 and len(grp) < 5 \
                    and s["o"]["kind"] != "blind" and S[j]["o"]["kind"] != "blind" \
                    and S[j]["cond"] == s["cond"] and (not s["cond"] or S[j]["q"] == s["q"]) and WHO(S[j]) == WHO(s):
                grp.append(S[j]); j += 1
        groups.append(grp); i = j
    groups = [g_ for g_ in groups if not (g_[0]["kind"] == "H" and not has_hs)]     # a bind nobody hearths back to is a wasted stop
    shown, prev_p = False, None
    _pin_prev = None          # the last pin written
    warned, staged_done = set(), set()
    warned_g = set()          # names already warned about on a gated step
    # Auction house option, as in RestedXP's own guides: an optional first step listing goods worth buying beforehand.
    # A quest is listed only if nothing but the goods stands between the player and its pick-up; goods sold by a
    # vendor outside the zone get their own step (it is not hidden in solo-self-found mode).
    buy_now, buy_vend, agg = [], [], {}
    for t in sorted((t for t in S if t["kind"] == "A"), key=lambda t: t["q"]):
        v = quests[t["q"]]
        if not v["ah_items"] or any(gk != "I" for gk, _ in t["gate"]): continue
        for iid, nm, cnt in v["ah_items"]:
            (buy_vend if iid in BUY_FROM else buy_now).append((iid, nm, cnt, t["q"], v["name"], XP.get(t["q"], (0, 0))[1]))
    for t in S:
        if t["kind"] != "O" or t.get("cond"): continue
        for x in (t["o"].get("subs") or [t["o"]]):
            # "saves N kills" is what the plan loses without this objective: kills another objective needs anyway do not count
            if x.get("tradeable") and x.get("kills"):
                e_ = agg.setdefault(x["tradeable"], [x["item"] or x["label"], 0, t["q"], [], 0])
                e_[1] += x["count"]; e_[4] += max(0, x.get("ah_saved") or 0)
                if quests[t["q"]]["name"] not in e_[3]: e_[3].append(quests[t["q"]]["name"])
    buy_skip = sorted(((iid, e_[0], e_[1], e_[2], join_and(e_[3]), e_[4]) for iid, e_ in agg.items() if e_[4] >= 8), key=lambda r: (-r[5], r[0]))[:6]
    ah_emitted = False
    if k == 1 and P["arrive"] >= 10 and (buy_now or buy_skip):
        ah_emitted = True
        L += ["step", "    #ah", "    #optional", "    #completewith czgah" + str(k),
              f"    >>{TALK_ICON}|cRXP_WARN_Auction house (optional), before you travel to {z['name']}:|r"]
        if buy_now:
            L.append("    >>|cRXP_WARN_Buy these for instant hand-ins. Their quests only show in the guide if you carry the items:|r")
            for iid, nm, cnt, i, qn, xp in buy_now:
                L.append(f"    >>{cnt}x {{icon:{iid}}}[|cRXP_LOOT_{nm}|r] for {qn}" + (f" (+{xp:,} XP)" if xp else ""))
        if buy_skip:
            L.append("    >>|cRXP_WARN_" + ("Or buy" if buy_now else "Buy") + " these to skip the farming (you lose the kill XP):|r")
            for iid, nm, cnt, i, qn, kills in buy_skip:
                L.append(f"    >>{cnt}x {{icon:{iid}}}[|cRXP_LOOT_{nm}|r] for {qn}, saves about {kills} kills")
        L.append("    *|cRXP_WARN_Skip this step if you do not want to buy any|r")
        for iid, nm, cnt, i, qn, _ in buy_now + buy_skip:
            L.append(f"    .collect {iid},{cnt},{i} --{nm} ({cnt})")
    if k == 1 and buy_vend:
        ah_emitted = True
        L += ["step", "    #optional", "    #completewith czgah" + str(k),
              f"    >>|cRXP_WARN_Vendor goods to bring to {z['name']} (optional). They are sold only outside the zone; their quests only show in the guide if you carry them:|r"]
        for iid, nm, cnt, i, qn, xp in buy_vend:
            L.append(f"    >>{cnt}x {{icon:{iid}}}[|cRXP_LOOT_{nm}|r] from " + " or ".join(f"|cRXP_FRIENDLY_{w_}|r" for w_ in BUY_FROM[iid]) + f", for {qn}" + (f" (+{xp:,} XP)" if xp else ""))
        L.append("    *|cRXP_WARN_Skip this step if you do not want to buy them|r")
        for iid, nm, cnt, i, qn, _ in buy_vend:
            L.append(f"    .collect {iid},{cnt},{i} --{nm} ({cnt})")
    labels, hs_target = {}, {}
    # ---- steps that cannot stop the guide -------------------------------------------------------------------
    # A "try" step is a pickup the game may refuse, or a hand-in to an NPC not marked friendly. It is written as a
    # side step (#completewith): it stays on screen while the player goes on and closes by itself when the next
    # ordinary step is done. Steps that need the quest are gated (.isOnQuest / .isQuestTurnedIn, checked once when
    # the step comes up), so between a try step and the first step gated on it there must be an ordinary step:
    # if the route has none, a short "go on to the next spot" arrival step is put there, or, when that spot is
    # too close to tell arriving from standing still, the gated step becomes a side step as well.
    def ORD(grp):               # a step every character does and that cannot complete by itself
        t = grp[0]
        if WHO(t): return False     # shown only to some races or classes: not a step every character does
        if t["kind"] in "HF": return True
        if t["kind"] not in "ATO" or (t["kind"] == "O" and t["o"]["kind"] == "blind"): return False
        return any(not GATED(x) for x in grp) and not TRY(grp)
    def TRY(grp):
        t = grp[0]
        if t["kind"] == "A" and quests[t["q"]].get("elite_opt") and t["g"].kind != "item": return True      # an optional elite quest: a pickup nobody has to take
        if t["kind"] == "A" and quests[t["q"]]["soft"] == "group" and (quests[t["q"]]["q"].get("23") or 0) & 64 and t["g"].kind != "item":
            return True             # a group quest the database marks as a raid quest (The Battle of Darrowshire): never holds a solo player back
        if t["kind"] == "A": return quests[t["q"]]["soft_pick"] and quests[t["q"]]["soft"] != "group" and t["g"].kind != "item"
        return t["kind"] in "TE" and t["g"].trust != "ok"       # (E: the extra hand-in of an uncertain quest)
    def NEEDS(grp):             # quests whose state decides whether this group shows
        t, out = grp[0], set()
        for gk_, gv_ in (t["gate"] if t["kind"] == "A" else []):
            out.update(gv_ if gk_ == "T" else [gv_] if gk_ == "O" else [])
        if t["kind"] in "OTE": out.update(x["q"] for x in grp if GATED(x))
        return out
    def OWN(grp):               # this group's own conditions: [(guide line, quest ids it reads)]
        t, out = grp[0], []
        if t["kind"] in "OTE" and all(GATED(x) for x in grp):
            ids = list(dict.fromkeys(x["q"] for x in grp))
            out.append(("    .isOnQuest " + ",".join(str(q_) for q_ in ids), frozenset(ids)))
        for gk_, gv_ in (t["gate"] if t["kind"] == "A" else []):
            out.append(("    .isQuestTurnedIn " + ",".join(str(q_) for q_ in gv_), frozenset(gv_)) if gk_ == "T" else
                       (f"    .itemcount {gv_[0]},{gv_[1]}", frozenset()) if gk_ == "I" else (f"    .isOnQuest {gv_}", frozenset([gv_])))
        return out
    # One pass over the groups, in route order. `pend` holds the quests an open side step may still give or hand in,
    # each with the conditions under which that side step shows (a step that follows it shows under the same ones).
    info, ng, queue, held = {}, [], list(groups), []
    open_, pend, held_q = [], {}, set()
    again = set()               # copies of objective groups that were written as "follow" side steps
    again_kept = []
    def CLOSE(which, by):
        for o_ in which:
            info[id(o_)]["close"] = by; open_.remove(o_)
        for q_ in [q_ for q_, (src_, _) in pend.items() if src_ not in open_]: del pend[q_]
    last_ = False
    tick_ids = set()            # groups that a tick step releases (see below)
    def _here(a_, b_, yd): return a_["kind"] not in "SBG" and b_["kind"] not in "SBG" and a_["p"][2] == b_["p"][2] and yards0(a_["p"], b_["p"]) < yd
    while queue or held:
        if not queue: queue, held, held_q, last_ = held, [], set(), True     # nothing ordinary followed: optional steps go last
        # The route is about to leave the place where held steps belong (the work and hand-ins of an
        # optional pickup) and no ordinary step comes before: a tick step here closes the open side steps and the held
        # steps follow at once, instead of after the next ordinary step far away (Felfire Burn: 4,500 yards back).
        # With no side step open any more (an arrival step closed them), the held steps simply come back: nothing they
        # wait for is still on screen.
        if held and queue and ng and not last_ and not _here(ng[-1][0], queue[0][0], 400) \
                and queue[0][0]["kind"] not in "SBG" and any(_here(h_[0], ng[-1][0], 400) for h_ in held):
            if open_: tick_ids.add(id(held[0]))
            queue[0:0] = held; held, held_q = [], set()
        grp = queue.pop(0); t = grp[0]
        d = info[id(grp)] = dict(side=False, close=None, bridge=None, lines=OWN(grp), noq=set(pend))
        if id(grp) in tick_ids:
            d["tick"] = True; CLOSE(list(open_), ("b", grp)); d["noq"] = set(pend)
        if NOTE(t) and t["q"] in held_q: held.append(grp); continue   # the note stays with its quest
        if t["kind"] in "SBG" or NOTE(t): ng.append(grp); continue
        if NEEDS(grp) & held_q: held.append(grp); held_q.update(x["q"] for x in grp); continue
        nd = NEEDS(grp) & set(pend)
        if nd and id(grp) in again:           # its side steps are still open (nothing ordinary came in between): no second copy
            del info[id(grp)]; again_kept.append(grp); continue      # (kept alive: the pass keys its tables by id())
        root = [ln for q_ in sorted(nd) for ln in pend[q_][1]]
        far = not last_ and all(yards0(o_[0]["p"], t["p"]) >= 150 for o_ in open_) and \
              (not ng or yards0(ng[-1][0]["p"], t["p"]) >= 150 or ng[-1] in open_)
        blind_t = t["kind"] in "TE" and any(o_["kind"] == "blind" for o_ in quests[t["q"]]["objs"])
        if nd and not ORD(grp) and not last_ and ((far and t.get("cond") and not root) or blind_t):
            # an optional quest anyone may try: what follows it waits until an ordinary step has been done in between.
            # So does the hand-in of a quest whose work has no map data: as a side step it would close before the work is done
            held.append(grp); held_q.update(x["q"] for x in grp); continue
        if nd and not ORD(grp) and far:
            d["bridge"] = list(dict.fromkeys(root))          # an arrival step in front of this group, under the same conditions
            # it closes the side steps that show whenever it shows ("on quest q" implies "on or done with q")
            def shows(o_): return all(any(a_ == b_ or (a_[1] == b_[1] and ".questcount 1," in b_[0]) for a_ in info[id(o_)]["lines"]) for b_ in root)
            CLOSE([o_ for o_ in open_ if shows(o_)], ("b", grp))
            nd, root = set(), []
        if TRY(grp) or (nd and not ORD(grp)):
            d["side"] = True
            d["lines"] = list(dict.fromkeys([ln for ln in d["lines"] if not (ln[1] & nd)] + root))
            d["follows"] = bool(nd)
            open_.append(grp)
            if t["kind"] == "O" and t["o"]["kind"] != "blind":
                # A side step closes when the next ordinary step is done, finished or not, and the hand-in later
                # waits on a quest whose work step is gone. So the same work stands once more behind that ordinary step,
                # as a step gated on the quest: done already, it ticks itself off; not done, it is the pinned step.
                c_ = list(grp); again.add(id(c_)); held.append(c_)
                # its hand-in waits behind this copy (Stemming the Demon Tide); not a timed or escort quest's,
                # whose steps must stay together
                held_q.update(x["q"] for x in grp if not (quests[x["q"]]["timed"] or quests[x["q"]]["escort"]))
            for x in grp:
                # what a later step may assume once this one is on screen
                pend[x["q"]] = (grp, [(f"    .questcount 1,{x['q']}", frozenset([x["q"]])) if ln[1] == frozenset([x["q"]]) and ".isOnQuest" in ln[0]
                                      else ln for ln in d["lines"]])
        elif ORD(grp):
            CLOSE(list(open_), ("g", grp))
            queue[0:0] = held; held, held_q = [], set()
        ng.append(grp)
    groups = ng
    tail_open = list(open_)                          # nothing ordinary follows: closed by the guide's last steps
    gidx = {id(g_): n_ for n_, g_ in enumerate(groups)}
    side = {gidx[i_]: v_ for i_, v_ in info.items() if v_["side"]}
    bridge = {gidx[i_]: v_["bridge"] for i_, v_ in info.items() if v_["bridge"] is not None}
    tick = {gidx[i_] for i_, v_ in info.items() if v_.get("tick") and i_ in gidx}
    drop = {gidx[i_]: v_["noq"] for i_, v_ in info.items()}
    def SIDE_LABEL(gi):
        c_ = side[gi]["close"]
        if c_ is None: return f"czgend{k}"
        tg = gidx[id(c_[1])]
        return f"czgb{k}x{tg}" if c_[0] == "b" else labels.setdefault(tg, f"czgc{k}x{tg}")
    def ABOVE_AT(g):
        """The step written right above the one being written is a side step at the same NPC or object, so the two show
        together. A tick, bridge, level or on-the-way step can stand between two side steps at one NPC: then the second
        step repeats the full note instead of pointing at a step that is not the one above it."""
        cur_, prev_ = None, None
        for j_ in range(len(L) - 1, -1, -1):
            if L[j_] == "step" or L[j_].startswith("step "):
                if cur_ is None: cur_ = j_
                else: prev_ = j_; break
        if prev_ is None: return False
        blk_ = L[prev_:cur_]
        tags_ = (f"|cRXP_WARN_{g.name}|r", f"|cRXP_FRIENDLY_{g.name}|r", f"|cRXP_PICK_{g.name}|r")
        return any(x_.startswith("    #completewith") for x_ in blk_) and any(t_ in x_ for x_ in blk_ for t_ in tags_)
    def TRY_TEXT(gi, grp):
        """Plain words for a side step: what is not known, and what to do."""
        t = grp[0]; v, g = quests[t["q"]], t["g"]
        cls, who, nm = v["soft"], ("the " if g.kind == "object" else "") + g.name, v["name"]
        go = "carry on"
        nc = ", not counted in the plan" if v["uncounted"] else ""
        hostile = f"If {who} is hostile, not there or offers nothing, {go}."
        end_ = next((e for e in v["ends"] if e.kind == "npc" and e.trust != "ok"), None)
        prev_ = groups[gi - 1][0] if gi > 0 and (gi - 1) in side else None
        # not when the 'not marked complete' step of an uncertain hand-in stands between them (Barkskin Beginnings)
        ask_ = t["kind"] == "T" and v.get("uncertain") and not any(o_.get("located") for o_ in v["objs"])
        if prev_ is not None and prev_.get("g") is not None and (prev_["g"].kind, prev_["g"].id) == (g.kind, g.id) and (g.trust != "ok" or side[gi]["follows"]) and not ask_ \
                and ABOVE_AT(g):
            return [f"Optional as well: same as the step above ({who})."]
        if g.kind == "npc" and g.trust == "note": m = [NPC_NOTES[g.id] + f" If that does not work, {go}."]
        elif g.kind == "npc" and g.trust == "ally":
            m = [f"Not confirmed: {who} is not marked friendly in the data, but {g.why}, so {who} should talk to you. {hostile}"]
        elif g.kind == "npc" and g.trust == "rep" and g.id in NPC_REQ:
            m = [f"{NPC_REQ[g.id]} Optional branch{nc}. {hostile}"]
        elif g.kind == "npc" and g.trust == "rep":
            m = [f"Optional branch{nc}. {who} may be hostile to you" + (f": {g.why}" if g.why else "") +
                 f". Look at the name colour from a distance. {hostile}"]
        elif g.kind == "npc" and g.trust == "unknown" and g.id in NPC_OPEN:
            m = [f"{NPC_OPEN[g.id]} Optional{nc}."]
        elif g.kind == "npc" and g.trust == "unknown":
            m = [f"Optional{nc}. The data does not say whether {who} is friendly to the Alliance. Look at the name colour from a distance. {hostile}"]
        elif side[gi]["follows"] or not TRY(grp): m = ["Follows the optional step above; skip it if you did not get that far."]
        elif cls is None and v.get("elite_opt"): m = []            # the "Optional, elite" line stands above
        elif cls == "lvl":
            m = [f"Optional: {nm} (level {v['lvl']}) may not be offered yet. If not, {go}."]
        elif cls == "new":
            m = [f"Optional: {nm} (level {v['lvl']}, needs level {v['req']} by the data) may not be offered yet. If not, {go}."]
        elif cls == "crumb":
            m = [f"Optional: {nm} only leads to {v['soft_why'] or 'another quest'}, and is gone once that one is started."]
        elif cls == "repq": m = [f"Optional: {nm}: {v['soft_why']}. If not offered, {go}."]
        elif cls == "repgoal": m = [f"Optional{nc}. {nm}: {v['soft_why']}. Hand it in whenever it completes."]
        elif cls == "pvp": m = [f"Optional PvP quest{nc}; it is not accepted automatically. {nm}: {v['soft_why']}. Take it only if you want that fight."]
        elif cls == "disputed": m = [f"Optional{nc}: {nm}: {v['soft_why']}. If not offered, {go}."]
        elif cls == "group": m = [f"Optional{nc}: {nm} {v['soft_why']}. Take it only with a group; alone, {go}."]
        elif end_ is not None and end_.id in NPC_REQ:
            m = [f"Optional{nc}. {nm} is handed in to {end_.name}. {NPC_REQ[end_.id]} If {who} does not offer it, {go}."]
        else:
            m = [f"Optional{nc}. {nm} is handed in to {end_.name if end_ else 'an NPC'}, who is not marked friendly in the data" +
                 (f" ({end_.why})" if end_ and end_.why and end_.trust != "note" else "") + f". If {who} does not offer it, {go}."]
        m += [x_ for x_ in ([NPC_SEEN.get(g.id)] if g.kind == "npc" else []) + ([QUEST_SEEN.get(t["q"])] if t["kind"] == "A" else []) if x_]
        return m
    _first_real = next((j for j, g_ in enumerate(groups) if ORD(g_) and g_[0]["kind"] not in "HF"), None)
    if lead_step:
        ah_emitted = True                     # shares the label of the auction step: both close with the first real step
        L += ["step", "    #optional", "    #completewith czgah" + str(k),
              f"    >>|cRXP_WARN_Before you travel to {z['name']} (optional): quests you can pick up in a city and hand in here.|r"] + city_lines
        L += [f"    .accept {i} >>Accept {quests[i]['name']} in {quests[i]['city']}" for i in lead_ids]
    if ah_emitted and _first_real is not None: labels[_first_real] = "czgah" + str(k)
    elif ah_emitted: L[:] = [x.replace("#completewith czgah" + str(k), "#completewith next") for x in L]
    # A flight point the way in passes (config "fp_on_way_in"): a side step before the first stop. It closes with the next
    # step, so a character who comes another way is never held up.
    wi_ = FP_WAY_IN.get(z["name"]) if k == 1 else None
    wn_ = NPC.get(int(wi_["npc"])) if wi_ else None
    wp_ = next(((p_[0], p_[1], zone_of(int(a_))) for a_, ps_ in area_map(wn_.get("7")).items() for p_ in ps_ if len(p_) >= 2), None) if wn_ else None
    if wp_ and AREA2MAP.get(wp_[2]):
        who_ = clean(wn_.get("1"))
        L += ["step", "    #completewith next", f"    .goto {AREA2MAP[wp_[2]]},{wp_[0]:.1f},{wp_[1]:.1f}",
              f"    >>|cRXP_WARN_On the way from {wi_['from']}: the road passes {wi_['fp']}. Learn its flight path there, later guides fly to it. "
              "If you come another way, carry on: this step closes with the next one.|r",
              f"    >>{TALK_ICON}Talk to |cRXP_FRIENDLY_{who_}|r", f"    .fp {wi_['fp']} >>Get the {wi_['fp']} flight path"] + \
             ([f"    .target {who_}"] if OKTARGET(who_) else [])
    # the travel note goes on the first step every player sees, whatever its kind
    # ("every player sees": not gated, no condition lines)
    _first_any = next((j for j, g_ in enumerate(groups) if not GATED(g_[0]) and not WHO(g_[0]) and not info[id(g_)]["lines"] and g_[0]["kind"] not in "SB"
                       and not (g_[0]["kind"] == "O" and g_[0]["o"]["kind"] == "blind")), None)
    vnotes_ = vendor_notes(P)
    for gi, grp in enumerate(groups):          # a hearth step completes together with the first step after it that is not optional
        if grp[0]["kind"] != "S": continue
        gj = next((j for j in range(gi + 1, len(groups)) if ORD(groups[j])), None)
        if gj is not None and gj != gi + 1:
            labels.setdefault(gj, f"czghs{k}x{gi}"); hs_target[gi] = labels[gj]
    # "On the way" steps, the way RestedXP's own guides do it: when the route passes through the spawn area of a
    # kill or loot objective that has its own step later, show that objective early as a side step that stays up
    # until its own step is reached. Kills made in passing count, and the later step is shorter or already done.
    def seg_dist(p, a, b):
        ax, ay, bx, by, px, py = a[0], a[1], b[0], b[1], p[0], p[1]
        dx, dy = bx - ax, by - ay
        t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        return math.hypot(px - (ax + t * dx), py - (ay + t * dy))
    accept_at = {}
    for gi, grp in enumerate(groups):
        for t in grp:
            if t["kind"] == "A": accept_at.setdefault(t["q"], gi)
    passing, active = collections.defaultdict(list), []          # group index -> side steps to show before it
    for gj, grp in enumerate(groups):
        if grp[0]["kind"] != "O" or grp[0].get("cond"): continue
        for t in grp:
            o, q = t["o"], t["q"]
            if o["kind"] == "blind" or not (o["mobs"] or o["kind"] in ("creature", "killcredit")) or o.get("talk"): continue
            if not (o.get("kills") or o["mobs"]): continue
            ga = accept_at.get(q)
            if ga is None: continue
            for gi in range(ga + 1, gj - 1):
                a, b = groups[gi - 1][0], groups[gi][0]
                if a["kind"] in "BS" or b["kind"] in "BS" or a["p"][2] != b["p"][2]: continue
                if (o.get("moblvl") or 0) > (b.get("level") or 0) + 2: continue      # mobs still too high there
                near = [pt for pt in o["pts"] if pt[2] == a["p"][2] and seg_dist(pt, a["p"], b["p"]) < 3.5]
                if len(near) < 2: continue
                if gj - gi > 30: continue
                if any(x == gi for (x, y) in active): break       # one "On the way" step per leg: the window stays readable
                active.append((gi, gj)); passing[gi].append((t, gj)); break
    for gi, items in passing.items():
        for t, gj in items: labels.setdefault(gj, f"czgow{k}x{gj}")
    # kills the plan makes on the way (replay's "ow" on the step that walks past the mobs, see build_zone): written with
    # that stop, in the same box as the note above
    grp_of = {id(t): gi for gi, grp in enumerate(groups) for t in grp}
    booked = collections.defaultdict(list)                     # group index -> [(objective step, objective, kills, "leg" or "camp", XP)]
    own_ow = collections.defaultdict(lambda: [0, 0])           # group index -> [kills, XP] made on the way for a later step of the same stop
    for t in S:
        for q_, oi_, j_, n_, wh_, xp_ in t.get("ow") or ():
            gi, at_ = grp_of.get(id(t)), next((n for n, x in enumerate(S) if x is t), 0)
            t2 = next((x for x in S[at_ + 1:] if x["kind"] == "O" and x["q"] == q_ and x["o"]["idx"] == oi_), None)
            if gi is None or t2 is None or grp_of.get(id(t2), gi) < gi: continue
            if grp_of.get(id(t2), gi) == gi:            # the same stop: its own kill line counts them
                own_ow[gi][0] += n_; own_ow[gi][1] += xp_
                continue
            booked[gi].append((t2, j_, n_, wh_, xp_)); labels.setdefault(grp_of[id(t2)], f"czgow{k}x{grp_of[id(t2)]}")
    if 1 < P["arrive"] <= 60 and _first_real is not None:     # a clear line if the character is below the arrival level (never a level above the cap: .xp 61 cannot complete)
        at_ = next((n_ for n_, x_ in enumerate(L) if x_ == "step"), len(L))
        L[at_:at_] = ["step", "    #completewith " + labels.setdefault(_first_real, f"czgc{k}x{_first_real}"), "    #czgnote level",
                      f"    .xp {P['arrive']} >>|cRXP_WARN_You are below level {P['arrive']}, the level this guide is planned for "
                      f"(its quests are level {P['qlo']}-{P['qhi']}). Some pickups are not offered yet and the mobs will be hard. "
                      f"Level up first if you can. If you go on anyway, the guide stops with a 'reach level' step before each pickup that needs more.|r"]
    pending_text = {t["q"]: quests[t["q"]]["hand_text"] for t in S if t["kind"] == "T" and quests[t["q"]].get("hand_text")}
    noted = set()
    guard_lv = max(1, P["arrive"] - 2)  # a "reach level N" step is written for requirements from arrival - 1 upward
    # ... and from the lowest recorded requirement of the part's ordinary pickups upward, so that the opening
    # step's promise holds for a character who comes in below the plan (a Night Elf from Teldrassil at 12 in Darkshore):
    # the extra steps complete at once for anyone at the plan level
    _reqs = [quests[t["q"]]["req"] for t in S if t["kind"] == "A" and not t["cond"] and quests[t["q"]]["q"].get("4")]
    if _reqs: guard_lv = max(1, min(guard_lv, min(_reqs) - 1))
    if P.get("enter_at"): guard_lv = max(1, min(guard_lv, P["enter_at"]))     # the chain may bring you in lower
    side_lv_ = {}                       # the level the last level step of a side (try) pickup asked for, per race/class filter
    guard_by = {}                       # the same for steps shown only to some races or classes: their own level, not everyone's
    for gi, grp in enumerate(groups):
        s = grp[0]
        if gi in tick:          # a tick step before the route leaves: the side steps above close, what follows them comes next
            L += ["step", f"    #label czgb{k}x{gi}", "    #czgnote bridge",
                  "    +|cRXP_WARN_Done with the optional steps above? Tick this box.|r"]
        if gi in bridge:        # an arrival step, so that the side steps above close before this step is judged
            bp_ = pins_for(grp, prev_p)[0] if s["kind"] == "O" and (s["o"]["kind"] != "blind" or s["o"].get("located")) else s["p"]
            L += ["step", f"    #label czgb{k}x{gi}", "    #czgnote bridge"] + [ln[0] for ln in bridge[gi]] + [
                  f"    .goto {AREA2MAP[bp_[2]]},{bp_[0]:.1f},{bp_[1]:.1f},60 >>|cRXP_WARN_Carry on to the next marked spot.|r"]
        tr_ = [x_ for t in grp for x_ in (t.get("train_here") or [])]
        vn_ = next((vnotes_[id(t)] for t in grp if id(t) in vnotes_), None)
        if tr_ or vn_:
            # side steps shown with this stop and open until the next step every character makes
            gj_ = next((j for j in range(gi + 1, len(groups)) if ORD(groups[j])), None)
            lab_ = labels.setdefault(gj_, f"czgtr{k}x{gi}") if gj_ is not None else "next"
            for cls_, npc_, name_, pt_, extra_, via_ in tr_:
                L += [f"step << {cls_}", "    #completewith " + lab_] + trainer_lines(name_, pt_, extra_, "from here", via_)
            if vn_:
                vname_, vpt_, vmins_, vrep_ = vn_
                L += ["step", "    #completewith " + lab_, f"    .goto {AREA2MAP[vpt_[2]]},{vpt_[0]:.1f},{vpt_[1]:.1f}",
                      f"    +|cRXP_WARN_{'Sell and repair' if vrep_ else 'Sell your loot'} at|r |cRXP_FRIENDLY_{vname_}|r|cRXP_WARN_: no vendor "
                      f"for the next {vmins_} min.|r"]
                if OKTARGET(vname_): L.append(f"    .target {vname_}")
        # One "On the way" box for this stop (also before a step the data cannot follow): the kills the plan makes in
        # passing (with their number) and the note above, one line per kind of mob, at most three of them (the planned
        # ones first)
        ents_ = collections.OrderedDict()                           # mob names -> what they serve
        def _ent(names, gj, t, ixs, items, n_, wh_, xp_=0):
            e_ = ents_.setdefault(names, dict(gj=gj, ts=[], items=[], n=0, xp=0, booked=False, camp=True))
            e_["gj"] = max(e_["gj"], gj)
            e_["ts"] += [(t, ix) for ix in ixs if not any(t2_["q"] == t["q"] and ix2_ == ix for t2_, ix2_ in e_["ts"])]
            e_["items"] += [x_ for x_ in items if x_ not in e_["items"]]
            if n_: e_["n"] += n_; e_["xp"] += xp_; e_["booked"] = True
            e_["camp"] = e_["camp"] and wh_ == "camp"
        for t2, j_, n_, wh_, xp_ in booked.get(gi, []):
            x_ = (t2["o"].get("subs") or [t2["o"]])[j_]
            _ent(tuple(dict.fromkeys(n for n in (x_.get("mobs") or ()) if n)), grp_of[id(t2)], t2,
                 [x_["idx"]] if t2["o"].get("subs") else (t2["o"].get("idxs") or [t2["o"]["idx"]]),
                 [item_tag(x_)] if x_["kind"] == "item" and x_.get("item") else [], n_, wh_, xp_)
        for t, gj in passing.get(gi, []):
            o = t["o"]
            names = tuple(dict.fromkeys(n for n in (o["mobs"] or [o["label"]]) if n))
            def _theirs(x_): return bool(set(x_.get("mobs") or ()) & set(names))       # an objective these mobs serve (a kill or a drop)
            # only what these mobs drop: an object pickup, a vendor item or a critter the data marks friendly has no mobs
            items = list(dict.fromkeys(item_tag(x_) for x_ in (o.get("subs") or [o]) if x_["kind"] == "item" and x_.get("item") and _theirs(x_)))
            ixs_ = [x_["idx"] for x_ in o["subs"] if _theirs(x_)] if o.get("subs") else []     # a mixed step: only these mobs' parts
            _ent(names, gj, t, ixs_ or o.get("idxs") or [o["idx"]], items, 0, "leg")
        if ents_:
            es_ = sorted(ents_.items(), key=lambda kv: (not kv[1]["booked"], -kv[1]["n"]))[:3]
            what, bk_ = [], [e_ for _, e_ in es_ if e_["booked"]]
            for names, e_ in es_:
                w_ = join_and([f"|cRXP_ENEMY_{P_(n)}|r" for n in names])
                if e_["items"]: w_ += " for " + join_and(e_["items"])
                if e_["booked"] and len(bk_) > 1: w_ += f" (about {e_['n']})"
                what.append(w_)
            # the planned kills' number and XP in the form the level replay reads ("about N kills, +X XP")
            nk_, xk_ = sum(e_["n"] for e_ in bk_), sum(e_["xp"] for e_ in bk_)
            tot_ = f" (about {nk_} kill{'s' if nk_ != 1 else ''}, +{xk_:,} XP)" if nk_ and xk_ else f" (about {nk_})" if nk_ else ""
            L += ["step", "    #completewith " + labels[max(e_["gj"] for _, e_ in es_)],
                  f"    >>|cRXP_WARN_On the way:|r Kill {join_and(what)} " + ("here as well" if all(e_["camp"] for _, e_ in es_) else "as you pass") + tot_ + "."]
            for names, e_ in es_:      # each objective line with its own label (a mixed step's parts differ)
                for t, ix in e_["ts"]:
                    sub_lb = {x_["idx"]: x_.get("label") or "" for x_ in (t["o"].get("subs") or [])}
                    L.append(f"    .complete {t['q']},{ix} --{quests[t['q']]['name']}: {(sub_lb.get(ix) or t['o']['label'])[:40]}")
            L += [f"    .mob {n}" for n in dict.fromkeys(n for names, _ in es_ for n in names) if OKNAME(n)]
        if s["kind"] == "O" and s["o"]["kind"] == "blind":
            # Work the data cannot follow (no objective list, or an item with no known source). The step says so and can
            # never hold the guide up for good: with a place it is a step the player ticks off himself; without one it
            # is a side step that stays up until the hand-in.
            v0, o = quests[s["q"]], s["o"]
            if o.get("noobj") and o["text"]: pending_text[s["q"]] = o["text"]
            gate_ = [f"    .isOnQuest {s['q']}"]
            if o.get("located"):
                pins = pins_for(grp, prev_p)
                L.append("step")
                if gi in side: L += ["    #completewith " + SIDE_LABEL(gi), "    #czgtry follow"]
                L += [ln[0] for ln in info[id(grp)]["lines"]]         # the side-step conditions; ".isOnQuest <quest>" unless it follows an open side step
                if gi in side: L.append("    >>|cRXP_WARN_Follows the optional step above; skip it if you did not get that far.|r")
                if len(pins) > 1:
                    L.append("    #loop")
                    L += [f"    .goto {AREA2MAP[p_[2]]},{p_[0]:.1f},{p_[1]:.1f},50,0" for p_ in pins]
                    L += [f"    .goto {AREA2MAP[p_[2]]},{p_[0]:.1f},{p_[1]:.1f},0" for p_ in pins[:4]]
                else: L.append(f"    .goto {AREA2MAP[pins[0][2]]},{pins[0][0]:.1f},{pins[0][1]:.1f}")
                prev_p = s["p"]
                L.append(f"    >>|cRXP_WARN_{v0['name']}:|r {clip(o['text'], 400)}")
                how_ = ("The pins show where the zone has " + join_and(o["where"]) + ", named in the quest text" if o["located"] == "names" else
                        "The pin is a place checked by hand" if o["located"] == "spot" else
                        "It starts here as soon as you accept it" + (": an escort, so stay with them" if v0["escort"] else ""))
                L.append(f"    >>|cRXP_WARN_The data does not list this quest's objectives. {how_}.|r")
                L += step_notes(v0, s, "O", noted)
                L.append(f"    +|cRXP_WARN_Tick this box once your quest log shows {v0['name']} as complete. The guide cannot see its progress.|r")
                L += [f"    .mob {n}" for n in o["mobs"] if OKNAME(n)]
                continue
            if ("b", s["q"]) in noted: continue                      # its unplaced objectives were listed together in one step
            noted.add(("b", s["q"]))
            mine_ = [t["o"] for t in S if t["kind"] == "O" and t["q"] == s["q"] and t["o"]["kind"] == "blind" and not t["o"].get("located")]
            later_ = [j for j in range(gi + 1, len(groups)) if groups[j][0]["kind"] in "TE" and any(t["q"] == s["q"] for t in groups[j])]
            if later_:
                gT = later_[-1]
                labels.setdefault(gT, f"czgtx{k}x{gT}")
                nos_ = [x.get("item") or x.get("label") for x in mine_ if x.get("unknown_src") and (x.get("item") or x.get("label"))]
                what_ = ("the data has no source for " + join_and(nos_) if nos_ else
                         "the data does not say where or how this is done" if o.get("noobj") else
                         "the data does not place " + join_and([x.get("item") or x.get("label") or "one objective" for x in mine_]) + f" anywhere in {z['name']}")
                L += ["step"] + gate_ + ["    #completewith " + labels[gT],
                      f"    >>|cRXP_WARN_{v0['name']}: no pin ({what_}).|r" + (f" {clip(o['text'], 160)}" if o["text"] else "")] + [
                      "    >>|cRXP_WARN_Its hand-in shows once your quest log marks it complete; if it never does, hand it in yourself.|r"]
                L += step_notes(v0, s, "O", noted) + [f"    .complete {s['q']},{x['idx']}" for x in mine_]
            continue
        v0 = quests[s["q"]] if s["q"] else None
        if s["kind"] in "AT":   # the guide says so before a pickup needs a level
            gl_ = max(guard_lv, guard_by.get(WHO(s), 0))
            lv_ = [(quests[t["q"]]["req"], quests[t["q"]]["name"]) for t in grp if t["kind"] == "A" and (not t["cond"] or quests[t["q"]].get("extra"))
                   and quests[t["q"]]["q"].get("4") and quests[t["q"]]["req"] > gl_]
            if lv_ and gi in side and max(r_ for r_, _ in lv_) <= side_lv_.get(WHO(s), 0): lv_ = []      # said already for an earlier side step
            if lv_:
                top_ = max(r_ for r_, _ in lv_); lv_ = [x_ for x_ in lv_ if x_[0] == top_][:3]
                if gi in side: side_lv_[WHO(s)] = top_
                gl_keep_ = guard_lv
                guard_lv = top_
                near_ = [(yards0((c_[0], c_[1], c_[2]), s["p"]), nm_, c_) for nm_, ml_, pts_ in P.get("grind_mobs", [])
                         if guard_lv - 4 <= ml_ <= guard_lv + 1 and OKNAME(nm_) for c_ in clusters(pts_) if c_[2] == s["p"][2]]
                mob_ = min(near_, key=lambda x_: (x_[0], x_[1]))[1] if near_ else None
                # "near here" only when they are; otherwise where they are
                far_ = min(near_, key=lambda x_: (x_[0], x_[1])) if near_ and min(near_, key=lambda x_: (x_[0], x_[1]))[0] > 300 else None
                where_ = f" around {far_[2][0]:.0f},{far_[2][1]:.0f} (about {int(round(far_[0], -1)):,} yards away)" if far_ else " near here"
                who_ = join_and([n_ for r_, n_ in lv_])
                # a level step for a pickup the guide only tries (a side step) must not hold the
                # guide up: it closes with that side step, and the next ordinary pickup keeps its own level step
                side_guard_ = gi in side
                L += ["step" + (f" << {WHO(grp[0])}" if WHO(grp[0]) else "")] + (["    #completewith " + SIDE_LABEL(gi)] if side_guard_ else []) + ["    #czgnote level",
                      f"    .xp {guard_lv} >>|cRXP_WARN_Reach level {guard_lv} first: {who_} need{'s' if len(lv_) == 1 else ''} it and "
                      f"{'is' if len(lv_) == 1 else 'are'} not offered below it.|r " +
                      (f"Kill |cRXP_ENEMY_{P_(mob_)}|r{where_} until level {guard_lv}." if mob_ else
                       f"Kill mobs of your level near here until level {guard_lv}.")]
                if mob_: L.append(f"    .mob {mob_}")
                if WHO(s): guard_by[WHO(s)], guard_lv = (guard_by.get(WHO(s), 0) if side_guard_ else guard_lv), gl_keep_      # a filtered level step guards only its own characters
                elif side_guard_: guard_lv = gl_keep_
        elif s["kind"] in "GB": guard_lv = max(guard_lv, s["need"])
        if s["kind"] == "T" and v0 and v0.get("uncertain") and not any(o_.get("located") for o_ in v0["objs"]):
            # The planned hand-in of work the guide cannot see is the last stop at its NPC: do not let it slip by unseen.
            # One step asks (and says how many quests hang on it); it is skipped when the quest is already complete.
            deps_ = [w for w in sorted(quests) if s["q"] in (quests[w]["q"].get("13") or []) + [abs(g_) for g_ in (quests[w]["q"].get("12") or [])]]
            # the objective's text, else the quest's own (an item that drops by chance has no objective text)
            txt_ = next((o_["text"] for o_ in v0["objs"] if o_.get("text")), "") or clean(" ".join(x for x in (v0["q"].get("8") or []) if x))
            more_ = (f", and {len(deps_)} quest{'s' if len(deps_) != 1 else ''} of this guide open{'' if len(deps_) != 1 else 's'} only after it" if deps_ else "")
            L += ["step", f"    .isOnQuest {s['q']}", f"    .isQuestNotComplete {s['q']}", f"    .goto {AREA2MAP[s['p'][2]]},{s['p'][0]:.1f},{s['p'][1]:.1f}",
                  f"    >>|cRXP_WARN_{v0['name']} is not marked complete{more_}. The guide hands it in at this stop and cannot follow "
                  "the quest's progress." + (f" Quest text:|r {clip(txt_, 300)}" if txt_ else "|r"),
                  "    +|cRXP_WARN_Tick this box when your quest log shows it complete, or to go on without it.|r"]
        L.append("step" + (f" << {v0['who']}" if v0 and v0.get("who") else ""))      # race and class filter
        if v0 and v0.get("elite_opt"):
            # the header for an optional elite quest. Where the side-step pass has made the step a side step, its closing label
            # stands (one #completewith a step) and the hand-in needs no "only when complete" test.
            L += [x_ for x_ in elite_opt_lines(z, k, groups, gi, labels) if gi not in side or not x_.startswith(("    #completewith", "    .isQuestComplete"))]
        if s["kind"] == "S": L.append("    #completewith " + hs_target.get(gi, "next"))
        if s["kind"] == "O" and gi not in side and all(t.get("o") and t["o"].get("chance_any") for t in grp):
            # a chance drop from many kinds of mob: open until the guide's closing steps, never waits
            _END_NEEDED.add((z["name"], k)); L += [f"    #completewith czgend{k}",          # (its .isOnQuest gate follows: the quest is optional)
                  "    >>|cRXP_WARN_A chance drop from many kinds of mob here: this step stays open while you do the rest of the guide, and its hand-in shows only once you have it.|r"]
        if gi in side: L += ["    #completewith " + SIDE_LABEL(gi), "    #czgtry " + ("follow" if side[gi]["follows"] else v0["soft"] or ("elite" if v0.get("elite_opt") else "follow"))]
        if gi in labels: L.append("    #label " + labels[gi])
        L += [ln[0] for ln in info[id(grp)]["lines"]]
        grp_n = max([GROUP_QUESTS.get(t["q"], 0) for t in grp if t.get("q")] + [0])
        if grp_n: L.append(f"    .group {grp_n} >>|cRXP_WARN_Group quest: do not try this alone. Bring {grp_n} players or more.|r")
        if s["kind"] in "TE" and v0 and v0.get("uncertain"): L.append(f"    .isQuestComplete {s['q']}")     # its work cannot be followed: never wait on it
        elif s["kind"] in "TE" and v0 and ABILITY_RE.search(" ".join(h_[2] for h_ in (v0["q"].get("29") or []) if h_ and len(h_) > 2 and h_[2])) \
                and not any(x_ == f"    .isQuestComplete {s['q']}" for x_ in L[-12:]):
            # work that needs a class's spells (the data's hint: "Ignite the bellows using fire abilities"):
            # a character without them cannot complete it, so the hand-in never waits
            L += [f"    .isQuestComplete {s['q']}"]
        elif s["kind"] in "TE" and v0 and v0.get("soft") == "repgoal" and not any(x_ == f"    .isQuestComplete {s['q']}" for x_ in L[-12:]):
            # a reputation goal: shown only once the game marks the quest complete
            L += [f"    .isQuestComplete {s['q']}", f"    >>|cRXP_WARN_{v0['name']} needs a reputation standing: this step shows only once your quest log marks it complete.|r"]
        for t_ in grp if s["kind"] == "T" else []:          # config: an item to use before this hand-in (the Earth Sapta)
            if t_["kind"] == "T" and t_["q"] in HANDIN_USE:
                iu_, w_ = HANDIN_USE[t_["q"]]
                L.append(f"    .use {iu_} >>|cRXP_WARN_Use|r {{icon:{iu_}}}[|cRXP_LOOT_{clean((ITEM.get(iu_) or {}).get('1')) or iu_}|r] |cRXP_WARN_{w_}|r")
        if k > 1 and gi == _first_any and ARRIVE.get(f"{z['name']} part {k}"):          # a later part: where you land
            L.append(f"    >>|cRXP_WARN_Getting to {z['name']}:|r {ARRIVE[z['name'] + ' part ' + str(k)]}")
        elif k == 1 and gi == _first_any and ARRIVE.get(z["name"]):
            L.append(f"    >>|cRXP_WARN_Getting to {z['name']}:|r {ARRIVE[z['name']]}")
        elif k == 1 and gi == _first_any and ARRIVE and P["arrive"] > 1:
            L.append(f"    >>|cRXP_WARN_Getting to {z['name']}: the guide has no travel note for this zone. The first stop is the point marked on this step.|r")
        blind = s["kind"] == "O" and s["o"]["kind"] == "blind"
        pins = pins_for(grp, prev_p) if s["kind"] == "O" and not blind else None
        if pins and len(pins) > 1:
            m_id = AREA2MAP[pins[0][2]]
            L.append("    #loop")
            L += [f"    .goto {m_id},{p[0]:.1f},{p[1]:.1f},50,0" for p in pins]       # the arrow walks this loop
            L += [f"    .goto {m_id},{p[0]:.1f},{p[1]:.1f},0" for p in pins[:4]]      # numbered pins on the map (the addon shows a few at once)
        elif pins: L.append(f"    .goto {AREA2MAP[pins[0][2]]},{pins[0][0]:.1f},{pins[0][1]:.1f}")
        elif gi in side and s["kind"] in "ATE":     # the arrow lets go at a safe distance; the pin stays on the map
            rad_ = 20 if s["g"].trust == "ok" else 50
            L += [f"    .goto {AREA2MAP[s['p'][2]]},{s['p'][0]:.1f},{s['p'][1]:.1f},{rad_},0",
                  f"    .goto {AREA2MAP[s['p'][2]]},{s['p'][0]:.1f},{s['p'][1]:.1f},0"]
        elif s["kind"] != "S" and not blind: L.append(f"    .goto {AREA2MAP[s['p'][2]]},{s['p'][0]:.1f},{s['p'][1]:.1f}")
        _pp, prev_p = prev_p, s["p"]
        if gi in side and s["kind"] == "O":
            L.append("    >>|cRXP_WARN_Follows the optional step above; skip it if you did not get that far.|r")
        if not shown and s["kind"] != "S" and not WHO(s) and (ORD(grp) or _first_real is None or gi > _first_real):
            L += ["    " + summary] + ([] if lead_step else city_lines); shown = True
            L += char_lines(z, P, k)       # who the numbers are for, and what each race and class gets on top
        # the travel line measures from the pin written on the step before to the pin written here
        here_pin = pins[0] if pins else s.get("p")
        same_ = bool(_pin_prev and here_pin and _pin_prev[2] == here_pin[2] and s.get("dir") != "zone")
        geo_ = yards0(_pin_prev, here_pin) if same_ else s.get("yards_geo", s.get("yards", 0))
        _pin_prev_w = _pin_prev
        if s["kind"] not in "SB" and here_pin: _pin_prev = here_pin
        if s.get("yards", 0) >= 500 and s["kind"] not in "SB" and (geo_ >= 500 or not same_):
            mins = (s["travel_s"] + s.get("escort_s", 0)) / 60        # an escort's way at its walking pace
            if same_ and s.get("yards"): mins *= geo_ / s["yards"]      # minutes for the yards printed, not the route model's leg
            how = "into the next zone" if s["dir"] == "zone" else f"{compass(_pin_prev_w, here_pin) if same_ else s['dir']}, about {int(round(geo_, -1)):,} yards"
            if s.get("swim"): how += ", part of it across water (swim, or take a boat if one runs)"
            L.append(f"    >>|cRXP_WARN_Travel {how} ({mins:.0f} min).|r" if mins >= 1 else f"    >>|cRXP_WARN_Travel {how}.|r")
        L += list(dict.fromkeys(x for t in grp for x in t.get("extra", [])))      # lines attached by the planner under __main__ (level bands)
        if s["kind"] not in "SBG" and s.get("p"):
            # Automatic warnings from the data: Horde-only NPCs near the straight line to this step, hostile elites at it.
            H_, E_ = danger_index(s["p"][2])
            shy_ = any(t.get("q") for t in grp) and all(GATED(t) for t in grp if t.get("q"))
            a_ = _pp if (_pp and _pp[2] == s["p"][2] and s.get("yards", 0) < 4000) else s["p"]
            mine_ = {nm for t in grp if t.get("o") for nm in (t["o"].get("mobs") or []) + (t["o"].get("names") or [])}
            if s.get("g") is not None: mine_.add(s["g"].name)       # never "do not pull" the NPC this step talks to
            if s["kind"] in "AT" and s.get("guards") and s.get("g") is not None:
                # the time model books a fight with an elite standing on top of this NPC: say so instead of "do not pull"
                n_g, nm_g, lv_g = s["guards"]
                mine_.add(nm_g)
                L.append(f"    >>|cRXP_WARN_{nm_g} (elite, level {lv_g}) stands next to {s['g'].name}" +
                         (f" with {n_g - 1} more" if n_g > 1 else "") + ": you will probably have to fight it to get here. Pull it away first, or bring help.|r")
            hz = {}
            # a Horde town: one fixed sentence on every step with a pin within 250 yards of it (or 60 of its
            # guards' records), or whose way in passes its guards; its guards get no other Horde line
            town_ = None if z["name"] in _CFG.get("shared_hubs", []) else \
                next((t_ for p_ in ((pins or []) + [s["p"]]) if p_[2] == s["p"][2] for t_ in [in_horde_town(p_)] if t_), None)
            for x_, y_, nm_, lv_, ev_ in H_:
                if ev_ == "town":
                    if town_ is None and z["name"] not in _CFG.get("shared_hubs", []) and seg_yards((x_, y_), a_, s["p"], s["p"][2]) < 60:
                        town_ = in_horde_town((x_, y_, s["p"][2]))
                    continue
                # a step at an NPC also warns of a Horde camp within 250 yards of the NPC (Talen and Zoram'gar)
                near_ = seg_yards((x_, y_), a_, s["p"], s["p"][2]) < 110 or (s["kind"] in "ATE" and seg_yards((x_, y_), s["p"], s["p"], s["p"][2]) < 250)
                if lv_ >= s["level"] + 3 and z["name"] not in _CFG.get("shared_hubs", []) and ("H", nm_) not in warned and not (shy_ and ("H", nm_) in warned_g) and near_:
                    hz.setdefault(nm_, (lv_, x_, y_, ev_))
            if town_ is not None:          # Horde NPCs of the town itself are covered by the town's sentence
                hz = {nm_: v_ for nm_, v_ in hz.items() if yards0((v_[1], v_[2], s["p"][2]), (town_[0], town_[1], s["p"][2])) > 400}
            if hz:
                top_ = sorted(hz.items(), key=lambda kv: -kv[1][0])[:2]
                for nm_ in hz: (warned_g if shy_ else warned).add(("H", nm_))     # a gated step may not show: the next ungated step warns again
                # a crowd of records inside an Alliance town (Tarren Mill Elites in Southshore) looks like a
                # battle event in the data: the warning says so instead of claiming they always stand there
                ev_l = sorted(((nm_, v_) for nm_, v_ in hz.items() if v_[3]), key=lambda kv: -kv[1][0])[:2]
                hz_n = {nm_: v_ for nm_, v_ in hz.items() if not v_[3]}
                if ev_l:
                    L.append("    >>|cRXP_WARN_The data has many records of " + join_and([f"{nm_} (Horde, level {v_[0]})" for nm_, v_ in ev_l]) +
                             " in and around this Alliance town, which looks like a battle event: they may not be there on a normal day. If they are, stay away from them.|r")
                if hz_n:
                    top_ = sorted(hz_n.items(), key=lambda kv: -kv[1][0])[:2]
                    L.append("    >>|cRXP_WARN_Horde NPCs near this path: " + ", ".join(f"{nm_} (level {v_[0]}) around {v_[1]:.0f},{v_[2]:.0f}" for nm_, v_ in top_) +
                             (f" and {len(hz_n) - 2} more" if len(hz_n) > 2 else "") + ". Go round them.|r")
            if town_ is not None:
                line_ = horde_town_line(town_)
                g_t = s.get("g") if s["kind"] in "ATE" else None
                if g_t is not None and g_t.kind == "npc" and g_t.trust == "ok" and in_horde_town(s["p"]) is town_:
                    # the stop itself is a friendly NPC inside the town (Maxwort Uberglint in Flame Crest)
                    line_ = line_.replace(". Stay out of it and go round it.|r",
                                          f". {g_t.name} stands in it and is friendly to you: go in for this stop and keep clear of the Horde there.|r")
                L.append(line_)
            ez = {}
            talk_ok_ = s["kind"] in "ATE" and s.get("g") is not None and s["g"].kind == "npc"
            for x_, y_, nm_, lv_, cnt_, sub_ in E_:
                # at a quest NPC, an elite with a title (Master-at-Arms) or a crowd of records is the town's own guard
                if talk_ok_ and (sub_ or cnt_ > 20) and " the " not in clean(nm_): continue
                # the same NPC inside an Alliance town (within 60 yd of an Alliance-marked NPC) on any step: the
                # town's own people (Farholde Keep's Donald Armstrong, Abbot Schuncke, Thaddeus Brillyard)
                if (sub_ or cnt_ <= 3) and " the " not in clean(nm_) and in_ally_town((x_, y_), s["p"][2]): continue
                if lv_ >= s["level"] - 3 and nm_ not in mine_ and ("E", nm_) not in warned and not (shy_ and ("E", nm_) in warned_g) and seg_yards((x_, y_), s["p"], s["p"], s["p"][2]) < 45:
                    ez.setdefault(nm_, lv_)
            # an elite standing next to something this step collects or clicks (Overseer Maltorius beside the
            # Secret Plans: Fiery Flux) is named on every such step, wherever the step's main pin is
            spots_ = [(p_, x.get("item") or (x["label"] if x["kind"] == "object" else "") or "") for t in grp if t.get("o") for x in (t["o"].get("subs") or [t["o"]])
                      if x["kind"] == "object" or (x["kind"] == "item" and not x.get("mobs")) or (x["kind"] in ("creature", "killcredit") and x.get("talk"))
                      for p_ in x["pts"][:12] if p_[2] == s["p"][2]]          # (a spot to reach, the Andorhal towers)
            ez_at = {}
            for x_, y_, nm_, lv_, cnt_, sub_ in E_ if spots_ else []:
                if lv_ < s["level"] - 3 or nm_ in mine_ or nm_ in ez or cnt_ > 20 or any(t.get("guards") and t["guards"][1] == nm_ for t in grp): continue
                hit_ = next((w_ for p_, w_ in spots_ if seg_yards((x_, y_), p_, p_, s["p"][2]) < 25), None)
                if hit_ is not None: ez_at.setdefault(nm_, (lv_, hit_))
            for nm_, (lv_, w_) in sorted(ez_at.items())[:2]:
                L.append(f"    >>|cRXP_WARN_{nm_} (elite, level {lv_}) stands next to " + (f"the {w_}" if w_ else "the marked spot") + ": pull it away first, or bring help.|r")
            if ez:
                for nm_ in ez: (warned_g if shy_ else warned).add(("E", nm_))
                L.append("    >>|cRXP_WARN_Elite nearby: " + ", ".join(f"{nm_} (level {lv_})" for nm_, lv_ in sorted(ez.items(), key=lambda kv: -kv[1])[:2]) + (". Do not pull them.|r" if len(ez) > 1 else ". Do not pull it.|r"))
            el_ = [(nm, t["o"]["moblvl"]) for t in grp if t.get("o") and t["o"].get("elite") for nm in (t["o"].get("mobs") or [])[:1]]
            if el_: L.append(f"    >>|cRXP_WARN_{el_[0][0]} is an elite (level {round(el_[0][1])}): bring a group or be well above it.|r")
            up_ = max((t["o"]["moblvl"] - s["level"] for t in grp if t.get("o") and t["o"].get("mobs")), default=0)
            if up_ >= 3 and not el_ and not any(r_.search(x_) for x_ in L[max([n_ for n_, x2_ in enumerate(L) if x2_.startswith("step")] or [0]):] for r_ in _BAND_SAID[:1]):     # not under the planner's band line
                L.append(f"    >>|cRXP_WARN_These mobs are {round(up_)} levels above the plan level here: pull one at a time.|r")
        if s["kind"] == "H":
            where = s["hub"] or f"{s['npc']}'s inn"
            L.append(f"    >>{TALK_ICON}Talk to |cRXP_FRIENDLY_{s['npc']}|r")
            if has_hs: L.append("    >>|cRXP_WARN_You will hearth back here later in this guide|r")
            L.append(f"    .home >>Set your Hearthstone to {where}")
            L.append("    >>|cRXP_WARN_Stopping for the day? Log out here in the inn: rested XP doubles your kill XP.|r")
            ba = BIND_AREA.get(s["hub"]) or BIND_AREA_EXTRA.get(s["hub"]) or BIND_AREA_EXTRA.get(s["npc"]) or {"Innkeeper Belm": 131, "Innkeeper Farley": 87}.get(s["npc"])
            if ba: L.append(f"    .bindlocation {ba}")
            if s.get("keep_area"):                 # a run that keeps the stone bound on the other continent
                L.append(f"    >>|cRXP_WARN_Skip this if your hearthstone is still set to {s['keep_hub']} ({s['keep_from']}): keep it there, "
                         f"you hearth back to it at the end of {s['keep_until']}.|r")
                L.append(f"    .bindlocation {s['keep_area']}")
            if OKTARGET(s["npc"]): L.append(f"    .target {s['npc']}")
        elif s["kind"] == "F":
            L.append(f"    >>{TALK_ICON}Talk to |cRXP_FRIENDLY_{s['npc']}|r")
            L.append(f"    .fp {s['hub']} >>Get the {s['hub']} flight path")
            if OKTARGET(s["npc"]): L.append(f"    .target {s['npc']}")
        elif s["kind"] == "S":
            L.append(f"    .hs >>Hearth to {s['hub']} (saves about {s['saved'] / 60:.0f} min of running)")
            if s.get("skip_area"): L.append(f"    .bindlocation {s['skip_area']}")      # not while the stone is kept on the other continent
            L.append("    .cooldown item,6948,>0,1")
        elif s["kind"] == "G" and s.get("catch"):
            a_, b_ = s["piece"]
            lv_ = f"{s['need']}" + (f" ({s['need_frac']}%)" if s["need_frac"] else "")
            m_ = s["kills"] * (KILL_SEC + GRIND_WALK) / 60
            # (dungeon_parts() reads the gap from "before <guide>" / "to level 60")
            why_ = "to level 60" if s["to60"] else f"before {short_title(s['for_title'])}"
            L.append(f"    >>|cRXP_WARN_Grind stop {a_} of {b_} {why_}:|r kill these until level {lv_}, about {s['kills']} kills, "
                     f"{m_:.0f} min. Ticks itself off.")
            L.append(f"    .xp {s['need']}" + (f".{s['need_frac']:02d}" if s["need_frac"] else "") +
                     f" >>Kill |cRXP_ENEMY_{P_(s['mob'])}|r (level {s['mob_lo']}-{s['mob_hi']}) until level {lv_}")
            if OKNAME(s["mob"]): L.append(f"    .mob {s['mob']}")
        elif s["kind"] == "G":
            reason = (f"requires level {s['why_req']}" if s["why_req"] >= s["need"] else
                      f"is a level {s['why_lvl']} quest, more than {QUEST_ABOVE} levels above you until level {s['need']}"
                      if s["why_lvl"] - QUEST_ABOVE >= s["need"] or not s.get("why_mob") else
                      f"needs level {s['why_mob']} mobs, more than 4 levels above you until level {s['need']}")
            L.append(f"    >>|cRXP_WARN_Next up, {s['why']} {reason}. You are {s['kxp']:,} XP short of level {s['need']}: "
                     f"about {s['kills']} kills of level {s['moblvl']} mobs.|r")
            L.append(f"    .xp {s['need']} >>Kill |cRXP_ENEMY_{P_(s['mob'])}|r until level {s['need']}")
            if OKNAME(s["mob"]): L.append(f"    .mob {s['mob']}")
        elif s["kind"] == "B":
            opts = suggestions(s["level"], s["need"], z["name"])
            where = f" Good zones for level {s['level']}-{s['need']}: {', '.join(opts)}." if opts else ""
            L.append(f"    >>|cRXP_WARN_End of this part. You should be about level {s['level']} ({s['pct'] * 100:.0f}%). The next {s['waiting']} quests in "
                     f"{z['name']} are for level {s['need']} and up (required level, or quest level more than {QUEST_ABOVE} above you). "
                     f"That is {s['short']:,} XP away, more than this zone has left.{where} "
                     f"Log out in an inn or city when you stop: rested XP doubles kill XP.|r")
            L.append(f"    .xp {s['need']} >>Reach level {s['need']}, then come back for the next part")
        elif s["kind"] == "E":
            g, v = s["g"], quests[s["q"]]
            # the wording for a hand-in to an NPC not marked friendly applies to the extra hand-in as well
            if gi in side: L += ["    >>|cRXP_WARN_" + m_ + "|r" for m_ in TRY_TEXT(gi, grp)]
            if g.kind == "npc" and g.id in NPC_NOTES and not (gi in side and g.trust != "ok"): L.append(f"    >>|cRXP_WARN_{NPC_NOTES[g.id]}|r")
            if g.kind == "npc" and g.id in NPC_USE: L.append(USE_LINE(g))
            L.append((f"    >>{TALK_ICON}Talk to |cRXP_FRIENDLY_{g.name}|r" if g.trust == "ok" else
                      f"    >>{TALK_ICON}Try to talk to |cRXP_WARN_{g.name}|r") if g.kind == "npc" else f"    >>Click the |cRXP_PICK_{g.name}|r")
            L.append(f"    >>|cRXP_WARN_{v['name']} is complete: hand it in while you are here.|r")
            L += step_notes(v, s, "T", noted)
            L.append(f"    .turnin {v['id']} >>Turn in {v['name']}" + (f" (+{s['dxp']:,} XP, extra: not counted in the plan)" if s.get("dxp") else ""))
            if g.kind == "npc" and OKTARGET(g.name): L.append(f"    .target {g.name}")
        elif s["kind"] in "AT":
            g = s["g"]
            if g.kind == "item" and g.rare:
                # a chance drop: the step shows only if the item is in your bags (.itemcount, checked when it comes up)
                tag = f"{{icon:{g.id}}}[|cRXP_LOOT_{g.name}|r]"
                pos_ = next((n_ for n_, x in enumerate(P["steps"]) if x is s), len(P["steps"]))
                hit_ = next((kill_src(x["o"]) & g.droppers for x in reversed(P["steps"][:pos_]) if x["kind"] == "O" and kill_src(x["o"]) & g.droppers), set())
                who_ = sorted({clean(NPC[n_].get("1")) for n_ in hit_}) or g.mobs
                L.append(f"    >>|cRXP_WARN_Optional: only if |r{tag}|cRXP_WARN_ dropped for you (a chance drop from |r" + join_and([f"|cRXP_ENEMY_{P_(n)}|r" for n in who_[:3]]) +
                         "|cRXP_WARN_). Without it this step skips itself.|r")      # the kill step before may have been optional or for one class
                L.append(f"    .use {g.id} >>|cRXP_WARN_Use|r {tag} |cRXP_WARN_in your bags to start the quest|r")
            elif g.kind == "item":
                tag = f"{{icon:{g.id}}}[|cRXP_LOOT_{g.name}|r]"
                src_ = ("Kill " + join_and([f"|cRXP_ENEMY_{P_(n)}|r" for n in g.mobs]) + f" until one drops {tag}") if g.mobs else \
                       (f"Open the |cRXP_PICK_{join_and(g.objs)}|r for {tag}")
                L.append(f"    >>{src_}")
                L.append(f"    .use {g.id} >>|cRXP_WARN_Use|r {tag} |cRXP_WARN_in your bags to start the quest|r")
                for x in credit_.get(id(s), ()):       # the same kill counts for a quest already in the log
                    L.append(f"    >>|cRXP_WARN_This kill also counts for {quests[x['q']]['name']}.|r")
                    L.append(f"    .complete {x['q']},{x['o']['idx']} --{quests[x['q']]['name']}: {x['o']['label'][:40]}")
                for nm in g.mobs:
                    if OKNAME(nm): L.append(f"    .mob {nm}")
            else:
                if gi in side: L += ["    >>|cRXP_WARN_" + m_ + "|r" for m_ in TRY_TEXT(gi, grp)]
                if g.kind == "npc" and g.id in NPC_NOTES and not (gi in side and g.trust != "ok"): L.append(f"    >>|cRXP_WARN_{NPC_NOTES[g.id]}|r")
                if g.kind == "npc" and g.id in NPC_USE: L.append(USE_LINE(g))
                L.append((f"    >>{TALK_ICON}Talk to |cRXP_FRIENDLY_{g.name}|r" if g.trust == "ok" else
                          f"    >>{TALK_ICON}Try to talk to |cRXP_WARN_{g.name}|r") if g.kind == "npc" else f"    >>Click the |cRXP_PICK_{g.name}|r")
            for t in grp:
                v = quests[t["q"]]
                if t["kind"] == "T":
                    xp = f" (+{t['xp']:,} XP)" if t["xp"] else (f" (+{t['dxp']:,} XP, extra for {char_words(v['who'])}: not in the numbers of the first step)"
                                                              if t.get("dxp") and v.get("extra") else
                                                              f" (+{t['dxp']:,} XP, extra: not counted in the plan)" if t.get("dxp") else "")
                    tid = f"-{v['id']},1" if (v["inbound"] and v["outside"]) else str(v["id"])
                    if v["id"] in pending_text:
                        L.append("    >>|cRXP_WARN_" + v["name"] + " (quest text):|r " + pending_text.pop(v["id"])[:400])
                    L.append(f"    .turnin {tid} >>Turn in {v['name']}{xp}")
                else:
                    req = f" (requires level {v['req']})" if v["req"] >= t["level"] and v["req"] > 1 else ""
                    L.append(f"    .accept {v['id']}{',1' if v['soft'] == 'pvp' else ''} >>Accept {v['name']}{req}" + (" (you have the items for it)" if v["ah_items"] else
                                                                                 " (started by the item)" if v["rare_item"] and g.kind == "item" else
                                                                                 f" (shown only while you carry {clean((ITEM.get(v['rare_item'][0]) or {}).get('1'))})" if v["rare_item"] else
                                                                                 " (only offered after its lead-in quest)" if t["gate"] else ""))
                    if gi in side and not side[gi]["follows"] and g.kind == "npc" and v["soft"] != "pvp":
                        L.append(f"    .isQuestOffered {g.id},{v['id']}")     # closes the step when the NPC's quest list lacks it
                    if v["id"] in ACCEPT_NOTES: L.append(f"    >>|cRXP_WARN_{ACCEPT_NOTES[v['id']]}|r")
                L += step_notes(v, t, t["kind"], noted)       # quest notes, time limits and "nothing is known" texts, on every step of the quest
            if g.kind == "npc" and OKTARGET(g.name): L.append(f"    .target {g.name}")
        else:
            names = list(dict.fromkeys(nm for t in grp for nm in t["o"]["names"]))[:4]
            kinds = {t["o"]["kind"] for t in grp}
            if kinds <= {"creature", "killcredit"}: verb = "Kill"   # (wording is built per objective below)
            elif "mixed" in kinds: verb = "Do every objective of the quest here:"
            elif kinds == {"object"}: verb = "Click"
            elif kinds == {"event"}: verb = "Go to the marked spot:"
            else: verb = "Get what you need from"
            est = sum(t["kills"] for t in grp) + own_ow[gi][0]       # (with the kills one of its steps makes for another on the way)
            tail = f" (about {est} kills, +{sum(t['kxp'] for t in grp) + own_ow[gi][1]:,} XP)" if est else ""
            first_obj_ = len(L)
            L += ["    >>" + ln for ln in objective_lines(grp)]
            for i_ in dict.fromkeys(t["q"] for t in grp): L += step_notes(quests[i_], grp[0], "O", noted)
            said_one_ = set()              # one line per mob, also when two quests on the step want it
            for t in grp:                  # a drop from one named mob with one spawn: say what to do when he is not there
                src_ = t["o"].get("src") or []
                if len(src_) == 1 and spawn_count(NPC[src_[0][0]]) <= 1 and not t["o"].get("talk") and src_[0][0] not in said_one_:
                    said_one_.add(src_[0][0])
                    if (t["o"].get("count") or 1) <= 1:
                        L.append(f"    >>|cRXP_WARN_{clean(NPC[src_[0][0]].get('1'))} has a single spawn point. If it is not there, it was killed a moment ago: "
                                 "wait, or skip this step by hand and come back.|r")
                    else:       # many kills of a mob the data records once (new Forever NPCs): the record is not the camp
                        L.append(f"    >>|cRXP_WARN_The data records only one spawn point for {P_(clean(NPC[src_[0][0]].get('1')))}; there are more of them "
                                 "than that. Search the area around the pin.|r")
            for i_ in dict.fromkeys(t["q"] for t in grp):
                if i_ in QUEST_USE:        # config: an item the quest's work needs that the data does not tie to it
                    iu_ = QUEST_USE[i_]; L.append(f"    .use {iu_} >>|cRXP_WARN_Use|r {{icon:{iu_}}}[|cRXP_LOOT_{clean((ITEM.get(iu_) or {}).get('1')) or iu_}|r] |cRXP_WARN_when the note above says|r")
                txt_ = clean(" ".join(x for x in (quests[i_]["q"].get("8") or []) if x))
                given_ = clean((ITEM.get(quests[i_]["q"].get("11")) or {}).get("1"))      # an item handed over with the quest is there to be used
                if quests[i_]["q"].get("11") in [e_[0] for e_ in (pos(quests[i_]["q"].get("10"), 2) or [])]: given_ = ""   # unless it is what you bring back
                if quests[i_]["q"].get("11") in (pos(quests[i_]["q"].get("2"), 2) or []): given_ = ""   # or the item that started the quest (Flute of Xavaric: you carry it back)
                if given_ and re.search(r"\b(?:bring|return|take|deliver|give)\b[^.]{0,80}\b" + re.escape(given_), txt_, re.I): given_ = ""   # one you hand in (Hildelve's Journal)
                # or the item an NPC of the quest needs before he talks (Dartol's Rod for Krolg): his own steps carry it
                if quests[i_]["q"].get("11") in {NPC_USE.get(g_.id) for g_ in quests[i_]["starts"] + quests[i_]["ends"] if g_.kind == "npc"}: given_ = ""
                # the item the quest handed over gets its button even where the text is already on the step
                btn_ = (f"    .use {quests[i_]['q'].get('11')} >>|cRXP_WARN_Use|r {{icon:{quests[i_]['q'].get('11')}}}[|cRXP_LOOT_{given_}|r] |cRXP_WARN_where the quest text says|r"
                        if given_ and i_ not in staged_done and not any(t["o"]["kind"] == "blind" or t["o"].get("noobj") for t in grp if t["q"] == i_) else None)
                if i_ in NOTES or i_ in staged_done or not (STAGED.search(txt_) or given_) or any(t["o"]["kind"] == "blind" or t["o"].get("noobj") or all(x.get("spell") for x in (t["o"].get("subs") or [t["o"]])) for t in grp if t["q"] == i_):
                    if btn_: L.append(btn_); staged_done.add(i_)
                    continue
                if any(t["o"].get("talk") and t["o"]["talk"][0] != "the marked spot" and not re.search(r"\b(speak|talk)", t["o"].get("qtext") or "", re.I)
                       for t in grp if t["q"] == i_ and not t["o"].get("subs")):
                    staged_done.add(i_)                                 # the "At X: <quest text>" line of this step already carries it
                    if btn_: L.append(btn_)
                    continue
                staged_done.add(i_)
                L.append(f"    >>|cRXP_WARN_{quests[i_]['name']} " + ("has several stages" if STAGED.search(txt_) else f"gives you {given_} to use") +
                         f". Quest text:|r {clip(txt_, 360)}")
                if given_:      # the item button for what the quest handed you (Banner of Ironforge)
                    gid_ = quests[i_]["q"]["11"]
                    L.append(f"    .use {gid_} >>|cRXP_WARN_Use|r {{icon:{gid_}}}[|cRXP_LOOT_{given_}|r] |cRXP_WARN_where the quest text says|r")
            if est:
                paid, counted = sum(t.get("dxp", 0) for t in grp) + own_ow[gi][1], sum(t["kxp"] for t in grp) + own_ow[gi][1]
                note = (f", +{paid:,} XP" if paid == counted else
                        f", +{paid:,} XP (extra: optional quest, not counted in the plan)" if counted == 0 else
                        f", +{paid:,} XP ({counted:,} counted in the plan, the rest is from an optional quest)") if paid else \
                       " (these mobs are too far below your level to give XP)"
                # "about N kills, +X XP" stays in one piece: the level replay reads the step's kills from it
                left_ = "; the rest are the ones on the way" if any(t.get("owcut") for t in grp) else ""
                kl_ = f" |cRXP_WARN_(about {est} kill{'s' if est != 1 else ''}{note.replace(' (', '; ').rstrip(')')}{left_})|r"
                if first_obj_ < len(L) and L[first_obj_].startswith("    >>"): L[first_obj_] += kl_
                else: L.append(f"    >>|cRXP_WARN_About {est} kill{'s' if est != 1 else ''}{note}{left_}|r")
            elif all(t.get("gone") for t in grp):        # (only when nothing else is left on the stop: a pylon to click keeps it)
                L.append("    >>|cRXP_WARN_The guide has you kill these on the way here: if you did, this step skips itself.|r")
            elif any(t.get("gone") or t.get("owcut") for t in grp):     # (the stop stays for its other work, or for the kills it makes on the way itself)
                L.append("    >>|cRXP_WARN_The guide has you kill these on the way here: if you did, they are done.|r")
            for t in grp:
                v, o = quests[t["q"]], t["o"]
                # the addon rejects .complete without an objective number, so a merged step lists each one
                for ix in (o.get("idxs") or [o["idx"]]):
                    L.append(f"    .complete {v['id']},{ix} --{v['name']}: {o['item'] or ', '.join(o['names'])}")
            # a stackable item that other quests in the log want too: the bags must hold all their copies
            sn_ = {}
            for t in grp:
                for e_, nm_, tot_, oth_ in stack_needs_.get(id(t), ()):
                    if tot_ > sn_.get(e_, (0,))[0]: sn_[e_] = (tot_, nm_, sorted(set(oth_) | set(sn_.get(e_, (0, 0, []))[2])))
            for e_ in sorted(sn_):
                tot_, nm_, oth_ = sn_[e_]
                L.append(f"    >>|cRXP_WARN_Collect {tot_}|r {{icon:{e_}}}[|cRXP_LOOT_{nm_}|r] |cRXP_WARN_in all, for {join_and(list(dict.fromkeys(oth_)))}: "
                         f"each hand-in takes its own copies.|r")
                L.append(f"    .collect {e_},{tot_} --{nm_} ({tot_}, for every quest in your log that wants it)")
            for nm in list(dict.fromkeys(m for t in grp for m in t["o"]["mobs"]))[:4]:
                if OKNAME(nm): L.append(f"    .mob {nm}")
    if k != len(parts): L += END_HS
    if k == len(parts):
        back = [v for v in z["carried"] if v["ends"]]
        for v in back:
            g = v["ends"][0]
            L += ["step", f"    .isQuestComplete {v['id']}", f"    .goto {AREA2MAP[g.pts[0][2]]},{g.pts[0][0]:.1f},{g.pts[0][1]:.1f}",
                  f"    >>{TALK_ICON + 'Talk to' if g.kind == 'npc' else 'Click'} |cRXP_FRIENDLY_{g.name}|r",
                  f"    .turnin {v['id']} >>Turn in {v['name']} " + ("(shown because your quest log marks it complete)" if v.get("uncertain") else
                                                                    f"(objectives are outside {z['name']})")]
            if g.kind == "npc" and OKTARGET(g.name): L.append(f"    .target {g.name}")
        L += END_HS                            # after the hand-ins above, before the city errands on the way out
    if True:                                   # every part ends with the city errands of the quests it picked up
        # Quests that end in a city on the way to the next guide: handed in there, and what the same NPC then offers is
        # taken along if a later guide hands it in. Shown only to a character who carries the quest; counts no XP here.
        # A quest picked up in an earlier part leaves the zone with that part: its errand stands at the end of that
        # part, before the guide that comes next (Seeking Wisdom at the end of Duskwood part 1, The Doomed Fleet for Wetlands).
        errands = part_errands(z, P, k)
        nxt_ = NEXT_GUIDE.get(P["title"]) or (parts[k]["title"] if k < len(parts) else None)
        for v in errands:                     # side steps: they never hold the guide; the closing step below does the waiting
            town, g = v["city_end"]
            xp_ = adjusted_xp(v["id"], P["end"])
            L += ["step", f"    #completewith czgcity{k}", f"    .isOnQuest {v['id']}", f"    .goto {AREA2MAP[g.pts[0][2]]},{g.pts[0][0]:.1f},{g.pts[0][1]:.1f}",
                  f"    >>|cRXP_WARN_{errand_way(z['name'], k, town, nxt_)}|r " + (TALK_ICON + "Talk to" if g.kind == "npc" else "Click the") + f" |cRXP_FRIENDLY_{g.name}|r",
                  f"    .turnin {v['id']} >>Turn in {v['name']}" + (f" (+{xp_:,} XP, extra: not counted in the plan)" if xp_ else "")]
            for f_ in sorted(Q):
                qf = Q[f_]
                if v["id"] not in (qf.get("13") or []) + [abs(x) for x in (qf.get("12") or [])] or g.kind != "npc" or g.id not in (pos(qf.get("2"), 0) or []): continue
                if eligible(f_, qf) or len((qf.get("12") or [])) > 1: continue
                # a taker must come after the part the errand stands at (this part's own chain position)
                # (The Doomed Fleet was taken at the end of Duskwood part 2 for the Wetlands guide, which the chain has done by then)
                end_ = ((GUIDE_PARTS.get(z["name"]) or {}).get(k, GUIDE_LAST.get(z["name"], GUIDE_LEVEL.get(z["name"], 99))), z["name"])
                takers = sorted((b for b in GUIDE_HANDS.get(f_, ()) if guide_order(b) > end_), key=guide_order)
                if takers: L.append(f"    .accept {f_} >>Accept {clean(qf.get('1'))} (handed in by the {takers[0]} guide)")
            if g.kind == "npc" and OKTARGET(g.name): L.append(f"    .target {g.name}")
        if errands:
            towns = join_and(list(dict.fromkeys(v["city_end"][0] for v in errands)))
            L += ["step", f"    #label czgcity{k}", "    .isOnQuest " + ",".join(str(v["id"]) for v in errands),
                  f"    +|cRXP_WARN_End of the guide. The hand-ins in {towns} listed with this step are optional: "
                  "this step closes by itself when they are done. To leave them out, tick this box.|r"]
    if k == len(parts) and TAIL.get(z["name"]):
        L += [re.sub(r"\{map:(\d+)\}", lambda m: str(AREA2MAP[int(m.group(1))]), ln) for ln in TAIL[z["name"]]]
    # class training on the way to the next guide: one side step per class, open until the guide's closing tick step (a
    # side step still open at the end would keep the next guide from loading)
    for cls_, npc_, name_, pt_, extra_, via_ in CLASS_STOPS.get((z["name"], k), []):
        L += [f"step << {cls_}", f"    #completewith czgend{k}"] + trainer_lines(name_, pt_, extra_, "on the way to the next guide", via_)
        _END_NEEDED.add((z["name"], k))
    if tail_open or (z["name"], k) in _END_NEEDED:      # side steps still open at the end close with the step before the last one
        L += ["step", f"    #label czgend{k}", "    #czgnote end",
              f"    +|cRXP_WARN_End of {P['title']}.|r Optional steps are still open above: do the ones you can, then click this line to finish.",
              "step", "    #czgnote end", f"    >>End of {P['title']}."]
    # an objective line of a gated quest ticks itself off when the quest is not in the log (.complete -id), so a
    # shared kill step never waits for a quest the game refused. Not inside side steps, which must stay open.
    keep_ = {groups[gi][0]["q"] for gi in drop if NOTE(groups[gi][0]) and groups[gi][0]["q"] in drop[gi]}
    out_, in_try = [], False
    for n_, ln in enumerate(L):
        if ln.startswith("step"): in_try = False
        elif ln.startswith("    #czgtry"): in_try = True
        m_ = re.match(r"    \.complete (\d+),", ln)
        if m_ and not in_try and quests.get(int(m_.group(1)), {}).get("gated") and int(m_.group(1)) not in keep_:
            ln = "    .complete -" + ln[len("    .complete "):]
        m_ = re.match(r"    \.isOnQuest (\d+)$", ln)
        if m_ and int(m_.group(1)) in keep_ and out_ and out_[-1] == "step" and L[n_ + 1].startswith("    #completewith"): continue
        out_.append(ln)
    L = out_
    L = band_lines(L, z, P)          # a level statement on every kill step more than 2 levels above the plan
    L = char_filter(L, quests)       # every line that gives, does or hands in a quest is shown only to who can take it
    L += ["]]))", ""]
    return "\n".join(L)

_ELEM = re.compile(r"    \.(accept|turnin|complete|collect)\s+(-?\d+)(?:,(\d+))?(?:,(\d+))?")
def char_filter(L, quests):
    """Race and class filters on the written guide. A step whose quest lines (.accept, .turnin, .complete, and the
    quest of a .collect) are all for some races or classes gets their filter after "step <<"; in a step that also holds
    a quest for everyone, each limited line gets its own "<< filter" (GuideLoader.lua:991-995 reads it on any line;
    before the line's "--" comment, which the loader strips first). Gate lines (.isOnQuest ...) are never filtered."""
    def who(q_):
        if q_ in quests: return quests[q_].get("who", "")
        return char_tag(char_combos(q_)) if q_ in Q else ""
    out, blk = [], []
    def flush():
        if not blk: return
        hdr, body = blk[0], blk[1:]
        refs = []
        for n_, ln in enumerate(body):
            m_ = _ELEM.match(ln)
            if not m_: continue
            q_ = abs(int(m_.group(2))) if m_.group(1) != "collect" else (int(m_.group(4)) if m_.group(4) else None)
            if q_ is not None: refs.append((n_, who(q_)))
        if refs and hdr.startswith("step"):
            base = hdr.split(" << ", 1)[0]
            if all(w for _, w in refs): hdr = base + " << " + "/".join(dict.fromkeys(w for _, w in refs))
            else: hdr = base                     # a quest for everyone is in it: the step is for everyone
            htag = hdr.split(" << ", 1)[1] if " << " in hdr else ""
            for n_, w in refs:
                ln = body[n_]
                if w and w != htag and " << " not in ln:
                    i_ = ln.find(" --")
                    body[n_] = (ln[:i_] + " << " + w + ln[i_:]) if i_ >= 0 else ln + " << " + w
        out.extend([hdr] + body)
    for ln in L:
        if ln.startswith("step"): flush(); blk[:] = [ln]
        elif blk: blk.append(ln)
        else: out.append(ln)
    flush()
    return out

# An NPC with no faction mark that a quest lists as a creature to kill (objective marker 0) is a mob for that quest even
# if it gives quests to someone else (Fleet Master Firallon: Bloodsail quests, and a kill target of The Bloodsail Buccaneers).
KILL_TARGET_IDS = {e[0] for _q in Q.values() for e in (pos(_q.get("10"), 0) or [])
                   if isinstance(e, list) and len(e) > 2 and not isinstance(e[0], list) and not e[2]}
NOT_MOB_NAMES = {}
for _i, _n in NPC.items():
    _k = clean(_n.get("1"))
    if _k: NOT_MOB_NAMES[_k] = NOT_MOB_NAMES.get(_k, True) and not_a_mob(_n) and not (_n.get("13") is None and _i in KILL_TARGET_IDS)
NOT_MOB_NAMES = {k_ for k_, v_ in NOT_MOB_NAMES.items() if v_} | {P_(k_) for k_, v_ in NOT_MOB_NAMES.items() if v_}
MAYBE = re.compile(r"\.(?:isQuestTurnedIn|isOnQuest|itemcount|isQuestOffered|reputation|isQuestComplete|questcount)\b|#czgtry\b")

def validate(z, P, text, state):
    """Structural and level checks on one generated guide part. Returns a list of problems.
    Besides syntax and order it checks, step by step, what a player following only this part has in the quest log:
    no ungated pickup may need a hand-in this part does not contain; no objective or hand-in may be asked of a quest
    that is not surely held unless the step is gated; a quest with work is not handed in next to its pickup; a timed
    quest has nothing but its own steps between pickup and hand-in; a kill line never names an Alliance NPC."""
    probs, quests = [], z["quests"]
    acc, tur = state["acc"], state["tur"]
    sure, here = set(), set()           # quests surely in the log now; quests surely handed in during this part
    at_acc, at_tur, work_at, kinds = {}, {}, collections.defaultdict(list), []
    for n, st in enumerate(text.split("\nstep")[1:]):
        side = "#completewith" in st
        if "#completewith czgcity" in st:          # a city errand's hand-in is the delivery trip itself
            for x_ in re.findall(r"\.turnin -?(\d+)", st): work_at[int(x_)].append(n)
        on = {int(x) for x in re.findall(r"\.isOnQuest (\d+)", st)} | {int(x) for x in re.findall(r"\.isQuestComplete (\d+)", st)}
        was = {int(x) for x in re.findall(r"\.isQuestTurnedIn (\d+)", st)}
        maybe = bool(MAYBE.search(st))
        try_ = "#czgtry" in st          # a side step: it closes by itself, so what it asks for need not be sure
        kinds.append("side" if side else "hs" if "\n    .hs " in st else "step")
        for line in st.split("\n"):
            m = re.match(r"\s*\.goto (\d+),([\d.]+),([\d.]+)", line)
            if m and not (0 <= float(m.group(2)) <= 100 and 0 <= float(m.group(3)) <= 100): probs.append("bad coords: " + line)
            m = re.match(r"\s*\.accept (\d+)", line)
            if m:
                i = int(m.group(1))
                if "accept_level" not in quests.get(i, {}): acc.add(i); continue      # hand-written closing steps (config "tail")
                q = quests[i]["q"]
                if i in acc: probs.append(f"accepted twice: {i}")
                pre = q.get("13") or []
                if pre and not quests[i]["cond"] and not any(p in tur for p in pre): probs.append(f"accept {i} before prerequisite")
                if pre and not try_ and not any(p in here for p in pre) and not any(p in was for p in pre):
                    probs.append(f"ungated accept {i}: needs a hand-in ({pre[0]}) this guide does not surely contain")
                for p2 in [abs(g) for g in (q.get("12") or [])]:
                    if not quests[i]["cond"] and p2 not in tur: probs.append(f"accept {i} before group prerequisite {p2}")
                    if p2 not in here and p2 not in was and not try_:
                        probs.append(f"ungated accept {i}: needs a hand-in ({p2}) this guide does not surely contain")
                if quests[i]["accept_level"] < quests[i]["req"]: probs.append(f"accept {i} below its required level")
                y_ = q.get("34")            # offered only with Y in the log or handed in
                if y_ and y_ not in acc and y_ not in on and y_ not in was: probs.append(f"accept {i} before {y_}, which it needs in the log (field 34)")
                y_ = q.get("33")            # not offered once Y is handed in
                if y_ and y_ in tur: probs.append(f"accept {i} after the hand-in of {y_}, which ends its offer (field 33)")
                acc.add(i); at_acc.setdefault(i, n)
                if not maybe: sure.add(i)
            m = re.match(r"\s*\.turnin (-?)(\d+)", line)
            if m:
                i = int(m.group(2))
                if i not in quests: continue
                if i not in acc and not quests[i]["inbound"]: probs.append(f"turn-in {i} before accept")
                if i in tur and i not in on: probs.append(f"turned in twice: {i}")
                if quests[i].get("soft") == "repgoal" and not re.search(rf"\.isQuestComplete {i}\b", st):
                    probs.append(f"hand-in {i} asks for a reputation standing but is not gated on .isQuestComplete")
                if i not in sure and i not in on and not try_ and not m.group(1) and "accept_level" in quests[i]:
                    probs.append(f"hand-in {i} is not gated, but the quest is not surely in the log")
                tur.add(i); at_tur.setdefault(i, n)
                if i in sure and not maybe: here.add(i)
                sure.discard(i)
            if re.match(r"\s*\.complete \d+\s*(--|$)", line): probs.append("objective line without an objective number: " + line.strip())
            m = re.match(r"\s*\.complete (-?)(\d+)", line)
            if m:
                i = int(m.group(2))
                if i not in acc and not quests[i]["inbound"]: probs.append(f"objective {i} before accept")
                if try_ or (side and i in on): work_at[i].append(n)   # a "follow" side step, or an optional elite kill step, holds the work
                if not side:
                    work_at[i].append(n)
                    if i not in sure and i not in on and not m.group(1): probs.append(f"objective line for {i}, which is not surely in the log, in an ungated step")
            if line.lstrip().startswith("+") and on: 
                for i in on: work_at[i].append(n)                                     # a step the player ticks off himself
            if "Kill |cRXP_ENEMY_" in line:
                for nm in re.findall(r"\|cRXP_ENEMY_(.*?)\|r", line.split(". Loot them")[0]):
                    if nm in NOT_MOB_NAMES: probs.append(f"kill line names {nm}, who is friendly to the Alliance or an NPC you talk to")
            if line.count("|c") != line.count("|r"): probs.append("unbalanced colour codes: " + line)
    for i, a in sorted(at_acc.items()):
        v = quests[i]
        if i not in at_tur: continue
        b = at_tur[i]
        between = [n for n in range(a + 1, b) if kinds[n] == "step"]
        tail_ = any(re.match(rf"\s*\.turnin -?{i}\b", l) for l in TAIL.get(z["name"], []))   # a hand-written closing step is the trip itself
        if (v["objs"] or v.get("uncertain")) and not v["ah_items"] and not any(a <= n <= b for n in work_at[i]) and not between and not tail_:
            probs.append(f"hand-in of {i} follows its pickup with no step for its work")
        if v.get("timed") and (not v.get("tmin") or v["tmin"] <= 30) and any(n not in work_at[i] for n in between):
            probs.append(f"timed quest {i} has other steps between pickup and hand-in")
    # replay the XP: the level the guide claims must follow from the XP it lists
    lvl, bank = P["arrive"], 0
    for s in P["steps"]:
        bank += s["xp"] + s["kxp"] + s.get("owxp", 0)
        while lvl < 60 and bank >= XP_TO_NEXT[lvl]: bank -= XP_TO_NEXT[lvl]; lvl += 1
    if lvl != P["end"]: probs.append(f"level replay gives {lvl}, guide says {P['end']}")
    return probs

# ---- Levels, visits and the chain of guides ----
# One character does the guides of both continents in one sequence. A guide starts at the level the guides before it
# leave that character at, or at the lowest level its own quests allow if that is higher. XP missing in between is
# ground at the model's rate and charged to the plan. Which guide comes next, which guides are left out and which zones
# are done in two visits is whatever takes that character from the end of the starting zone to level 60 in the least
# model time (guide time + travel between guides + grinding). Nothing here is a hand-set level.
TWO_VISITS = {"Stranglethorn Vale", "Riverglades", "Duskwood", "Wetlands", "Redridge Mountains", "Ashenvale"}
# ^ the zones split into an early and a late guide by choice (Ashenvale already had two). Any other zone whose quests fall
# into level bands several levels apart may be split the same way when the whole run gains; those splits are listed
# apart with their gain (report.json "splits") so that each can be refused: name the zone in "one_visit" in a config
# file or in CZG_ONE_VISIT and it stays one guide.
ONE_VISIT = set(_CFG.get("one_visit", [])) | {x.strip() for x in _os.environ.get("CZG_ONE_VISIT", "").split(",") if x.strip()}
CHAIN_MIN_GAIN_MIN = float(_os.environ.get("CZG_MIN_GAIN", "0"))     # a guide stays in the chain only if the run gains this many minutes
# Pure grinding (a gap before a guide, or after the last one) counts this many times in the chain search's score, so that a
# plan with more quest content and less grinding wins even when it is a little slower; the hours reported stay real.
# 1.25 takes about 40 minutes more over the run for about 6 hours less pure grinding (Stonetalon, Thousand Needles and
# Shen'dralas come back into the chain).
GRIND_WEIGHT = float(_os.environ.get("CZG_GRIND_WEIGHT", "1.25"))
GAP_TIE_MIN = 5.0                                                     # plans this close: the one with the shortest single grind wins
CHAIN_TIE_MIN = float(_os.environ.get("CZG_TIE", "10"))              # ties go to questing: guides left out are put back while the whole run
                                                                      # stays within this many minutes of the best plan found (the size of the
                                                                      # assumed travel times; grinding is charged at an ideal rate nobody reaches)
RETURN_LATE = 1                                                       # a second visit is planned at most this many levels after it opens
TRAVEL_SAME_MIN = float(_os.environ.get("CZG_TRAVEL_SAME", "8"))    # assumed: minutes from one guide's zone to the next on one continent
TRAVEL_SEA_MIN = float(_os.environ.get("CZG_TRAVEL_SEA", "20"))     # assumed: the same when a boat or tram crossing is needed
GRIND_EFF = float(_os.environ.get("CZG_GRIND_EFF", "1.0"))          # grinding a gap: share of the model's one same-level kill per KILL_SEC
ENTRY_SPAN = 8                                                        # arrival levels tried per zone: the lowest its quests allow, to that + 8
ENTRY_MIN = {str(k): v for k, v in _CFG.get("entry_min", {}).items()}   # zone name -> [level, "reason"]: never plan the zone below this level
# zone name -> [lowest, highest, "reason"]: the chain enters the zone at one of these levels only (a settled arrival level)
ENTRY_LEVELS = {str(k): (int(v[0]), int(v[1])) for k, v in _CFG.get("entry_levels", {}).items()}
# Grinding a gap is neutral in the search's score (it costs its grind time and saves the same), so the
# search could ask for a guide several levels above the level the chain reaches and leave the character a long grind
# before it (Hinterlands -> Blasted Lands 52: 468,853 XP, 16.8 h). A guide is planned for an arrival level that needs
# more than CHAIN_MAX_GAP_MIN of grinding only when no lower arrival level of that zone is open; the grind the run
# still needs then falls where the guides' own levels force it, or after the last guide.
# Off by default (0): a full build with 60 min moved the 468,853 XP gap from Blasted Lands to Un'Goro (the
# zones' own lowest arrival levels force it: build_zone's soft rule "quest level at most 3 above you"), opened new gaps
# before Swamp of Sorrows (6.1 h) and Stranglethorn part 2 (13.1 h) and made the run 1.4 h longer.
CHAIN_MAX_GAP_MIN = float(_os.environ.get("CZG_MAX_GAP", "0"))
# Zones the chain may only visit after other zones (the way in needs something learned there), and zones kept out
# of the chain as side guides, with the reason their first step gives. Config: "chain_after": {"zone": ["zone", ...]},
# "chain_exclude": {"zone": "reason"}.
CHAIN_AFTER = {str(k): sorted(str(x) for x in v) for k, v in _CFG.get("chain_after", {}).items()}
CHAIN_EXCLUDE = {str(k): str(v) for k, v in _CFG.get("chain_exclude", {}).items()}
# A closing step asks for the next guide's planned level only when the grind to it is short; above
# this the step asks only for the level the next guide's quests need and says how big the rest of the gap is.
LONG_GRIND_MIN = 60
DUNGEON_GROUP = "Zero Dollar XP Dungeon Quests (A)"    # the in-game group of the dungeon guide file
# The dungeon quest guides (group "Zero Dollar XP Dungeon Quests (A)", generator/dungeons): level range
# and name as in their titles (dungeon guide build 874420c26aad). A closing step with a gap names those that fit.
DUNGEON_GUIDES = [(13, 18, "The Hall of Thanes"), (17, 26, "The Deadmines"), (15, 20, "Ruins of Lordaeron"), (17, 24, "Wailing Caverns"),
                  (24, 32, "Blackfathom Deeps"), (24, 32, "The Stockade"), (24, 29, "Excavation Site: Wetlands"),
                  (29, 38, "Gnomeregan"), (28, 33, "City of Dalaran"), (29, 38, "Razorfen Kraul"), (34, 45, "Scarlet Monastery"),
                  (35, 40, "The Drowned City"), (37, 46, "Razorfen Downs"), (41, 51, "Uldaman"), (40, 45, "Krol'dok Stronghold"),
                  (44, 54, "Zul'Farrak"), (46, 55, "Maraudon"), (48, 53, "Alcaz Prison"), (50, 56, "The Temple of Atal'Hakkar"),
                  (52, 60, "Blackrock Depths"), (55, 60, "Blackmaw Hold"), (55, 60, "Blackrock Spire"), (56, 60, "Dire Maul"),
                  (58, 60, "Scholomance"), (58, 60, "Stratholme")]
# Dungeon quest guides that pay for a player in a group, measured against grinding with the chain planner (each offered as
# an optional stop at its level): (band low, band high, name, level it joins the chain, quest XP that no zone guide gives,
# minutes with the walking its guide does, its runs and 15 minutes a run to form a group, pays at the model's grind rate).
# Without "pays" it pays only when grinding is slower than the model's (at 75% of it). Below level 40 none pays.
GAP_DUNGEONS = [(41, 51, "Uldaman", 41, 80000, 135, True), (52, 60, "Blackrock Depths", 52, 150000, 330, True),
                (46, 55, "Maraudon", 47, 45000, 170, False), (56, 60, "Dire Maul", 58, 70000, 190, False),
                (58, 60, "Stratholme", 58, 135000, 275, False), (58, 60, "Scholomance", 59, 140000, 335, False)]
SLOW_GRIND = 0.75         # "with eating and drinking": the share of the model's grind rate the closing lines also quote
XP_AT = [0, 0]
for _l in range(1, 60): XP_AT.append(XP_AT[-1] + XP_TO_NEXT[_l])      # XP_AT[L] = total XP at the start of level L
XP_60 = XP_AT[60]
def xp_pos(level, pct=0.0): return XP_AT[level] + (XP_TO_NEXT[level] * pct if level < 60 else 0)
def level_of(x):
    L = 1
    while L < 60 and XP_AT[L + 1] <= x: L += 1
    return L, ((x - XP_AT[L]) / XP_TO_NEXT[L] if L < 60 else 0.0)
def grind_rate(level):
    """XP per second killing mobs of your own level: the model's grind rate. The time per kill includes the walk between
    mobs (GRIND_WALK) when the costing model defines one."""
    return mob_xp(level, level) / (KILL_SEC + globals().get("GRIND_WALK", 0)) * GRIND_EFF
_GRIND_T = [0.0, 0.0]
for _l in range(1, 60): _GRIND_T.append(_GRIND_T[-1] + XP_TO_NEXT[_l] / grind_rate(_l))
def grind_time_to(x):
    L = level_of(x)[0]
    return _GRIND_T[L] + ((x - XP_AT[L]) / grind_rate(L) if L < 60 else 0.0)
def grind_secs(x0, x1): return max(0.0, grind_time_to(min(x1, XP_60)) - grind_time_to(min(x0, XP_60)))
def lvl_text(x):
    L, f = level_of(x)
    return f"{L} ({f * 100:.0f}%)" if L < 60 else "60"

# ---- Build cache (CZG_CACHE=<directory>; off when unset or empty) --------------------------------------------------
# Every planning build (task_first, task_plan: a zone's summary at one arrival level, drop rounds included) and every
# final zone build (full) is kept on disk under a key that holds everything that can change its result:
#  - the inputs (_cache_static): this file's source, every file the generator has opened for reading (configs, the
#    decoded database, the QuestieDB/Questie/addon files: recorded by the open() above), the value of every
#    environment variable this file names, the data paths and the Python version;
#  - the unit and its arguments (zone, areas, arrival levels, quests excluded);
#  - the cross-guide tables the build reads (_CACHE_KEYED: quest ownership EXCLUSIVE_TAKEN, the guide index
#    GUIDE_LEVEL/HANDS/TAKES/AREAS, the other build's guides EXTERNAL, INDEX_ON), in their iteration order.
# Two globals change while builds run and are read by later builds in the same process; they are recorded instead:
#  - UNIQUE_NAMES (only `in` and add() are ever used on it): every membership answer a unit got before adding the name
#    itself is stored and must be the same for a stored result to be used; its additions are applied again on a hit;
#  - BUY_FROM (only written by builds, read by emit_part): the writes are applied again on a hit, in order.
# Anything else a unit could read is checked, not trusted (_cache_guard): every other global the build code can reach
# (found from the bytecode) must be exactly as it was when the cache started, except the memo tables in _CACHE_PURE,
# whose entries are pure functions of their key and the read-only data (checked against fresh recomputation). If a
# check fails, or a unit touches UNIQUE_NAMES/BUY_FROM another way or changes a keyed table, nothing is stored or used
# from then on in that process: a miss costs minutes, a wrong hit would cost a wrong guide.
# Results keep their links to the database records (persistent ids into Q/NPC/OBJ/ITEM). The final build's lazy
# z["low"] (read only by plan_zone) is not stored. Debug output (CZG_DEBUG, CZG_DEBUG_MV, CZG_ROUTE) turns the cache off.
# A log of every unit and build call goes to <out>/cache.log, a summary to <out>/cache.txt (not part of the guides).
import pickle as _pk, hashlib as _hl, types as _ty, dis as _dis, time as _time, io as _io
_CACHE_DIR = _os.environ.get("CZG_CACHE", "")
_CACHE_KEYED = ("EXCLUSIVE_TAKEN", "GUIDE_LEVEL", "GUIDE_HANDS", "GUIDE_TAKES", "GUIDE_TAKES_SURE", "GUIDE_AREAS", "EXTERNAL", "INDEX_ON")
_CACHE_RECORDED = ("UNIQUE_NAMES", "BUY_FROM")
_CACHE_PURE = ("_YC", "_TMEMO", "_AXP", "_HOSTILE", "_TRUST", "_STRAY", "_COPIED", "_QENT", "_ZONE_NAMES", "_NPCQ", "_QNPC", "_QKILL", "_ITEM_BY_NAME", "_HUB", "_DANGER")
_CACHE = dict(on=bool(_CACHE_DIR) and not any(_os.environ.get(v_) for v_ in ("CZG_DEBUG", "CZG_DEBUG_MV", "CZG_ROUTE")),
              started=False, pid=None, checked_pid=None, static=None, static_files=0, names=None, base=None, pids=None,
              in_unit=False, run=None, warned=False)
def _cache_say(msg):
    if not _CACHE["warned"]: print(f"(build cache off: {msg})", file=sys.stderr, flush=True)
    _CACHE["warned"] = True
def _cache_off(msg):
    if _CACHE["on"]:
        _CACHE["on"] = False; _cache_say(msg); _cache_log(f"off {msg}")
def _cache_log(line):
    try:
        with _open0(_os.path.join(OUT, "cache.log"), "a", encoding="utf-8") as f_: f_.write(line + "\n")
    except OSError: pass
def _cenc(o, out):
    """Canonical text of a value, in iteration order (no object identities). Unknown types raise TypeError."""
    t = type(o)
    if o is None or t in (bool, int, float, str, bytes): out.append(t.__name__ + ":" + repr(o)); return
    if t in (list, tuple, set, frozenset):
        out.append(f"{t.__name__}[{len(o)}")
        for x in o: _cenc(x, out)
        out.append("]"); return
    if isinstance(o, dict) and t in (dict, collections.Counter, collections.defaultdict):
        out.append(f"{t.__name__}{{{len(o)}" + (":" + o.default_factory.__name__ if t is collections.defaultdict and o.default_factory else ""))
        for k, v in o.items(): _cenc(k, out); _cenc(v, out)
        out.append("}"); return
    raise TypeError(f"cannot key a {t.__name__}")
def _cenc_hash(o):
    out = []; _cenc(o, out)
    return _hl.sha256("\x00".join(out).encode("utf-8", "surrogatepass")).hexdigest()
_CODE_ONLY = {}
def _code_only(src):
    """The source as tokens without comments and blank lines (nothing in the generator reads its own comments)."""
    if src not in _CODE_ONLY:
        import tokenize as _tok
        _CODE_ONLY.clear()
        _CODE_ONLY[src] = repr([(t_.type, t_.string) for t_ in _tok.tokenize(_io.BytesIO(src).readline)
                                if t_.type not in (_tok.COMMENT, _tok.NL)]).encode("utf-8")
    return _CODE_ONLY[src]
def _cache_static():
    """Hash of the inputs: source, every file opened for reading so far, the environment variables named in the source."""
    if _CACHE["static"] is not None and _CACHE["static_files"] == len(_READ_FILES): return _CACHE["static"]
    h = _hl.sha256(b"czg-cache-1\x00" + sys.version.encode() + b"\x00")
    src = _open0(_os.path.abspath(__file__), "rb").read()
    h.update(_hl.sha256(_code_only(src)).digest())        # an edit to a comment, or other line ends, keeps the cache
    for p_ in sorted(set(_READ_FILES)):                 # by file name and contents (a copy elsewhere gives the same key)
        try: h.update(_os.path.basename(p_).encode() + b"\x00" + _hl.sha256(_open0(p_, "rb").read()).digest())
        except OSError: h.update(p_.encode() + b"\x00missing")
    names_ = sorted((set(re.findall(r"[\"']([A-Z][A-Z0-9_]{2,})[\"']", src.decode("utf-8"))) | {"PYTHONHASHSEED"}) - {"CZG_CACHE", "CZG_JOBS"})
    h.update(repr([(k_, _os.environ[k_]) for k_ in names_ if k_ in _os.environ]).encode())
    h.update(repr(sys.argv[1:4]).encode())
    _CACHE["static"], _CACHE["static_files"] = h.hexdigest(), len(_READ_FILES)
    return _CACHE["static"]
def _code_globals(fn_names):
    """Module globals the named functions, and every module function they call, can load (from their bytecode)."""
    g = globals(); seen, todo, out = set(), list(fn_names), set()
    while todo:
        f_ = todo.pop()
        if f_ in seen or f_ not in g: continue
        seen.add(f_); o = g[f_]
        codes = [o.__code__] if isinstance(o, _ty.FunctionType) else \
                [m_.__code__ for m_ in vars(o).values() if isinstance(m_, _ty.FunctionType)] if isinstance(o, type) else []
        while codes:
            c = codes.pop()
            codes += [k_ for k_ in c.co_consts if isinstance(k_, _ty.CodeType)]
            ins_ = list(_dis.get_instructions(c))
            by_name = any(i_.opname in ("LOAD_GLOBAL", "LOAD_NAME") and i_.argval in ("globals", "vars", "getattr") for i_ in ins_)
            for ins in ins_:
                # a name in a string counts where the code can look a global up by name (globals()["x"])
                if ins.opname in ("LOAD_GLOBAL", "LOAD_NAME", "STORE_GLOBAL", "DELETE_GLOBAL") or \
                        (by_name and ins.opname == "LOAD_CONST" and isinstance(ins.argval, str) and ins.argval in g):
                    n_ = ins.argval
                    if isinstance(g.get(n_), (_ty.FunctionType, type)): todo.append(n_)
                    elif n_ in g: out.add(n_)
    return out
_CACHE_OWN = ("_READ_FILES", "_CACHE", "_CACHE_DIR", "_CACHE_KEYED", "_CACHE_RECORDED", "_CACHE_PURE", "_CACHE_OWN", "_PIDS", "_LOW_NOT_STORED", "_HOLDS_SET", "_SPAWN_OK", "_SPAWN_TABLES", "_CODE_ONLY")
def _top_and_main_names():
    """Names bound at module level outside / inside the `if __name__ == "__main__"` block (not inside functions)."""
    import ast as _ast
    T_ = _ast.parse(_open0(_os.path.abspath(__file__), encoding="utf-8").read())
    def bound(nodes):
        out, stack = set(), list(nodes)
        while stack:
            n_ = stack.pop()
            if isinstance(n_, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)): out.add(n_.name); continue
            if isinstance(n_, (_ast.Lambda, _ast.ListComp, _ast.SetComp, _ast.DictComp, _ast.GeneratorExp)): continue
            if isinstance(n_, _ast.Name) and isinstance(n_.ctx, (_ast.Store, _ast.Del)): out.add(n_.id)
            if isinstance(n_, (_ast.Import, _ast.ImportFrom)): out |= {(a_.asname or a_.name).split(".")[0] for a_ in n_.names}
            stack += list(_ast.iter_child_nodes(n_))
        return out
    is_main = lambda n_: isinstance(n_, _ast.If) and "__main__" in _ast.unparse(n_.test)
    return bound([n_ for n_ in T_.body if not is_main(n_)]), bound([n_ for n_ in T_.body if is_main(n_)])
def _cache_guard_hash():
    return _state_hash(_CACHE["names"])          # sets compared without their order (see _canon)
def _cache_start():
    """In the main process, before the first unit: the globals to guard and their state (inherited by the workers)."""
    if _CACHE["started"] or not _CACHE["on"]: return
    _CACHE.update(started=True, pid=_os.getpid(), checked_pid=_os.getpid(), run=f"{_os.getpid()}-{_time.time():.3f}")
    g = globals()
    roots = [n_ for n_ in ("_build_zone_inner", "build_zone", "plan_zone", "task_first", "task_plan", "summary", "claims_view", "totals") if n_ in g]
    skip = set(_CACHE_KEYED) | set(_CACHE_RECORDED) | set(_CACHE_PURE) | set(_CACHE_OWN)
    top_, main_ = _top_and_main_names()
    _CACHE["names"] = sorted(n_ for n_ in _code_globals(roots) if n_ not in skip and not isinstance(g[n_], (_ty.ModuleType, re.Pattern))
                             and not (n_ in main_ and n_ not in top_))     # main's own tables: their parts a unit reads are keyed
    try: _CACHE["base"] = _cache_guard_hash()
    except Exception as e: _cache_off(f"globals cannot be checked: {e}"); return
    _os.makedirs(_CACHE_DIR, exist_ok=True)
    _cache_static()
    try: _os.remove(_os.path.join(OUT, "cache.log"))
    except OSError: pass
def _cache_guard():
    if _cache_guard_hash() != _CACHE["base"]:
        g = globals(); _cache_off("a global the builds read changed outside the key; nothing more is cached in this process"); return False
    return True
class _NamesRec:
    """UNIQUE_NAMES during a unit: answers given before the unit added a name itself, and the names added."""
    def __init__(self, real): self.real, self.seen, self.added, self.mine, self.other = real, {}, [], set(), None
    def __contains__(self, x):
        r_ = x in self.real
        if x not in self.mine and x not in self.seen: self.seen[x] = r_
        return r_
    def add(self, x): self.mine.add(x); self.added.append(x); self.real.add(x)
    def __iter__(self): self.other = "iter"; return iter(self.real)
    def __len__(self): self.other = "len"; return len(self.real)
    def __getattr__(self, a): self.other = a; return getattr(self.real, a)
class _WritesRec:
    """BUY_FROM during a unit: the writes, in order (anything else is noted and the unit is not stored)."""
    def __init__(self, real): self.real, self.log, self.other = real, [], None
    def __setitem__(self, k, v): self.log.append((k, v)); self.real[k] = v
    def __getitem__(self, k): self.other = "get"; return self.real[k]
    def __contains__(self, k): self.other = "in"; return k in self.real
    def __iter__(self): self.other = "iter"; return iter(self.real)
    def __len__(self): self.other = "len"; return len(self.real)
    def __getattr__(self, a): self.other = a; return getattr(self.real, a)
_PIDS = {}
def _cache_pids():
    """id -> (object, path) for every dict and list inside the database tables, so that a stored result points at the
    live records again when it is read back."""
    if not _PIDS:
        for nm_ in ("Q", "NPC", "OBJ", "ITEM"):
            stack = [(v_, (nm_, k_)) for k_, v_ in globals()[nm_].items()]
            while stack:
                o, p_ = stack.pop()
                if type(o) not in (dict, list): continue
                _PIDS[id(o)] = (o, p_)
                stack += [(v_, p_ + (k_,)) for k_, v_ in (o.items() if type(o) is dict else enumerate(o))]
    return _PIDS
class _Pickler(_pk.Pickler):
    def persistent_id(self, obj):
        if type(obj) in (dict, list):
            e_ = _PIDS.get(id(obj))
            if e_ is not None and e_[0] is obj: return e_[1]
        return None
class _Unpickler(_pk.Unpickler):
    def persistent_load(self, pid):
        o = globals()[pid[0]]
        for k_ in pid[1:]: o = o[k_]
        return o
_LOW_NOT_STORED = "(build cache: z['low'] not stored)"
def _cache_low_missing(): raise RuntimeError("build cache: this final build was read from the cache without z['low'] (only plan_zone reads it)")
def cached_unit(unit, args, fn, final=False):
    """fn() through the cache (see above). `final`: the result is (z, stats) of build_zone."""
    if not _CACHE["on"] or _CACHE["in_unit"]: return fn()
    if not _CACHE["started"]:
        if _CACHE["pid"] is None: _cache_start()
        if not _CACHE["on"]: return fn()
    pid_ = _os.getpid()
    if pid_ == _CACHE["pid"] or _CACHE["checked_pid"] != pid_:           # main process: every unit; a worker: its first
        if not _cache_guard(): return fn()
        _CACHE["checked_pid"] = pid_
    g = globals()
    try:
        dyn = _cenc_hash([(n_, g[n_]) for n_ in _CACHE_KEYED])
        key = _hl.sha256(f"{_cache_static()}|{unit}|{_cenc_hash(args)}|{dyn}".encode()).hexdigest()
    except TypeError as e:
        _cache_log(f"{unit} nokey {e}"); return fn()
    path = _os.path.join(_CACHE_DIR, key[:2], key + ".pkl")
    t0 = _time.time()
    variants = []
    try:
        with _open0(path, "rb") as f_: variants = _pk.load(f_)
    except (OSError, EOFError, _pk.UnpicklingError, ValueError): variants = []
    for v_ in variants:
        if all((x in g["UNIQUE_NAMES"]) == r_ for x, r_ in v_["seen"].items()):
            res, writes = _Unpickler(_io.BytesIO(v_["blob"])).load()
            g["UNIQUE_NAMES"].update(v_["added"])
            for k_, val in writes: g["BUY_FROM"][k_] = val
            if final and res[0] and res[0].get("low") == _LOW_NOT_STORED: res[0]["low"] = _Later(_cache_low_missing)
            _cache_log(f"{unit} {'repeat' if v_['run'] == _CACHE['run'] else 'hit'} {_time.time() - t0:.2f} {v_['secs']:.2f} {key[:16]} {args!r:.80}")
            return res
    recN, recB = _NamesRec(g["UNIQUE_NAMES"]), _WritesRec(g["BUY_FROM"])
    g["UNIQUE_NAMES"], g["BUY_FROM"], _CACHE["in_unit"] = recN, recB, True
    try: res = fn()
    finally: g["UNIQUE_NAMES"], g["BUY_FROM"], _CACHE["in_unit"] = recN.real, recB.real, False
    secs = _time.time() - t0
    why = (f"UNIQUE_NAMES.{recN.other}" if recN.other else f"BUY_FROM.{recB.other}" if recB.other else
           "a keyed table changed" if _cenc_hash([(n_, g[n_]) for n_ in _CACHE_KEYED]) != dyn else None)
    if why is None and not _cache_guard(): why = "guard"
    if why is None:
        try:
            if final:
                z_, st_ = res
                z_ = dict(z_, low=z_["low"]._v if isinstance(z_.get("low"), _Later) and z_["low"]._v is not None else _LOW_NOT_STORED) if z_ else z_
                _cache_pids(); buf = _io.BytesIO(); _Pickler(buf, 4).dump(((z_, st_), recB.log)); blob = buf.getvalue()
            else: blob = _pk.dumps((res, recB.log), 4)
            variants.append(dict(seen=recN.seen, added=recN.added, blob=blob, run=_CACHE["run"], secs=secs))
            _os.makedirs(_os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.{pid_}.tmp"
            with _open0(tmp, "wb") as f_: _pk.dump(variants, f_, 4)
            _os.replace(tmp, path)
        except Exception as e: why = f"store failed: {type(e).__name__}: {e}"
    _cache_log(f"{unit} {'miss' if why is None else 'nostore'} {secs:.2f} {secs:.2f} {key[:16]} {args!r:.80}" + (f" ({why})" if why else ""))
    return res
def _cache_wrap_build():
    """Log a key of every build_zone call (arguments and keyed tables), to count builds repeated inside one run."""
    def build_zone_logged(zone, zname, exclude=frozenset(), entry=0, entry2=0, seed=0, above=None):
        if _CACHE["on"]:
            try:
                k_ = _cenc_hash([sorted(zone), zname, sorted(exclude), entry, entry2] + ([seed] if seed else []) + [(n_, globals()[n_]) for n_ in _CACHE_KEYED])
                _cache_log(f"call {k_[:16]} {zname} {entry} {entry2} {len(exclude)}" + (f" seed {seed}" if seed else ""))
            except TypeError: pass
        return _build_zone_inner(zone, zname, exclude, entry, entry2, seed, above)
    return build_zone_logged
def _cache_summary():
    """<out>/cache.txt: units by result, and how many build_zone calls repeated an earlier one exactly."""
    if not _CACHE["started"]: return
    try: lines = _open0(_os.path.join(OUT, "cache.log"), encoding="utf-8").read().splitlines()
    except OSError: return
    cnt, secs, calls = collections.Counter(), collections.Counter(), collections.Counter()
    for l_ in lines:
        w_ = l_.split()
        if not w_: continue                                     # skip a blank line
        if w_[0] == "call": calls[w_[1]] += 1; continue
        if len(w_) >= 4 and w_[1] in ("hit", "repeat", "miss", "nostore"):
            cnt[(w_[0], w_[1])] += 1; secs[(w_[0], w_[1])] += float(w_[3])
        else: cnt[(w_[0], w_[1] if len(w_) > 1 else "")] += 1
    out = [f"{u:<6} {r:<8} {n:>5}  build seconds {secs[(u, r)]:9.1f}" for (u, r), n in sorted(cnt.items())]
    tot = sum(calls.values())
    out.append(f"build_zone calls {tot}, distinct {len(calls)}, exact repeats {tot - len(calls)}"
               + (f" ({(tot - len(calls)) / tot:.1%})" if tot else ""))
    end_ok = _CACHE["on"] and _cache_guard()            # also after the guides were written: the database tables are unchanged
    out.append("cache " + ("on" if _CACHE["on"] else "OFF (see cache.log)") + f", guard: {len(_CACHE['names'] or [])} globals checked"
               + (", unchanged at the end of the run" if end_ok else ""))
    with _open0(_os.path.join(OUT, "cache.txt"), "w", encoding="utf-8") as f_: f_.write("\n".join(out) + "\n")
_build_zone_inner = build_zone
if _CACHE["on"]: build_zone = _cache_wrap_build()


# ---- Planning tasks (module level, so that worker processes started with "spawn" can run them) ----
# They read the planner's tables AREAS, CLAIMS, STARTERS and EXTRA_EXCL, which the main block fills.

def claims_view(zname):
    """Fill EXCLUSIVE_TAKEN for a build of `zname`. The starting zones are alternatives (a character does one of them),
    so one starting zone never takes a quest away from another."""
    EXCLUSIVE_TAKEN.clear()
    for q, owners in CLAIMS.items():
        for o in owners:
            if zname in STARTERS and o in STARTERS and o != zname: continue
            EXCLUSIVE_TAKEN[q] = o; break
def part_ends(P):
    """The first and the last place (x, y, area) a guide part sends the player to: where travel into it ends and out of it
    starts."""
    real = [st for st in P["steps"] if not st.get("cond") and st["kind"] not in "SB" and st.get("p")]
    return (list(real[0]["p"][:3]), list(real[-1]["p"][:3])) if real else (None, None)
def summary(z, stats, excl=(), dropped=(), accepts=False):
    """What the planner needs from a build (small enough to pass between processes)."""
    if not z: return dict(parts=[], stats=dict(stats))
    s = dict(lo=z["lo"], hi=z["hi"], excluded=sorted(excl), dropped=[list(d) for d in dropped], stats=dict(stats),
             parts=[dict(arrive=P["arrive"], end=P["end"], pct=P.get("pct", 0), xp=P["xp"] + P["kill_xp"] + P["grind_xp"],
                         secs=P["secs"], n=len(P["home"]), first=part_ends(P)[0], last=part_ends(P)[1]) for P in z["parts"]])
    s["sure"] = sorted({st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "A" and not z["quests"][st["q"]]["cond"]})
    if accepts:
        s["accepts"] = [st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "A"]
        s["hands"] = sorted({st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "T"})
    return s
def task_first(zname):
    EXCLUSIVE_TAKEN.clear()
    return cached_unit("first", (zname, AREAS[zname]), lambda: summary(*build_zone(AREAS[zname], zname), accepts=True))
def totals(z): return (sum(P["secs"] for P in z["parts"]), sum(P["xp"] + P["kill_xp"] + P["grind_xp"] for P in z["parts"]))
def passed_givers(z, near=60, far=150):
    """Pickups the route passes by before it makes them: a step within `near` yards of the giver (the quest's lead-ins
    handed in, its level reached), then one more than `far` yards away, then the pickup. The guide reads as a mistake there
    (the escort giver stood beside, left, come back to): a route search with more of them than the plain build is not taken."""
    out = set()
    for P in z["parts"]:
        S = [st for st in P["steps"] if st.get("p") and st["kind"] not in "BS"]
        for k, st in enumerate(S):
            if st["kind"] != "A" or st.get("g") is None or not st["g"].pts: continue
            v = z["quests"][st["q"]]
            pre = set(v["q"].get("13") or []) | {abs(g_) for g_ in (v["q"].get("12") or [])}
            ready = max([j for j in range(k) if S[j]["kind"] == "T" and S[j]["q"] in pre] or [0])      # (from the lead-in's hand-in on)
            def gap(pt): return min(yards0(pt, g_) if pt[2] == g_[2] else 1e9 for g_ in st["g"].pts)
            for j in range(ready, k):
                if S[j]["level"] >= v["req"] and gap(S[j]["p"]) <= near and any(gap(S[m]["p"]) > far for m in range(j + 1, k)):
                    out.add(st["q"]); break
    return out
def drop_loses_carried(za, zb, ex):
    """The rebuild zb (quests ex left out) no longer picks up a quest that za picks up for a later guide to hand in (a
    follow-up that needs a quest left out): that XP is not in the drop's charge, so such a drop is not made."""
    if not za or not zb: return False
    acc_a = {st["q"] for P in za["parts"] for st in P["steps"] if st["kind"] == "A"}
    tur_a = {st["q"] for P in za["parts"] for st in P["steps"] if st["kind"] == "T"}
    acc_b = {st["q"] for P in zb["parts"] for st in P["steps"] if st["kind"] == "A"}
    return bool(acc_a - tur_a - acc_b - set(ex))
def run_change(za, zb, w=1.0):
    """Seconds the whole run gains (negative) or loses with build zb of a zone instead of za: the guide's time, plus the XP
    zb gives up (or adds), ground at the level the part ends in which it is lost, times w (the grind weight). Builds with
    other parts are compared as wholes, at the level the last part ends. None when zb has more parts."""
    if not za or not zb or len(zb["parts"]) > len(za["parts"]): return None
    def one(A, B):
        xa, xb = A["xp"] + A["kill_xp"] + A["grind_xp"], B["xp"] + B["kill_xp"] + B["grind_xp"]
        ea, eb = xp_pos(A["end"], A.get("pct", 0)), xp_pos(B["end"], B.get("pct", 0))
        return B["secs"] - A["secs"] + w * (grind_secs(eb, eb + xa - xb) if xa > xb else -grind_secs(ea, ea + xb - xa))
    if [P["arrive"] for P in za["parts"]] == [P["arrive"] for P in zb["parts"]]:
        return sum(one(A, B) for A, B in zip(za["parts"], zb["parts"]))
    (sa, xa), (sb, xb) = totals(za), totals(zb)
    return one(dict(za["parts"][-1], secs=sa, xp=xa, kill_xp=0, grind_xp=0), dict(zb["parts"][-1], secs=sb, xp=xb, kill_xp=0, grind_xp=0))
def plan_zone(zname, e1=0, e2=0):
    """Build a zone for arrival at e1 (second visit not before e2), then the drop rounds: rebuild without the quests
    the efficiency test marks as slower than grinding (z["low"]), and keep the shorter guide only if the whole run
    gets faster: the XP it gives up has to be ground instead, at the level the part ends in which it is lost, and that
    time (times the grind weight) is charged."""
    zone = AREAS[zname]; claims_view(zname)
    excl, dropped = frozenset(EXTRA_EXCL.get(zname, ())), []
    z, stats = build_zone(zone, zname, excl, entry=e1, entry2=e2)
    for _round in range(3):                       # dropping one quest changes the route, so look again
        if not (z and DROP_LOW and z["low"]): break
        cand = frozenset(excl | set(z["low"]))
        z2, stats2 = build_zone(zone, zname, cand, entry=e1, entry2=e2)
        d = run_change(z, z2, DROP_GRIND_WEIGHT)
        if d is None or drop_loses_carried(z, z2, cand): break
        if d < 0:
            dropped += [(i, z["quests"][i]["name"]) for i in sorted(z["low"])]
            z, stats, excl = z2, stats2, cand
        else: break
    return z, stats, excl, dropped
def task_plan(key):
    claims_view(key[0])                   # (what plan_zone does first: the cache key sees the table the builds read)
    return cached_unit("plan", (tuple(key), AREAS[key[0]], frozenset(EXTRA_EXCL.get(key[0], ()))), lambda: summary(*plan_zone(*key)))
def final_build(n, ex, req, seed, units, above=None):
    """One final build of guide n: the quests ex left out, route search `seed` (0: the plain one). units: keep the drop
    round's unit list in it (as plain data, so that the build cache can store it). above: for a route search, the quests
    the plain build of the same quests reached below their level (its z["above"])."""
    claims_view(n)
    above = frozenset(above or ()) if seed else None
    def build():
        z_, st_ = build_zone(AREAS[n], n, ex, entry=req[0], entry2=req[1], seed=seed, above=above)
        if z_: z_["units"] = list(z_["units"]) if units else []
        return z_, st_
    return cached_unit("final", (AREAS[n], n, ex, tuple(req)) + ((seed, above) if seed else ()), build, final=True)
def task_final(key):
    """A final build on a worker process, for the build cache (the main process then reads it from there); returns the
    unit list of a build that keeps one."""
    n, ex, req, seed, units, above = key
    z_, _ = final_build(n, frozenset(ex), tuple(req), seed, units, above)
    return [(r, sorted(u)) for r, u in z_["units"]] if units and z_ else None

# ---- Worker processes without fork (Windows) ----
# A spawned worker imports this file afresh, so it has every table the module builds at import, but not what the main
# block has filled since. _spawn_state() takes that from the main process when a pool starts (what a forked worker
# would inherit at that moment); _spawn_init() puts it in place in the worker and then checks, with the hash the build
# cache guards with, that every global a build can read is the same as in the main process. If one differs, the
# worker builds nothing and the batch is built in the main process instead.
_SPAWN_TABLES = ("AREAS", "CLAIMS", "STARTERS", "EXTRA_EXCL")
def _guard_names():
    if _CACHE.get("names") is not None: return _CACHE["names"]
    g = globals()
    roots = [n_ for n_ in ("_build_zone_inner", "build_zone", "plan_zone", "task_first", "task_plan", "summary", "claims_view", "totals") if n_ in g]
    skip = set(_CACHE_KEYED) | set(_CACHE_RECORDED) | set(_CACHE_PURE) | set(_CACHE_OWN) | set(_SPAWN_TABLES)
    top_, main_ = _top_and_main_names()
    return sorted(n_ for n_ in _code_globals(roots) if n_ not in skip and not isinstance(g[n_], (_ty.ModuleType, re.Pattern))
                  and not (n_ in main_ and n_ not in top_))
def _holds_set(o, depth=0):
    if type(o) in (set, frozenset): return True
    if depth > 3: return False
    if isinstance(o, dict): return any(_holds_set(k, depth + 1) or _holds_set(v, depth + 1) for k, v in list(o.items())[:2000])
    if type(o) in (list, tuple): return any(_holds_set(v, depth + 1) for v in o[:2000])
    return False
def _canon(o):
    """o with every set as a sorted list: two equal sets give the same hash whatever order they iterate in. (A set
    written in the source can iterate in another order in a fresh process, as the compiler builds it, even with
    PYTHONHASHSEED fixed. The builds only test such sets with `in`, or iterate them into a frozenset or sorted().)"""
    t = type(o)
    if t in (set, frozenset): return (t.__name__, sorted((_canon(x) for x in o), key=repr))
    if t in (list, tuple): return t(_canon(x) for x in o)
    if isinstance(o, dict): return (t.__name__, [(_canon(k), _canon(v)) for k, v in o.items()])
    return o
_HOLDS_SET = {}
def _state_hash(names):
    g = globals()
    for n_ in names:
        if n_ not in _HOLDS_SET: _HOLDS_SET[n_] = _holds_set(g.get(n_))
    return _hl.sha256(_pk.dumps([(n_, _canon(g.get(n_)) if _HOLDS_SET[n_] else g.get(n_)) for n_ in names], 4)).hexdigest()
def _spawn_state():
    g = globals(); names = _guard_names()
    return dict(tables={n_: g[n_] for n_ in _SPAWN_TABLES}, keyed={n_: g[n_] for n_ in _CACHE_KEYED + _CACHE_RECORDED},
                read=list(_READ_FILES), cache={k_: v_ for k_, v_ in _CACHE.items() if k_ != "in_unit"}, names=names,
                each={n_: _state_hash([n_]) for n_ in names})
def _spawn_init(st):
    g = globals()
    for n_, v_ in st["tables"].items(): g[n_] = v_
    for n_, v_ in st["keyed"].items():
        cur = g[n_]
        if isinstance(cur, (dict, set, list)) and type(cur) is type(v_):
            cur.clear(); cur.update(v_) if not isinstance(cur, list) else cur.extend(v_)
        else: g[n_] = v_
    _READ_FILES[:] = st["read"]
    _CACHE.update(st["cache"])
    _SPAWN_OK[0] = [n_ for n_ in st["names"] if _state_hash([n_]) != st["each"][n_]]
_SPAWN_OK = [None]
def _spawn_task(job):
    """One planning build in a spawned worker (an exception from the pool initializer would make the pool restart its
    workers for ever, so the check made there is acted on here)."""
    if _SPAWN_OK[0] is None or _SPAWN_OK[0]: raise RuntimeError(f"a spawned worker does not see the main process's tables: {_SPAWN_OK[0]}")
    return globals()[job[0]](job[1])

if __name__ == "__main__":
    import os, csv, hashlib
    os.makedirs(OUT, exist_ok=True)
    if not FP_NAMES: sys.exit(f"flight point names not found under RXP_DIR={RXP_DIR}: the guides would lose their flight steps. Set RXP_DIR.")
    report = []
    grouped = set().union(*GROUPS.values()) if GROUPS else set()
    todo = sorted([(frozenset({a}), n) for a, n in ZONES.items() if a not in grouped] + [(frozenset(v), k) for k, v in GROUPS.items()],
                  key=lambda kv: kv[1])
    _only = [x.strip() for x in os.environ.get("CZG_ONLY", "").split(",") if x.strip()]      # testing aid: build only these zones
    if _only: todo = [t for t in todo if t[1] in _only]
    AREAS = {n: zone for zone, n in todo}
    JOBS = max(1, int(os.environ.get("CZG_JOBS") or os.cpu_count() or 2))    # worker processes for the planning builds (1 = none; default: one per core)
    # The chain search runs once per beam width and keeps the shortest result (one width alone can miss a plan the others
    # find: the result is not monotone in the width).
    BEAMS = sorted({int(b_) for b_ in os.environ.get("CZG_BEAM", "32,48,96").split(",") if b_.strip()})
    LOCAL_ROUNDS = int(os.environ.get("CZG_LOCAL", "6"))           # perturbation rounds of the local search after polish (0: none)
    SEED_PLAN = json.load(open(os.environ["CZG_SEED"], encoding="utf-8")) if os.environ.get("CZG_SEED") else None   # an earlier chain.json
    import random
    # A plan written by an earlier full build (chain.json): with CZG_ONLY it gives the listed zones the levels, quest
    # ownership and neighbours they have in the full build, without planning again.
    PLAN_IN = json.load(open(os.environ["CZG_PLAN"], encoding="utf-8")) if os.environ.get("CZG_PLAN") else None
    def say(*a): print(*a, flush=True)

    # ---- who accepts what: a quest offered in several zones belongs to the guide that comes first by level ----
    CLAIMS, STARTERS = {}, set()          # quest id -> zone names in order of their lowest arrival level; the level 1 zones
    EXTRA_EXCL = {}                       # zone -> quests taken out because no later guide of the chain hands them in
    # Development aid (never set by build.sh): CZG_TABLE names a file that keeps every planning build as it finishes,
    # so an interrupted run goes on where it stopped and the chain search can be tried again without building.
    # The file is not checked against the generator or the data: delete it when either changes.
    TABLE, CKPT = os.environ.get("CZG_TABLE"), {}
    if TABLE and os.path.exists(TABLE):
        for line in open(TABLE, encoding="utf-8"):
            if line.strip(): CKPT.update([json.loads(line)])
    def run_tasks(fn, keys):
        """fn over keys, results in the order of keys, on JOBS processes."""
        _cache_start()
        tag = lambda k: fn.__name__ + "|" + json.dumps([k, sorted(EXTRA_EXCL.get(k[0], ())) if fn is task_plan else []])
        res = {tag(k): CKPT[tag(k)] for k in keys if tag(k) in CKPT}
        left = [k for k in keys if tag(k) not in res]
        if left:
            f = open(TABLE, "a", encoding="utf-8") if TABLE else None
            def got(k, v):
                res[tag(k)] = v
                if f: f.write(json.dumps([tag(k), v]) + "\n"); f.flush()
                if len(left) > 20 and len(res) % 20 == 0: say(f"  {len(res)} of {len(keys)} builds")
            done_ = False
            if JOBS > 1 and len(left) > 3:
                import multiprocessing
                if "fork" in multiprocessing.get_all_start_methods():
                    with multiprocessing.get_context("fork").Pool(JOBS) as pool:
                        for k, v in zip(left, pool.imap(fn, left, chunksize=1)): got(k, v)
                    done_ = True
                else:
                    try:
                        st_ = _spawn_state()
                        with multiprocessing.get_context("spawn").Pool(min(JOBS, len(left)), _spawn_init, (st_,)) as pool:
                            for k, v in zip(left, pool.imap(_spawn_task, [(fn.__name__, k) for k in left], chunksize=1)): got(k, v)
                        done_ = True
                    except Exception as e:
                        say(f"  (worker processes failed: {type(e).__name__}: {e}; building in this process)")
                        left = [k for k in left if tag(k) not in res]
            if not done_:
                # A batch that worker processes would build: what each build adds to UNIQUE_NAMES and BUY_FROM stays out
                # of this process, as it does with workers, so the guides are the same for any CZG_JOBS.
                alone = len(left) > 3
                for k in left:
                    if alone: names0, buy0 = set(UNIQUE_NAMES), dict(BUY_FROM)
                    v = fn(k)
                    if alone:
                        UNIQUE_NAMES.clear(); UNIQUE_NAMES.update(names0); BUY_FROM.clear(); BUY_FROM.update(buy0)
                    got(k, v)
            if f: f.close()
        return [res[tag(k)] for k in keys]
    SUM = {}                              # (zone, e1, e2) -> summary of that build
    def summ(zname, e1, e2=0):
        if (zname, e1, e2) not in SUM: SUM[(zname, e1, e2)] = run_tasks(task_plan, [(zname, e1, e2)])[0]
        return SUM[(zname, e1, e2)]
    HELD = set()                          # zones held to one guide: for a what-if run (the gain of a split), or because the split gained too little
    REFUSED_BY_GAIN = {}                  # zone -> the test that held it to one guide
    def chain_set(order): return {n for n, _ in order}
    def allowed(zname): return 1 if (zname in ONE_VISIT or zname in HELD) else 2
    def cont_of(n): return CONTINENT_OF.get(n, CONTINENT)
    def hop_secs(c0, c1): return 60.0 * (TRAVEL_SAME_MIN if c0 == c1 else TRAVEL_SEA_MIN)
    # Travel between guides: from the last point of one guide part to the first point of the next (travel_secs), flying
    # only between flight points the character has: those in zones whose guides are done (every guide takes its own
    # flight point) and those a character from its starting zone has (travel.json "known_at_start"). Without points or
    # without travel.json, TRAVEL_SAME_MIN / TRAVEL_SEA_MIN on the continent the guide before ends on.
    FP_ZONE = {nm: GROUP_OF_AREA.get(v[0]) or ZONES.get(zone_of(v[0])) or CITIES.get(v[0]) for nm, v in TRAVEL_FP.items()}
    KNOWN_AT = {str(k): frozenset(v) for k, v in TRAVEL.get("known_at_start", {}).items()}
    _KNOWN = {}
    def known_fps(done, start):
        k_ = (done, start)
        if k_ not in _KNOWN: _KNOWN[k_] = KNOWN_AT.get(start, frozenset()) | frozenset(nm for nm, z in FP_ZONE.items() if z in done)
        return _KNOWN[k_]
    def pt_cont(p, dflt):
        w_ = world_pos(tuple(p)) if p else None
        return ("Kalimdor" if w_[2] == 1 else "Eastern Kingdoms") if w_ else dflt
    def leg_secs(prev, P, n, done, x, start):
        """Seconds of travel into guide part P (a summary part or a PI row) of zone n. prev = (zone, the part before) or
        None; done = the zones whose guides are done (the zone itself only on a return); start = the starting zone."""
        a_ = prev[1].get("last") if prev else None
        b_ = P.get("first")
        if a_ and b_:
            s_ = travel_secs(tuple(a_), tuple(b_), known_fps(done, start), level_of(x)[0])
            if s_ is not None: return s_
        c0 = pt_cont(a_, prev[1].get("cont_out") or cont_of(prev[0])) if prev else cont_ref
        return hop_secs(c0, cont_of(n))

    names = [n for _, n in todo]
    if PLAN_IN and _only:
        # single zones at the levels of an earlier full build
        CLAIMS.update({int(q): list(o) for q, o in PLAN_IN["claims"].items()}); STARTERS |= set(PLAN_IN["starters"])
        names = [n for n in names if n in PLAN_IN["zones"]]
        for n in sorted(set(AREAS) - set(names)): report.append(dict(zone=n, status="none", stats={}))
        REQ = {n: tuple(PLAN_IN["zones"][n]["req"]) for n in names}
        for n in names: EXTRA_EXCL[n] = frozenset(PLAN_IN["zones"][n]["extra_excluded"])
        order = [tuple(t) for t in PLAN_IN["order"]]
        x_ref, cont_ref, ref = PLAN_IN["start"]["x"], PLAN_IN["start"]["continent"], PLAN_IN["start"]["zone"]
        cands, SPLITS = {}, PLAN_IN.get("splits", [])
    else:
        first = dict(zip(names, run_tasks(task_first, names)))
        for n in names:
            if not first[n]["parts"]: report.append(dict(zone=n, status="none", stats=first[n]["stats"]))
        names = [n for n in names if first[n]["parts"]]
        nat = {n: first[n]["parts"][0]["arrive"] for n in names}
        STARTERS |= {n for n in names if nat[n] <= 5}                      # a starting zone starts at level 1
        for n in sorted(names, key=lambda n: (nat[n], n)):
            for q in first[n]["accepts"]: CLAIMS.setdefault(q, []).append(n)
        for n in names:
            if n in ENTRY_MIN: nat[n] = max(nat[n], int(ENTRY_MIN[n][0]))
        # The table of who picks up and hands in what: filled
        # from the first pass here, before the planning builds start, so that every later build sees it.
        if "_merge_index" in globals():
            for n in names:
                globals()["_merge_index"]({n: dict(level=first[n]["parts"][0]["arrive"], areas=sorted(AREAS[n]), hands=first[n]["hands"],
                                               takes=sorted(set(first[n]["accepts"])), takes_sure=first[n]["sure"])})
        # ---- what every zone gives at every arrival level it could have (with its drop rounds done) ----
        keys = [(n, 0, 0) for n in names if n in STARTERS] + \
               [(n, e, 0) for n in names if n not in STARTERS for e in range(nat[n], min(60, nat[n] + ENTRY_SPAN) + 1)]
        say(f"planning: {len(names)} zones, {len(keys)} builds, {JOBS} processes")
        for k, s in zip(keys, run_tasks(task_plan, keys)): SUM[k] = s
        def settle(n, e1):
            """The second-visit level e2 at which zone n, entered at e1, has no more guides than it may have:
            ("ok", e2), ("need", key of a build to make first) or ("no", None)."""
            e2 = 0
            for _ in range(4):
                s = SUM.get((n, e1, e2))
                if s is None: return "need", (n, e1, e2)
                if not s["parts"]: return "no", None
                if len(s["parts"]) <= allowed(n): return "ok", e2
                nxt = s["parts"][-1]["arrive"]
                if allowed(n) < 2 or nxt <= e2: return "no", None
                e2 = nxt                                  # more than two parts: come back once, when all the rest is open
            return "no", None
        for _ in range(4):
            need = [r[1] for r in (settle(n, e1) for (n, e1, e2) in sorted(SUM) if e2 == 0 and n not in STARTERS) if r[0] == "need"]
            if not need: break
            for k, s in zip(need, run_tasks(task_plan, need)): SUM[k] = s
        def make_cands(side_too=False):
            """zone -> {arrival level: (e1, e2) of the build to use}, for the visits each zone may have right now. Side
            guides (config chain_exclude) stay out, unless pure grinding is weighted (CZG_GRIND_WEIGHT above 1): then the
            plan may take one back where it replaces grinding."""
            c = {n: {} for n in names if n not in STARTERS and (side_too or GRIND_WEIGHT > 1 or n not in CHAIN_EXCLUDE)}
            for (n, e1, e2) in sorted(SUM):
                if e2 or n not in c: continue
                r = settle(n, e1)
                if r[0] != "ok": continue
                a = SUM[(n, e1, r[1])]["parts"][0]["arrive"]
                if n in ENTRY_LEVELS and not ENTRY_LEVELS[n][0] <= a <= ENTRY_LEVELS[n][1]: continue
                if a not in c[n] or e1 == a: c[n][a] = (e1, r[1])          # of two builds that arrive at the same level, the one asked for at it
            for n in sorted(c):
                if not c[n]:                  # never fits its allowance: take the arrival levels with the fewest parts
                    opts = {e1: SUM[(n, e1, 0)] for (n2, e1, e2) in sorted(SUM) if n2 == n and e2 == 0 and SUM[(n2, e1, e2)]["parts"]}
                    few = min(len(s["parts"]) for s in opts.values())
                    for e1, s in sorted(opts.items()):
                        if len(s["parts"]) == few: c[n].setdefault(s["parts"][0]["arrive"], (e1, 0))
            return c
        cands = make_cands()
        # ---- the chain: one character from the end of a starting zone to 60 ----
        starts = {n: xp_pos(SUM[(n, 0, 0)]["parts"][-1]["end"], SUM[(n, 0, 0)]["parts"][-1]["pct"]) for n in sorted(STARTERS & set(names))}
        if starts:
            ref = min(starts, key=lambda n: (starts[n], n))      # plan for the starting zone that ends lowest: nobody arrives below the plan
            x_ref, cont_ref = int(starts[ref]), cont_of(ref)
        else:
            ref = None; x_ref, cont_ref = XP_AT[min(min(c) for c in cands.values())], cont_of(sorted(cands)[0])
        START_PART = (ref, SUM[(ref, 0, 0)]["parts"][-1]) if ref else None
        def prev_of(seq):
            """(zone, summary part) of the last visit of a sequence, or the starting zone's last part."""
            if not seq: return START_PART
            n, k, a = seq[-1]
            return (n, SUM[(n,) + cands[n][a]]["parts"][k])
        def take(x, t, prev, n, P, done):
            """One visit: travel there, grind up to its arrival level if short, then the guide. -> (x, t). t is the
            search's time, in which a second of pure grinding counts GRIND_WEIGHT times."""
            gap = max(0, XP_AT[P["arrive"]] - x)
            t += leg_secs(prev, P, n, done, x, ref) + GRIND_WEIGHT * grind_secs(x, x + gap); x += gap
            if x + P["xp"] >= XP_60 and P["xp"] > 0: return XP_60, t + P["secs"] * (XP_60 - x) / P["xp"]
            return x + P["xp"], t + P["secs"]
        def bucket(x):                                      # two buckets per level
            L, f = level_of(x)
            return L * 2 + (1 if f >= 0.5 else 0)
        def options(n, L, x=None):
            """Arrival levels zone n can be planned for by a character of level L: the lowest that is open, and those up
            to 3 levels on (grinding up to a level at which the zone runs better is a choice like any other), as long as
            the grind to it stays within CHAIN_MAX_GAP_MIN."""
            ar = [a for a in sorted(cands[n]) if a >= L]
            ok = [a for a in ar if a <= L + 3 and (x is None or CHAIN_MAX_GAP_MIN <= 0 or a == ar[0] or grind_secs(x, XP_AT[a]) <= CHAIN_MAX_GAP_MIN * 60)]
            return ok or ar[:1]
        def blocked(n, done):
            """A zone whose way in needs another zone first (config chain_after) is not open before that zone."""
            return any(p not in done for p in CHAIN_AFTER.get(n, ()) if p in cands)
        def search(beam):
            """Beam search over sequences of visits (zone, part index, arrival level asked for). States are compared only
            with states at about the same XP (same half level) and on the same continent, by the time they have saved
            against grinding to that XP; the `beam` best of each group go on. Comparing by depth instead lets a state that
            grinds ahead to the rich high-level guides push out one that is still doing a block of modest guides which
            pays only once it is finished. Two states are the same only if they also stand in the same guide (the next
            leg starts there). A plan may end only when every zone it has begun is finished: no part of a zone is left
            as a guide no chain reaches."""
            g0 = grind_time_to(x_ref)
            B = collections.defaultdict(dict)               # bucket -> {key: [score, state, expanded]}
            def put(x, t, cont, done, pend, seq):
                score = round(GRIND_WEIGHT * (grind_time_to(x) - g0) - t, 3)
                d, key = B[bucket(x)], (done, pend, cont, seq[-1][:2] if seq else None)
                if key not in d or (-score, seq) < (-d[key][0], d[key][1][5]): d[key] = [score, (x, t, cont, done, pend, seq), False]
            put(x_ref, 0.0, cont_ref, frozenset(), (), ())
            best = None
            for b in range(bucket(x_ref), 121):
                while True:
                    pick, seen = [], collections.Counter()
                    for v in sorted(B[b].values(), key=lambda v: (-v[0], v[1][5])):
                        seen[v[1][2]] += 1
                        if seen[v[1][2]] <= beam and not v[2]: pick.append(v)
                    if not pick: break
                    for v in pick:
                        v[2] = True
                        x, t, cont, done, pend, seq = v[1]
                        if not pend:
                            total = t + GRIND_WEIGHT * grind_secs(x, XP_60)
                            if best is None or (round(total, 3), seq) < best: best = (round(total, 3), seq)
                        if x >= XP_60: continue
                        L = level_of(x)[0]
                        moves = [(a - L, n, a, 0) for n in sorted(cands) if n not in done and not blocked(n, done) for a in options(n, L, x)]
                        for n, a, k in pend:                  # the rest of a zone: its numbers hold when it is done about when it opens
                            back = SUM[(n,) + cands[n][a]]["parts"][k]["arrive"]
                            if L <= back + RETURN_LATE: moves.append((max(0, back - L), n, a, k))
                        prev = prev_of(seq)
                        for gapl, n, a, k in sorted(moves)[:16]:          # the nearest in level; any of them may be skipped
                            parts = SUM[(n,) + cands[n][a]]["parts"]
                            x2, t2 = take(x, t, prev, n, parts[k], done)
                            pend2 = tuple(sorted([p for p in pend if p[0] != n] + ([(n, a, k + 1)] if k + 1 < len(parts) else [])))
                            put(x2, t2, pt_cont(parts[k].get("last"), cont_of(n)), done | {n}, pend2, seq + ((n, k, a),))
                del B[b]
            return best
        def walk(seq, weight=None, detail=False):
            """Follow a sequence of visits (zone, part index, arrival level asked for): every arrival level is the one
            asked for or, if the character is past it, the lowest one open at the level reached. -> (seconds to 60, in which
            pure grinding counts `weight` times (default GRIND_WEIGHT), [(zone, part index, arrival level used)]), or None
            if the sequence cannot be done or leaves part of a zone it has begun undone. detail: also the pure-grind
            stretches (seconds, before each visit and after the last) and the travel legs."""
            w_ = GRIND_WEIGHT if weight is None else weight
            x, t, prev, used, out, gaps, legs = x_ref, 0.0, START_PART, {}, [], [], []
            for n, k, a in seq:
                if k == 0:
                    if blocked(n, used): return None                      # its way in is not open yet
                    ar = [c for c in sorted(cands[n]) if c >= max(level_of(x)[0], a)]
                    if not ar: return None
                    # no deliberate long grind: a higher arrival level than the lowest open one only
                    # when the grind to it is short
                    low = min(c for c in cands[n] if c >= level_of(x)[0])
                    if CHAIN_MAX_GAP_MIN > 0 and ar[0] > low and grind_secs(x, XP_AT[ar[0]]) > CHAIN_MAX_GAP_MIN * 60: return None
                    if n in used: return None
                    used[n] = ar[0]
                elif n not in used: return None
                parts = SUM[(n,) + cands[n][used[n]]]["parts"]
                if k >= len(parts) or (k and level_of(x)[0] > parts[k]["arrive"] + RETURN_LATE): return None
                P = parts[k]
                gap = max(0, XP_AT[P["arrive"]] - x)
                g_ = grind_secs(x, x + gap)
                l_ = leg_secs(prev, P, n, frozenset(z for z in used if z != n or k > 0), x, ref)
                t += l_ + w_ * g_; x += gap
                gaps.append(g_); legs.append(l_)
                if x + P["xp"] >= XP_60 and P["xp"] > 0: t += P["secs"] * (XP_60 - x) / P["xp"]; x = XP_60
                else: t += P["secs"]; x += P["xp"]
                prev = (n, P)
                out.append((n, k, used[n]))
            for n_, a_ in used.items():                                   # every zone begun is finished
                if len(SUM[(n_,) + cands[n_][a_]]["parts"]) > sum(1 for v in out if v[0] == n_): return None
            tail = grind_secs(x, XP_60)
            if detail: return t + w_ * tail, out, dict(gaps=gaps + [tail], legs=legs)
            return t + w_ * tail, out
        def polish(seq, banned=frozenset()):
            """Hill climbing on the result: add a visit that is not in it, take one out, move one, or ask for another
            arrival level, as long as the run to 60 gets shorter. Catches what the beam's ranking cut off."""
            best, cur = walk(list(seq))
            while True:
                opts, inside = [], {n for n, _, _ in cur}
                for n in sorted(cands):
                    if n not in inside and n not in banned:
                        opts += [cur[:i] + [(n, 0, a)] + cur[i:] for i in range(len(cur) + 1) for a in sorted(cands[n])]
                for i, (n, k, a) in enumerate(cur):
                    if k == 0 and not any(v[0] == n and v[1] == 1 for v in cur) and (n, 1) not in banned:
                        opts += [cur[:j] + [(n, 1, a)] + cur[j:] for j in range(i + 1, len(cur) + 1)]
                    rest = [v for v in cur[:i] + cur[i + 1:] if not (k == 0 and v[0] == n)]
                    opts.append(rest)
                    if len(rest) == len(cur) - 1:
                        opts += [rest[:j] + [(n, k, a)] + rest[j:] for j in range(len(rest) + 1) if j != i]
                        if k == 0: opts += [cur[:i] + [(n, 0, a2)] + cur[i + 1:] for a2 in sorted(cands[n]) if a2 != a]
                found = None
                for o in opts:
                    r = walk(o)
                    if r is not None and r[0] < best - 1e-6 and (found is None or r[0] < found[0] - 1e-9): found = r
                if not found: return best, cur
                best, cur = found
        def local_moves(cur, rnd, banned):
            """Every plan one move away: take a visit out, put a zone in, move a visit or a block of two or three, swap
            two visits, change an arrival level, add a second visit; in a seeded random order."""
            n_, out = len(cur), []
            inside = {v[0] for v in cur}
            for i in range(n_):
                n, k, a = cur[i]
                out.append([v for j, v in enumerate(cur) if j != i and not (k == 0 and v[0] == n)])
                rest = cur[:i] + cur[i + 1:]
                out += [rest[:j] + [cur[i]] + rest[j:] for j in range(n_) if j != i]
                if k == 0:
                    out += [cur[:i] + [(n, 0, a2)] + cur[i + 1:] for a2 in sorted(cands[n]) if a2 != a]
                    if not any(v[0] == n and v[1] == 1 for v in cur) and (n, 1) not in banned:
                        out += [cur[:j] + [(n, 1, a)] + cur[j:] for j in range(i + 1, n_ + 1)]
                for j in range(i + 1, n_):
                    s_ = list(cur); s_[i], s_[j] = s_[j], s_[i]; out.append(s_)
                for L_ in (2, 3):
                    if i + L_ <= n_:
                        blk, rest2 = cur[i:i + L_], cur[:i] + cur[i + L_:]
                        out += [rest2[:j] + blk + rest2[j:] for j in range(len(rest2) + 1) if j != i]
            for n in sorted(cands):
                if n not in inside and n not in banned:
                    out += [cur[:j] + [(n, 0, a)] + cur[j:] for a in sorted(cands[n]) for j in range(n_ + 1)]
            rnd.shuffle(out)
            return out
        def local_search(total, seq, banned=frozenset()):
            """After polish: first-improvement descent over local_moves, then LOCAL_ROUNDS times two random moves and
            the same descent, keeping the shortest plan. Seeded, so a build gives the same plan every time."""
            rnd = random.Random(0)
            def descend(t_, s_):
                while True:
                    for o in local_moves(s_, rnd, banned):
                        r = walk(o)
                        if r is not None and r[0] < t_ - 1e-6: t_, s_ = r[0], list(r[1]); break
                    else: return t_, s_
            bt, bs = descend(total, list(seq))
            for _ in range(LOCAL_ROUNDS):
                c, ok = list(bs), True
                for _k in range(2):
                    nxt = next((walk(o) for o in local_moves(c, rnd, banned) if walk(o) is not None), None)
                    if nxt is None: ok = False; break
                    c = list(nxt[1])
                if not ok: continue
                r = walk(c)
                t2, s2 = descend(r[0], list(r[1]))
                if t2 < bt - 1e-6: bt, bs = t2, s2
            return bt, bs
        def seed_seq():
            """The order of an earlier chain.json (CZG_SEED) as a sequence, each zone asked for at its earlier entry level."""
            req = SEED_PLAN.get("zones", {})
            return [(n, int(k), int((req.get(n, {}).get("req") or [0])[0])) for n, k in SEED_PLAN.get("order", []) if n in cands]
        def longest_grind(seq):
            r = walk(seq, detail=True)
            return max(r[2]["gaps"]) if r else 0.0
        def plan_chain():
            """The sequence of visits for the candidates as they stand: the shortest of the beam searches (one per
            width in BEAMS) and of the earlier chain (CZG_SEED), each polished, then the local search. A visit stays only
            if the run gains at least CHAIN_MIN_GAIN_MIN from it: a smaller gain is inside the error of the travel
            times, and a guide that is not worth the trip is better left as a side guide. Then ties go to questing, and
            among plans within GAP_TIE_MIN of the one chosen, the one whose longest stretch of pure grinding is shortest.
            -> (seconds to 60 (pure grinding weighted), sequence)"""
            pool = []
            for b_ in BEAMS:
                r = search(b_)
                if r and walk(list(r[1])) is not None: pool.append(polish(r[1]))
            if SEED_PLAN:
                r = walk(seed_seq())
                if r is not None: pool.append(polish(r[1]))
            total, seq = min(pool, key=lambda r: (round(r[0], 3), r[1]))
            total, seq = local_search(total, seq)
            banned = set()
            while True:
                weak = []
                for n in sorted({v[0] for v in seq}):
                    two = any(v[0] == n and v[1] == 1 for v in seq)
                    for cut in ([v for v in seq if v[0] != n], [v for v in seq if not (v[0] == n and v[1] == 1)] if two else None):
                        r = walk(cut) if cut is not None else None
                        if r is not None and r[0] - total < CHAIN_MIN_GAIN_MIN * 60: weak.append((r[0] - total, n, len(cut), r[1]))
                if not weak: break
                _, n, _, cut = min(weak)
                banned.add((n, 1) if any(v[0] == n for v in cut) else n)             # only the second visit goes, or the zone
                total, seq = polish(cut, frozenset(banned))
            # Ties go to questing. The best plan found may leave a guide out and grind instead for a gain of a few minutes,
            # which is less than the travel assumptions are good for. Such guides are put back, cheapest first, as long as
            # the whole run stays within CHAIN_TIE_MIN of the best plan.
            best_total = total
            while CHAIN_TIE_MIN > 0:
                inside, found = {v[0] for v in seq}, None
                for n in sorted(cands):
                    if n in banned: continue
                    if n not in inside:
                        opts = [seq[:i] + [(n, 0, a)] + seq[i:] for i in range(len(seq) + 1) for a in sorted(cands[n])]
                    elif not any(v[0] == n and v[1] == 1 for v in seq) and (n, 1) not in banned:
                        i0 = next(i for i, v in enumerate(seq) if v[0] == n)
                        opts = [seq[:j] + [(n, 1, seq[i0][2])] + seq[j:] for j in range(i0 + 1, len(seq) + 1)]
                    else: continue
                    for o in opts:
                        r = walk(o)
                        if r is not None and r[0] - best_total <= CHAIN_TIE_MIN * 60 and (found is None or r[0] < found[0] - 1e-9): found = r
                if not found: break
                total, seq = found
            zones_ = {v[0] for v in seq}               # (a plan that leaves out a guide the ties put back is not a tie)
            near = [(t_, list(s_)) for t_, s_ in pool + [(total, seq)] if t_ <= total + GAP_TIE_MIN * 60 and {v[0] for v in s_} >= zones_]
            return min(near, key=lambda r: (round(longest_grind(r[1]) / 60), round(r[0], 3), r[1]))
        def show_plan(seq):
            x, cont = x_ref, cont_ref
            for n, k, a in seq:
                P = SUM[(n,) + cands[n][a]]["parts"][k]
                gap = max(0, XP_AT[P["arrive"]] - x)
                say(f"  {n[:34]:<34} part {k + 1}/{len(SUM[(n,) + cands[n][a]]['parts'])} {cont_of(n)[:4]} plan {P['arrive']:>2} in {lvl_text(x):<9} "
                    f"gap {gap:>7,} XP {grind_secs(x, x + gap) / 3600:4.1f} h | {P['xp']:>7,} XP {P['secs'] / 3600:4.1f} h | out {lvl_text(x + gap + P['xp'])}")
                x = min(XP_60, x + gap + P["xp"])
            say("  not in the chain: " + ", ".join(sorted(set(cands) - {v[0] for v in seq})))
        def above_table(n, L):
            for e1 in range(L, 61):
                r = settle(n, e1)
                while r[0] == "need": summ(*r[1]); r = settle(n, e1)
                if r[0] == "ok": return (e1, r[1])
            return max(cands[n].values())
        def exact(seq):
            """Walk the chain again with exact builds: the level reached decides the arrival level of every guide, also
            for a second visit that the chain comes back to a level after the zone itself would ask for. -> zone: (e1, e2)"""
            asked, req = {n: a for n, k, a in seq if k == 0}, {}
            for _ in range(6):
                x, want = x_ref, {}
                for n, k, a in seq:
                    L = level_of(x)[0]
                    if k == 0:
                        ar = [c for c in sorted(cands[n]) if c >= max(L, asked[n])]
                        e1, e2 = cands[n][ar[0]] if ar else above_table(n, L)
                        if req.get(n, (None, 0))[0] == e1: e2 = max(e2, req[n][1])      # keep the return level found last time
                        want[n] = used = (e1, e2)
                    else:
                        used = want[n]
                        back = summ(n, *used)["parts"][k]["arrive"]
                        if k == 1 and L > back: want[n] = (used[0], L)                  # the chain comes back later: plan the rest from there
                    parts = summ(n, *used)["parts"]
                    P = parts[min(k, len(parts) - 1)]
                    x = min(XP_60, max(x, XP_AT[P["arrive"]]) + P["xp"])
                if want == req: break
                req = want
            return req
        # Plan; then test every zone the plan does in two visits: what would the run take with that zone held to one
        # guide? A split of a zone listed above stays if the run gains at all; any other split has to gain at least
        # CHAIN_TIE_MIN, otherwise the zone is held to one guide and the chain is planned again.
        SPLITS = []
        for _ in range(4):
            cands = make_cands()
            best = plan_chain()
            REQ = exact(best[1])
            SPLITS, fail = [], []
            for n in sorted(n for n in {v[0] for v in best[1]} if len(summ(n, *REQ[n])["parts"]) > 1):
                HELD.add(n); keep_cands, cands = cands, make_cands()
                alt = plan_chain()
                HELD.discard(n); cands = keep_cands
                gain = (alt[0] - best[0]) / 60
                SPLITS.append(dict(zone=n, named=n in TWO_VISITS, hours_two_visits=round(best[0] / 3600, 2), hours_one_guide=round(alt[0] / 3600, 2),
                                   gain_minutes=round(gain), both_visits_in_chain=sum(1 for v in best[1] if v[0] == n) > 1, kept=True))
                if gain <= (0 if n in TWO_VISITS else CHAIN_TIE_MIN): fail.append(n); SPLITS[-1]["kept"] = False
                say(f"two visits: {n}" + ("" if n in TWO_VISITS else " (not one of the five named zones)") +
                    f": the run gains {gain:.0f} min against one guide" + ("" if SPLITS[-1]["kept"] else " -> held to one guide"))
            if not fail: break
            HELD.update(fail); REFUSED_BY_GAIN.update({sp["zone"]: sp for sp in SPLITS if not sp["kept"]})
        SPLITS += [sp for n, sp in sorted(REFUSED_BY_GAIN.items()) if not any(x["zone"] == n for x in SPLITS)]
        order = [(n, k) for n, k, a in best[1]]
        real_ = walk(best[1], weight=1.0, detail=True)
        say(f"chain: {len(order)} visits, model time from {ref or 'level ' + str(level_of(x_ref)[0])} to 60: {real_[0] / 3600:.1f} h "
            f"(grinding everything: {grind_secs(x_ref, XP_60) / 3600:.1f} h); longest pure grind {max(real_[2]['gaps']) / 3600:.1f} h"
            + (f"; search score with pure grinding x{GRIND_WEIGHT:g}: {best[0] / 3600:.1f} h" if GRIND_WEIGHT != 1 else ""))
        if os.environ.get("CZG_PLAN_ONLY"):                  # development aid: show the search result from the table and stop
            show_plan(best[1]); sys.exit(0)
        def alone(n, a):
            """Seconds a zone saves against grinding when it is done on its own from arrival level a."""
            x, save = XP_AT[a], 0.0
            for P in SUM[(n,) + cands[n][a]]["parts"]:
                x = max(x, XP_AT[P["arrive"]]); save += grind_secs(x, x + P["xp"]) - P["secs"]; x += P["xp"]
            return save
        cands = make_cands(True)                    # with the zones kept out of the chain (config chain_exclude)
        for n in sorted(cands):                     # guides the chain leaves out: built for the level at which they pay best on their own
            if n not in REQ:
                few = min(len(SUM[(n,) + c]["parts"]) for c in cands[n].values())          # as one guide, where the zone has such a level
                REQ[n] = cands[n][max((a for a in sorted(cands[n]) if len(SUM[(n,) + cands[n][a]]["parts"]) == few),
                                      key=lambda a: (round(alone(n, a), 3), -a))]
        for n in sorted(STARTERS & set(names)): REQ[n] = (0, 0)

    # ---- final builds ----
    def problems_of(z_):
        """The problems validate() finds in a built guide, from a trial write of a copy of it (nothing is kept)."""
        import copy as _copy
        z_, st_, out_ = _copy.deepcopy(z_), dict(acc=set(), tur=set()), []
        for k_, P_ in enumerate(z_["parts"]):
            out_ += validate(z_, P_, emit_part(z_, P_, k_ + 1, lambda *a: []), st_)
        return out_
    # ---- final builds: drop round by measured rebuilds, then the route searches (the choice of each guide's build) ----
    # Every candidate build starts from the same tables (UNIQUE_NAMES, BUY_FROM as the planning left them), as a worker
    # process would, so the choice is the same for any CZG_JOBS; the chosen build is then made (or read from the cache)
    # guide after guide, each from the tables the one before left, as before.
    FINAL_LOG = []
    def one(n, ex, seed, units=False, state=None, above=None):
        names_, buy_ = state if state is not None else FINAL_PRE
        UNIQUE_NAMES.clear(); UNIQUE_NAMES.update(names_); BUY_FROM.clear(); BUY_FROM.update(buy_)
        z_, st_ = final_build(n, ex, REQ[n], seed, units, above)
        return dict(ex=ex, seed=seed, z=z_, stats=st_, above=above)
    def above_of(t0): return sorted((t0["z"] or {}).get("above") or [])      # the plain build's answer, for its route searches
    def drop_round(n, base):
        """Each unit the estimate puts under DROP_TEST times grinding (divided by the grind weight) is left out in a
        rebuild of its own; those that gain at least DROP_MIN_SEC are then left out together, best first, each kept
        while the run still gains. Returns the build without them and [(quest id, name)]."""
        w = DROP_GRIND_WEIGHT
        if not (DROP_LOW and base["z"] and base["z"]["parts"]): return base, []
        gain = []
        for ratio, u in base["z"]["units"]:
            if ratio >= DROP_TEST / w: break
            if not u.isdisjoint(base["ex"]): continue
            t = one(n, base["ex"] | u, 0)
            d = run_change(base["z"], t["z"], w)
            if d is not None and d <= -DROP_MIN_SEC and not drop_loses_carried(base["z"], t["z"], t["ex"]): gain.append((d, ratio, sorted(u), t))
        cur, out = base, []
        for d, ratio, u, t in sorted(gain, key=lambda x: (round(x[0], 1), x[2])):
            if cur is not base:
                t = one(n, cur["ex"] | set(u), 0); d = run_change(cur["z"], t["z"], w)
            if d is None or d > -DROP_MIN_SEC or drop_loses_carried(cur["z"], t["z"], t["ex"]): continue
            nm_ = [cur["z"]["quests"][i]["name"] for i in u if i in cur["z"]["quests"]]
            out += [(i, cur["z"]["quests"][i]["name"]) for i in u if i in cur["z"]["quests"]]
            say(f"  drop round, {n}: {', '.join(nm_)} left out (estimate {ratio:.2f} of grinding): the run gains {-d / 60:.1f} min")
            cur = t
        return cur, out
    def pick(n, sets):
        """The fastest build among the plain builds of the quest sets and their route searches: same arrival levels, each
        route search ending every part where the plain build of its set does, and no problem the plain build of the
        plan's set does not have. Time is compared to the same XP: the guide's time plus grinding (times the grind
        weight) from where each part ends to where the best one ends."""
        w, base = DROP_GRIND_WEIGHT, sets[0]
        tried = [t for t0 in sets for t in [t0] + ([one(n, t0["ex"], sd, above=above_of(t0)) for sd in range(1, ROUTE_TRIES + 1)] if t0["z"] and t0["z"]["parts"] else [])]
        if len(tried) == 1 or not (base["z"] and base["z"]["parts"]): return base
        def ends(z_): return [(P["arrive"], P["end"]) for P in z_["parts"]]
        arr0 = [P["arrive"] for P in base["z"]["parts"]]
        ok = [t for t in tried if t["z"] and [P["arrive"] for P in t["z"]["parts"]] == arr0
              and ends(t["z"]) == ends(next(t0 for t0 in sets if t0["ex"] == t["ex"])["z"])]
        top = [max(xp_pos(t["z"]["parts"][k]["end"], t["z"]["parts"][k].get("pct", 0)) for t in ok) for k in range(len(arr0))]
        def cost(t): return sum(P["secs"] + w * grind_secs(xp_pos(P["end"], P.get("pct", 0)), top[k]) for k, P in enumerate(t["z"]["parts"]))
        keep, probs0, refused = base, None, 0
        for t in sorted(ok, key=lambda t: (round(cost(t), 1), t["ex"] != base["ex"], t["seed"])):
            if t is base: break
            try:
                if probs0 is None: probs0 = (set(problems_of(base["z"])), passed_givers(base["z"]))
                if set(problems_of(t["z"])) <= probs0[0] and len(passed_givers(t["z"])) <= len(probs0[1]): keep = t; break
            except Exception as e:
                say(f"  final build, {n}: the trial write failed ({type(e).__name__}: {e}); the plain build stays"); break
            refused += 1
        saved = (cost(base) - cost(keep)) / 60
        FINAL_LOG.append((n, keep["seed"], saved, len(ok), refused, keep["ex"] != base["ex"]))
        if keep is not base:
            say(f"  final build, {n}: " + (f"route search {keep['seed']} of {ROUTE_TRIES}" if keep["seed"] else "the plain route") +
                (" without the quests the drop round left out" if keep["ex"] != base["ex"] else "") +
                f" is {saved:.1f} min faster than the plain build ({len(ok)} of {len(tried)} builds keep the parts; {refused} refused for a new problem)")
        return keep
    if PLAN_IN and _only:
        for n in names: SUM[(n,) + REQ[n]] = dict(excluded=PLAN_IN["zones"][n]["excluded"], dropped=PLAN_IN["zones"][n]["dropped"])
    # guide_order() ranks guides by GUIDE_LEVEL: once the chain is known, that is the chain position.
    # Starting zones come first. A guide outside the chain also ranks before the chain: no chain guide may count on
    # it for a hand-in, while what it picks up can still be handed in along the chain.
    if "GUIDE_LEVEL" in globals():
        for n in names:
            at = [i for i, t in enumerate(order) if t[0] == n]
            globals()["GUIDE_LEVEL"][n] = -1 if n in STARTERS else at[0] if at else -0.5
            if at and "GUIDE_LAST" in globals(): globals()["GUIDE_LAST"][n] = at[-1]      # a zone visited twice: where its last part stands
            GUIDE_PARTS[n] = {t[1] + 1: i for i, t in enumerate(order) if t[0] == n}        # and each part (city errands)
        # development aid (CZG_ALLPOS=1): a single-zone build at an earlier plan gives every guide of that plan its chain
        # position, as the full build does; without it the guides not built rank by arrival level and the cross-guide
        # rules (hand-ins left to a later guide, inbound quests) differ from the full build
        if PLAN_IN and _only and os.environ.get("CZG_ALLPOS") == "1":
            for n in sorted(PLAN_IN["zones"]):
                if n in names: continue
                at = [i for i, t in enumerate(order) if t[0] == n]
                globals()["GUIDE_LEVEL"][n] = -1 if n in STARTERS else at[0] if at else -0.5
                if at and "GUIDE_LAST" in globals(): globals()["GUIDE_LAST"][n] = at[-1]
                GUIDE_PARTS[n] = {t[1] + 1: i for i, t in enumerate(order) if t[0] == n}
    # The counted pickups the final builds count carried quests on: each guide's planning build at the levels the plan
    # gives it (closer to the final guides than the first pass, whose table the planning builds used)
    if not (PLAN_IN and _only):
        GUIDE_TAKES_SURE.clear()
        for n in names:
            for q in summ(n, *REQ[n]).get("sure", []): GUIDE_TAKES_SURE[q].add(n)
    FINAL_PRE = (set(UNIQUE_NAMES), dict(BUY_FROM))
    # With the build cache and worker processes, the candidate builds run on the workers first, in three batches (plain
    # builds and their route searches; the drop round's single tests; the route searches of the quest sets the drop
    # round finds); the choice then reads them from the cache.
    pre_ = _CACHE["on"] and JOBS > 1 and bool(ROUTE_TRIES or DROP_LOW)
    def prebuild(keys, what):
        if not (pre_ and keys): return
        UNIQUE_NAMES.clear(); UNIQUE_NAMES.update(FINAL_PRE[0]); BUY_FROM.clear(); BUY_FROM.update(FINAL_PRE[1])
        say(f"final builds: {len(keys)} {what} on {JOBS} processes")
        run_tasks(task_final, keys)
    EX0 = {n: frozenset(summ(n, *REQ[n])["excluded"]) for n in names}
    prebuild([(n, sorted(EX0[n]), list(REQ[n]), 0, True, None) for n in names], "plain builds")
    BASE = {n: one(n, EX0[n], 0, units=True) for n in names}
    prebuild([(n, sorted(EX0[n]), list(REQ[n]), sd, False, above_of(BASE[n])) for n in names if BASE[n]["z"] for sd in range(1, ROUTE_TRIES + 1)],
             "route searches")
    prebuild([(n, sorted(EX0[n] | set(u)), list(REQ[n]), 0, False, None) for n in names if DROP_LOW and BASE[n]["z"]
              for r, u in BASE[n]["z"]["units"] if r < DROP_TEST / DROP_GRIND_WEIGHT and u.isdisjoint(EX0[n])], "drop tests")
    DROPS = {n: drop_round(n, BASE[n]) for n in names}
    prebuild([(n, sorted(DROPS[n][0]["ex"]), list(REQ[n]), sd, False, above_of(DROPS[n][0])) for n in names if DROPS[n][1] for sd in range(1, ROUTE_TRIES + 1)],
             "route searches without the dropped quests")
    CHOICE = {n: pick(n, [BASE[n]] + ([DROPS[n][0]] if DROPS[n][1] else [])) for n in names}
    if FINAL_LOG:
        say(f"final builds: {sum(1 for r in FINAL_LOG if r[1])} of {len(FINAL_LOG)} guides keep a seeded route search, {sum(1 for r in FINAL_LOG if r[5])} "
            f"leave out what the drop round found, {sum(r[2] for r in FINAL_LOG):.1f} min faster in all "
            f"({sum(r[4] for r in FINAL_LOG)} faster builds refused for a new problem)")
    UNIQUE_NAMES.clear(); UNIQUE_NAMES.update(FINAL_PRE[0]); BUY_FROM.clear(); BUY_FROM.update(FINAL_PRE[1])
    def full(n):
        ex0 = frozenset(summ(n, *REQ[n])["excluded"])
        if n not in CHOICE or ex0 != EX0[n]:
            # planned again (pickups no later guide hands in were taken out), or a carried quest no longer counts: the
            # choice is made again, from the same tables as the first choice
            state_ = (set(UNIQUE_NAMES), dict(BUY_FROM))
            EX0[n] = ex0; BASE[n] = one(n, ex0, 0, units=True); DROPS[n] = drop_round(n, BASE[n])
            CHOICE[n] = pick(n, [BASE[n]] + ([DROPS[n][0]] if DROPS[n][1] else []))
            UNIQUE_NAMES.clear(); UNIQUE_NAMES.update(state_[0]); BUY_FROM.clear(); BUY_FROM.update(state_[1])
        c = CHOICE[n]
        t = one(n, c["ex"], c["seed"], state=(set(UNIQUE_NAMES), dict(BUY_FROM)), above=c["above"])
        z, stats = t["z"], t["stats"]
        z["excluded"], z["entry"] = c["ex"], REQ[n][0]
        z["dropped"] = [tuple(d) for d in summ(n, *REQ[n])["dropped"]] + (DROPS[n][1] if c["ex"] != EX0[n] else [])
        return z, stats
    BUILT = {n: full(n) for n in names}
    if PLAN_IN and _only:          # a single zone built at an earlier plan's levels may have fewer parts than that plan
        order = [t for t in order if t[0] not in BUILT or t[1] < len((BUILT[t[0]][0] or {}).get("parts") or [])]
    chain_zones = list(dict.fromkeys(n for n, _ in order))
    def position(n, k):
        """Where a guide part sits in the run: starting zones first, then the chain; a guide outside the chain counts
        as done just before the chain guide it links to."""
        if n in STARTERS: return -1.0
        if (n, k) in order: return float(order.index((n, k)))
        # a side guide: just before the first chain guide whose level range holds the level it ends at (as link() picks
        # its next guide), so what it carries away can still be handed in along the chain (Westfall: The Defias Brotherhood)
        z_ = (BUILT.get(n) or [None])[0]
        if z_ and z_.get("parts"):
            end_ = z_["parts"][-1]["end"]
            for i_, (n2, k2) in enumerate(order):
                p2_ = ((BUILT.get(n2) or [None])[0] or {}).get("parts") or []
                if k2 < len(p2_) and p2_[k2]["arrive"] <= end_ <= max(p2_[k2]["end"], p2_[k2]["arrive"]): return i_ - 0.5
        return None
    if not (PLAN_IN and _only):
        # A quest picked up here and handed in elsewhere is kept only if a later guide of the chain hands it in.
        # Otherwise the pickup is dead. Every quest of the zone that would be dead is taken out at once (not only the
        # ones picked up this time: the route takes at most three such quests along and would pick the next ones), and
        # the zone is built again.
        for _ in range(3):
            hand_in = {}                                    # quest -> positions of the guide parts that take its hand-in
            for n in names:
                z = BUILT[n][0]
                for k, P in enumerate(z["parts"]):
                    # a side guide's hand-in does not keep another guide's pickup: the chain may never go there
                    # (Elwynn Forest's Report to Gryan Stoutmantle would stay in the log)
                    if not (n in STARTERS or (n, k) in order): continue
                    for st in P["steps"]:
                        if st["kind"] == "T" and z["quests"][st["q"]]["inbound"] and position(n, k) is not None:
                            hand_in.setdefault(st["q"], []).append(position(n, k))
            changed = []
            for n in names:
                z = BUILT[n][0]
                acc_at = {st["q"]: k for k, P in enumerate(z["parts"]) for st in P["steps"] if st["kind"] == "A"}
                last = position(n, len(z["parts"]) - 1)
                dead = set()
                for i, v in z["quests"].items():
                    if v["inbound"] or v["finishable"] or v["ends"]: continue       # v["ends"]: handed in here, work outside the zone
                    if v.get("city_end"): continue                                  # handed in in a city on the way to the next guide
                    here = position(n, acc_at[i]) if i in acc_at else last
                    if here is None or not any(p > here for p in hand_in.get(i, [])): dead.add(i)
                dead -= set(EXTRA_EXCL.get(n, ()))
                if dead and (dead & set(acc_at) or _ == 0):
                    EXTRA_EXCL[n] = frozenset(EXTRA_EXCL.get(n, frozenset()) | dead)
                    if dead & set(acc_at): changed.append(n)
            if not changed: break
            say("pickups no later guide hands in, removed: " + ", ".join(f"{n} {sorted(i for i in EXTRA_EXCL[n])[:12]}" for n in changed))
            for n in changed:
                for key in [k for k in SUM if k[0] == n]: del SUM[key]
                BUILT[n] = full(n)

    # ---- side trips at the ends of guide parts ----
    _plan_rows = {(r_["zone"], r_["part"]): r_ for r_ in (PLAN_IN or {}).get("guides", [])}
    def part_ends_of(n, k0):
        """(first, last) point of part k0 of zone n: from this build, else from the plan's guide rows."""
        z_ = (BUILT.get(n) or [None])[0]
        if z_ and k0 < len(z_["parts"]): return part_ends(z_["parts"][k0])
        r_ = _plan_rows.get((n, k0))
        return (r_.get("first"), r_.get("last")) if r_ else (None, None)
    def part_leg(n, k0):
        """The way out of part k0 of zone n to the guide part the chain does next: (its last point, the next part's first
        point, the flight points known on the way, the level), or None (a side guide, the end of the chain)."""
        if (n, k0) in order:
            i_ = order.index((n, k0))
            if i_ + 1 >= len(order): return None
            nxt_, done_, start_ = order[i_ + 1], {ref} | {z_ for z_, _ in order[:i_ + 1]}, ref
        elif n in STARTERS and order and (n, k0 + 1) not in _plan_rows and not ((BUILT.get(n) or [None])[0] and k0 + 1 < len(BUILT[n][0]["parts"])):
            nxt_, done_, start_ = order[0], {n}, n
        else: return None
        last_, first_ = part_ends_of(n, k0)[1], part_ends_of(*nxt_)[0]
        if not last_ or not first_: return None
        z_ = (BUILT.get(n) or [None])[0]
        lvl_ = z_["parts"][k0]["end"] if z_ and k0 < len(z_["parts"]) else _plan_rows.get((n, k0), {}).get("end", 30)
        return tuple(last_), tuple(first_), known_fps(frozenset(done_), start_), lvl_
    def errand_extra(errs, towns, leg):
        """Seconds the hand-ins of these towns add to the way out of a part (each NPC in turn, the walk in the city and a
        talk each), or None."""
        last_, first_, kn_, lvl_ = leg
        via_ = [v_ for v_ in errs if v_["city_end"][0] in towns]
        a_ = trip_secs([last_] + [v_["city_end"][1].pts[0][:3] for v_ in via_] + [first_], kn_, lvl_)
        b_ = trip_secs([last_, first_], kn_, lvl_)
        return None if a_ is None or b_ is None else a_ - b_ + TALK_SEC * len(via_)
    def price_errands(n, k0):
        """The towns whose hand-ins pay for the trip at the end of part k0 of zone n -> ({town: seconds it adds}, [ids of
        the towns that do not pay]); a town is dropped, the worst first, while what it adds to the way is longer than
        grinding its XP at the part's level."""
        z_ = BUILT[n][0]; P_ = z_["parts"][k0]
        errs, leg = part_errands(z_, P_, k0 + 1), part_leg(n, k0)
        if not errs or not leg: return {}, []
        towns = list(dict.fromkeys(v_["city_end"][0] for v_ in errs))
        worth = {t_: sum(adjusted_xp(v_["id"], P_["end"]) for v_ in errs if v_["city_end"][0] == t_) / grind_rate(P_["end"]) for t_ in towns}
        while towns:
            all_ = errand_extra(errs, set(towns), leg)
            if all_ is None: return {}, []
            add = {t_: all_ - (errand_extra(errs, set(towns) - {t_}, leg) or 0.0) for t_ in towns}
            worst = max(towns, key=lambda t_: (add[t_] - worth[t_], t_))
            if add[worst] <= worth[worst]: return add, [v_["id"] for v_ in errs if v_["city_end"][0] not in towns]
            towns.remove(worst)
        return {}, [v_["id"] for v_ in errs]
    if not (PLAN_IN is None and _only):
        # City errands (quests handed in in Stormwind or Ironforge on the way out of a guide part) cost the way through the
        # city; a town's hand-ins stay only where they pay more XP than grinding gives in the minutes they add. The pickups
        # of the others are taken out and the zone is built again.
        changed = []
        for n in names:
            z = BUILT[n][0]
            if not z: continue
            gone_ = [i for k0 in range(len(z["parts"])) for i in price_errands(n, k0)[1]]
            if gone_:
                EXTRA_EXCL[n] = frozenset(EXTRA_EXCL.get(n, frozenset()) | set(gone_)); changed.append((n, gone_))
        if changed:
            say("city errands that do not pay for the trip, removed: " + ", ".join(f"{n} {sorted(g_)}" for n, g_ in changed))
            for n, _g in changed:
                for key in [k for k in SUM if k[0] == n]: del SUM[key]
                BUILT[n] = full(n)
        for n in names:
            if not BUILT[n][0]: continue
            for k0 in range(len(BUILT[n][0]["parts"])):
                add_ = price_errands(n, k0)[0]
                if add_: ERRAND_TRIP[(n, k0 + 1)] = add_

    if not _only:
        # carried quests counted because an earlier guide picks them up as a counted step (in the planning builds): the
        # same held against the final builds
        sure_ = collections.defaultdict(set)
        for m, (zm, _s) in BUILT.items():
            for P in (zm or {}).get("parts", []):
                for st in P["steps"]:
                    if st["kind"] == "A" and not zm["quests"][st["q"]]["cond"]: sure_[st["q"]].add(m)
        miss_ = [(n, i, v["name"]) for n, (z, _s) in sorted(BUILT.items()) if z for i, v in sorted(z["quests"].items())
                 if v.get("carried_sure") and not v["cond"] and not any(b not in STARTERS and guide_order(b) < guide_order(n) for b in sure_[i])]
        say(f"carried quests counted: {sum(1 for z, _s in BUILT.values() if z for v in z['quests'].values() if v.get('carried_sure') and not v['cond'])}; "
            f"without a counted pickup earlier in the final guides: {len(miss_)}" + (f" {miss_[:6]}" if miss_ else ""))
        if miss_:
            # (a pickup the planning build counted that the final guides do not make, such as one taken out above because
            # no later guide hands it in): the quest no longer counts, and the guides that counted it are built again
            for n, i, _nm in miss_: GUIDE_TAKES_SURE.pop(i, None)
            for n in sorted({n for n, i, _nm in miss_}):
                CHOICE.pop(n, None); BUILT[n] = full(n)
            say("carried quests counted again: " + ", ".join(f"{n} {sum(1 for v in BUILT[n][0]['quests'].values() if v.get('carried_sure') and not v['cond'])}"
                                                            for n in sorted({n for n, i, _nm in miss_})))

    # ---- parts, names, and the run of the planned character through the chain ----
    def mob_range(o):
        """Database levels (NPC fields 4 and 5) of the mobs an objective sends you to: (lowest, highest), or None."""
        ids = [nid for sub in (o.get("subs") or [o]) for nid, _ in (sub.get("src") or [])]
        lv = [((NPC[i].get("4") or NPC[i].get("5") or 0), (NPC[i].get("5") or NPC[i].get("4") or 0)) for i in ids if i in NPC]
        lv = [(a, b) for a, b in lv if a > 0 and b <= 63]                 # level 9999 = an NPC you talk to
        return (min(a for a, _ in lv), max(b for _, b in lv)) if lv else None
    def step_key(st): return f"{st['q']}:{(st['o'].get('idxs') or [st['o']['idx']])[0]}"
    def bands_of(z, P):
        """Level bands of a guide part: its kill and collect steps grouped by the database level of their mobs. A band
        holds the steps whose highest mob level lies within 3 levels (41-46 and 46-49 are two bands). Each step keeps
        the level the plan has the character at, so every step where the mobs are above the character can be seen."""
        rows = []
        for idx, st in enumerate(P["steps"]):
            mr = mob_range(st["o"]) if st["kind"] == "O" else None
            if not mr: continue
            rows.append(dict(key=step_key(st), quest=z["quests"][st["q"]]["name"], mobs=list(st["o"].get("mobs") or [])[:4], mob_lo=mr[0], mob_hi=mr[1],
                             plan_level=st["level"], above=mr[1] - st["level"], kills=st["kills"], optional=bool(st.get("cond")), order=idx))
        bands = []
        for r in sorted(rows, key=lambda r: (r["mob_hi"], r["mob_lo"], r["order"])):
            if bands and r["mob_hi"] <= bands[-1][0] + 2: bands[-1][1].append(r)
            else: bands.append((r["mob_hi"], [r]))
        out = []
        for _, rs in bands:
            rs = sorted(rs, key=lambda r: r["order"])
            out.append(dict(mob_lo=min(r["mob_lo"] for r in rs), mob_hi=max(r["mob_hi"] for r in rs), steps=len(rs), kills=sum(r["kills"] for r in rs),
                            plan_lo=min(r["plan_level"] for r in rs), plan_hi=max(r["plan_level"] for r in rs),
                            most_above=max(r["above"] for r in rs), list=rs))
        return out
    PI = {}                                # (zone, part index) -> numbers of that guide part
    # the continent a guide part ends on, from the area of its last step (Zephras Isle ends in Stormwind)
    AREA_CONT = {1519: "Eastern Kingdoms", 1537: "Eastern Kingdoms", 1497: "Eastern Kingdoms", 1637: "Kalimdor", 1638: "Kalimdor"}
    for a_, n_ in sorted(ZONES.items()): AREA_CONT.setdefault(a_, CONTINENT_OF.get(n_, CONTINENT))
    for n_, as_ in sorted(GROUPS.items()):
        for a_ in sorted(as_): AREA_CONT.setdefault(a_, CONTINENT_OF.get(n_, CONTINENT))
    def area_cont(a, dflt):
        for _ in range(4):
            if a in AREA_CONT: return AREA_CONT[a]
            if a not in PARENT: break
            a = PARENT[a]
        return dflt
    def need_level(z, P):
        """The level a guide part's quests really need: the lowest recorded required level of its
        counted quests (a quest with no recorded requirement says nothing), never above the part's planned level."""
        rq = [z["quests"][i]["req"] for i in P["home"] if z["quests"][i]["q"].get("4") and (z["quests"][i]["req"] > 1 or P["arrive"] <= 5)]
        return min([P["arrive"]] + [max(1, min(rq))] if rq else [P["arrive"]])
    for n in names:
        z = BUILT[n][0]
        for k, P in enumerate(z["parts"]):
            if P["steps"] and P["steps"][-1]["kind"] == "B": P["break"] = P["steps"].pop()    # said in the closing step instead
            P["bands"] = bands_of(z, P)
            # the mobs the name speaks of: counted steps only, without mobs that are grey to the plan's character
            counted = [r for b in P["bands"] for r in b["list"] if not r["optional"] and r["mob_hi"] > gray_level(r["plan_level"])]
            # a part whose kill steps are all optional (no data to count them) names their range instead
            counted = counted or [r for b in P["bands"] for r in b["list"] if r["mob_hi"] > gray_level(r["plan_level"])]
            P["mob_span"] = (min(max(r["mob_lo"], gray_level(r["plan_level"]) + 1) for r in counted), max(r["mob_hi"] for r in counted)) if counted else None
            mobs = "" if not P["mob_span"] else f"mobs {P['mob_span'][0]}-{P['mob_span'][1]}" if P["mob_span"][1] > P["mob_span"][0] else f"mobs {P['mob_span'][0]}"
            tag = ", ".join(x for x in (f"part {k + 1} of {len(z['parts'])}" if len(z["parts"]) > 1 else "", mobs) if x)
            # the name says what the guide covers: the character's levels from arrival to the end, and the levels of its mobs
            P["title"] = (f"{P['arrive']}-{P['end']} {n}" if P["end"] > P["arrive"] else f"{P['arrive']} {n}") + (f" ({tag})" if tag else "")
            P["continent"] = cont_of(n)
            real = [st for st in P["steps"] if not st.get("cond") and st["kind"] not in "SB" and st.get("p")]
            PI[(n, k)] = dict(zone=n, part=k, parts=len(z["parts"]), title=P["title"], continent=cont_of(n), arrive=P["arrive"], end=P["end"],
                              pct=P.get("pct", 0), xp=P["xp"] + P["kill_xp"] + P["grind_xp"], secs=P["secs"], quests=len(P["home"]),
                              map_in=AREA2MAP.get(real[0]["p"][2]) if real else None, map_out=AREA2MAP.get(real[-1]["p"][2]) if real else None,
                              cont_out=area_cont(real[-1]["p"][2], cont_of(n)) if real else cont_of(n), need=need_level(z, P), mob_span=P["mob_span"])
            tail_maps_ = [int(m_) for l_ in (TAIL.get(n) or []) for m_ in re.findall(r"\{map:(\d+)\}", l_)] if k == len(z["parts"]) - 1 else []
            if tail_maps_: PI[(n, k)]["cont_out"] = area_cont(tail_maps_[-1], PI[(n, k)]["cont_out"])      # the closing steps of the config end there
            PI[(n, k)]["first"], PI[(n, k)]["last"] = part_ends(P)                                          # where travel in ends and out starts
            tail_pts_ = [[float(x_), float(y_), int(m_)] for l_ in (TAIL.get(n) or []) for m_, x_, y_ in re.findall(r"\{map:(\d+)\},([\d.]+),([\d.]+)", l_)] if tail_maps_ else []
            if tail_pts_: PI[(n, k)]["last"] = tail_pts_[-1]
        # Later parts: a quest whose lead-in was handed in during an earlier part, or that was picked up there, is only
        # there for a character who did that part. Its pickup is gated on the lead-in and its other steps on having
        # the quest, so a character who starts with the later part is never told to do something the game refuses.
        seen_t, seen_a, gated = set(), set(), {}
        for k, P in enumerate(z["parts"]):
            if k:
                tur_here = set()
                for st in P["steps"]:
                    i = st["q"]
                    if i is None or z["quests"][i]["cond"] or st.get("cond") or st["kind"] not in "AOT": continue
                    if st["kind"] == "T": tur_here.add(i)
                    if st["kind"] != "A":
                        if i in seen_a: gated.setdefault(i, [])
                        continue
                    q = z["quests"][i]["q"]
                    single, group, parent = (q.get("13") or []), [abs(g) for g in (q.get("12") or [])], q.get("25")
                    lead = []
                    if single and not any(p in tur_here and p not in gated for p in single):
                        lead += ([("T", p) for p in single if p in gated] or [("T", p) for p in single if p in seen_t])[:1]
                    lead += [("T", p) for p in group if p in seen_t or p in gated]
                    if parent and (parent in gated or parent in seen_a): lead.append(("O", parent))
                    if lead: gated[i] = lead
                for st in P["steps"]:
                    if st["q"] in gated:
                        st["cond"] = True
                        # the gate form: ("T", (ids,)); the pass in build_zone normally got here first
                        if st["kind"] == "A": st["gate"] = list(dict.fromkeys(list(st["gate"]) + [(gk_, (gv_,)) if gk_ == "T" and not isinstance(gv_, tuple) else (gk_, gv_) for gk_, gv_ in gated[st["q"]]]))
            seen_t |= {st["q"] for st in P["steps"] if st["kind"] == "T"}
            seen_a |= {st["q"] for st in P["steps"] if st["kind"] == "A"}
        for i in gated: z["quests"][i]["cond"] = True
        z["gated_parts"] = sorted(gated)
    if PLAN_IN and _only:
        for row in PLAN_IN["guides"]:
            PI.setdefault((row["zone"], row["part"]), row)
    # Keep the hearthstone bound on the other continent. The chain crosses the sea between runs of guides on one continent;
    # a run that binds nowhere keeps the stone at the last inn of the run before it, and one hearth at its end crosses
    # back. The run's own hearths go (for the planned character: a character whose stone is set elsewhere still binds and
    # hearths there, every changed step is gated on where the stone is set). A run is kept when the shorter way out gains
    # more than its own hearths save; no two neighbouring runs (a kept run binds nowhere, so the run after it has nothing
    # to keep). CZG_KEEPBIND=0 turns it off.
    def kb_area(st_):
        return BIND_AREA.get(st_.get("hub")) or BIND_AREA_EXTRA.get(st_.get("hub")) or BIND_AREA_EXTRA.get(st_.get("npc")) or \
               {"Innkeeper Belm": 131, "Innkeeper Farley": 87}.get(st_.get("npc"))
    def kb_part(t_): return BUILT[t_[0]][0]["parts"][t_[1]]
    KEPT_BIND = []
    if TRAVEL and order and os.environ.get("CZG_KEEPBIND", "1") == "1" and all(t_[0] in BUILT for t_ in order):
        ks_ = [k_ for (n_, k_) in PI if n_ == ref and n_ in BUILT]
        kb_seq = ([(ref, max(ks_))] if ks_ else []) + list(order)
        kb_runs = []
        for t_ in kb_seq:
            if kb_runs and PI[t_]["continent"] == PI[kb_runs[-1][-1]]["continent"]: kb_runs[-1].append(t_)
            else: kb_runs.append([t_])
        def kb_last_bind(run_):
            for t_ in reversed(run_):
                hb_ = [st for st in kb_part(t_)["steps"] if st["kind"] == "H" and not st.get("cond")]
                if hb_: return t_, hb_[-1]
            return None, None
        kb_cands = []
        for r_ in range(1, len(kb_runs) - 1):
            run_ = kb_runs[r_]; kt_, kh_ = kb_last_bind(kb_runs[r_ - 1])
            last_ = run_[-1]; i_ = kb_seq.index(last_); nxt_ = kb_seq[i_ + 1]
            area_ = kb_area(kh_) if kh_ else None
            if not area_ or not PI[last_].get("last") or not PI[nxt_].get("first"): kb_cands.append(None); continue
            done_ = frozenset([ref] + [z_ for z_, _ in kb_seq[1:i_ + 1]])
            x_ = xp_pos(PI[last_]["end"], PI[last_]["pct"])
            way_ = leg_secs((last_[0], PI[last_]), PI[nxt_], nxt_[0], frozenset(z_ for z_ in done_ if z_ != nxt_[0] or nxt_[1] > 0), x_, ref)
            via_ = travel_secs(tuple(kh_["p"]), tuple(PI[nxt_]["first"]), known_fps(done_, ref), level_of(x_)[0])
            if via_ is None: kb_cands.append(None); continue
            cost_ = sum(st.get("saved", 0) for t_ in run_ for st in kb_part(t_)["steps"] if st["kind"] == "S" and not st.get("cond"))
            kb_cands.append(dict(run=run_, kt=kt_, kh=kh_, area=area_, via=via_, gain=way_ - via_ - HS_CAST, cost=cost_))
        kb_best, kb_take = [0.0] * (len(kb_cands) + 1), {}
        for i_, c_ in enumerate(kb_cands):
            v_ = c_["gain"] - c_["cost"] if c_ and c_["gain"] - c_["cost"] > 60 else None
            b_ = ((kb_best[i_ - 1] if i_ else 0.0) + v_) if v_ is not None else -1.0
            kb_take[i_] = b_ > kb_best[i_]; kb_best[i_ + 1] = max(kb_best[i_], b_)
        i_ = len(kb_cands) - 1
        while i_ >= 0:
            if kb_take.get(i_): KEPT_BIND.insert(0, kb_cands[i_]); i_ -= 2
            else: i_ -= 1
        for c_ in KEPT_BIND:
            hub_ = c_["kh"].get("hub") or next((nm_ for nm_, a_ in BIND_AREA.items() if a_ == c_["area"]), None) or f"{c_['kh']['npc']}'s inn"
            from_, until_ = PI[c_["kt"]]["title"], PI[c_["run"][-1]]["title"]
            for t_ in c_["run"]:
                PP_, add_ = kb_part(t_), 0.0
                for st in PP_["steps"]:
                    if st.get("cond"): continue
                    if st["kind"] == "H":
                        st.update(keep_area=c_["area"], keep_hub=hub_, keep_from=from_, keep_until=until_)
                        add_ -= st.get("travel_s", 0) + st.get("act_s", 0)        # the planned character skips the bind
                    elif st["kind"] == "S":
                        st["skip_area"] = c_["area"]; add_ += st.get("saved", 0)    # and runs where the hearth was
                PP_["secs"] += add_; PI[t_]["secs"] = PP_["secs"]
            PP_ = kb_part(c_["run"][-1])
            PP_["steps"].append(dict(kind="S", q=None, p=tuple(c_["kh"]["p"]), g=None, o=None, gate=[], inbound=False, saved=c_["gain"], hub=hub_,
                                    last=True, kept_area=c_["area"], kept_from=from_, part=PP_["steps"][-1].get("part"), level=PP_["end"],
                                    travel_s=HS_CAST, act_s=0.0, xp=0, kxp=0, dxp=0, kills=0, cond=False, yards=0, dir=None))
            PP_["secs"] += HS_CAST
            PI[c_["run"][-1]].update(secs=PP_["secs"], last=list(c_["kh"]["p"]), kept_hs=hub_)
            say(f"kept bind: {' + '.join(PI[t_]['title'] for t_ in c_['run'])} keep the stone at {hub_} ({from_}): the way on "
                f"{(c_['gain'] + c_['via'] + HS_CAST) / 60:.1f} -> {(c_['via'] + HS_CAST) / 60:.1f} min, their own hearths {c_['cost'] / 60:.1f} min")
    # the planned character
    x, cont, prev, t_guides, t_grind, t_travel = x_ref, cont_ref, None, 0.0, 0.0, 0.0
    ks_ = [k_ for (n_, k_) in PI if n_ == ref]
    at_ = (ref, max(ks_)) if ks_ else None                 # where the character stands: the end of the starting zone's guide
    done_ = set()
    for n, k in order:
        r = PI[(n, k)]
        gap = max(0, XP_AT[r["arrive"]] - x)
        r.update(kind="chain", pos=order.index((n, k)), x_before=x, gap=gap, grind_secs=grind_secs(x, x + gap),
                 travel_secs=leg_secs((at_[0], PI[at_]) if at_ else None, r, n, frozenset(z for z in done_ if z != n or k > 0), x, ref),
                 prev=prev, leg_from=PI[at_]["title"] if at_ else None)
        x = min(XP_60, x + gap + r["xp"]); r["x_out"] = x
        t_guides += r["secs"]; t_grind += r["grind_secs"]; t_travel += r["travel_secs"]
        cont, prev = r["continent"], (n, k)
        done_.add(n); at_ = (n, k)
    for (n, k), r in sorted(PI.items()):
        if r.get("kind") == "chain": continue
        r.update(kind="start" if n in STARTERS else "side", pos=None, x_before=None, gap=0, grind_secs=0.0, travel_secs=0.0, prev=None,
                 x_out=int(xp_pos(r["end"], r["pct"])))
    def link(n, k):
        """The guide after (n, k): the next one of the chain; from a starting zone or a guide outside the chain, the
        first chain guide planned for the level the character has by then (never one planned for a lower level)."""
        r = PI[(n, k)]
        if r["kind"] == "chain": return order[r["pos"] + 1] if r["pos"] + 1 < len(order) else None
        if k + 1 < r["parts"] and r["kind"] == "start": return (n, k + 1)
        L = level_of(r["x_out"])[0]
        # the chain guide whose level range holds the character's level (on the continent the guide ends on
        # first); only if none does, the first one planned above it
        fits = [t for t in order if t[0] != n and PI[t]["arrive"] <= L <= max(PI[t]["end"], PI[t]["arrive"])]
        fits.sort(key=lambda t: (PI[t]["continent"] != r.get("cont_out", r["continent"]), order.index(t)))
        return fits[0] if fits else next((t for t in order if PI[t]["arrive"] >= L and t[0] != n), None)
    NEXT_GUIDE.clear()
    for (n, k), r in sorted(PI.items()):
        nx = link(n, k)
        r["next"] = nx
        if nx: NEXT_GUIDE[r["title"]] = PI[nx]["title"]
    for (n, k), r in sorted(PI.items()):       # the way from a starting zone (or a side guide) to the guide it links to
        if r["kind"] != "chain" and r.get("next"):
            r["leg_out_secs"] = leg_secs((n, r), PI[r["next"]], r["next"][0], frozenset({n}), r["x_out"], n if n in STARTERS else ref)
    SIDE = sorted((t for t, r in PI.items() if r["kind"] == "side"), key=lambda t: (PI[t]["arrive"], t))
    # Hand-written closing steps (config "tail") were needed when a quest left the continent. With one quest table the
    # route may pick such a quest up itself, and the chain decides which guide comes next: a pickup in the tail is
    # dropped when the route has it already, or when no guide on the way from here hands it in.
    for n in names:
        if not TAIL.get(n): continue
        z = BUILT[n][0]
        acc_ = {st["q"] for P in z["parts"] for st in P["steps"] if st["kind"] == "A"}
        if PLAN_IN and _only:                                 # as written by the full build
            # less what this build's route picks up itself (Zephras Isle: "accepted twice: 94946")
            src_, out_, cur_, had_ = TAIL[n], [], None, False      # (the config's tail: the plan file holds the old one)
            for l in src_ + ["step"]:
                if l.strip() == "step":
                    if cur_ and (any(re.match(r"\s*\.(accept|turnin) ", x) for x in cur_) or not had_): out_ += cur_
                    cur_, had_ = [l], False; continue
                m_ = re.match(r"\s*\.accept (\d+)", l)
                had_ = had_ or bool(re.match(r"\s*\.(accept|turnin) ", l))
                if not (m_ and int(m_.group(1)) in acc_) and cur_ is not None: cur_.append(l)
            TAIL[n] = out_
            continue
        nx = PI[(n, len(z["parts"]) - 1)].get("next")
        path = order[order.index(nx):] if nx in order else []
        handed = {st["q"] for t in path if t[0] in BUILT for st in BUILT[t[0]][0]["parts"][t[1]]["steps"] if st["kind"] == "T"}
        in_tail = {int(m.group(1)) for l in TAIL[n] for m in [re.match(r"\s*\.turnin -?(\d+)", l)] if m}
        blocks, cur_ = [], None
        for ln in TAIL[n]:
            if ln.strip() == "step": cur_ = [ln]; blocks.append(cur_)
            elif cur_ is not None: cur_.append(ln)
        out_ = []
        for b in blocks:
            keep = []
            for l in b:
                m = re.match(r"\s*\.accept (\d+)", l)
                i_ = int(m.group(1)) if m else None
                if m and (i_ in acc_ or (i_ not in in_tail and i_ not in handed)): continue
                keep.append(l)
            if any(re.match(r"\s*\.(accept|turnin) ", l) for l in keep) or not any(re.match(r"\s*\.(accept|turnin) ", l) for l in b): out_ += keep
        TAIL[n] = out_
    # Level bands inside a guide: say so on every step whose mobs are more than 2 levels above the plan's character, and
    # turn every grind step into a level break that names the levels of the next area and what else can be done.
    for n in names:
        z = BUILT[n][0]
        for k, P in enumerate(z["parts"]):
            S = P["steps"]
            for i, st in enumerate(S):
                if st["kind"] == "O" and not st["o"].get("elite"):
                    mr = mob_range(st["o"])
                    # at 3 and more emit_part warns itself, with the level the plan uses; the real top of the range
                    # is said as well when it is higher than that
                    if mr and mr[1] - st["level"] > 2 and (st["o"]["moblvl"] - st["level"] < 3 or mr[1] - st["level"] > round(st["o"]["moblvl"] - st["level"])):
                        st["extra"] = [f"    >>|cRXP_WARN_The mobs here are level {mr[0]}-{mr[1]}: up to {mr[1] - st['level']} levels above the "
                                       f"plan's level {st['level']} at this step. Pull one at a time.|r"]
                elif st["kind"] == "G":
                    after = [m for m in (mob_range(t["o"]) for t in S[i + 1:i + 9] if t["kind"] == "O") if m]
                    area = f"mobs of level {min(a for a, _ in after)}-{max(b for _, b in after)}" if after else "the next quests"
                    nx = PI[(n, k)].get("next")
                    alt = (f", or leave {n} for now, do {PI[nx]['title']} (planned for level {PI[nx]['arrive']}) and come back at level {st['need']}"
                           if nx and PI[nx]["arrive"] <= st["need"] + 1 else "")
                    st["extra"] = [f"    >>|cRXP_WARN_Level break: what comes next in {n} ({area}) is for level {st['need']}. The plan has you at level "
                                   f"{st['level']} here, {st['kxp']:,} XP short.|r Grind it on the mobs below (about {st['kills'] * (KILL_SEC + GRIND_WALK) / 60:.0f} min){alt}."]
    def hours_text(secs):
        m = secs / 60
        return f"{m:.0f} min" if m < 90 else f"{m / 60:.1f} hours"
    def dungeons_for(lo, hi):
        """Dungeon quest guides that pay at a gap from level lo to hi (GAP_DUNGEONS): those that pay at the model's grind,
        then those that pay only when grinding is slower."""
        fit = [d for d in GAP_DUNGEONS if d[3] <= lo + 2 and d[1] >= hi]
        return [d for d in fit if d[6]], [d for d in fit if not d[6]]
    def dungeon_line(lo, hi):
        """The "with a group" line of a closing step (two lines at most), or None."""
        pay, slow = dungeons_for(lo, hi)
        ds_ = pay + slow
        if not ds_: return None
        def one(d): return f"{d[2]} ({d[0]}-{d[1]}, +{d[4] // 1000}k quest XP" + ("" if d[6] else ", if grinding is slow") + ")"
        return ("    >>|cRXP_WARN_With a group:|r " + join_and([one(d) for d in ds_[:2]]) +
                (f"; also {join_and([d[2] for d in ds_[2:]])}" if ds_[2:] else "") + " (dungeon guides). Alone, skip them.")
    def honest(secs): return f"{hours_text(secs)} at {KILL_SEC + GRIND_WALK} s a kill, about {hours_text(secs / SLOW_GRIND)} with eating and drinking"
    INN_LINE = "    >>|cRXP_WARN_Stopping for the day? Log out in an inn or a city: rested XP doubles your kill XP.|r"
    def alt_text(L, x_out, r2):
        """Other guides that fill a gap below r2: side zone guides at this level, and chain guides passed over."""
        alts = [PI[t] for t in SIDE if t[0] != r2["zone"] and PI[t]["arrive"] <= L + 1 and PI[t]["end"] + 2 >= L and PI[t]["x_out"] > x_out]
        skipped = [PI[t] for t in order if PI[t]["arrive"] < r2["arrive"] and PI[t]["x_out"] > x_out and PI[t]["zone"] != r2["zone"]
                   and PI[t]["pos"] < r2["pos"]] if r2.get("pos") is not None else []
        zs = sorted(alts + skipped[-2:], key=lambda a: (-a["xp"], a["title"]))[:2]
        return [f"{short_title(a['title'])} (level {a['arrive']})" for a in zs]
    def gap_text(x_out, nxt):
        """What the closing step says about the XP between the end of a guide and the level the next one expects (two
        lines at most). -> (lines, level the step's .xp asks for or 0). A short grind to the planned level is asked for;
        a long one never: the step then asks only for the level the next guide's quests need, says how big the gap is and
        names the guides that fill it."""
        r2 = PI[nxt]
        gap = max(0, XP_AT[r2["arrive"]] - x_out)
        L = level_of(x_out)[0]
        if not gap:
            ahead = "" if L == r2["arrive"] else f" You are {L - r2['arrive']} level{'s' if L - r2['arrive'] != 1 else ''} ahead."
            return [f"    >>|cRXP_WARN_It expects level {r2['arrive']}; you should be about level {lvl_text(x_out)}.|r{ahead}"], 0
        kills = math.ceil(gap / mob_xp(L, L)); secs = grind_secs(x_out, x_out + gap)
        alts = alt_text(L, x_out, r2)
        dg_ = dungeon_line(L, r2["arrive"])
        stops = (BUILT[nxt[0]][0]["parts"][nxt[1]].get("catch") or BUILT[nxt[0]][0]["parts"][nxt[1]].get("catch_carry")) if nxt[0] in BUILT else None
        need = min(r2.get("need", r2["arrive"]), r2["arrive"])
        wait_ = f" The step below waits for level {need}." if need > L else ""
        head_ = f"    >>|cRXP_WARN_It is planned for level {r2['arrive']}; you should be about level {lvl_text(x_out)}, {gap:,} XP below.|r"
        if stops:
            # the grind is cut into stops at the next guide's own quest mobs (written there)
            return ([head_ + f" {len(stops)} grind stop{'s' if len(stops) > 1 else ''} there make{'' if len(stops) > 1 else 's'} it up.{wait_}"] +
                    ([dg_] if dg_ else [])), (need if need > L else 0)
        if secs <= LONG_GRIND_MIN * 60:
            return [f"    >>|cRXP_WARN_It expects level {r2['arrive']}; you should be about level {lvl_text(x_out)}, {gap:,} XP short.|r "
                    f"Grind it (about {kills:,} kills, {hours_text(secs)})" + (f" or do {alts[0]} first." if alts else ".")] + \
                   ([dg_] if dg_ else []), r2["arrive"]
        return [head_ + (" You can start it now." if need <= L else wait_) + f" Grinding it: about {kills:,} kills, {hours_text(secs)}.",
                ] + (["    >>|cRXP_WARN_Or first:|r " + " or ".join(alts) + "."] if alts else []) + \
               ([dg_] if dg_ else []), (need if need > L else 0)
    def optional_text(n, k):
        """A guide whose optional steps hold much more XP than it counts: what that does to the level."""
        r = PI[(n, k)]; z = BUILT[n][0]; P = z["parts"][k]
        lv = max(1, min(59, P["end"]))
        opt = sum(adjusted_xp(i, lv) for i in sorted(set(P.get("optional", []))) if not z["quests"][i].get("extra"))
        opt += int((P.get("opt_kills") or 0) * mob_xp(lv, lv) * 0.8)
        if opt < 0.2 * max(1, r["xp"]) or opt < XP_TO_NEXT[lv] / 4: return []
        hi = min(XP_60, r["x_out"] + opt)
        return [f"    >>|cRXP_WARN_Optional steps, not counted: up to about {opt:,} XP more (about level {lvl_text(hi)} instead of "
                f"{lvl_text(r['x_out'])} if you did most of them).|r"]
    def closing_step(n, k):
        r = PI[(n, k)]; nxt = r["next"]; z = BUILT[n][0]; P = z["parts"][k]
        L = ["step", f"    >>|cRXP_WARN_End of {r['title']}.|r"]
        if P.get("break"):
            b = P["break"]
            # not "for level N and up": N is where part 2 is planned, the quests themselves need less
            L.append(f"    >>The other {b['waiting']} quests of {n} need a higher level (their required level, or quest level more than {QUEST_ABOVE} above you): "
                     f"they are part {k + 2}, planned from level {b['need']}" + (", which the chain comes back for." if (n, k + 1) in order else ", a side guide outside the chain."))
        L += optional_text(n, k)
        if not nxt:
            short = max(0, XP_60 - r["x_out"])
            Lv = level_of(r["x_out"])[0]
            stops = P.get("catch60") or (P.get("catch") if P.get("to60") else None)
            L.append((f"    >>|cRXP_WARN_This is the last guide of the chain: with its grind stops you should be level 60 now.|r" if stops else
                      f"    >>|cRXP_WARN_This is the last guide of the chain. You should be about level {lvl_text(r['x_out'])}.|r") +
                     (f" Level 60 is about {short:,} XP away and no zone guide covers it: grind mobs of your level (about "
                      f"{math.ceil(short / mob_xp(59, 59)):,} kills, {honest(grind_secs(r['x_out'], XP_60))})." if short and not stops else ""))
            dg_ = dungeon_line(Lv, 60) if short else None
            if dg_: L.append(dg_)
            L.append(INN_LINE)
            L.append("    .xp 60 >>Reach level 60")
            return L
        r2 = PI[nxt]
        L.append(f"    >>|cRXP_WARN_Next guide: {r2['title']}|r ({r2['continent']})." +
                 ("" if r["kind"] == "chain" else " It is the chain guide for your level."))
        lines, ask = gap_text(r["x_out"] + sum(x_ for _, x_ in P.get("catch_next", [])) - P.get("carry_out", 0), nxt); L += lines
        L.append(INN_LINE)
        here = r.get("cont_out", r["continent"])            # where this guide really ends
        if r.get("kept_hs") and r2["continent"] != here:
            L.append(f"    >>|cRXP_WARN_The hearth above takes you across:|r your hearthstone is still set to {r['kept_hs']}. "
                     f"Without it:")
        if r2["continent"] != here:
            L.append(f"    >>|cRXP_WARN_{r2['zone']} is on the other continent:|r Menethil to Auberdine or Theramore, Booty Bay to Ratchet "
                     f"(Classic boats; not checked on Forever).")
        if r["kind"] != "chain":            # a starting zone or side guide: name the first chain guide that needs no crossing
            Lv = level_of(r["x_out"])[0]
            near = next((PI[t] for t in order if PI[t]["continent"] == here and PI[t]["arrive"] >= Lv and t[0] != n and t != nxt), None)
            g2 = max(0, XP_AT[near["arrive"]] - r["x_out"]) if near else 0
            # (not when the grind there would take longer than half a day's play: then it is no real choice)
            if near and r2["continent"] != here and grind_secs(r["x_out"], r["x_out"] + g2) <= 4 * 3600:
                L.append(f"    >>To stay on this continent: the first guide of the chain here is {near['title']}, planned for level {near['arrive']}" +
                         (f" (about {g2:,} XP short: grinding, {honest(grind_secs(r['x_out'], r['x_out'] + g2))})." if g2 else "."))
                if GUIDE_RACE.get(n) == "NightElf":
                    L.append(f"    >>Night Elves: the addon's own guides go on to Darkshore at this level. This chain's {near['title']} is planned "
                             f"for level {near['arrive']} and is not built for an earlier start, so this guide sends you to {r2['zone']}, which fits your level.")
        # the way into the part that comes next (a later part has its own note: where you land)
        arr_ = (ARRIVE.get(f"{r2['zone']} part {r2['part'] + 1}") if r2["part"] else None) or ARRIVE.get(r2["zone"])
        if arr_: L.append(f"    >>|cRXP_WARN_Getting to {r2['zone']}:|r {arr_}")
        for c_, t_ in CLASS_NOTES.get((n, k + 1), []): L.append(f"    >>|cRXP_WARN_{t_}|r << {c_}")       # shown to that class only
        if ask: L.append(f"    .xp {ask} >>Reach level {ask}")
        if r2["map_in"] and r2["map_in"] != r["map_out"]: L.append(f"    .zone {r2['map_in']} >>Travel to {r2['zone']}")
        elif not ask: L.append(f"    .xp {min(r2['arrive'], level_of(r['x_out'])[0])} >>Go on with the next guide")
        return L
    def head_line(n, k):
        """Chain facts for the first step (two lines at most): the level the guide is planned for and how the chain gets
        there."""
        r = PI[(n, k)]; z = BUILT[n][0]; P = z["parts"][k]
        if r["kind"] == "start": return None
        # only requirements the data records (a missing one reads as level 1)
        reqs = [z["quests"][i]["req"] for i in P["home"] if z["quests"][i]["q"].get("4") and z["quests"][i]["req"] > 1] or [r["arrive"]]
        span = f"level {min(reqs)}-{max(reqs)}" if max(reqs) > min(reqs) else f"level {min(reqs)}"
        # what to do below the planned level is said by the level step, shown first to a character below it;
        # this line keeps the chain facts
        low = f"Quests need {span}."
        if r["kind"] == "side" and n in CHAIN_EXCLUDE:
            return f"    >>|cRXP_WARN_Side guide, planned for level {r['arrive']}, not in the chain: {CHAIN_EXCLUDE[n]}|r {low}"
        if r["kind"] == "side":
            return (f"    >>|cRXP_WARN_Side guide, planned for level {r['arrive']}, not in the chain (by the plan's numbers it does not "
                    f"pay against the guides around it): use it to fill a gap.|r {low}")
        pr = PI[r["prev"]] if r["prev"] else None
        came = (f"The chain reaches it from {short_title(pr['title'])} at about level {lvl_text(r['x_before'])}" if pr else
                f"The chain starts here after {ref}, at about level {lvl_text(r['x_before'])}" if ref else "")
        gap = f", then {r['gap']:,} XP of grinding" if r["gap"] else ""
        if r["gap"] and P.get("catch"):
            gap = (f", {r['gap']:,} XP below: {len(P['catch'])} grind stop{'s' if len(P['catch']) > 1 else ''} here" +
                   (f", the last {P['carry_out']:,} XP at stops after it" if P.get("carry_out") else ""))
        elif r["gap"] and r["grind_secs"] > LONG_GRIND_MIN * 60:           # the closing step before does not force it
            gap = f", {r['gap']:,} XP below: the guide waits before each pickup that needs more"
        if P.get("carry_in") and P.get("catch_carry"):
            # the grind stops of a gap before an earlier guide that this guide takes over
            gap += f"; {len(P['catch_carry'])} more grind stop{'s' if len(P['catch_carry']) > 1 else ''} here for the gap before"
        return f"    >>|cRXP_WARN_Planned for level {r['arrive']}.|r {came}{gap}. {low}"
    def header_fix(text, n, k):
        """The guide's summary line: the levels the chain brings and leaves the
        character at, and how much of the counted XP rests on pickups the data does not confirm (steps that close by
        themselves when the game does not offer the quest)."""
        r = PI[(n, k)]; z = BUILT[n][0]; P = z["parts"][k]
        head = f">>|cRXP_WARN_{z['name']}: arrive at level {P['arrive']}, leave at about level {P['end']} ({P.get('pct', 0) * 100:.0f}% into it). "
        if head not in text: return text
        x_in = r["x_before"] if r["kind"] == "chain" and r["x_before"] is not None else xp_pos(P["arrive"])
        x_in = max(x_in, XP_AT[P["arrive"]])
        x_out = r["x_out"] if r["kind"] == "chain" else x_in + r["xp"]
        new = f">>|cRXP_WARN_{z['name']}: arrive at level {P['arrive']}"
        if x_in > XP_AT[P["arrive"]] + 0.05 * XP_TO_NEXT[min(59, P["arrive"])]:
            new += f" (the chain brings you at about level {lvl_text(x_in)})"
        new += f", leave at about level {lvl_text(x_out)}. "
        text = text.replace(head, new, 1)
        tried = set()
        for blk in text.split("\nstep")[1:]:
            acc = [int(m.group(1)) for m in re.finditer(r"^\s*\.accept (\d+)", blk, re.M)]
            if not acc: continue
            gates = {int(m.group(1)) for m in re.finditer(r"^\s*\.(?:isQuestTurnedIn|isOnQuest|isQuestComplete|questcount 1,)\s*(\d+)", blk, re.M)}
            if re.search(r"^\s*#czgtry\b", blk, re.M) or gates & tried: tried.update(acc)
        q_try = sorted({st["q"] for st in P["steps"] if st["kind"] == "T" and st["xp"] > 0 and st["q"] in tried})
        if not q_try: return text
        t_xp = sum(st["xp"] for st in P["steps"] if st["kind"] == "T" and st["q"] in q_try) + \
               sum(st["kxp"] for st in P["steps"] if st["kind"] == "O" and st["q"] in q_try)
        add = (f" Of the counted XP, about {t_xp:,} XP ({len(q_try)} quest{'s' if len(q_try) != 1 else ''}) rest on pickups the data does not confirm "
               f"(steps that close by themselves if the game does not offer the quest): without them you leave at about level {lvl_text(max(x_in, x_out - t_xp))}.")
        at = text.index(new) + len(new)
        end = text.index("|r", at)
        return text[:end] + add + text[end:]
    def with_chain(text, n, k):
        """Add the chain line to the first step every character sees, and the closing step."""
        text = header_fix(text, n, k)
        blocks = text.split("\nstep")
        hl = head_line(n, k)
        # a later part whose first step is gated on the earlier part gets its own opening step (below)
        gated_open = k > 0 and len(blocks) > 1 and bool(re.search(r"^\s*(\.isOnQuest|\.isQuestTurnedIn|\.questcount)\b", blocks[1], re.M))
        if hl and not (PLAN_IN is None and _only):
            for bi in (range(1, len(blocks)) if not gated_open else ()):
                b = blocks[bi]
                if re.search(r"^\s*(\.isOnQuest|\.isQuestTurnedIn|\.isQuestComplete|\.isQuestNotComplete|\.questcount|\.itemcount|\.group|#ah|#completewith|#optional|#czgnote|#czgtry)\b", b, re.M) or \
                        b.split("\n", 1)[0].strip().startswith("<<"): continue
                lines = b.split("\n")
                at = next((j for j, l in enumerate(lines) if l.startswith("    >>")), len(lines))
                blocks[bi] = "\n".join(lines[:at] + [hl] + lines[at:]); break
            else:
                # every step is gated on an earlier part: an opening step every character sees, with the chain
                # facts and the level the quests need
                r_ = PI[(n, k)]; nd_ = min(r_.get("need", r_["arrive"]), r_["arrive"])
                if len(blocks) > 1:
                    # a later part says why its steps wait; a first part whose every step is optional gets its travel
                    # note here, since no step carries it (Shen'dralas)
                    lead_ = (f"\n    >>|cRXP_WARN_The steps of this part continue quests of the earlier part of {n}: each shows only if you have "
                             "that quest or its lead-in.|r" if k > 0 else
                             f"\n    >>|cRXP_WARN_Getting to {n}:|r {ARRIVE[n]}" if ARRIVE.get(n) and f"Getting to {n}:" not in text else "")
                    blocks[1:1] = ["\n" + hl + lead_ + f"\n    .xp {nd_} >>Its quests need level {nd_}"]
        text = "\nstep".join(blocks)
        if PLAN_IN is None and _only: return text                 # a single-zone test build has no chain
        end = text.rindex("]]))")
        # the text-only last step exists so that its "optional steps are still open" step is not the guide's
        # last step; the closing step takes that place
        tail_ = f"step\n    #czgnote end\n    >>End of {BUILT[n][0]['parts'][k]['title']}.\n"
        if text[:end].endswith(tail_): text = text[:end - len(tail_)] + text[end:]; end -= len(tail_)
        return text[:end] + "\n".join(closing_step(n, k)) + "\n" + text[end:]

    # The chain as the addon follows it. '#next A;B;C': the addon opens the first guide of the list that is active for the
    # character (functions.lua, addon.functions.next). '#maxlevel L' would make a guide inactive above level L
    # (RXPGuides.lua, stepLogic.LevelCheck, with the addon's XP step skipping setting, on by default), but an inactive
    # guide is also left out of the guide menu, so a character above it could no longer pick it there. No guide gets
    # '#maxlevel' (MAXLEVEL_SLACK None): every guide stays in the menu, and '#next' opens the guide after this one.
    NEXT_COUNT, MAXLEVEL_SLACK = 3, None
    def max_level(t):
        """'#maxlevel' of a chain or starting guide: the level the plan has the character at when the guide after it starts
        (or when this one ends, if that is later), plus MAXLEVEL_SLACK. None for side guides and the last chain guide, and
        for every guide while MAXLEVEL_SLACK is None."""
        r = PI[t]; nx = r.get("next")
        if MAXLEVEL_SLACK is None or r["kind"] == "side" or not nx: return None
        return max(PI[nx]["arrive"], level_of(r["x_out"])[0]) + MAXLEVEL_SLACK
    def next_list(t):
        """The guides the addon may open after t: the guide after it and the chain guides after that one, NEXT_COUNT in all."""
        nx = PI[t].get("next")
        if not nx: return []
        out = [nx]
        if nx in order: out += [u for u in order[order.index(nx) + 1:] if u[0] in BUILT][:NEXT_COUNT - 1]
        return out
    def chain_links(text, n, k):
        """The guide's '#next' list and '#maxlevel'; the closing step closes by itself when the guide it sends the
        character to is out-levelled, so that the addon opens the next guide that fits."""
        if PLAN_IN is None and _only: return text                 # a single-zone test build has no chain
        lst = next_list((n, k))
        if not lst: return text
        at = text.index("\nstep")
        head, rest = text[:at], text[at:]
        line = "#next " + ";".join(PI[u]["title"] for u in lst)
        ml = max_level((n, k))
        if ml: line += f"\n#maxlevel {ml}"
        head = re.sub(r"^#next .*$", lambda m_: line, head, count=1, flags=re.M) if re.search(r"^#next ", head, re.M) else head.rstrip("\n") + "\n" + line + "\n"
        ml_a = max_level(lst[0])
        if ml_a and len(lst) > 1:
            end = rest.rindex("]]))")
            rest = (rest[:end] + f"    .xp {ml_a + 1},1 >>|cRXP_WARN_Closes by itself from level {ml_a + 1} on.|r\n" + rest[end:])
        return head + rest

    # Dungeon parts, "with a group" (generator/dungeons/chain_parts.json): the steps of a dungeon quest guide, written into the
    # chain guide where the character passes at the level they pay. Every step carries '#dungeon TAG', so the addon shows
    # the part only when that dungeon is ticked in its dungeon list (options, Guide Routing; RXPGuides.lua,
    # stepLogic.DungeonCheck); the first step's '.dungeon TAG' puts the dungeon in that list. The part goes into the first
    # guide at or after every chain guide that does one of its quests, so a quest the zone guides do stays theirs and the
    # part leaves it out: with the part ticked, each quest is done once. A side guide's quests (and the part's quests that
    # need them) are left out too, as the chain does not pass the side guide. The dungeon guide file itself is unchanged.
    def dungeon_parts(texts):
        cfg_ = os.path.join(_HERE, "..", "dungeons", "chain_parts.json")
        src_ = os.environ.get("CZG_DUNGEON_GUIDES") or os.path.join(_HERE, "..", "..", "addon", "CustomDungeonGuides.lua")
        if (PLAN_IN is None and _only) or not order or not os.path.exists(cfg_): return texts, [], {}
        if not os.path.exists(src_):
            say(f"(no dungeon guide file at {src_}: no dungeon parts written)"); return texts, [], {}
        cfg_all = json.load(open(cfg_, encoding="utf-8"))
        conf = cfg_all["parts"]
        GROUP_MIN, KILL_SHARE = float(cfg_all.get("group_min", 15)), float(cfg_all.get("kill_share", 0.5))
        dfile = open(src_, encoding="utf-8").read().replace("\r\n", "\n")
        db_ = open(f"{RXP_DIR}/DB/forever/db.lua", encoding="utf-8").read()
        tags = set(re.findall(r'\["([A-Z]+)"\]\s*=\s*\d+', db_.split("local dungeonList", 1)[1].split("}", 1)[0])) if "local dungeonList" in db_ else set()
        # dungeon -> (band, its guides' texts in play order): a dungeon whose runs are guides of their own names itself
        # and its band in '#zdxdungeon' (an older file: in '#name')
        dg = {}
        for m_ in re.finditer(r"RXPGuides\.RegisterGuide\(WithIcons\(\[\[\n(.*?)\]\]\)\)", dfile, re.S):
            nm_ = re.search(r"^#zdxdungeon (\d+)-(\d+) (.+)$", m_.group(1), re.M) or re.search(r"^#name (\d+)-(\d+) (.+)$", m_.group(1), re.M)
            if nm_: dg.setdefault(nm_.group(3).strip(), (int(nm_.group(1)), int(nm_.group(2)), []))[2].append(m_.group(1))
        def quest_of(line):
            m_ = re.match(r"\s*\.(?:accept|turnin|complete) -?(\d+)", line) or re.match(r"\s*\.collect \d+,\d+,(\d+)", line)
            return int(m_.group(1)) if m_ else None
        def quests_in(s): return {q_ for q_ in map(quest_of, s.split("\n")) if q_ is not None}
        def pre_of(q_):
            qq_ = Q.get(q_) or {}
            return qq_.get("13") or [], [abs(g_) for g_ in (qq_.get("12") or [])], qq_.get("25")
        def needs(q_, of, seen):
            """q_ cannot be had while the quests of `of` it needs are missing: all of its single pre-quests that a guide here
            has (`seen`; the others are for other characters), any of its group, its parent."""
            single_, group_, parent_ = pre_of(q_)
            single_ = [x_ for x_ in single_ if x_ in seen]
            return (bool(single_) and all(x_ in of for x_ in single_)) or any(x_ in of for x_ in group_) or parent_ in of
        # The order of a part's steps. The dungeon guide's order follows its quest chains one after another, which sends the
        # player across the sea many times (Blackrock Spire: eleven crossings). Between two runs through the dungeon the
        # steps are put in a travel order instead: from the written order and from a nearest-first order (the steps on the
        # other continent(s) first, then the ones on the continent of the next run's entrance, or of the host guide after
        # the last run), each improved by moving one to three steps in a row while the stretch gets shorter. A step never passes an
        # earlier step it is linked to (a quest in common, a gate on that quest, a prerequisite, a field-33/34 link), and a
        # step with a 'reach level' line stays after every earlier hand-in. Side steps ('#completewith') travel with the
        # steps up to their label, and a step without a map point with the step before it. Where the written order goes
        # away between a quest's pickup and its hand-in at the same spot, the new order does too (with a step every
        # character sees, or with the same steps). The new order is kept only where it is shorter by the chain's own
        # travel model.
        _m2a = {}
        for a_, m_ in sorted(AREA2MAP.items()):
            if m_ > 0 and (a_ in WORLD_AT or a_ in CITY_WORLD) and m_ not in _m2a: _m2a[m_] = a_
        GOTO_RE = re.compile(r"\s*\.goto (\d+),([\d.]+),([\d.]+)")
        TRAVEL_RE = re.compile(r"^    >>\|cRXP_WARN_Travel to (.+?)(?: \((?:Kalimdor|Eastern Kingdoms)\))?\|r$")
        SHOWGATE_RE = re.compile(r"\s*\.(is[A-Z]\w*|questcount|maxlevel|itemcount|cooldown|bindlocation|zoneskip|skill)\b")
        def pin_of(lines):
            for l_ in lines:
                m_ = GOTO_RE.match(l_)
                if m_ and int(m_.group(1)) in _m2a: return (float(m_.group(2)), float(m_.group(3)), _m2a[int(m_.group(1))])
            return None
        def cont_of(p_):
            w_ = world_pos(p_) if p_ else None
            return w_[2] if w_ else None
        def links(q_):
            s_, g_, p_ = pre_of(q_)
            qq_ = Q.get(q_) or {}
            return set(s_) | set(g_) | ({p_} if p_ else set()) | {x_ for x_ in (qq_.get("33"), qq_.get("34")) if x_}
        def part_route(steps_, relabel, host_text, c):
            info = []
            for sub in steps_:
                lab = next((re.match(r"\s*#label (\S+)", l_).group(1) for l_ in sub if re.match(r"\s*#label ", l_)), None)
                cw = next((re.match(r"\s*#completewith (\S+)", l_).group(1) for l_ in sub if re.match(r"\s*#completewith ", l_)), None)
                info.append((relabel.get(lab, lab) if lab else None, relabel.get(cw, cw) if cw else None))
            units, i_ = [], 0
            while i_ < len(steps_):
                cw = info[i_][1]
                j_ = next((k_ for k_ in range(i_, len(steps_)) if info[k_][0] == cw), len(steps_) - 1) if cw else i_
                blk = list(range(i_, j_ + 1))
                # a step without a map point goes with the step before it, unless it has no quest (an opening or closing
                # line of the dungeon guide: it keeps its place)
                if units and not cw and pin_of(steps_[i_]) is None and quests_in("\n".join(steps_[i_])): units[-1] += blk
                else: units.append(blk)
                i_ = j_ + 1
            F = []
            for blk in units:
                acc, tin, allq, gate, xp_ = set(), set(), set(), set(), False
                for k_ in blk:
                    for l_ in steps_[k_]:
                        q_ = quest_of(l_)
                        if q_ is not None:
                            allq.add(q_)
                            if re.match(r"\s*\.accept ", l_): acc.add(q_)
                            elif re.match(r"\s*\.turnin ", l_): tin.add(q_)
                        m_ = re.match(r"\s*\.(isOnQuest|isQuestTurnedIn|isQuestAvailable|questcount)\s+([\d,]+)", l_)
                        if m_: gate |= {int(x_) for x_ in m_.group(2).split(",")[(1 if m_.group(1) == "questcount" else 0):] if x_}
                        if re.match(r"\s*\.xp ", l_): xp_ = True
                pins = [p_ for p_ in (pin_of(steps_[k_]) for k_ in blk) if p_]
                run_ = any(info[k_][1] and re.search(r"_run\d+$", info[k_][1]) for k_ in blk) or (not pins and not allq)
                F.append(dict(acc=acc, tin=tin, allq=allq, gate=gate, xp=xp_, run=run_, first=pins[0] if pins else None,
                              last=pins[-1] if pins else None, lk=set().union(*(links(q_) for q_ in allq)) if allq else set()))
            def dep(a_, b_):
                A_, B_ = F[a_], F[b_]
                return bool(A_["allq"] & (B_["allq"] | B_["gate"] | B_["lk"]) or B_["allq"] & A_["lk"] or A_["gate"] & B_["allq"]
                            or (B_["xp"] and A_["tin"]))
            lvl_ = max(c["level"], MOUNT_LEVEL)
            def tsec(a_, b_):
                if a_ is None or b_ is None: return 0.0
                s_ = travel_secs(a_, b_, None, lvl_)
                return 1e6 if s_ is None else s_
            def length(us, start, end):
                pos_, t_ = start, 0.0
                for u_ in us:
                    if F[u_]["first"] is not None: t_ += tsec(pos_, F[u_]["first"]); pos_ = F[u_]["last"]
                return t_ + tsec(pos_, end)
            at_ = host_text.rindex("\nstep")
            gl_ = re.findall(r"^\s*\.goto (\d+),([\d.]+),([\d.]+)", host_text[:at_], re.M)
            home = next(((float(x_), float(y_), _m2a[int(m_)]) for m_, x_, y_ in reversed(gl_) if int(m_) in _m2a), None)
            segs, seg = [], []
            for u_ in range(len(units)):
                if F[u_]["run"]: segs.append((seg, u_)); seg = []
                else: seg.append(u_)
            segs.append((seg, None))
            def valid(o_):
                return not any(o_[j_] < o_[i_] and dep(o_[j_], o_[i_]) for i_ in range(len(o_)) for j_ in range(i_ + 1, len(o_)))
            def near_quests(order_):
                """quests picked up and handed in at one spot (within 100 yards), each with the ordinary steps between the
                two that go more than 100 yards away (a run's own steps are side steps)"""
                seq_ = [k_ for u_ in order_ for k_ in units[u_]]
                at_, out_ = {}, {}
                def far(k_, pa_):
                    pm_ = pin_of(steps_[k_]) if info[k_][1] is None else None
                    return bool(pm_) and (pm_[2] != pa_[2] or yards0(pm_, pa_) > 100)
                for i2_, k_ in enumerate(seq_):
                    for l_ in steps_[k_]:
                        q_ = quest_of(l_)
                        if q_ is None: continue
                        if re.match(r"\s*\.accept ", l_): at_.setdefault(q_, i2_)
                        elif re.match(r"\s*\.turnin ", l_) and q_ in at_:
                            pa_, pt_ = pin_of(steps_[seq_[at_[q_]]]), pin_of(steps_[k_])
                            if pa_ and pt_ and pa_[2] == pt_[2] and yards0(pa_, pt_) <= 100:
                                out_[q_] = frozenset(m_ for m_ in seq_[at_[q_] + 1:i2_] if far(m_, pa_))
                return out_
            def sure(k_):
                """a step every character sees: no race or class filter, no quest or item gate"""
                return "<<" not in steps_[k_][0] and not any(SHOWGATE_RE.match(l_) for l_ in steps_[k_])
            def joined(ch_): return [u_ for (seg, bar), use in zip(segs, ch_) for u_ in use + ([bar] if bar is not None else [])]
            chosen = [list(seg) for seg, bar in segs]
            base_ = near_quests(joined(chosen))
            def keeps_away(o_):
                """a new order must not hand a quest in at its pickup spot without going away first where the written order
                does go away: between the two it keeps a step every character sees that goes away, or every step of the
                written order that goes away"""
                for q_, aw_ in near_quests(o_).items():
                    was_ = base_.get(q_)
                    if was_ is not None and not was_: continue
                    if any(sure(k_) for k_ in aw_) or (was_ is not None and aw_ >= was_): continue
                    return False
                return True
            def improve(o_, start, end, ok):
                """moves of one to three steps in a row to another place, while the stretch gets shorter"""
                best_ = length(o_, start, end)
                while True:
                    for ln_ in (1, 2, 3):
                        hit_ = None
                        for i_ in range(len(o_) - ln_ + 1):
                            rest_ = o_[:i_] + o_[i_ + ln_:]
                            for j_ in range(len(rest_) + 1):
                                if j_ == i_: continue
                                c_ = rest_[:j_] + o_[i_:i_ + ln_] + rest_[j_:]
                                if valid(c_):
                                    l_ = length(c_, start, end)
                                    if l_ < best_ - 1 and ok(c_): hit_ = (c_, l_); break
                            if hit_: break
                        if hit_: break
                    if not hit_: return o_
                    o_, best_ = hit_
            pos = home
            for si_, (seg, bar) in enumerate(segs):
                # the stretch ends where the next fixed step with a map point is (a run's entrance), else at the host guide
                end = next((F[b2_]["first"] for _, b2_ in segs[si_:] if b2_ is not None and F[b2_]["first"]), None) or home or pos
                def ok(o_): return keeps_away(joined(chosen[:si_] + [o_] + chosen[si_ + 1:]))
                tgt, left, placed, p_ = cont_of(end), list(seg), [], pos
                while left:
                    avail = [u_ for u_ in left if not any(dep(v_, u_) for v_ in left if v_ < u_)]
                    off = any(F[u_]["first"] is not None and cont_of(F[u_]["first"]) not in (tgt, None) for u_ in left)
                    u_ = min(avail, key=lambda u_: (1 if off and F[u_]["first"] is not None and cont_of(F[u_]["first"]) == tgt else 0,
                                                     round(tsec(p_, F[u_]["first"])), u_))
                    placed.append(u_); left.remove(u_)
                    if F[u_]["last"] is not None: p_ = F[u_]["last"]
                # the better of the two starts (as written, and nearest first), each improved by moves
                starts_ = [list(seg)] + ([placed] if ok(placed) else [])
                best = min((improve(o_, pos, end, ok) for o_ in starts_), key=lambda o_: length(o_, pos, end))
                if length(best, pos, end) < length(seg, pos, end) - 30: chosen[si_] = best
                for u_ in chosen[si_] + ([bar] if bar is not None else []):
                    if F[u_]["last"] is not None: pos = F[u_]["last"]
            final = joined(chosen)
            if final == list(range(len(units))): return steps_
            def total(order_):
                return length([u_ for u_ in order_], home, home)
            t_old, t_new = total(list(range(len(units)))), total(final)
            say(f"dungeon part {c['dungeon']} ({c['tag']}): its steps in a travel order, {t_old / 60:.0f} -> {t_new / 60:.0f} min of travel")
            new_ = [steps_[k_] for u_ in final for k_ in units[u_]]
            # the 'Travel to' lines follow the new order: one where the zone changes (with the continent when that
            # changes too), none where it does not. Steps for some races or classes keep theirs.
            zname = {}
            for sub in steps_:
                p_ = pin_of(sub)
                tl_ = next((TRAVEL_RE.match(l_) for l_ in sub if TRAVEL_RE.match(l_)), None)
                if p_ and tl_: zname.setdefault(p_[2], tl_.group(1))
            out_, prev_ = [], home
            for sub in new_:
                p_ = pin_of(sub)
                if "<<" in sub[0] or p_ is None or p_[2] not in zname:
                    out_.append(sub); continue
                sub = [l_ for l_ in sub if not TRAVEL_RE.match(l_)]
                if prev_ is None or prev_[2] != p_[2]:
                    cs_ = cont_of(p_)
                    suf = f" ({'Kalimdor' if cs_ == 1 else 'Eastern Kingdoms'})" if prev_ is not None and cs_ is not None and cont_of(prev_) not in (cs_, None) else ""
                    k_ = max(i2_ for i2_, l_ in enumerate(sub) if GOTO_RE.match(l_)) + 1
                    sub = sub[:k_] + [f"    >>|cRXP_WARN_Travel to {zname[p_[2]]}{suf}|r"] + sub[k_:]
                out_.append(sub); prev_ = p_
            return out_
        # where the zone guides do each quest, and where they pick it up: (chain position, step) (a starting zone counts as
        # before the chain); and the grind stops of each gap: the gap's key (the guide the chain reaches below its planned
        # level, or level 60), and for each stop where it is and the level it grinds to
        def steps_of(t_): return re.split(r"\n(?=step\b)", t_)
        STOP_RE = re.compile(r"Grind stop (\d+) of (\d+) (?:before (.+?)|to (level 60)):")
        short2title = {short_title(PI[t_]["title"]): PI[t_]["title"] for t_ in list(PI) + list(order)}     # (chain guides win)
        zpos, zacc, side_q = collections.defaultdict(list), collections.defaultdict(list), set()
        stops_ = collections.defaultdict(list)
        for (n_, k_), t_ in zip(emit_order, texts):
            r_ = PI[(n_, k_)]
            if r_["kind"] == "side": side_q |= quests_in(t_); continue
            p_ = -1 if r_["kind"] == "start" else order.index((n_, k_))
            for bi_, b_ in enumerate(steps_of(t_)):
                for q_ in quests_in(b_): zpos[q_].append((p_, bi_))
                for x_ in re.findall(r"^\s*\.accept (\d+)", b_, re.M): zacc[int(x_)].append((p_, bi_))
                m_ = STOP_RE.search(b_)
                if m_ and r_["kind"] == "chain":
                    lv_ = re.search(r"^\s*\.xp (\d+)", b_, re.M)
                    stops_[short2title.get(m_.group(3), m_.group(3)) if m_.group(3) else m_.group(4)].append(dict(at=(p_, bi_), piece=int(m_.group(1)), of=int(m_.group(2)),
                                                                     level=int(lv_.group(1)) if lv_ else None, head=m_.group(0)))
        gaps_ = {}
        for key_, ss_ in stops_.items():
            s1_ = min(ss_, key=lambda s_: s_["at"])
            if s1_["level"] is None: continue
            gaps_[key_] = dict(key=key_, at=s1_["at"], level=s1_["level"], head=s1_["head"], stops=sorted(ss_, key=lambda s_: s_["at"]))
        def band_ok(t_, lo_, hi_):
            """a chain guide inside the dungeon's band: planned from its top or below, left at its low end or above"""
            return PI[t_]["arrive"] <= hi_ and level_of(PI[t_]["x_out"])[0] >= lo_
        plan_, openings_ = [], {}                    # (openings_: dungeon -> its guides' opening steps)
        for c in conf:
            if c["dungeon"] not in dg or c["tag"] not in tags:
                say(f"(dungeon part {c['dungeon']}: " + ("no such dungeon guide" if c["dungeon"] not in dg else f"the addon knows no dungeon {c['tag']}") + "; left out)")
                continue
            lo_, hi_, bodies = dg[c["dungeon"]]
            # one part from all of the dungeon's guides: the first guide's opening and level steps, then every guide's own
            # steps; the opening and level steps of the later guides and the closing step of all but the last are left out.
            # The guides of one run of the dungeon's plan ('#zdxrun': a wing's guide each) go back together as one run:
            # their steps before the run, then the wings' runs, then their steps after it (with the part ticked the group
            # does them in one go, and need not leave the dungeon between two wings).
            blocks, opening_, runs_g = [], openings_.setdefault(c["dungeon"], []), []
            for gi_, body in enumerate(bodies):
                bl_ = re.split(r"^(?=step\b)", body, flags=re.M)[1:]
                opening_.append(bl_[0])
                if gi_ > 0: bl_ = [b_ for b_ in bl_[1:] if not re.match(r"step\n\s*\.xp \d+ >>Reach level ", b_)]
                if gi_ < len(bodies) - 1: bl_ = bl_[:-1]
                rn_ = re.search(r"^#zdxrun (\d+)\s*$", body, re.M)
                if rn_ and runs_g and runs_g[-1][0] == rn_.group(1): runs_g[-1][1].append(bl_)
                else: runs_g.append((rn_.group(1) if rn_ else None, [bl_]))
            for _rn, gl_ in runs_g:
                pre_g, run_g, post_g = [], [], []
                for bl_ in gl_:
                    ix_ = [i_ for i_, b_ in enumerate(bl_) if re.search(r"^\s*#(?:completewith|label) dq\d+_run\d+\s*$", b_, re.M)]
                    if not ix_: pre_g += bl_; continue
                    pre_g += bl_[:ix_[0]]; run_g += bl_[ix_[0]:ix_[-1] + 1]; post_g += bl_[ix_[-1] + 1:]
                blocks += pre_g + run_g + post_g
            every_ = [l_ for b_ in blocks[1:] if b_.split("\n")[0].strip() == "step" for l_ in b_.split("\n") if re.match(r"\s*\.turnin ", l_)]
            noxp_ = sum(1 for l_ in every_ if not re.search(r"\(\+[\d,]+ XP\b", l_))     # "(+285 XP)" or "(+285 XP; <who>)"
            if not every_ or noxp_ * 2 > len(every_):
                say(f"(dungeon part {c['dungeon']}: " + ("no quest that every character gets" if not every_ else
                    f"{noxp_} of its {len(every_)} hand-ins for every character have no XP on record") + "; left out)")
                continue
            own = set().union(*(quests_in(b_) for b_ in blocks)) if blocks else set()
            need = max([pp_ for q_ in own for pp_ in zpos.get(q_, ())] or [(-2, 0)])
            lvl_ = max(lo_, c.get("level", lo_))
            # the first gap the band fits: in front of its first grind stop at a level inside the band, in a guide inside the
            # band, after every zone guide step that does one of its quests; a stop in a 'near' zone first
            fit_ = []
            for g_ in gaps_.values():
                s_ = next((s_ for s_ in g_["stops"] if s_["at"] > need and s_["level"] is not None and lvl_ <= s_["level"] <= hi_ - 1
                           and band_ok(order[s_["at"][0]], lo_, hi_)), None)
                if s_: fit_.append((g_, s_))
            fit_.sort(key=lambda gs_: (order[gs_[1]["at"][0]][0] not in c.get("near", ()), gs_[1]["at"]))
            if fit_:
                g_, s_ = fit_[0]
                plan_.append((s_["at"], lvl_, c["dungeon"], c, order[s_["at"][0]], lo_, hi_, blocks, own, (g_["key"], s_["piece"]), s_["level"]))
                continue
            # no gap fits: the end of the first chain guide (after those steps) that the character leaves at that level
            cands = [t_ for t_ in order if order.index(t_) >= need[0] and PI[t_]["x_out"] >= XP_AT[lvl_]]
            host = next((t_ for t_ in cands if t_[0] in c.get("near", ()) and level_of(PI[t_]["x_out"])[0] <= hi_), None) or \
                   (cands[0] if cands else order[-1])
            hp_ = order.index(host)
            plan_.append(((hp_, len(steps_of(texts[emit_order.index(host)])) - 1), lvl_, c["dungeon"], c, host, lo_, hi_, blocks, own,
                          None, min(59, max(lvl_, level_of(PI[host]["x_out"])[0]))))
        out, done, kept_before = list(texts), [], set()
        # parts at one place go in the table's order (Stratholme before Scholomance: Stratholme's guide has some of
        # Scholomance's quests as its own steps, and the first part at a place keeps the quests the two share)
        for ins, _, _, c, host, lo_, hi_, blocks, own, gkey, at_lvl in sorted(plan_, key=lambda x_: (x_[0], conf.index(x_[3]))):
            # a quest that a zone guide picks up before the part stays with the zone guides (one that a zone guide only hands in
            # is the part's: its pickup is in the dungeon)
            zone_owned = {q_ for q_ in own if any(pp_ < ins for pp_ in zacc.get(q_, ()))} | (own & side_q)
            seen_ = own | set(zpos) | side_q
            # a side guide's quests stay with it, and so does what needs them: the chain does not pass that guide; a quest
            # whose exclusive partner a zone guide picks up before the part cannot be had any more, nor what needs it
            excl_ = {q_ for q_ in own - zone_owned
                     if any(pp_ < ins for x_ in ((Q.get(q_) or {}).get("16") or []) for pp_ in zacc.get(x_, ()))}
            zone_owned |= excl_
            gone_ = (own & side_q) | excl_
            while True:
                more_ = {q_ for q_ in own - zone_owned if needs(q_, gone_, seen_)}
                if not more_: break
                zone_owned |= more_; gone_ |= more_
            # quests of the part that need a zone guide's quest (or one of these): their steps carry the zone guides' own
            # gates, so they wait for that quest as a step of a later guide does
            gated = set()
            while True:
                more_ = {q_ for q_ in own - zone_owned - gated if needs(q_, zone_owned | gated, seen_)}
                if not more_: break
                gated |= more_
            shared = (own - zone_owned) & kept_before          # an earlier part has them too (when that one is ticked)
            tag, sfx = c["tag"], "_" + c["tag"].lower()
            steps_, relabel, carry = [], {}, None
            for b_ in blocks[1:]:                       # the first block is the dungeon guide's opening step
                qs = quests_in(b_)
                lines = b_.rstrip("\n").split("\n")
                gone = qs & zone_owned
                if gone:
                    names_ = [clean((Q.get(q_) or {}).get("1")) for q_ in gone]
                    lines = [l_ for l_ in lines if quest_of(l_) not in gone and
                             not (l_.startswith("    >>") and any(f"_{x_}:|r" in l_ or f"_{x_} (quest text):|r" in l_ for x_ in names_ if x_))]
                    if not (qs - gone):                 # nothing of its own left: the step goes, its label passes on
                        lab_ = re.search(r"^\s*#label (\S+)", b_, re.M)
                        if lab_: carry = carry or lab_.group(1)
                        continue
                if carry:
                    lab_ = next((re.match(r"\s*#label (\S+)", l_).group(1) for l_ in lines if re.match(r"\s*#label ", l_)), None)
                    if lab_: relabel[carry] = lab_
                    else: lines.insert(1, f"    #label {carry}")
                    carry = None
                left = qs - gone
                # a step that mixes quests an earlier part also has, quests that wait for a zone guide's quest, and the
                # others is split into one step per kind at the same place, so that each can carry its own gate
                groups_ = [g_ for g_ in (left & shared, (left & gated) - shared, left - shared - gated) if g_]
                subs = [lines]
                # a run's side step (#completewith ..._runN) holds all the run's quests. Only the quests an earlier part also
                # has go to a side step of their own (it closes once that part has handed them in); the rest stays one side
                # step, without a gate when it holds quests that wait for a zone guide's quest and others. Every piece keeps
                # #completewith (a piece without it would hold the guide); the run's finish tick closes them.
                run_step_ = any(re.match(r"\s*#completewith \S*_run\d+\s*$", l_) for l_ in lines)
                if run_step_: groups_ = [g_ for g_ in (left & shared, left - shared) if g_]
                if len(groups_) > 1:
                    nm_ = {q_: clean((Q.get(q_) or {}).get("1")) for q_ in left}
                    def of_quest(l_):
                        q_ = quest_of(l_)
                        if q_ is not None: return q_
                        return next((x_ for x_, n2_ in nm_.items() if n2_ and l_.startswith("    >>") and
                                     (f"_{n2_}:|r" in l_ or f"_{n2_} (quest text):|r" in l_)), None)
                    def last_only(l_): return re.match(r"\s*(#label|\.xp)\b" if run_step_ else r"\s*(#label|#completewith|\.xp)\b", l_)
                    subs = [[lines[0]] + [l_ for l_ in lines[1:] if of_quest(l_) in g_ or
                                          (of_quest(l_) is None and (i2_ == len(groups_) - 1 or not last_only(l_)))]
                            for i2_, g_ in enumerate(groups_)]
                for sub in subs:
                    sq = quests_in("\n".join(sub))
                    gates = []
                    if sq and sq <= shared:             # closes by itself once the earlier part has handed them in
                        gates.append("    .isQuestAvailable " + ",".join(map(str, sorted(sq))))
                    if sq and sq <= gated:
                        acc_ = {q_ for q_ in sq if any(quest_of(l_) == q_ and re.match(r"\s*\.accept ", l_) for l_ in sub)}
                        work = {q_ for q_ in sq if any(quest_of(l_) == q_ and not re.match(r"\s*\.accept ", l_) for l_ in sub)} - acc_
                        if work and acc_:               # hands one in and picks the next up: held or already handed in
                            gates.append("    .questcount 1," + ",".join(map(str, sorted(work))))
                        elif work: gates.append("    .isOnQuest " + ",".join(map(str, sorted(work))))
                        else:
                            pre_ = sorted({x_ for q_ in sq for x_ in pre_of(q_)[0] + pre_of(q_)[1] if x_ in zone_owned | gated})
                            if pre_: gates.append("    .isQuestTurnedIn " + ",".join(map(str, pre_)))
                    sub[1:1] = [f"    #dungeon {tag}"] + gates
                    steps_.append(sub)
            if not steps_ or host not in emit_order: continue          # (a single-zone build without the host guide)
            i_ = emit_order.index(host)
            t_ = out[i_]
            # where it goes: in front of the gap's first grind stop, or in front of the host's closing step
            gk_, gp_ = gkey if gkey else (None, None)
            head_ = next(s_["head"] for s_ in gaps_[gk_]["stops"] if s_["piece"] == gp_) if gk_ else None
            at = t_.rindex("\nstep", 0, t_.index(head_)) if gk_ else t_.rindex("\nstep")
            steps_ = part_route(steps_, relabel, t_[:at] + "\nstep", c)
            # A quest picked up and handed in at one spot whose work is inside the dungeon: between the two the guide must go
            # somewhere. The run's own entrance step is a side step; where every other step in between that goes away may
            # close by itself (a gate: the quest it waits for may never come), the run gets a plain step to its entrance.
            def gated_(sub): return any(SHOWGATE_RE.match(l_) for l_ in sub)
            def side_(sub): return any(re.match(r"\s*#completewith ", l_) for l_ in sub)
            def raw_pin(sub):
                m_ = next((GOTO_RE.match(l_) for l_ in sub if GOTO_RE.match(l_)), None)
                return (int(m_.group(1)), float(m_.group(2)), float(m_.group(3))) if m_ else None
            def near_(a_, b_): return a_[0] == b_[0] and math.hypot(a_[1] - b_[1], a_[2] - b_[2]) <= 1.5      # map units, about 100 yards
            need_in, acc_at = set(), {}
            for i2_, sub in enumerate(steps_):
                for l_ in sub:
                    q_ = quest_of(l_)
                    if q_ is None: continue
                    if re.match(r"\s*\.accept ", l_): acc_at.setdefault(q_, i2_)
                    elif re.match(r"\s*\.turnin ", l_) and q_ in acc_at:
                        a_, p1_, p2_ = acc_at[q_], raw_pin(steps_[acc_at[q_]]), raw_pin(sub)
                        if not (p1_ and p2_ and near_(p1_, p2_)): continue
                        away_ = [k_ for k_ in range(a_ + 1, i2_) if not side_(steps_[k_]) and "<<" not in steps_[k_][0] and
                                 raw_pin(steps_[k_]) and not near_(raw_pin(steps_[k_]), p1_)]      # (steps every character sees)
                        if away_ and not all(gated_(steps_[k_]) for k_ in away_): continue
                        ent_ = next((k_ for k_ in range(a_ + 1, i2_) if side_(steps_[k_]) and raw_pin(steps_[k_]) and
                                     re.search(r"#completewith dq\d+_run\d+", "\n".join(steps_[k_]))), None)
                        if ent_ is not None: need_in.add(ent_)
            for k_ in sorted(need_in, reverse=True):
                g_ = next(l_ for l_ in steps_[k_] if GOTO_RE.match(l_))
                # with a radius the point is a place to reach: the step closes on arrival (without one it is an arrow only)
                steps_.insert(k_, [steps_[k_][0], f"    #dungeon {tag}", ",".join(g_.split(" >>")[0].split(",")[:3]) + ",20",
                                   f"    >>|cRXP_WARN_Go to the entrance of {c['dungeon']}.|r"])
            # A kill step whose mobs are 3 or more levels above the level there says so, as the zone guides' own steps do
            # (band_lines, which runs before the parts are put in): against the part's level or the host guide's
            # arrival level, whichever is lower (the grind stop before the part may not have been played to its end)
            if not _NPC_BY_NAME:
                for nid_ in sorted(NPC):
                    nm2_ = clean(NPC[nid_].get("1"))
                    if nm2_: _NPC_BY_NAME.setdefault(nm2_, []).append(nid_)
            lv0_ = min(at_lvl, PI[host]["arrive"])
            for sub in steps_:
                mi_ = [i2_ for i2_, l_ in enumerate(sub) if re.match(r"\s*\.mob ", l_)]
                if not mi_ or any(r_.search(l_) for l_ in sub for r_ in _BAND_SAID): continue
                def placed_(nm2_):
                    """the NPCs of that name with a spawn on record, those near the dungeon's band first (Forever re-uses
                    names: a level 62 Techbot stands in Tanaris)"""
                    ids_ = _NPC_BY_NAME.get(nm2_, [])
                    ids_ = [i_ for i_ in ids_ if NPC[i_].get("7")] or ids_
                    return [i_ for i_ in ids_ if lo_ - 5 <= (NPC[i_].get("5") or NPC[i_].get("4") or 0) <= hi_ + 5] or ids_
                # per name the lowest top level of its namesakes (the dungeon's ordinary mob, not a harder copy of it)
                top_ = max([min([lv_ for i_ in placed_(l_.split(".mob", 1)[1].strip())
                                 for lv_ in [NPC[i_].get("5") or NPC[i_].get("4") or 0] if 0 < lv_ <= 63] or [0])
                            for l_ in (sub[i2_] for i2_ in mi_)] or [0])
                if top_ - lv0_ >= 3:
                    sub.insert(mi_[0], f"    >>|cRXP_WARN_These mobs are {top_ - lv0_} levels above the plan level here.|r")
            kept_before |= own - zone_owned
            text_ = "\n".join("\n".join(l_) for l_ in steps_)
            for a_, b2_ in relabel.items(): text_ = re.sub(rf"(?<=[ ,]){re.escape(a_)}\b", b2_, text_)
            text_ = re.sub(r"\b(dq\d+_(?:run|s)\d+)\b", lambda m_: m_.group(1) + sfx, text_)     # labels unique in the zone file
            # the numbers count what every character gets: hand-ins on steps without a race or class filter, each quest once
            # (the dungeon guide's own opening lines name the race and class quests)
            turned, xp_ = set(), 0
            for l_ in (l_ for sub in steps_ if sub[0].strip() == "step" for l_ in sub):
                m_ = re.match(r"\s*\.turnin -?(\d+)(?:.*?\(\+([\d,]+) XP)?", l_)
                if m_ and int(m_.group(1)) not in turned:
                    turned.add(int(m_.group(1))); xp_ += int((m_.group(2) or "0").replace(",", ""))
            # what it is worth there, against grinding at that level (times assumed, see chain_parts.json)
            runs_ = int(c.get("runs", 1)); run_ = float(c.get("run_min", 60)) * (1 + 0.5 * (runs_ - 1))
            mins_ = float(c.get("world_min", 0)) + run_ + GROUP_MIN * runs_
            def value(L, skip=frozenset(), turned=turned, run_=run_):
                """(quest XP, kill XP) at level L, without the quests in skip"""
                return (sum(adjusted_xp(q_, L) for q_ in turned - set(skip) if q_ in Q), int(KILL_SHARE * grind_rate(L) * 60 * run_))
            qx_, kx_ = value(at_lvl)
            pays_ = (qx_ + kx_) > grind_rate(at_lvl) * 60 * mins_
            worth_ = (f"about {qx_:,} quest XP at level {at_lvl} and about {kx_:,} XP from kills inside, in about {hours_text(mins_ * 60)} "
                      f"with a group ({'more' if pays_ else 'less'} XP an hour than grinding at that level"
                      f"{'' if pays_ else ': worth it if you have a group anyway'}). The times are assumed, not measured: "
                      f"{run_:.0f} min inside, {GROUP_MIN:.0f} min to form a group for each run, about {float(c.get('world_min', 0)):.0f} min "
                      f"of walking to the quest givers")
            keep_ = []
            for o_ in openings_[c["dungeon"]]:
                for l_ in [l_ for l_ in o_.split("\n")[1:] if l_.startswith("    >>") and "skips itself" not in l_][1:]:
                    if l_ not in keep_ and " first:|r this guide goes on from where it ends." not in l_: keep_.append(l_)
            intro = ["step",                         # '.dungeon TAG' with a text: the addon keeps it as the step's first line
                     f"    .dungeon {tag} >>|cRXP_WARN_With a group: {c['dungeon']} (dungeon level {lo_}-{hi_}), an optional part of the chain.|r These steps show "
                     f"because {c['dungeon']} is ticked in the addon's dungeon list (options, Guide Routing, Dungeons); untick it there to leave "
                     f"them out. Alone, skip it.",
                     f"    >>{len(turned)} quests: {worth_}.",
                     f"    >>Quests that a zone guide does, and quests that need those, are left out here "
                     f"({c['dungeon'] if c['dungeon'].startswith('The ') else 'the ' + c['dungeon']} "
                     f"{'guides' if len(openings_[c['dungeon']]) > 1 else 'guide'} in group {DUNGEON_GROUP} "
                     f"{'have' if len(openings_[c['dungeon']]) > 1 else 'has'} them all); "
                     f"a step whose quests an earlier part also has closes by itself once they are handed in."] + \
                    keep_ + ["    +Tick this to start"]
            part = "\n".join(intro) + "\n" + text_
            out[i_] = t_[:at] + "\n" + part + t_[at:]
            done.append(dict(dungeon=c["dungeon"], tag=tag, band=[lo_, hi_], host=PI[host]["title"], gap=gk_, stop=gp_, level=at_lvl,
                             steps=len(steps_) + 1, quests=len(turned), xp=xp_, quest_xp_at_level=qx_, kill_xp=kx_, minutes=round(mins_),
                             pays=pays_, saved_hours=round((qx_ + kx_) / (grind_rate(at_lvl) * 3600) - mins_ / 60, 2),
                             left_to_zone_guides=sorted(zone_owned), waits_for_zone_guides=sorted(gated), also_in_earlier_part=sorted(shared),
                             _value=value, _quests=frozenset(turned), _minutes=mins_, _ins=ins, _host=host))
            say(f"dungeon part {c['dungeon']} ({tag}) in {PI[host]['title']} " + (f"at grind stop {gp_} of the gap before {gk_}" if gk_ else "before its closing step") +
                f", level {at_lvl}: {len(steps_) + 1} steps, {len(turned)} quests, {qx_:,} quest XP + {kx_:,} kill XP in about {mins_:.0f} min "
                f"({'beats' if pays_ else 'does not beat'} grinding); left to the zone guides: {sorted(zone_owned)}; waiting for them: "
                f"{sorted(gated)}; also in an earlier part: {sorted(shared)}")
        group = group_texts(out, done, gaps_, GROUP_MIN, KILL_SHARE)
        for d_ in done:
            for k_ in [k_ for k_ in d_ if k_.startswith("_")]: del d_[k_]
        return out, done, group

    def group_texts(out, done, gaps_, GROUP_MIN_, KILL_SHARE_):
        """What the zone guides say about the dungeon parts, and the group plan.
        - the closing step before each gap with parts names them, one line each (at most two, the rest by name): what they
          are worth there and whether that beats grinding at that level (their times are assumed);
        - the group plan: the planned character's run with parts ticked, each part's XP worked out at the level the character
          has when it gets there and its time added; the recommended parts are those that bring level 60 sooner, taken one by
          one, the largest gain first, while the run gets shorter. The solo plan is unchanged: parts are not counted in it;
        - the first chain guide's first step names the recommended parts for a group."""
        def short(d_):
            """a part at its gap in a few words: its XP and time, and what it does to the run to 60 by the plan's numbers (it
            replaces only the grinding still left in the run: late in the chain that is little, whatever it pays an hour)"""
            h_ = alone[d_["dungeon"]]
            m_ = d_["_minutes"]
            verdict_ = (f"60 about {h_:.1f} h sooner" if h_ >= 0.05 else
                        "beats grinding here, not 60 sooner" if d_["pays"] else "slower than grinding here")
            return (f"{d_['dungeon']} ({d_['band'][0]}-{d_['band'][1]}), +{(d_['quest_xp_at_level'] + d_['kill_xp']) / 1000:.0f}k XP "
                    f"in ~{f'{m_ / 60:.1f} h' if m_ >= 90 else f'{m_:.0f} min'}, {verdict_}.")
        # the group plan
        x0 = PI[order[0]]["x_before"]
        at_gap = collections.defaultdict(list); at_end = collections.defaultdict(list)
        for d_ in sorted(done, key=lambda d_: d_["_ins"]):
            if d_["gap"] == "level 60": at_gap[None].append(d_)
            elif d_["gap"]: at_gap[next(t_ for t_ in order if PI[t_]["title"] == d_["gap"])].append(d_)
            else: at_end[d_["_host"]].append(d_)
        def run_secs(sel):
            x, secs, had = x0, 0.0, set()
            def take(ds_):
                nonlocal x, secs, had
                for d_ in ds_:
                    if d_["dungeon"] not in sel: continue
                    q_, k_ = d_["_value"](level_of(x)[0], had)
                    x = min(XP_60, x + q_ + k_); had |= d_["_quests"]; secs += d_["_minutes"] * 60
            for t_ in order:
                take(at_gap.get(t_, ()))
                gap = max(0, XP_AT[PI[t_]["arrive"]] - x)
                secs += grind_secs(x, x + gap)
                x = min(XP_60, x + gap + PI[t_]["xp"])
                take(at_end.get(t_, ()))
            take(at_gap.get(None, ()))
            return secs + grind_secs(x, XP_60)
        solo = run_secs(set())
        alone = {d_["dungeon"]: (solo - run_secs({d_["dungeon"]})) / 3600 for d_ in done}
        chosen = set()
        for nm_ in sorted((n_ for n_, h_ in alone.items() if h_ > 0), key=lambda n_: -alone[n_]):
            if run_secs(chosen | {nm_}) < run_secs(chosen): chosen.add(nm_)
        saved = (solo - run_secs(chosen)) / 3600
        rec = [d_ for d_ in sorted(done, key=lambda d_: d_["_ins"]) if d_["dungeon"] in chosen]
        by_gap = collections.defaultdict(list)
        for d_ in done:
            if d_["gap"]: by_gap[d_["gap"]].append(d_)
        title2i = {PI[t_]["title"]: i_ for i_, t_ in enumerate(emit_order)}
        # once per gap, before its parts: in the closing step of the guide before the one that holds the gap's first grind
        # stop (the closing step before the gap, or an earlier one where the stops start in an earlier guide); in the first
        # chain guide, on that stop. Two lines at most: two parts named (those that bring level 60 sooner first, then those
        # that beat grinding), the others by name. The closing step right before the gap drops its dungeon guide line.
        at_close, strip_ = collections.defaultdict(list), set()
        for key_, ds_ in sorted(by_gap.items(), key=lambda kv_: gaps_[kv_[0]]["stops"][0]["at"]):
            ds_ = sorted(ds_, key=lambda d_: (alone[d_["dungeon"]] < 0.05, not d_["pays"], -alone[d_["dungeon"]], d_["_ins"]))
            more_ = [d_["dungeon"] for d_ in ds_[2:]]
            lines_ = [f"    >>|cRXP_WARN_With a group:|r {short(ds_[0])} Tick {'it' if len(ds_) == 1 else 'them'} in options (Guide Routing, Dungeons)."]
            if len(ds_) > 1: lines_.append(f"    >>Also {short(ds_[1])}" + (f" And: {join_and(more_)}." if more_ else ""))
            s0_ = gaps_[key_]["stops"][0]
            before_ = PI[order[s0_["at"][0] - 1]]["title"] if s0_["at"][0] > 0 else None
            if before_ in title2i:
                at_close[title2i[before_]] += lines_
            elif PI[order[s0_["at"][0]]]["title"] in title2i:          # (or a build of a few zones without that guide)
                i_ = title2i[PI[order[s0_["at"][0]]]["title"]]
                t_ = out[i_]
                eol = t_.index("\n", t_.index(s0_["head"]))
                out[i_] = t_[:eol] + "\n" + "\n".join(lines_) + t_[eol:]
            t2_ = next((t_ for t_ in order if PI[t_]["title"] == key_), None)
            direct_ = order[order.index(t2_) - 1] if t2_ is not None and order.index(t2_) > 0 else (order[-1] if key_ == "level 60" else None)
            if direct_ is not None and PI[direct_]["title"] in title2i: strip_.add(title2i[PI[direct_]["title"]])
        for i_ in sorted(set(at_close) | strip_):
            t_ = out[i_]
            cs_ = t_.rindex("\nstep")
            blk_ = [l_ for l_ in t_[cs_:].split("\n") if not l_.startswith("    >>|cRXP_WARN_With a group:|r ")]   # (dungeon_line)
            j_ = next((j_ for j_, l_ in enumerate(blk_) if j_ > 1 and l_.startswith("    .")), len(blk_))
            blk_[j_:j_] = at_close.get(i_, [])
            out[i_] = t_[:cs_] + "\n".join(blk_)
        group = dict(recommended=[d_["dungeon"] for d_ in rec], hours_saved=round(saved, 2),
                     check_solo_grind_hours=round(solo / 3600, 2),
                     parts=[dict(dungeon=d_["dungeon"], gap=d_["gap"], level=d_["level"], hours_saved_alone=round(alone[d_["dungeon"]], 2))
                            for d_ in sorted(done, key=lambda d_: d_["_ins"])],
                     assumptions=dict(group_min_per_run=GROUP_MIN_, kill_share=KILL_SHARE_,
                                      note="run times assumed (chain_parts.json), not measured; the solo plan does not count parts"))
        # the first chain guide's first step: the parts to tick for a group
        i_ = emit_order.index(order[0])
        t_ = out[i_]
        m_ = re.search(r"^    >>\|cRXP_WARN_Planned for level.*$", t_, re.M) or re.search(r"^    >>.*$", t_, re.M)
        if m_:
            line_ = ("    >>|cRXP_WARN_In a group?|r Tick " + join_and([d_["dungeon"] for d_ in rec]) +
                     f" in options (Guide Routing, Dungeons): level 60 about {hours_text(saved * 3600)} sooner (run times assumed)."
                     if rec else "    >>|cRXP_WARN_In a group?|r By the plan's numbers no dungeon brings level 60 sooner.")
            out[i_] = t_[:m_.end()] + "\n" + line_ + t_[m_.end():]
        say(f"group plan: tick {', '.join(group['recommended']) or 'nothing'}: about {saved:.2f} h sooner to 60 (run times assumed); alone: " +
            ", ".join(f"{n_} {h_:+.2f}" for n_, h_ in sorted(alone.items(), key=lambda x_: -x_[1])))
        return group

    # Where a closing step lets the character in below the next guide's planned level (the grind to it
    # would be long), that guide writes its "reach level" steps from the level the character may have on arrival.
    for (n, k), r in sorted(PI.items()):
        nx = r.get("next")
        if not nx or nx[0] not in BUILT or (n, k) not in PI: continue
        r2 = PI[nx]
        if grind_secs(r["x_out"], XP_AT[r2["arrive"]]) > LONG_GRIND_MIN * 60:
            P2 = BUILT[nx[0]][0]["parts"][nx[1]]
            P2["enter_at"] = min(P2.get("enter_at", 99), max(min(r2.get("need", r2["arrive"]), r2["arrive"]), level_of(r["x_out"])[0]))
    # Grind stops. The XP the chain lacks before a guide (its gap) is not ground in one block: the guide is entered below its
    # planned level and stops after its own kill steps, at those quest mobs, until the character is back on the plan. The
    # same goes for the grind to 60 after the last guide. Each stop is about CATCH_MIN minutes where the guide has kill steps
    # enough; the plan's numbers do not change (the same XP, ground at the same rate).
    def catch_spots(n, P):
        qs_ = BUILT[n][0]["quests"]; out = []
        # never inside the window of a timed quest (between its pickup and its hand-in: the clock runs)
        acc_, timed_ = {}, set()
        for i, st in enumerate(P["steps"]):
            if st.get("q") in qs_ and qs_[st["q"]].get("timed"):
                if st["kind"] == "A": acc_[st["q"]] = i
                elif st["kind"] == "T" and st["q"] in acc_: timed_ |= set(range(acc_.pop(st["q"]), i))
        timed_ |= {j for a_ in acc_.values() for j in range(a_, len(P["steps"]))}
        for i, st in enumerate(P["steps"]):
            if i in timed_: continue
            if st["kind"] != "O" or st.get("cond") or not st.get("o") or not st.get("p"): continue
            o = st["o"]; v_ = qs_.get(st["q"]) or {}
            if o.get("elite") or o["kind"] == "blind" or not o.get("mobs") or v_.get("who") or v_.get("gated") or st.get("stop_after"): continue
            mr = mob_range(o)
            if mr and OKNAME(o["mobs"][0]): out.append((i, mr))
        return out
    def _real_xs(P, x0):
        """XP of the player before each step of a part entered at x0, counting the grind stops already written in it
        (the part's own deficit is the caller's offset)."""
        xs, x_ = [], x0
        for st in P["steps"]:
            xs.append(x_)
            x_ += (st.get("cxp") or 0) if st.get("catch") else (st.get("xp") or 0) + (st.get("kxp") or 0)
        return xs
    def catch_up(segs, D, title, to60=False, dry=False):
        """Cut D XP of grinding into stops after kill steps. segs: [(zone, part, x0, offset, from_step, role)]: the part's
        planned character starts at x0, the player is `offset` XP off the plan there before any stop of this gap (negative:
        below it; the stops already written in the part are counted on top), stops come only after step from_step, and
        role says where the part stands: "back" (before the gap's guide), "gap" (that guide) or "fwd" (after it). Every
        stop raises the player for the steps after it. -> the stops written (dry: the stops it would write, nothing written)."""
        spots = []                       # (segment, step index, mob range, player XP after the step before this gap's stops)
        for si, (n, k, x0, off, frm, role) in enumerate(segs):
            P = BUILT[n][0]["parts"][k]; xs = _real_xs(P, x0)
            spots += [(si, i, mr, xs[i] + (P["steps"][i].get("kxp") or 0)) for i, mr in catch_spots(n, P) if i >= frm]
        if not spots or D <= 0: return []
        def fits(sp, done):
            # mobs from 3 levels above the player down to 3 below (5 below in a guide before the gap, where the player is
            # ahead of the plan: they still pay, and the stop's kills are counted at what they pay)
            x_me = sp[3] + segs[sp[0]][3] + done
            Lp = level_of(max(1, x_me))[0]
            low_ = 5 if segs[sp[0]][5] == "back" else 3
            return not (sp[2][1] < Lp - low_ or sp[2][0] > Lp + 3 or mob_xp(Lp, sp[2][1]) <= 0), x_me
        n_fit = max(1, sum(1 for sp in spots if fits(sp, D / 2)[0]))      # (judged half way through the grind)
        floor_ = CATCH_MIN / 3 * 60 * grind_rate(level_of(max(1, spots[0][3] + segs[spots[0][0]][3]))[0])
        # the stops: kill steps whose mobs suit the player there (judged with an even split of the grind)
        el = []
        for sp in spots:
            if fits(sp, min(D, D * (len(el) + 0.5) / n_fit))[0]: el.append(sp)
        if not el: return []
        # what must be ground by each stop: enough for the required level of every pickup before the next stop
        need = []
        for j_, sp in enumerate(el):
            si, i = sp[0], sp[1]; n, k, x0, off, frm, role = segs[si]
            nxt_i = next((sp2[1] for sp2 in el[j_ + 1:] if sp2[0] == si), len(BUILT[n][0]["parts"][k]["steps"]))
            need_ = 0
            if role != "back":
                P = BUILT[n][0]["parts"][k]; S = P["steps"]; qs_ = BUILT[n][0]["quests"]; xs = _real_xs(P, x0)
                for t in range(i + 1, nxt_i):
                    st_ = S[t]
                    if st_["kind"] == "A" and st_.get("q") in qs_ and not st_.get("cond"):
                        need_ = max(need_, XP_AT[min(qs_[st_["q"]]["req"], 60)] - (xs[t] + off))
            need.append(min(D, need_))
        # the same amount at every stop, as small as the requirements allow (a pickup that needs a level spreads over the
        # stops before it, not into one long stop); the cumulative amount after stop j is min(D, M * (j + 1))
        M = max(D / len(el), floor_, max(nd_ / (j_ + 1) for j_, nd_ in enumerate(need)))
        # (in whole XP, so that the stops add up to exactly D: a series a few XP short would leave the guide before the
        # gap asking for the next guide's whole level at its end)
        cut, done = [], 0
        for j_, sp in enumerate(el):
            c_ = min(D, round(M * (j_ + 1)))
            if c_ <= done: break
            cut.append([sp[0], sp[1], sp[2], c_ - done, sp[3] + segs[sp[0]][3] + done]); done = c_
        if not cut: return []
        if D - done > 0: cut[-1][3] += D - done              # (rounding)
        out = []
        for c_, (si, i, mr, p_, x_me) in enumerate(cut):
            n, k = segs[si][0], segs[si][1]; S = BUILT[n][0]["parts"][k]["steps"]
            Lp = level_of(x_me)[0]; ml = (mr[0] + mr[1]) / 2
            per = mob_xp(Lp, round(ml)) or mob_xp(Lp, Lp)
            kills = max(1, math.ceil(p_ / per))
            Lt, ft = level_of(min(x_me + p_, XP_60))
            out.append(dict(kind="G", catch=True, q=None, p=S[i]["p"], g=None, o=None, level=Lp, gate=[], inbound=False, xp=0,
                            kills=kills, kxp=0, cxp=int(p_), need=Lt, need_frac=int(ft * 100) if Lt < 60 else 0, mob=S[i]["o"]["mobs"][0],
                            moblvl=round(ml), mob_lo=mr[0], mob_hi=mr[1], part=S[i].get("part"), why="", why_req=0, why_lvl=0,
                            why_mob=0, secs=kills * (KILL_SEC + GRIND_WALK), after=i, seg=si, to60=to60, piece=(c_ + 1, len(cut)), for_title=title))
        if dry: return out
        for s_ in sorted(out, key=lambda s_: (s_["seg"], -s_["after"])):
            S_ = BUILT[segs[s_["seg"]][0]][0]["parts"][segs[s_["seg"]][1]]["steps"]
            S_[s_["after"]]["stop_after"] = True                 # one stop per kill step: two in a row would be one long block
            S_.insert(s_["after"] + 1, s_)
        return out
    CATCH_MIN = 30            # minutes a grind stop aims at; the grind before a guide is cut into stops when it is longer than 2/3 of this
    CATCH_MAX = 45            # longest stop wanted: more guides before (up to 6) and after (up to 2) the gap give their kill steps until then
    # (a stop's XP is the gap's, already in the chain's numbers: it is kept as cxp, never as the guide's own kxp, so the
    # guide's XP replay, the quest list's running totals and the plan export are unchanged)
    def _stops_of(out, si): return [(round(s_["kills"] * (KILL_SEC + GRIND_WALK) / 60), s_["cxp"]) for s_ in out if s_["seg"] == si]
    last_ = order[-1] if order else None
    to60_ = (XP_60 - PI[last_]["x_out"]) if last_ and grind_secs(PI[last_]["x_out"], XP_60) > CATCH_MIN * 2 / 3 * 60 else 0
    for pos_, (n, k) in enumerate(order):
        r = PI[(n, k)]
        if n not in BUILT or not r["gap"] or r["grind_secs"] <= CATCH_MIN * 2 / 3 * 60: continue
        # the last guide: one series of stops for its gap and the grind to 60 after it
        D_ = r["gap"] + (to60_ if (n, k) == last_ else 0)
        title_, t60_ = (r["title"] if D_ == r["gap"] else "level 60"), D_ != r["gap"]
        # Where to stop: the guide itself and the one before; when their kill steps give stops longer than CATCH_MAX, also
        # up to six guides before it (any kill step not taken yet: the player's level there counts the stops already
        # written and the deficit still open), and only when those are not enough, up to two after it that have no gap of
        # their own (the player is still below the plan there: their pickups' required levels are kept). The layout with
        # the fewest guides after and then before the gap whose longest stop is CATCH_MAX or less, else the one with the
        # shortest longest stop (the guide alone when that is shorter still).
        back_segs, fwd_segs = [], []
        def open_at(t_):
            """XP the player is below the plan at the start of guide part t_, before the stops written in it: its own gap
            less what was ground for it in the guides before, and what an earlier gap left to it."""
            PP_ = BUILT[t_[0]][0]["parts"][t_[1]]
            own_ = (PI[t_]["gap"] - PP_.get("catch_before", 0)) if PI[t_].get("stops_n") else 0
            return own_ + PP_.get("carry_in", 0)
        for back_ in range(1, 7):
            if pos_ - back_ < 0 or order[pos_ - back_][0] not in BUILT: break
            pn, pk = order[pos_ - back_]; pr = PI[(pn, pk)]
            back_segs.append((pn, pk, max(pr["x_before"], XP_AT[pr["arrive"]]), -open_at((pn, pk)), 0, "back"))
        if not t60_:
            for fwd_ in (1, 2):
                if pos_ + fwd_ >= len(order) or order[pos_ + fwd_][0] not in BUILT or PI[order[pos_ + fwd_]]["gap"]: break
                fn_, fk_ = order[pos_ + fwd_]; fr_ = PI[(fn_, fk_)]
                fwd_segs.append((fn_, fk_, max(fr_["x_before"], XP_AT[fr_["arrive"]]), -r["gap"] - open_at((fn_, fk_)), 0, "fwd"))
        best_, alone_ = None, None
        for nf_ in range(0, len(fwd_segs) + 1):
            for nb_ in range(0, len(back_segs) + 1):
                segs_ = list(reversed(back_segs[:nb_])) + [(n, k, XP_AT[r["arrive"]], -r["gap"] - open_at((n, k)), 0, "gap")] + fwd_segs[:nf_]
                dry_ = catch_up(segs_, D_, title_, to60=t60_, dry=True)
                if not dry_: continue
                long_ = max(s_["kills"] * (KILL_SEC + GRIND_WALK) / 60 for s_ in dry_)
                if nb_ == 0 and back_segs:
                    # without the guide before: used only when no layout with it reaches CATCH_MAX and this one gives
                    # shorter stops (an early pickup that needs a level can crowd the stops before it into the guide before)
                    if alone_ is None or long_ < alone_[0]: alone_ = (long_, segs_)
                    continue
                key_ = (max(long_, CATCH_MAX), nf_, nb_, long_)
                if best_ is None or key_ < best_[0]: best_ = (key_, segs_)
                if best_[0][0] <= CATCH_MAX: break
            if best_ and best_[0][0] <= CATCH_MAX: break
        if alone_ and (best_ is None or (best_[0][0] > CATCH_MAX and alone_[0] < best_[0][3])):
            best_ = ((alone_[0], 0, 0, alone_[0]), alone_[1])
        if not best_: continue
        segs = best_[1]
        bi_ = next(i_ for i_, s_ in enumerate(segs) if (s_[0], s_[1]) == (n, k))       # the guide of the gap in the layout
        out = catch_up(segs, D_, title_, to60=t60_)
        if not out: continue
        r["stops_n"] = len(out)
        P2 = BUILT[n][0]["parts"][k]
        P2["catch"] = _stops_of(out, bi_)
        if D_ != r["gap"]: P2["to60"] = True; to60_ = 0
        for si_ in range(bi_):
            PA_ = BUILT[segs[si_][0]][0]["parts"][segs[si_][1]]
            PA_["catch_next"] = PA_.get("catch_next", []) + _stops_of(out, si_)
        carry_ = 0
        for si_ in range(bi_ + 1, len(segs)):
            # stops for this gap in a guide after it: that guide is entered below its plan by what is still left
            PF_ = BUILT[segs[si_][0]][0]["parts"][segs[si_][1]]
            left_ = sum(x_ for j_ in range(si_, len(segs)) for _, x_ in _stops_of(out, j_))
            PF_["catch_carry"] = PF_.get("catch_carry", []) + _stops_of(out, si_)
            PF_["carry_in"] = PF_.get("carry_in", 0) + left_
            PF_["enter_at"] = min(PF_.get("enter_at", 99), level_of(PI[(segs[si_][0], segs[si_][1])]["x_before"] - left_)[0])
            if si_ == bi_ + 1: carry_ = left_
        P2["carry_out"] = carry_
        P2["catch_before"] = sum(x_ for si_ in range(bi_) for _, x_ in _stops_of(out, si_))
        P2["catch_before_n"] = sum(1 for si_ in range(bi_) if _stops_of(out, si_))        # guides before it holding its stops
        P2["enter_at"] = min(P2.get("enter_at", 99), max(min(r.get("need", r["arrive"]), r["arrive"]),
                                                         level_of(r["x_before"] + P2["catch_before"])[0]))
    if order and order[-1][0] in BUILT and to60_:
        n, k = order[-1]; r = PI[(n, k)]
        if XP_60 - r["x_out"] > 0:
            out = catch_up([(n, k, max(r["x_before"], XP_AT[r["arrive"]]), 0, 0, "gap")], XP_60 - r["x_out"], "level 60", to60=True)
            if out: BUILT[n][0]["parts"][k]["catch60"] = _stops_of(out, 0)
    # The hearthstone over the chain: each guide part plans its hearths with the stone ready at its start; on the chain's
    # clock (the parts with their grind stops and the ways between them) the hearth before may be less than an hour back.
    # Such a hearth step stays in the guide (it closes by itself while the stone cools down) but the planned character
    # runs that leg instead: the plan counts it so.
    if order and all(t_[0] in BUILT for t_ in order):
        ks_ = [k_ for (n_, k_) in PI if n_ == ref and n_ in BUILT]
        hs_clock, hs_last, hs_late = 0.0, -1e18, []
        for t_ in ([(ref, max(ks_))] if ks_ else []) + list(order):
            PP_ = BUILT[t_[0]][0]["parts"][t_[1]]
            hs_clock += PI[t_]["travel_secs"] if PI[t_].get("kind") == "chain" else 0.0
            add_ = 0.0
            for st in PP_["steps"]:
                if st.get("cond"): continue
                if st["kind"] == "S" and not st.get("skip_area"):
                    if hs_clock - hs_last >= HS_COOLDOWN: hs_last = hs_clock
                    else:
                        st["on_cooldown"] = True; add_ += st.get("saved", 0); hs_late.append((PI[t_]["title"], st.get("saved", 0)))
                        hs_clock += st.get("saved", 0)
                if st["kind"] == "H" and st.get("keep_area"): continue
                if st["kind"] == "S" and st.get("skip_area"): hs_clock += st.get("saved", 0); continue
                hs_clock += st.get("travel_s", 0) + (st.get("act_s", 0) if "act_s" in st else st.get("secs", 0))
            if add_:
                PP_["secs"] += add_; PI[t_]["secs"] = PP_["secs"]
                if t_ in order: t_guides += add_
        for t_ in PI:
            if t_[0] in BUILT and t_[1] < len(BUILT[t_[0]][0]["parts"]):
                PP_ = BUILT[t_[0]][0]["parts"][t_[1]]
                used_ = [st for st in PP_["steps"] if st["kind"] == "S" and not st.get("cond") and not st.get("skip_area") and not st.get("on_cooldown")]
                PP_["hearths"], PP_["hearth_saved"] = len(used_), sum(st.get("saved", 0) for st in used_)
        if hs_late: say(f"hearths on cooldown from the guide before: {len(hs_late)}, {sum(x_ for _, x_ in hs_late) / 60:.1f} min run instead "
                        f"({', '.join(f'{a_} {b_ / 60:.1f}' for a_, b_ in hs_late)})")
    # ---- lead-ins, class training and class teleports along the chain ----
    # The plan stays classless: what follows only adds optional steps and lines; the chain and its numbers do not change.
    CLASS_SUMMARY = {}
    if order and not (PLAN_IN is None and _only):
        def area_set(n): return {a_ for a_, nm_ in ZONES.items() if nm_ == n} | set(GROUPS.get(n, ()))
        def chain_leg(i_):
            """(last point of chain part i_, first point of the part after it, known flight points, level), or None."""
            if i_ + 1 >= len(order): return None
            a_, b_ = PI[order[i_]], PI[order[i_ + 1]]
            if not a_.get("last") or not b_.get("first"): return None
            done_ = frozenset({ref} | {z_ for z_, _ in order[:i_ + 1]})
            return tuple(a_["last"]), tuple(b_["first"]), known_fps(done_, ref), level_of(a_["x_out"])[0]
        # Lead-ins of the first part of each chain guide: a city stays when picking its lead-ins up on the way in costs
        # fewer minutes than grinding their XP takes. The first chain guide is priced from the end of every starting zone.
        for i_, t in enumerate(order):
            n, k0 = t
            if k0 != 0 or n not in BUILT: continue
            z, P = BUILT[n][0], BUILT[n][0]["parts"][0]
            city_, ids_, at_ = lead_ins(z, P)
            if not city_: continue
            ways_ = ([(chain_leg(i_ - 1), None)] if i_ else
                     [((tuple(PI[s_]["last"]), tuple(PI[t]["first"]), known_fps(frozenset({s_[0]}), s_[0]), P["arrive"]), s_[0])
                      for s_ in sorted(PI) if PI[s_].get("kind") == "start" and tuple(PI[s_].get("next") or ()) == t and PI[s_].get("last") and PI[t].get("first")])
            pay_ = {}
            turned_ = {st["q"] for P_ in z["parts"] for st in P_["steps"] if st["kind"] == "T"}
            def opened(ids):
                """The quests this guide hands in that hang on these lead-ins (their follow-ups, at any depth)."""
                got_ = set(ids); out_ = set()
                for _ in range(8):
                    new_ = {i for i in turned_ - got_ - out_ if set((Q.get(i) or {}).get("13") or []) & (got_ | out_)
                            or {abs(g_) for g_ in ((Q.get(i) or {}).get("12") or [])} & (got_ | out_) or (Q.get(i) or {}).get("25") in (got_ | out_)}
                    if not new_: break
                    out_ |= new_
                return out_
            for c_ in city_:
                cid_ = [i for i in ids_ if z["quests"][i]["city"] == c_ and i in at_]
                if not cid_: continue
                # what the lead-ins pay: their own XP and that of the quests of this guide that open only with them
                worth_ = sum(adjusted_xp(i, P["arrive"]) for i in set(cid_) | opened(cid_)) / grind_rate(P["arrive"])
                for way_, from_ in ways_:
                    if not way_: continue
                    last_, first_, kn_, lvl_ = way_
                    a_ = trip_secs([last_] + [at_[i] for i in cid_] + [first_], kn_, lvl_)
                    b_ = trip_secs([last_, first_], kn_, lvl_)
                    if a_ is None or b_ is None: continue
                    x_ = a_ - b_ + TALK_SEC * len(cid_)
                    if x_ < worth_:
                        old_ = pay_.get(c_)
                        pay_[c_] = (min(x_, old_[0]) if old_ else x_, (old_[1] if old_ else []) + ([from_] if from_ else []))
            LEAD_TRIP[n] = pay_
        # Class trainers and teleports
        TP = TRAINER_DATA.get("teleports", {})
        def fp_point(nm):
            v_ = TRAVEL_FP.get(nm)
            if not v_: return None
            return (v_[1], v_[2], int(v_[0])) if v_[1] is not None else city_fm(int(v_[0]))
        zone_lo = {}
        for t in order:
            for a_ in area_set(t[0]): zone_lo.setdefault(zone_of(a_), PI[t]["arrive"])
        safe_ = set(CITIES) | {zone_of(a_) for s_ in STARTERS for a_ in area_set(s_)}
        def usable(pt, lvl): return zone_of(pt[2]) in safe_ or lvl >= zone_lo.get(zone_of(pt[2]), 99) - 3
        trainers = {}
        for c_, rows_ in sorted(TRAINER_DATA.get("trainers", {}).items()):
            best_ = {}
            for npc_, name_, a_, x_, y_ in rows_:
                pt_ = (float(x_), float(y_), int(a_))
                if int(a_) in CITY_WIDTH:          # in a capital: the trainer nearest its flight master (or the portal)
                    fm_ = city_fm(int(a_)); d_ = city_yards(fm_, pt_) if fm_ else 0.0
                    if int(a_) not in best_ or d_ < best_[int(a_)][0]: best_[int(a_)] = (d_, (npc_, name_, pt_))
                else: best_[(npc_, int(a_))] = (0.0, (npc_, name_, pt_))
            trainers[c_] = [v_[1] for _, v_ in sorted(best_.items(), key=lambda kv: str(kv[0]))]
        def fp_town(d_): return d_.split(",")[0] if int(TRAVEL_FP[d_][0]) in CITIES else d_.split(",")[1].strip()
        def teleports(c_, lvl, first_, kn_):
            """[(destination flight point, seconds from the cast to the next part's first point)] for a class at this level."""
            tp_ = TP.get(c_)
            if not tp_ or lvl < tp_["level"]: return []
            out_ = []
            for d_ in tp_["to"]:
                dp_ = fp_point(d_)
                s_ = trip_secs([dp_, first_], kn_ | {d_}, lvl) if dp_ else None
                if s_ is not None: out_.append((d_, dp_, tp_["cast_sec"] + s_))
            return out_
        opps = collections.defaultdict(list)
        for i_, t in enumerate(order):
            leg = chain_leg(i_)
            if leg:
                last_, first_, kn_, lvl_ = leg
                direct_ = trip_secs([last_, first_], kn_, lvl_)
                if direct_ is not None:
                    for c_ in trainers:
                        tps_ = teleports(c_, lvl_, first_, kn_)
                        if tps_:        # a teleport alone beating the way: a line in the closing step
                            d_, dp_, s_ = min(tps_, key=lambda x_: x_[2])
                            if direct_ - s_ >= 120:
                                town_ = fp_town(d_)
                                CLASS_NOTES.setdefault((t[0], t[1] + 1), []).append((c_,
                                    f"{c_}: Teleport: {town_}, then on from there: {mins_text(direct_ - s_)} less than the way below"
                                    + (f" (needs {TP[c_]['needs']})" if TP[c_].get("needs") else "") + ". Class teleports as in Classic; not checked on Forever."))
                                CLASS_SUMMARY.setdefault(c_, {}).setdefault("teleport_min", 0.0)
                                CLASS_SUMMARY[c_]["teleport_min"] += (direct_ - s_) / 60
                        best_ = None
                        for npc_, name_, pt_ in trainers[c_]:
                            tpo_ = [(d_, dp_, TP[c_]["cast_sec"]) for d_, dp_, _ in tps_ if dp_ and (dp_[2] == pt_[2] or zone_of(dp_[2]) == zone_of(pt_[2]))]
                            if not usable(pt_, lvl_) and not tpo_: continue
                            a_ = trip_secs([last_, pt_, first_], kn_, lvl_) if usable(pt_, lvl_) else None
                            via_ = ""
                            for d_, dp_, cast_ in tpo_:
                                b_ = trip_secs([dp_, pt_, first_], kn_ | {d_}, lvl_)
                                if b_ is not None and (a_ is None or cast_ + b_ < a_): a_, via_ = cast_ + b_, "Teleport: " + fp_town(d_)
                            if a_ is None: continue
                            x_ = max(TRAIN_SEC, a_ + TRAIN_SEC - direct_)
                            if best_ is None or x_ < best_[0]: best_ = (x_, npc_, name_, pt_, via_)
                        if best_: opps[c_].append(dict(t=i_ * 10000, lvl=lvl_, at=("end", t), who=best_[1:], cost=best_[0]))
            if t[0] not in BUILT: continue
            steps_ = [st for st in BUILT[t[0]][0]["parts"][t[1]]["steps"] if not st.get("cond") and st.get("p") and st["kind"] not in "SB"]
            for c_ in trainers:
                for npc_, name_, pt_ in trainers[c_]:
                    if int(pt_[2]) in CITY_WIDTH: continue
                    near_ = [(yards(tuple(st["p"]), pt_), j_, st) for j_, st in enumerate(steps_)
                             if zone_of(st["p"][2]) == zone_of(pt_[2]) and usable(pt_, st["level"])]
                    if not near_: continue
                    d_, j_, st = min(near_, key=lambda x_: (x_[0], x_[1]))
                    x_ = 2 * d_ / speed(st["level"]) + TRAIN_SEC
                    if x_ <= 120: opps[c_].append(dict(t=i_ * 10000 + 1 + j_, lvl=st["level"], at=("step", st), who=(npc_, name_, pt_, ""), cost=x_))
        def schedule(ops, lag, start_lvl):
            """The cheapest set of training stops so that the character is never more than `lag` levels past the last
            training, where the route offers a stop in time (otherwise the first one after it)."""
            ops = sorted(ops, key=lambda o_: o_["t"]); lv_ = [o_["lvl"] for o_ in ops]; n_ = len(ops)
            def reach(l0, j0):
                if any(l0 + 2 <= lv_[m_] <= l0 + lag for m_ in range(j0 + 1, n_)): return l0 + lag
                return min([lv_[m_] for m_ in range(j0 + 1, n_) if lv_[m_] > l0 + lag] or [99])
            INF = float("inf"); dp, back = [INF] * n_, [None] * n_
            r0 = reach(start_lvl, -1)
            for k_, o_ in enumerate(ops):
                if o_["lvl"] < start_lvl + 2: continue
                if o_["lvl"] <= r0: dp[k_], back[k_] = o_["cost"], -1
                for j_ in range(k_):
                    if dp[j_] < INF and lv_[j_] < o_["lvl"] <= reach(lv_[j_], j_) and dp[j_] + o_["cost"] < dp[k_]:
                        dp[k_], back[k_] = dp[j_] + o_["cost"], j_
            ends_ = [k_ for k_ in range(n_) if dp[k_] < INF and reach(lv_[k_], k_) >= 60]
            if not ends_: return []
            k_ = min(ends_, key=lambda k_: (dp[k_], k_)); out_ = []
            while k_ is not None and k_ >= 0: out_.append(ops[k_]); k_ = back[k_]
            return out_[::-1]
        start_lvl_ = level_of(x_ref)[0] // 2 * 2
        for c_ in sorted(opps):
            stops_ = schedule(opps[c_], TRAIN_BEHIND, start_lvl_)
            for o_ in stops_:
                npc_, name_, pt_, via_ = o_["who"]
                stop_ = (c_, npc_, name_, pt_, o_["cost"], via_)
                if o_["at"][0] == "end": CLASS_STOPS.setdefault((o_["at"][1][0], o_["at"][1][1] + 1), []).append(stop_)
                else: o_["at"][1].setdefault("train_here", []).append(stop_)
            CLASS_SUMMARY.setdefault(c_, {}).update(train_stops=len(stops_), train_min=round(sum(o_["cost"] for o_ in stops_) / 60, 1),
                                                    levels=[o_["lvl"] for o_ in stops_])
        for c_ in CLASS_SUMMARY:
            CLASS_SUMMARY[c_]["teleport_min"] = round(CLASS_SUMMARY[c_].get("teleport_min", 0.0), 1)
        say("class training (optional class steps, not in the plan's numbers): " + "; ".join(
            f"{c_} {v_.get('train_stops', 0)} stops {v_.get('train_min', 0)} min" + (f", teleports save {v_['teleport_min']} min" if v_.get("teleport_min") else "")
            for c_, v_ in sorted(CLASS_SUMMARY.items())))
    built = [BUILT[n] for n in names]          # the finished guides as a list (never_picked_up() reads it by this name)
    emit_order = [(n, k) for n in sorted(STARTERS & set(names)) for k in range(len(BUILT[n][0]["parts"]))] + \
                 [t for t in order if t[0] in BUILT] + [t for t in SIDE if t[0] in BUILT]
    emit_order += [(n, k) for n in names for k in range(len(BUILT[n][0]["parts"])) if (n, k) not in emit_order]
    rows, texts, states = [], [], {}
    plan_g, plan_q, plan_s, gi, plan_seen, plan_s_seen = [], [], [], 0, set(), set()
    plan_x, plan_xg = [], []          # race and class quests: not in the plan's numbers, exported for the module
    for n, k in emit_order:
        z, stats = BUILT[n]; P = z["parts"][k]; r = PI[(n, k)]
        state = states.setdefault(n, dict(acc=set(), tur=set()))
        text = emit_part(z, P, k + 1, lambda *a: [])
        probs = validate(z, P, text, state)
        text = chain_links(with_chain(text, n, k), n, k)
        text = few_boxes(text, k + 1)            # at most three boxes on screen
        texts.append(text)
        stepno, cnt = {}, 0                      # step numbers as they stand in the written guide, by quest and objective
        for blk in text.split("\nstep")[1:]:
            cnt += 1
            if re.search(r"^\s*#completewith\b", blk, re.M): continue           # side steps repeat an objective shown later
            for m in re.finditer(r"^\s*\.complete -?(\d+),(\d+)", blk, re.M): stepno.setdefault(f"{m.group(1)}:{m.group(2)}", cnt)
        for b in P["bands"]:
            for r_ in b["list"]: r_["step"] = stepno.get(r_["key"])
            nums = [r_["step"] for r_ in b["list"] if r_["step"]]
            b["step_first"], b["step_last"] = (min(nums), max(nums)) if nums else (None, None)
        brk = P.get("break")
        report.append(dict(zone=z["name"], status="ok", title=P["title"], part=k + 1, parts=len(z["parts"]), arrive=P["arrive"],
                           end=P["end"], pct=round(P.get("pct", 0) * 100), qlo=P["qlo"], qhi=P["qhi"], quests=len(P["home"]),
                           xp=P["xp"], kills=P["kills"], kill_xp=P["kill_xp"], grind_kills=P["grind_kills"], grind_xp=P["grind_xp"],
                           gained=round(P["gained"], 1), steps=text.count("\nstep"), problems=probs,
                           hours=round(P["secs"] / 3600, 2), travel_hours=round(P["travel_secs"] / 3600, 2),
                           optional_walk_hours=round(P.get("cond_travel_secs", 0) / 3600, 2),
                           hearths=P["hearths"], hearth_saved_min=round(P["hearth_saved"] / 60),
                           dropped=z["dropped"] if k == 0 else [],
                           grinds=[(s["need"], s["kxp"], s["kills"], s["why"]) for s in P["steps"] if s["kind"] == "G" and not s.get("catch")],
                           brk=[(brk["level"], brk["need"], brk["short"], brk["why"])] if brk else [],
                           stats=dict(stats) if k == 0 else {},
                           continent=r["continent"], kind=r["kind"], chain_pos=r["pos"], next=NEXT_GUIDE.get(P["title"]),
                           chain_level_before=lvl_text(r["x_before"]) if r["x_before"] is not None else None,
                           chain_gap_xp=r["gap"], chain_grind_hours=round(r["grind_secs"] / 3600, 2),
                           leg_in_hours=round(r["travel_secs"] / 3600, 3) if r["kind"] == "chain" else None, leg_from=r.get("leg_from"),
                           leg_out_hours=round(r["leg_out_secs"] / 3600, 3) if r.get("leg_out_secs") is not None else None,
                           chain_level_after=lvl_text(r["x_out"]), entry=list(REQ[n]), gated_by_earlier_part=z["gated_parts"] if k else [],
                           mob_levels=list(P["mob_span"]) if P["mob_span"] else None,
                           bands=[dict(mob_lo=b["mob_lo"], mob_hi=b["mob_hi"], steps=b["steps"], kills=b["kills"], plan_level_lo=b["plan_lo"],
                                       plan_level_hi=b["plan_hi"], most_above_plan=b["most_above"], step_first=b["step_first"], step_last=b["step_last"],
                                       list=[{f: r_[f] for f in ("step", "key", "quest", "mobs", "mob_lo", "mob_hi", "plan_level", "above", "kills", "optional")}
                                             for r_ in b["list"]]) for b in P["bands"]]))
        cum, lvl, bank = 0, P["arrive"], 0
        for s in P["steps"]:
            got = s["xp"] + s["kxp"] + s.get("owxp", 0); cum += got; bank += got
            while lvl < 60 and bank >= XP_TO_NEXT[lvl]: bank -= XP_TO_NEXT[lvl]; lvl += 1
            if s["kind"] == "T" and s["q"] not in never_picked_up(z):       # a quest the written guide dropped is not listed
                v = z["quests"][s["q"]]
                rows.append([P["title"], v["id"], v["name"], v["lvl"], v["req"], v.get("accept_level", ""), s["level"],
                             XP.get(v["id"], (0, 0))[1], s["xp"], cum, lvl, round(bank / XP_TO_NEXT[lvl] * 100) if lvl < 60 else 0])
        gi += 1
        # h: the guide's hours, the figure its "roughly H hours" sentence prints; c: chain, start or side guide;
        # w: on a starting zone, the races it is planned for (an addon filter)
        w_ = f', w = "{GUIDE_RACE[n]}"' if r["kind"] == "start" and GUIDE_RACE.get(n) else ""
        plan_g.append(f'  [{gi}] = {{t = "{P["title"]}", a = {P["arrive"]}, q = {P["xp"]}, k = {P["kill_xp"] + P["grind_xp"]}, n = {len(P["home"])}, h = {round(P["secs"] / 3600, 2)}, '
                      f'c = "{r["kind"]}"{w_}}},')
        ex_ = char_extra(z, P)
        for i_, (cs_, hx_, kx_) in sorted(ex_.items()):
            # b, ql: base XP and the level it is scaled from (as in quests); l: plan level at
            # the hand-in. Left out when the XP table has no entry, so the module says it cannot scale that one.
            lv_ = next((st["level"] for st in P["steps"] if st["kind"] in "TE" and st["q"] == i_), None)
            sc_ = f', b = {XP[i_][1]}, ql = {XP[i_][0]}, l = {lv_}' if i_ in XP and lv_ is not None else ""
            plan_x.append(f'  [{i_}] = {{g = {gi}, x = {hx_}, k = {kx_}, w = "{char_tag(cs_)}"{sc_}}},')
        tot_ = {}
        for c_ in sorted(VALID_COMBOS, key=lambda x: (RACE_NAMES[x[0]], CLASS_NAMES[x[1]])):
            x_ = sum(hx_ + kx_ for cs_, hx_, kx_ in ex_.values() if c_ in cs_)
            if x_: tot_[f"{RACE_NAMES[c_[0]]}:{CLASS_NAMES[c_[1]].upper()}"] = x_
        if tot_: plan_xg.append(f'  [{gi}] = {{' + ", ".join(f'["{a_}"] = {b_}' for a_, b_ in tot_.items()) + "},")
        for st in P["steps"]:
            if st["kind"] == "T" and st["xp"] > 0 and st["q"] not in plan_seen:
                plan_seen.add(st["q"])
                v = z["quests"][st["q"]]
                name = v["name"].replace("\\", "").replace('"', "'")
                base_lvl, base_xp = XP.get(v["id"], (v["lvl"], 0))
                plan_q.append(f'  [{v["id"]}] = {{x = {st["xp"]}, l = {st["level"]}, q = {v["lvl"]}, g = {gi}, b = {base_xp}, ql = {base_lvl}, n = "{name}"}},')
        # kill and collect steps, keyed "quest:objective" as on the step's .complete line: mob level used by the plan (m), the
        # database range (lo-hi), planned kills (k), the kill XP the plan counts (x) and what the kills pay at the plan level (d).
        # The kills the plan makes on the way for an objective (its "On the way" box carries the same .complete line) are
        # in its entry: the module reads one entry per objective, wherever its line is.
        ow_obj_ = collections.defaultdict(lambda: [0, 0])
        for P2_ in BUILT[n][0]["parts"]:
            for t_ in P2_["steps"]:
                for owq_, owi_, _j, own_, _w, owxp_ in t_.get("ow") or ():
                    ow_obj_[(owq_, owi_)][0] += own_; ow_obj_[(owq_, owi_)][1] += owxp_
        for st in P["steps"]:
            if st["kind"] != "O" or st["q"] is None: continue
            mr = mob_range(st["o"])
            owk_, owx_ = ow_obj_.pop((st["q"], st["o"]["idx"]), (0, 0))
            if not (mr or st["kills"] or owk_): continue
            ids = st["o"].get("idxs") or [st["o"]["idx"]]
            key0 = f"{st['q']}:{ids[0]}"
            if key0 in plan_s_seen: continue
            plan_s_seen.add(key0)
            # n: the mobs the objective counts, so the tracker can tell which of a step's objectives a kill is for
            nm_ = [m for x_ in [st["o"]] + list(st["o"].get("subs") or ()) for m in dict.fromkeys(x_.get("mobs") or ()) if OKNAME(m)]
            nm_ = f', n = {{{", ".join(chr(34) + m + chr(34) for m in dict.fromkeys(nm_))}}}' if nm_ else ""
            plan_s.append(f'  ["{key0}"] = {{g = {gi}, l = {st["level"]}, m = {round(st["o"]["moblvl"])}, lo = {mr[0] if mr else 0}, hi = {mr[1] if mr else 0}, '
                          f'k = {st["kills"] + owk_}, x = {st["kxp"] + owx_}, d = {st.get("dxp", 0) + owx_}{nm_}}},')
            for ix in ids[1:]:
                if f"{st['q']}:{ix}" not in plan_s_seen:
                    plan_s_seen.add(f"{st['q']}:{ix}"); plan_s.append(f'  ["{st["q"]}:{ix}"] = {{g = {gi}, same = "{key0}"}},')
    tracker = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "xp_tracker.lua"), encoding="utf-8").read()
    texts, DPARTS, GROUP_PLAN = dungeon_parts(texts)
    stamp = hashlib.sha1("\n".join(texts).encode("utf-8")).hexdigest()[:12]
    # Saved progress: the addon stores a step number per guide name. Guide names carry their level range, so they change
    # whenever the plan changes; the reset below also moves the "current guide" to the guide that takes its place: the
    # same part of the same zone, the zone's guide for that level, the guide of the group a zone joined, or (a zone with no
    # guide now) the chain guide for that level. It never opens a starting zone for a character past it.
    def lua_s(s): return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    zone_parts = collections.defaultdict(list)
    for t in emit_order: zone_parts[t[0]].append((t[1], PI[t]["arrive"], PI[t]["title"]))
    lua_zones = ", ".join(f"[{lua_s(n)}] = {{" + ", ".join(f"{{{a}, {lua_s(tt)}}}" for _, a, tt in sorted(v)) + "}" for n, v in sorted(zone_parts.items()))
    member = {ZONES[a]: g for g, as_ in GROUPS.items() for a in as_ if a in ZONES and ZONES[a] != g and ZONES[a] not in zone_parts and g in zone_parts}
    lua_member = ", ".join(f"[{lua_s(a)}] = {lua_s(g)}" for a, g in sorted(member.items()))
    lua_chain = ", ".join(f"{{{PI[t]['arrive']}, {lua_s(PI[t]['title'])}}}" for t in order if t[0] in BUILT)
    start_ = {}
    for n in sorted(STARTERS & set(zone_parts)):
        r = PI[(n, 0)]
        for race in (GUIDE_RACE.get(n) or "").split("/"):
            if race: start_[race] = f"{{{lua_s(r['title'])}, {r['map_in'] or 0}, {level_of(PI[(n, len(BUILT[n][0]['parts']) - 1)]['x_out'])[0]}}}"
    lua_start = ", ".join(f"[{lua_s(a)}] = {b}" for a, b in sorted(start_.items()))
    lua_names = ", ".join(f'[{lua_s(PI[t]["title"])}] = true' for t in emit_order)
    RESET = r"""
-- When this file's guides change, progress saved for the old version points at the wrong steps
-- (the addon stores a step number). Forget it once, before the addon reads it.
do
    local _, addon = ...
    local BUILD = "@BUILD@"
    local GROUP = "Zero Dollar XP Zone Guides (A)"
    local NAMES = {@NAMES@}
    -- zone -> its guides in this file, {planned level, name}, part 1 first
    local ZONES = {@ZONES@}
    -- a zone whose quests are now in the guide of another zone (routed together)
    local MEMBER = {@MEMBER@}
    -- the chain, {planned level, name} in order
    local CHAIN = {@CHAIN@}
    -- race -> its starting zone's guide, that zone's map and the level the guide ends at
    local START = {@START@}
    local function Affix(name)
        -- the addon keeps "1-11 Dun Morogh" as "01-11 Dun Morogh"
        if type(addon) == "table" and type(addon.affix) == "function" then return (name:gsub("^(%d)-(%d%d?)", addon.affix)) end
        return name
    end
    -- the guide of a list planned for the highest level at or below this one (the first if none is)
    local function ForLevel(list, level)
        local best = list[1] and list[1][2]
        for _, e in ipairs(list) do
            if e[1] <= level then best = e[2] end
        end
        return best
    end
    -- a guide name of an older version of this file -> the guide that takes its place
    local function Renamed(plain)
        local level = tonumber(plain:match("^(%d+)")) or 1
        local zone = (plain:gsub("^[%d%-]+ ", ""))
        local part = tonumber(zone:match("%(part (%d+) of"))
        zone = (zone:gsub(" %(.*$", ""))
        local list = ZONES[MEMBER[zone] or zone]
        if not list then return ForLevel(CHAIN, level) end
        if part and list[part] and #list > 1 then return list[part][2] end
        return ForLevel(list, level)
    end
    if type(addon) == "table" and type(addon.OnInitialize) == "function" and not addon.czgResetHook then
        addon.czgResetHook = true
        local orig = addon.OnInitialize
        addon.OnInitialize = function(self, ...)
            local d = _G.RXPCData
            if type(d) == "table" and d.czgBuild ~= BUILD then
                if type(d.guideProgress) == "table" then
                    for k in pairs(d.guideProgress) do
                        if type(k) == "string" and k:sub(1, #GROUP + 1) == GROUP .. "|" then d.guideProgress[k] = nil end
                    end
                end
                if d.currentGuideGroup == GROUP then
                    local name = d.currentGuideName
                    -- compare in this file's form ("01-11 ..." -> "1-11 ...")
                    local plain = type(name) == "string" and (name:gsub("^0(%d)%-0?(%d)", "%1-%2")) or nil
                    if plain and not NAMES[plain] then
                        local new = Renamed(plain)
                        if new then d.currentGuideName = Affix(new) end
                    end
                    d.currentStep, d.currentStepId = 1, nil
                    d.stepSkip, d.completedWaypoints = {}, {}
                end
                if type(d.adaptiveQuests) == "table" then d.adaptiveQuests.guides = nil end
                d.customGuideXP = nil
                d.czgBuild = BUILD
            end
            local r = orig(self, ...)
            -- a new character: the addon has just made its saved table, and there is no old progress to forget
            if d == nil and type(_G.RXPCData) == "table" and _G.RXPCData.czgBuild == nil then _G.RXPCData.czgBuild = BUILD end
            return r
        end
    end
    -- No guide open (a new character, or a saved guide that is gone): the addon calls LoadDefaultGuide, which this client
    -- does not define. Open the starting zone of the character's race while the character is still in it, otherwise the
    -- chain guide planned for its level.
    if type(addon) == "table" and addon.LoadDefaultGuide == nil and #CHAIN > 0 then
        addon.LoadDefaultGuide = function()
            local level = (UnitLevel and UnitLevel("player")) or 1
            local s = addon.player and START[addon.player.race]
            local map = C_Map and C_Map.GetBestMapForUnit and C_Map.GetBestMapForUnit("player")
            local name
            if s and (level < CHAIN[1][1] or (level <= s[3] and map == s[2])) then
                name = s[1]
            else
                name = ForLevel(CHAIN, level)
            end
            local g = name and addon.GetGuideTable and addon.GetGuideTable(GROUP, Affix(name))
            if g then addon:LoadGuide(g) end
        end
    end
end
""".replace("@BUILD@", stamp).replace("@NAMES@", lua_names).replace("@ZONES@", lua_zones).replace("@MEMBER@", lua_member) \
   .replace("@CHAIN@", lua_chain).replace("@START@", lua_start)
    # What this file was built from, so that a build can be told apart from a build of other inputs.
    # Every file the build has read is listed with its hash (report.json, chain.json), as <folder>/<path inside it>.
    def sha(paths, text=False):
        h = hashlib.sha1()
        for f in paths:
            b = _open0(f, "rb").read()
            h.update(b.replace(b"\r\n", b"\n") if text else b)      # the generator's own files: the same on a CRLF checkout
        return h.hexdigest()[:12]
    def role(p):
        p = os.path.abspath(p)
        for name, root in (("generator", _HERE), ("db", DATA), ("QuestieDB", QDB), ("Questie", QUESTIE), ("RXPGuides", RXP_DIR)):
            r = os.path.abspath(root)
            try:
                if os.path.commonpath([p, r]) == r: return name + "/" + os.path.relpath(p, r).replace(os.sep, "/")
            except ValueError: pass                                      # another drive
        return os.path.basename(p)
    def toc_version(p):
        try:
            with _open0(p, encoding="utf-8", errors="replace") as f_:
                return next((m_.group(1) for m_ in (re.match(r"##\s*Version:\s*(\S+)", l_) for l_ in f_) if m_), None)
        except OSError: return None
    # what the game checks before it offers each quest, for the module (plan_pre.py; the dungeon guides use it too)
    if _HERE not in sys.path: sys.path.insert(0, _HERE)
    import plan_pre
    pre_lua, pre_n = plan_pre.block(texts, Q, NPC, OBJ, lambda a: ZONES.get(a) or CITIES.get(a) or ZONES.get(PARENT.get(a)) or "",
                                    EXTRA_PRE, NPC_GATE)
    print(f"quest checks for the module: {pre_n} quests, {len(pre_lua):,} bytes")
    read = sorted({os.path.abspath(p) for p in _READ_FILES} | {os.path.abspath(__file__), os.path.join(_HERE, "xp_tracker.lua"),
                                                              os.path.join(_HERE, "plan_pre.py")}, key=role)
    own = [p for p in read if role(p).startswith("generator/")]
    inputs = dict(generator=sha(own, text=True), data=sha([p for p in read if p not in own]), python=sys.version.split()[0],
                  files={role(p): sha([p], text=p in own) for p in read},
                  versions=dict(QuestieDB=toc_version(f"{QDB}/QuestieDB_Forever.toc"), Questie=toc_version(f"{QUESTIE}/Questie_Forever.toc"),
                                RXPGuides=toc_version(f"{RXP_DIR}/RXPGuides.toc")),
                  settings={k: os.environ.get(k, "") for k in ("PYTHONHASHSEED", "BATCH", "OPTIMIZE", "SERVICES", "DROP_FRAC", "DROP_LOW", "HUB_YD",
                                                               "CZG_EXCLUDE", "CZG_ONLY", "CZG_PLAN", "CZG_TRAVEL_SAME", "CZG_TRAVEL_SEA", "CZG_GRIND_EFF",
                                                               "CZG_BEAM", "CZG_GRIND_WEIGHT", "CZG_LOCAL", "CZG_SEED", "CZG_DUNGEON_GUIDES")})
    conts = list(dict.fromkeys(PI[t]["continent"] for t in emit_order))
    head = ('-- Zero Dollar XP zone guides for RXPGuides (Alliance), WoW Forever: ' + " and ".join(conts) + '.\n-- Free and open source (GPLv3). Quest data from QuestieDB (GPLv3); made for the RXPGuides addon by RestedXP.\n-- Independent project, not made or endorsed by RestedXP or the Questie team.\n'
            + f'-- Built from generator {inputs["generator"]} and data {inputs["data"]} (see report.json).\n'
            + RESET + FRAME_FIX +
            '\nlocal faction = UnitFactionGroup("player")\nif faction ~= "Alliance" then return end\nif not (RXPGuides and RXPGuides.RegisterGuide) then return end\n\n'
            "local PLAN_GUIDES = {\n" + "\n".join(plan_g) + "\n}\nlocal PLAN_QUESTS = {\n" + "\n".join(plan_q) + "\n}\n"
            "local PLAN_STEPS = {\n" + "\n".join(plan_s) + "\n}\n"
            "local PLAN_EXTRA = {\n" + "\n".join(plan_x) + "\n}\n"
            "local PLAN_EXTRA_GUIDES = {\n" + "\n".join(plan_xg) + "\n}\n"
            "local XP_TO_NEXT = {" + ", ".join(str(x) for x in XP_TO_NEXT[1:]) + "}\n"
            "-- The plan, for the addon's other files: guides (t title, a arrival level, q quest XP, k kill XP, n quests),\n"
            "-- quests (x planned XP, l plan level at hand-in, q quest level, b base XP, ql level the XP is scaled from, g guide),\n"
            "-- steps keyed \"quest:objective\" (l plan level, m mob level, lo-hi database mob levels, k kills, x counted kill XP, d kill XP paid).\n"
            "-- The numbers above are for a character of any race and class (in a starting zone: any class of the races that start\n"
            "-- there). Race and class quests are extra: extra[questId] = {g guide, x hand-in XP and k kill XP at the plan level,\n"
            "-- w the step filter, for addon.applies}; extraByGuide[guide][\"Race:CLASS\"] = their sum for that character\n"
            "-- (race = select(2, UnitRace(\"player\")), class = select(2, UnitClass(\"player\"))); extra also b, ql, l as in quests.\n"
            "-- guides[i].h = the guide's hours, c = \"chain\", \"start\" or \"side\" (a guide off the chain), w = on a starting zone, the\n"
            "-- races it is planned for (an addon filter); grind = {sec seconds per grind kill, eff share of the model's kill rate,\n"
            "-- yps running speed in yards a second, mount the level from which the plan rides, at myps yards a second}.\n"
            "do\n    local _, addon = ...\n    if type(addon) == \"table\" then\n"
            "        addon.czgPlan = {guides = PLAN_GUIDES, quests = PLAN_QUESTS, steps = PLAN_STEPS, xpToNext = XP_TO_NEXT, extra = PLAN_EXTRA, extraByGuide = PLAN_EXTRA_GUIDES, "
            f"grind = {{sec = {KILL_SEC + GRIND_WALK}, eff = {GRIND_EFF}, yps = {RUN_YPS}, mount = {MOUNT_LEVEL}, myps = {round(RUN_YPS * MOUNT_FACTOR, 2)}}}}}\n    end\nend\n\n"
            + pre_lua + "\n"
            "-- Item icons are looked up from the game client when the guides load.\n"
            "local function WithIcons(text)\n"
            "    return (text:gsub(\"{icon:(%d+)}\", function(id)\n"
            "        id = tonumber(id)\n"
            "        local icon = (C_Item and C_Item.GetItemIconByID and C_Item.GetItemIconByID(id)) or (GetItemIcon and GetItemIcon(id))\n"
            "        return icon and (\"|T\" .. icon .. \":0|t\") or \"\"\n"
            "    end))\nend\n\n" + tracker + "\n")
    open(f"{OUT}/CustomZoneGuides.lua", "w", encoding="utf-8", newline="\r\n").write(head + "\n".join(texts))
    with open(f"{OUT}/quests.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Guide", "Quest ID", "Quest", "Quest level", "Required level", "Your level at accept", "Your level at turn-in",
                    "Base XP", "XP you get", "Guide XP so far (quests + kills)", "Level after", "% into level"])
        w.writerows(rows)
    # the run of the planned character, and the plan itself (flowsim.py prints it; CZG_PLAN reads it back)
    x_end = PI[order[-1]]["x_out"] if order else x_ref
    run = dict(start_zone=ref, start_level=lvl_text(x_ref), guides=len(order), guide_hours=round(t_guides / 3600, 2),
               gap_grind_hours=round(t_grind / 3600, 2), gap_grind_xp=sum(PI[t]["gap"] for t in order), travel_hours=round(t_travel / 3600, 2),
               end_level=lvl_text(x_end), xp_short_of_60=max(0, XP_60 - x_end), grind_hours_to_60_after=round(grind_secs(x_end, XP_60) / 3600, 2),
               total_hours=round((t_guides + t_grind + t_travel + grind_secs(x_end, XP_60)) / 3600, 2),
               pure_grind_hours=round(grind_secs(x_ref, XP_60) / 3600, 2),
               longest_grind_hours=round(max([PI[t]["grind_secs"] for t in order] + [grind_secs(x_end, XP_60)]) / 3600, 2),
               longest_grind_before=max([(PI[t]["grind_secs"], PI[t]["title"]) for t in order] + [(grind_secs(x_end, XP_60), "level 60")])[1] if order else None)
    # grinding with no quest in it: the largest gap of the plan, and the longest block left once gaps are cut into grind stops
    # (every grind written in the guides: each stop wherever it stands, the builder's own level breaks, and a gap or the
    # grind to 60 only where no stops were written for it)
    _gaps, _blocks, _nstops = [], [], 0
    for t in order:
        P_ = BUILT[t[0]][0]["parts"][t[1]] if t[0] in BUILT else {}
        if PI[t]["gap"]:
            _gaps.append(PI[t]["grind_secs"] / 60)
            if not PI[t].get("stops_n"): _blocks.append((PI[t]["grind_secs"] / 60, f"gap before {PI[t]['title']}"))
        for s_ in P_.get("steps", []):
            if s_["kind"] != "G": continue
            _nstops += 1 if s_.get("catch") else 0
            _blocks.append((s_["kills"] * (KILL_SEC + GRIND_WALK) / 60, ("grind stop in " if s_.get("catch") else "level break in ") + PI[t]["title"]))
    if order and x_end < XP_60:
        _gaps.append(grind_secs(x_end, XP_60) / 60)
        P_ = BUILT[order[-1][0]][0]["parts"][order[-1][1]] if order[-1][0] in BUILT else {}
        if not (P_.get("catch60") or P_.get("to60")): _blocks.append((grind_secs(x_end, XP_60) / 60, "after the last guide"))
    _blocks.sort(key=lambda b_: -b_[0])
    run.update(largest_gap_min=round(max(_gaps or [0])), largest_grind_block_min=round(_blocks[0][0]) if _blocks else 0,
               largest_grind_blocks=[[round(m_), w_] for m_, w_ in _blocks[:3]], grind_stops=_nstops)
    model = dict(travel_same_min=TRAVEL_SAME_MIN, travel_sea_min=TRAVEL_SEA_MIN, travel="travel.json" if TRAVEL else "flat", grind_weight=GRIND_WEIGHT,
                 beams=BEAMS, local_rounds=LOCAL_ROUNDS, grind_eff=GRIND_EFF, kill_sec=KILL_SEC, grind_walk=GRIND_WALK,
                 min_gain_minutes=CHAIN_MIN_GAIN_MIN, named_two_visits=sorted(TWO_VISITS), one_visit=sorted(ONE_VISIT))
    json.dump(dict(model=model, inputs=inputs, start=dict(zone=ref, x=x_ref, continent=cont_ref), starters=sorted(STARTERS),
                   order=[list(t) for t in order], run=run, splits=SPLITS, claims={str(q): o for q, o in CLAIMS.items()},
                   zones={n: dict(req=list(REQ[n]), excluded=sorted(BUILT[n][0]["excluded"]), dropped=BUILT[n][0]["dropped"],
                                  extra_excluded=sorted(EXTRA_EXCL.get(n, ())), tail=TAIL.get(n, [])) for n in names} if not (PLAN_IN and _only) else PLAN_IN["zones"],
                   guides=[PI[t] for t in emit_order] if not (PLAN_IN and _only) else PLAN_IN["guides"]),
              open(f"{OUT}/chain.json", "w", encoding="utf-8", newline="\n"), indent=1)
    json.dump(dict(report=report, inputs=inputs, run=run, model=model, splits=SPLITS,
                   travel={n: round(BUILT[n][0]["travel"]) for n in names},
                   greedy_travel={n: round(BUILT[n][0]["greedy_travel"]) for n in names},
                   done={n: sum(len(P["home"]) for P in BUILT[n][0]["parts"]) for n in names}, dungeon_parts=DPARTS,
                   group_plan=dict(GROUP_PLAN, solo_total_hours=run["total_hours"],
                                   total_hours=round(run["total_hours"] - GROUP_PLAN.get("hours_saved", 0), 2)) if GROUP_PLAN else {},
                   class_steps=CLASS_SUMMARY), open(f"{OUT}/report.json", "w", encoding="utf-8", newline="\n"), indent=1)
    for r in report:
        if r["status"] == "ok":
            say(f"{r['title']:<52} q{r['qlo']}-{r['qhi']} quests {r['quests']:>3} qXP {r['xp']:>7,} kXP {r['kill_xp']:>7,} grind {r['grind_xp']:>6,} "
                f"L{r['arrive']}->{r['end']}+{r['pct']}% problems {len(r['problems'])} {r['problems'][:2] if r['problems'] else ''}")
        else: say(f"{r['zone']:<52} no guide")
    say("\nThe planned character (" + (f"after {ref}" if ref else "test build") + f", level {lvl_text(x_ref)}):")
    for t in order:
        r = PI[t]
        say(f"  {r['title']:<52} {r['continent'][:4]} in {lvl_text(r['x_before']):<9} gap {r['gap']:>7,} XP {r['grind_secs'] / 3600:4.1f} h | "
            f"travel {r['travel_secs'] / 60:4.1f} min | guide {r['xp']:>7,} XP {r['secs'] / 3600:4.1f} h | out {lvl_text(r['x_out'])}")
    say(f"  total {run['total_hours']} h: guides {run['guide_hours']}, gaps {run['gap_grind_hours']} ({run['gap_grind_xp']:,} XP), travel {run['travel_hours']}, "
        f"to 60 after the last guide {run['grind_hours_to_60_after']} ({run['xp_short_of_60']:,} XP). Grinding everything: {run['pure_grind_hours']} h. "
        f"Longest pure grind: {run['longest_grind_hours']} h (before {run['longest_grind_before']}).")
    say(f"  largest single gap {run['largest_gap_min']} min; with {run['grind_stops']} grind stops at quest mobs, the longest grinding with no quest "
        f"in it is {run['largest_grind_block_min']} min" + (" (" + "; ".join(f"{m_} min, {w_}" for m_, w_ in run.get("largest_grind_blocks", [])) + ")" if run.get("largest_grind_blocks") else "") + ".")
    for t in SIDE: say(f"  outside the chain: {PI[t]['title']}")
    _cache_summary()
