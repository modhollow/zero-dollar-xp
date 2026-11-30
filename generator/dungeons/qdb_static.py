"""Read QuestieDB's Forever data from a source checkout WITHOUT running any of its code.

The checkout's .lua files are treated as text: a small tokenizer and expression reader in this file
pulls out table literals (base data, enum tables, the tables returned by each Static Correction
provider) and folds them together following the rules written in the checkout's own
src/corrections/registry.lua and tablePatch.lua. Then the requiredRaces Derived Pass is repeated.

Output: quest.json, npc.json, object.json, item.json, keyed by id then by field number (as strings),
the same layout decode.py produces from the baked TOC, plus keys.json and enums.json.

usage: qdb_static.py <questiedb_checkout> <out_dir>
"""
import sys, os, re, json, copy, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from luatext import tokenize, Reader, Scope, Undef, Func, seq, totable

ROOT, OUT = sys.argv[1], sys.argv[2]

def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as f: return f.read()

# ------------------------------------------------------------------ schema, enums
t0 = time.time()
META = {}
for name, f in (("Quest", "questMeta"), ("Npc", "npcMeta"), ("Object", "objectMeta"), ("Item", "itemMeta")):
    sc = Scope()
    r = Reader(tokenize(read("src/meta/%s.lua" % f)), sc, varargs=("QuestieDB", None))
    r.chunk()
    META[name] = sc["meta"]
    assert META[name]["entity"] == name

ENUM = {}
ADDON = {"Enum": ENUM}
for f in ("items", "quests", "npcs", "professions", "factions", "zones", "phases", "icons", "waypoints", "expansions"):
    sc = Scope()
    r = Reader(tokenize(read("src/corrections/enum/%s.lua" % f)), sc, varargs=("QuestieDB", ADDON))
    r.chunk()
    bad = {u for u in r.undef}
    if bad: print("  enum %s: unresolved %s" % (f, sorted(bad)[:6]))
FOREVER = ENUM["byExpansion"]["Forever"]
print("enums: %d tables; Forever raceKeys %s" % (len(ENUM), {k: v for k, v in FOREVER["raceKeys"].items() if k.startswith("ALL")}))

def pick(name):
    """Same rule as compat.lua: shared constant first (except classKeys/npcFlags), then the flavor's table, then its 'rules' fallback."""
    if name not in ("classKeys", "npcFlags") and name in ENUM: return ENUM[name]
    if name in FOREVER: return FOREVER[name]
    cfg_rules = "Classic"            # config.lua: Forever follows Classic rules
    return ENUM["byExpansion"][cfg_rules][name]

def keys_with_ops(meta):
    k = {}
    for name, ix in meta["keys"].items():
        k[name] = ix; k[name + "_add"] = ix + 1000; k[name + "_remove"] = ix - 1000
    return k
HINTS = {h: {} for h in ("killCreditObjectiveFirst", "objectObjectiveFirst", "itemObjectiveFirst", "eventObjectiveFirst", "spellObjectiveFirst")}
MODULES = {
    "QuestieDB": dict(questKeys=keys_with_ops(META["Quest"]), npcKeys=keys_with_ops(META["Npc"]),
                      itemKeys=keys_with_ops(META["Item"]), objectKeys=keys_with_ops(META["Object"]),
                      **{n: pick(n) for n in ("raceKeys", "classKeys", "sortKeys", "specialFlags", "factionIDs", "questFlags",
                                              "npcFlags", "npcRanks", "itemClasses", "waypointPresets")}),
    "ZoneDB": {"zoneIDs": pick("zoneIDs")},
    "QuestieProfessions": {n: pick(n) for n in ("professionKeys", "specializationKeys", "rankNames")},
    "QuestieCorrections": HINTS,
    "Phasing": {"phases": pick("phases")},
    "l10n": (lambda text, *a: text),
}
def import_module(_self, name, *a):
    if name not in MODULES: MODULES[name] = {}
    return MODULES[name]
LOADER = {"ImportModule": import_module, "CreateModule": import_module}
GLOBALS = Scope()
GLOBALS["QuestieLoader"] = LOADER
GLOBALS["Questie"] = dict(ENUM["iconTypes"])
GLOBALS["l10n"] = MODULES["l10n"]

# ------------------------------------------------------------------ base data
ENT = {}
DATAFILES = {"Quest": ("foreverQuestDB.lua", "questData", "questKeys"), "Npc": ("foreverNpcDB.lua", "npcData", "npcKeys"),
             "Object": ("foreverObjectDB.lua", "objectData", "objectKeys"), "Item": ("foreverItemDB.lua", "itemData", "itemKeys")}
for name, (fn, datafield, keysfield) in DATAFILES.items():
    qdb = {}
    sc = Scope(GLOBALS)
    sc["QuestieLoader"] = {"ImportModule": (lambda _s, n, *a: qdb), "CreateModule": (lambda _s, n, *a: qdb)}
    r = Reader(tokenize(read("data/Forever/" + fn)), sc)
    r.chunk()
    keys = qdb[keysfield]
    for k, ix in keys.items():
        assert META[name]["keys"].get(k) == ix, "key mismatch %s.%s" % (name, k)
    payload = qdb[datafield]
    r2 = Reader(tokenize(payload), Scope())
    ents = r2.chunk()
    assert isinstance(ents, dict)
    ENT[name] = ents
    print("base %-6s %6d rows (%.1fs)" % (name, len(ents), time.time() - t0))

# ------------------------------------------------------------------ corrections
GROUPED = {"questgivers", "objectives", "spawnlist", "waypointlist"}
ATOMIC = {"pair", "trigger"}
def deq(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(deq(a[k], b[k]) for k in a)
    return a == b
def holds(lst, v): return any(deq(x, v) for x in lst)

def resolve(fields, meta, row, no_overwrites, where):
    ops = None
    for key in fields:
        if isinstance(key, (int, float)) and (key <= 0 or key >= 1000):
            op = "add" if key >= 1000 else "remove"
            field = int(key - 1000 if key >= 1000 else key + 1000)
            ops = ops or {}
            ops.setdefault(field, {})[op] = fields[key]
    if not ops: return fields
    out = {k: v for k, v in fields.items() if not (isinstance(k, (int, float)) and (k <= 0 or k >= 1000))}
    for field, operands in ops.items():
        shape = meta["structures"].get(field)
        added, removed = operands.get("add") or {}, operands.get("remove") or {}
        if not added and not removed: continue
        existing = row.get(field) if row else None
        if no_overwrites and row and row.get(field) is not None: continue
        result = copy.deepcopy(existing) if isinstance(existing, dict) else {}
        grouped = shape in GROUPED
        targets = result if grouped else {1: result}
        adds = added if grouped else {1: added}
        removes = removed if grouped else {1: removed}
        for group in set(adds) | set(removes):
            cur, add, rem = targets.get(group) or {}, adds.get(group) or {}, removes.get(group) or {}
            if shape in ATOMIC or (shape == "objectives" and group == 4):
                if rem and deq(cur, rem): cur = {}
                if add: cur = copy.deepcopy(add)
            else:
                remv = seq(rem)
                kept = [x for x in seq(cur) if not holds(remv, x)]
                for x in seq(add):
                    if not holds(kept, x): kept.append(copy.deepcopy(x))
                cur = totable(kept)
            if cur: targets[group] = cur
            else: targets.pop(group, None)
        out[field] = targets if grouped else (targets.get(1) or {})
    return out

def merge_into(entities, corrections, meta, no_new=False, allow_named=False, no_overwrites=False, where=""):
    applied = created = 0
    for id_, fields in corrections.items():
        if not isinstance(fields, dict): continue
        row = entities.get(id_)
        resolved = resolve(fields, meta, row, no_overwrites, where)
        replacement_only = resolved is fields
        fields = resolved
        may_create = (not no_new) or (allow_named and fields.get(1) is not None)
        if row is None and may_create and (replacement_only or fields):
            row = {}; entities[id_] = row; created += 1
        if row is not None:
            for fi, value in fields.items():
                if isinstance(fi, (int, float)):
                    if no_overwrites:
                        if row.get(fi) is None: row[fi] = value; applied += 1
                    else:
                        row[fi] = value; applied += 1
    return applied, created

# Order and options exactly as config.ownedCorrections lists them for Forever.
PROVIDERS = [
    ("Forever/legacy/classicQuestFixes.lua", "QuestieQuestFixes.Load", "Quest", dict(inherited=True)),
    ("Forever/legacy/classicNPCFixes.lua", "QuestieNPCFixes.Load", "Npc", dict(inherited=True)),
    ("Forever/legacy/classicItemFixes.lua", "QuestieItemFixes.Load", "Item", dict(inherited=True)),
    ("Forever/legacy/classicObjectFixes.lua", "QuestieObjectFixes.Load", "Object", dict(inherited=True)),
    ("Forever/legacy/classicQuestReputationFixes.lua", "QuestieClassicQuestReputationFixes.Load", "Quest", {}),
    ("Forever/legacy/itemStartFixes.lua", "QuestieItemStartFixes.LoadAutomaticQuestStarts", "Item", dict(no_new=True, no_overwrites=True)),
    ("Forever/generated/foreverBaseNpc.lua", "ForeverBaseNpc.Load", "Npc", {}),
    ("Forever/generated/foreverBaseObject.lua", "ForeverBaseObject.Load", "Object", {}),
    ("Forever/generated/foreverBaseQuest.lua", "ForeverBaseQuest.Load", "Quest", {}),
    ("Forever/generated/foreverBaseItem.lua", "ForeverBaseItem.Load", "Item", {}),
    ("Forever/traces/foreverQuestTraces.lua", "ForeverQuestTraces.Load", "Quest", {}),
    ("Forever/traces/foreverNpcTraces.lua", "ForeverNpcTraces.Load", "Npc", {}),
    ("Forever/traces/foreverItemTraces.lua", "ForeverItemTraces.Load", "Item", {}),
    ("Forever/traces/foreverObjectTraces.lua", "ForeverObjectTraces.Load", "Object", {}),
    ("Forever/traces/foreverQuestRelationTraces.lua", "ForeverQuestRelationTraces.Load", "Quest", {}),
    ("Forever/foreverQuestFixes.lua", "ForeverQuestFixes.Load", "Quest", {}),
    ("Forever/foreverNPCFixes.lua", "ForeverNpcFixes.Load", "Npc", {}),
    ("Forever/foreverItemFixes.lua", "ForeverItemFixes.Load", "Item", {}),
    ("Forever/foreverObjectFixes.lua", "ForeverObjectFixes.Load", "Object", {}),
]
# check the list against the checkout's own config so a changed checkout is noticed
cfg = read("src/config.lua")
cfg_files = re.findall(r"owned = 'Forever', file = '([^']+)'", cfg)
assert cfg_files == [p[0] for p in PROVIDERS], "config.ownedCorrections changed: %s" % cfg_files

problems = []
for path, fname, dtype, opt in PROVIDERS:
    sc = Scope(GLOBALS)
    toks = tokenize(read("src/corrections/" + path))
    r = Reader(toks, sc)
    r.chunk()
    f = sc.get("__functions__", {}).get(fname)
    assert f, "provider %s not found in %s" % (fname, path)
    body = Reader(toks, Scope(f.scope))
    body.i = f.start
    table = body.chunk(stop_at_end=True)
    und = sorted(u for u in (r.undef | body.undef) if u not in ("UnitFactionGroup", "UnitClassBase", "Questie"))
    if und: problems.append((path, und[:8]))
    if not isinstance(table, dict):
        problems.append((path, "provider returned no table")); continue
    a, c = merge_into(ENT[dtype], table, META[dtype], no_new=opt.get("no_new") or opt.get("inherited", False),
                      allow_named=opt.get("inherited", False), no_overwrites=opt.get("no_overwrites", False), where=path)
    print("  %-52s %6d ids, %7d fields applied, %5d rows created (%.1fs)" % (path, len(table), a, c, time.time() - t0))
for p in problems: print("  PROBLEM", p)

# ------------------------------------------------------------------ requiredRaces Derived Pass (src/derived/requiredRaces.lua)
rk = FOREVER["raceKeys"]
qk, nk = META["Quest"]["keys"], META["Npc"]["keys"]
derived = 0
for q in ENT["Quest"].values():
    if not q.get(qk["requiredRaces"]):
        ca = ch = False
        starts = q.get(qk["startedBy"])
        if starts and starts.get(1):
            for nid in starts[1].values():
                npc = ENT["Npc"].get(nid)
                fr = npc.get(nk["friendlyToFaction"]) if npc else None
                if fr == "H": ch = True
                elif fr == "A": ca = True
                elif fr == "AH": ca = ch = True
            if ca != ch:
                q[qk["requiredRaces"]] = rk["ALL_ALLIANCE"] if ca else rk["ALL_HORDE"]; derived += 1
print("requiredRaces derived for %d quests" % derived)

# ------------------------------------------------------------------ JSON output
def plist(v):
    """Positional Lua table -> list (holes become null). Non-positional -> dict with string keys."""
    if not isinstance(v, dict): return undef_guard(v)
    if not v: return []
    ks = list(v.keys())
    if all(isinstance(k, int) and k >= 1 for k in ks):
        return [plist(v.get(i)) for i in range(1, max(ks) + 1)]
    return {str(k): plist(x) for k, x in v.items()}
def spawns(v):
    if not isinstance(v, dict): return undef_guard(v)
    return {str(k): plist(x) for k, x in v.items()}
UNDEF_OUT = []
def undef_guard(v):
    if isinstance(v, (Undef, Func)) or callable(v):
        UNDEF_OUT.append(repr(v)); return None
    return v
def conv(shape, v):
    if shape in ("spawnlist", "waypointlist"): return spawns(v)
    if shape == "trigger" and isinstance(v, dict): return [undef_guard(v.get(1)), spawns(v.get(2)) if v.get(2) else None]
    if shape == "extraobjectives" and isinstance(v, dict):
        out = []
        for i in range(1, max([k for k in v if isinstance(k, int)] or [0]) + 1):
            e = v.get(i)
            if not isinstance(e, dict): out.append(None); continue
            out.append([spawns(e.get(1)) if e.get(1) else None, undef_guard(e.get(2)), undef_guard(e.get(3)), undef_guard(e.get(4)),
                        plist(e.get(5)) if e.get(5) else None])
        return out
    return plist(v)

os.makedirs(OUT, exist_ok=True)
for name in ("Quest", "Npc", "Object", "Item"):
    meta = META[name]
    out = {}
    for id_, row in ENT[name].items():
        rec = {}
        for fi, v in row.items():
            if not isinstance(fi, int): continue
            if isinstance(v, dict) and not v and meta.get("emptyIsNil", {}).get(fi): continue
            if isinstance(v, dict) and not v: continue
            rec[str(fi)] = conv(meta["structures"].get(fi), v)
        out[str(id_)] = rec
    json.dump(out, open("%s/%s.json" % (OUT, name.lower()), "w", encoding="utf-8", newline="\n"), separators=(",", ":"))
    print("wrote %-6s %6d rows" % (name, len(out)))
json.dump({n: {str(i): nm for i, nm in META[n]["names"].items()} for n in META}, open(OUT + "/keys.json", "w", encoding="utf-8", newline="\n"), indent=1)
json.dump({"zoneIDs": pick("zoneIDs"), "sortKeys": pick("sortKeys"), "raceKeys": rk, "classKeys": pick("classKeys"),
           "factionIDs": pick("factionIDs"), "professionKeys": pick("professionKeys"), "questFlags": pick("questFlags"),
           "specialFlags": pick("specialFlags"), "npcFlags": pick("npcFlags"), "npcRanks": pick("npcRanks"),
           "hints": {k: sorted(v) for k, v in HINTS.items()}}, open(OUT + "/enums.json", "w", encoding="utf-8", newline="\n"), indent=1)
print("undefined values dropped from output: %d %s" % (len(UNDEF_OUT), UNDEF_OUT[:5]))
print("done in %.1fs" % (time.time() - t0))
