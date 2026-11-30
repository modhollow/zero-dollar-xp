"""What the game checks before it offers each quest of a guide file, for the addon module (AdaptiveQuests.lua).

The module tells a player who skipped a step which quest a later pickup needs, where to get it and whether going back
for it pays. It reads these fields from the table this file writes into the guide file (Questie's database is its
fallback when the table is missing):
  p   pre-quests, one of them is enough (preQuestSingle)     g   pre-quests, all of them (preQuestGroup, plus the
  pa  a quest that must be in the log (parentQuest)              generator's own lead-ins: extra_pre, npc_gate)
  l   required level                                         x   quests of which only one can be done (exclusiveTo)
  b   the quest this breadcrumb leads to                     gd  the guide of this file that hands the quest in, on a
  w   where a quest no guide of this file covers starts          pre-quest that a guide needs from another guide
      ("giver|zone|x,y|level", on that quest's own entry)
Both generators call block(); the zone guide generator and the dungeon guide generator read the same decoded data.
"""
import json
import re

_NAME = re.compile(r"^#name (.+?)\s*$", re.M)
_ELEMENT = re.compile(r"^\s*\.(accept|turnin|complete)\s+(-?\d+)", re.M)


def _starts(q):
    """Quest field 2 (startedBy) as [npcs, objects, items]."""
    s = q.get("2")
    if isinstance(s, dict): return [s.get("1") or [], s.get("2") or [], s.get("3") or []]
    s = list(s or []) + [[], [], []]
    return [x or [] for x in s[:3]]


def _givers(q):
    """NPC ids that start or finish the quest (for the npc_gate lead-ins)."""
    ends = q.get("3")
    if isinstance(ends, dict): ends = ends.get("1") or []
    elif isinstance(ends, list): ends = (ends[0] if ends else None) or []
    else: ends = []
    return list(_starts(q)[0]) + list(ends)


def _lua_list(v): return "{" + ", ".join(str(x) for x in v) + "}"


def _where(q, NPC, OBJ, zone_name):
    """'giver|zone|x,y|level' for the first giver with a spawn on record, else None."""
    npcs, objs, _ = _starts(q)
    for table, ids, spawns_key in ((NPC, npcs, "7"), (OBJ, objs, "4")):
        for gid in ids:
            g = table.get(gid) or {}
            sp = g.get(spawns_key) or {}
            for area, pts in (sorted(sp.items(), key=lambda kv: int(kv[0])) if isinstance(sp, dict) else []):
                if pts and isinstance(pts[0], list) and len(pts[0]) >= 2:
                    name = str(g.get("1") or "").replace("|", "").replace('"', "'").replace("\\", "")
                    if not name: continue
                    return f"{name}|{zone_name(int(area)) or ''}|{pts[0][0]:.1f},{pts[0][1]:.1f}|{q.get('4') or ''}"
    return None


def table(texts, Q, NPC, OBJ, zone_name, extra_pre=None, npc_gate=None):
    """-> {quest id: {field: value}} for every quest the guides in `texts` accept, and the pre-quests they name."""
    extra_pre, npc_gate = extra_pre or {}, npc_gate or {}
    guides = []                                              # [(title, accepted ids, handled ids, handed-in ids)]
    for t in texts:
        m = _NAME.search(t)
        acc, hnd, tin = set(), set(), set()
        for tag, qid in _ELEMENT.findall(t):
            qid = abs(int(qid))
            hnd.add(qid)
            if tag == "accept": acc.add(qid)
            elif tag == "turnin": tin.add(qid)
        guides.append((m.group(1) if m else "", acc, hnd, tin))
    accepted = set().union(*(g[1] for g in guides)) if guides else set()
    handled = set().union(*(g[2] for g in guides)) if guides else set()
    rows, needed_from = {}, {}                               # pre-quest -> guides whose pickups need it
    for title, acc, hnd, _ in guides:
        for qid in sorted(acc):
            q = Q.get(qid) or {}
            single = [int(p) for p in (q.get("13") or [])]
            group = [abs(int(p)) for p in (q.get("12") or [])]
            extra = list(extra_pre.get(qid, [])) + [npc_gate[n] for n in _givers(q) if n in npc_gate]
            group = list(dict.fromkeys(group + [int(p) for p in extra if int(p) != qid and int(p) not in single]))
            parent = int(q["25"]) if q.get("25") else None
            r = rows.setdefault(qid, {})
            if single: r["p"] = single
            if group: r["g"] = group
            if parent: r["pa"] = parent
            if q.get("4"): r["l"] = int(q["4"])
            if q.get("16"): r["x"] = [int(x) for x in q["16"]]
            if q.get("27"): r["b"] = int(q["27"])
            for p in single + group + ([parent] if parent else []):
                if p not in hnd: needed_from.setdefault(p, set()).add(title)
    for p, needers in sorted(needed_from.items()):
        if p in handled:
            # the guide that hands it in (else the one that takes it), for "it is in <guide>"
            gd = next((g[0] for g in guides if p in g[3]), None) or next((g[0] for g in guides if p in g[2]), None)
            if gd and gd not in needers: rows.setdefault(p, {})["gd"] = gd
        else:
            w = _where(Q.get(p) or {}, NPC, OBJ, zone_name)
            if w: rows.setdefault(p, {})["w"] = w
    return {k: v for k, v in rows.items() if v}


def block(texts, Q, NPC, OBJ, zone_name, extra_pre=None, npc_gate=None):
    """The Lua text that registers table(...) with the module: a do ... end block (no new main-chunk local)."""
    rows = table(texts, Q, NPC, OBJ, zone_name, extra_pre, npc_gate)
    lines = []
    for qid in sorted(rows):
        r = rows[qid]
        parts = []
        for k in ("p", "g", "pa", "l", "x", "b", "gd", "w"):
            if k in r:
                v = r[k]
                parts.append(f"{k} = " + (_lua_list(v) if isinstance(v, list) else json.dumps(v) if isinstance(v, str) else str(v)))
        lines.append(f"    [{qid}] = {{{', '.join(parts)}}},")
    return ("-- What the game checks before it offers each quest of these guides, from the quest data they were planned with\n"
            "-- (read by AdaptiveQuests.lua): p pre-quests (one is enough), g pre-quests (all), pa a quest that must be in the\n"
            "-- log, l required level, x quests only one of which can be done, b the quest a breadcrumb leads to, gd the guide\n"
            "-- that hands the quest in, w where a quest no guide here covers starts (giver|zone|x,y|level).\n"
            "do\n    local _, addon = ...\n    local PLAN_PRE = {\n" + "\n".join(lines) + "\n    }\n"
            "    local A = type(addon) == \"table\" and addon.adaptive\n"
            "    if type(A) == \"table\" and type(A.RegisterQuestInfo) == \"function\" then A.RegisterQuestInfo(PLAN_PRE) end\n"
            "end\n"), len(rows)
