"""Independent check of CustomDungeonGuides.lua. Reads only the finished file and the database, not the generator's plan.

usage: verify_dungeons.py <CustomDungeonGuides.lua> <data_dir> <questiedb_checkout> <questie_checkout> <rxpguides_checkout>

1. Parser rules: the same line rules as the addon's GuideLoader (comment stripping, `<<` filters, #tags, .commands
   that exist in functions.lua with arguments of the right shape, >> and + lines), labels, and that no step can
   finish by itself. The whole file is also compiled (not run) as Lua 5.1 when a Lua library is available.
2. Strict replay: a character who does exactly what each step lists, in order. Every pickup must be offered at
   that moment (prerequisites handed in, parent held, no exclusive twin taken, not a lead-in after its target),
   every objective and hand-in must be for a quest in the log, every pickup must be handed in by the end. Guides
   linked by '#next' (a dungeon's runs) are replayed as one, in that order, with the quest log carried along.
3. Database re-check: every pickup stands at one of the quest's starters, every hand-in at one of its finishers,
   pins are real spawn points, every quest is one an Alliance character of any class can take.
   Steps may carry the addon's race/class filter ("step << Paladin"): the replay runs once for every
   Alliance race x class combination (dq_who.VALID, no Gnome Shaman) over the steps that character sees, and a quest
   limited by race or class must only appear on steps filtered to characters who can take it.
4. Loading and NPC verdicts: every guide has '#forever' in its header (the addon loads no other guide on the Forever
   client), and every talk step at an NPC whose NPC verdict says it needs a standing or a condition (or that has no
   verdict) prints the verdict's line and is a side step; where sources disagree on the standing it says so.
5. Content: no pickup of a quest that needs level 60 (it pays no XP); no quest picked up and handed in on one step
   while its text says there is work to do and the database has no objectives; no "Speak with" an elite or boss that
   gives and takes no quest (a fight or an item use, not a talk); no doubled article ("the The"); no "Travel to" the
   zone everyone is already in; no line printed twice in one step where once is meant ("Have in your bags", ".xp").

--require-lua (after the five paths): a missing Lua library is an error instead of a warning.
"""
import sys, os, re, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dq_data import Data, clean, pos
from dq_model import Model, DUNGEONS
from dq_verdicts import Verdicts
from dq_who import Who, VALID, RACE_NAMES, CLASS_NAMES

LUA, DATA, QDB, QUESTIE, RXP = sys.argv[1:6]
REQUIRE_LUA = "--require-lua" in sys.argv[6:]
D = Data(DATA, QDB, QUESTIE)
M = Model(D)
V = Verdicts(D)
W = Who(D, M.prereqs)
def applies(tag, combo):
    """The addon's `applies` for the filters these guides write: alternatives split by '/', every word must match."""
    if not tag: return True
    r, c = RACE_NAMES[combo[0]], CLASS_NAMES[combo[1]].upper()
    return any(all(w == r or w.upper() == c for w in alt.split()) for alt in tag.split("/"))
CHARS = sorted(VALID, key=lambda x: (RACE_NAMES[x[0]], CLASS_NAMES[x[1]]))
src = open(LUA, encoding="utf-8").read()
fn_src = open(os.path.join(RXP, "functions.lua"), encoding="utf-8", errors="replace").read()
FUNCS = set(re.findall(r"^function addon\.functions\.([A-Za-z_]\w*)\(", fn_src, re.M)) | set(re.findall(r'^addon\.functions\["(\w+)"\]\s*=', fn_src, re.M)) | \
        set(re.findall(r"^\s*function addon\.functions\.([A-Za-z_]\w*)\(", fn_src, re.M)) | set(re.findall(r"^addon\.functions\.(\w+)\s*=\s*function", fn_src, re.M))
STEP_TAGS = {"completewith", "label", "sticky", "optional", "requires", "level"}
MAPS = set(D.AREA2MAP.values())
# map id -> the zone name the guides print in "Travel to" lines (the zone's own area first)
MAP2ZONE = {}
for a_, m_ in sorted(D.AREA2MAP.items()):
    if D.zone_of(a_) == a_ or m_ not in MAP2ZONE: MAP2ZONE[m_] = D.area_name(D.zone_of(a_))
# the generator's words for work to do (generate_dungeons.WORK, and "find")
WORK = re.compile(r"\b(slay|kill|collect|rescue|acquire|recover|obtain|defeat|destroy|gather|use the|eavesdrop|fill out|retrieve|capture|free the|escort|plant|learn what|investigate|examine|search the|find)\b", re.I)
errors, warns, counts = [], [], collections.Counter()
def err(g, n, msg): errors.append("%s step %s: %s" % (g, n, msg))

# ---------------------------------------------------------------- Lua compile (not executed)
try:
    from lupa import lua51
    lua = lua51.LuaRuntime(register_eval=False, register_builtins=False)
    ok = lua.eval("function(s) local f, e = loadstring(s, 'CustomDungeonGuides') if f then return true else return e end end")(src)
    if ok is not True: errors.append("Lua compile: %s" % ok)
    else: counts["lua_compiled"] = 1
except ImportError:
    # the Lua 5.1 library is lupa (pip install lupa). python -I does not see a per-user install.
    (errors if REQUIRE_LUA else warns).append("no Lua library (lupa) in this Python: file not compiled")

guides = re.findall(r"RXPGuides\.RegisterGuide\(WithIcons\(\[\[\n(.*?)\n\]\]\)\)", src, re.S)
if src.count("RXPGuides.RegisterGuide(") != len(guides): errors.append("guide blocks: %d registered, %d read" % (src.count("RXPGuides.RegisterGuide("), len(guides)))
names = set()
G = []                    # every guide, parsed: the strict replay follows '#next' chains across them
for text in guides:
    if "--" in text: errors.append("a guide contains '--' (the addon would cut the line there)")
    if "]]" in text or "[[" in text: errors.append("a guide contains a long bracket")
    lines = [l.strip() for l in text.split("\n")]
    head, steps, cur, whos = {}, [], None, []
    for l in lines:
        if not l: continue
        if l == "step" or l.startswith("step << "):
            cur = []; steps.append(cur); whos.append(l[len("step << "):] if l != "step" else ""); continue
        if cur is None:
            m = re.match(r"^#(\S+)\s*(.*)$", l)
            if m: head[m.group(1)] = m.group(2)
            else: errors.append("header line not understood: " + l[:60])
            continue
        cur.append(l)
    g = head.get("name", "?")
    counts["guides"] += 1
    if "name" not in head or "group" not in head: errors.append("guide without #name or #group")
    if "forever" not in head: errors.append("%s: no #forever in the header: the addon never loads it (GuideLoader.lua:661-681)" % head.get("name", "?"))
    if g in names: errors.append("duplicate guide name " + g)
    names.add(g)
    labels, wants = {}, []
    parsed = []
    for n, st in enumerate(steps, 1):
        counts["steps"] += 1
        els, tags, completable = [], {}, 0
        for l in st:
            if "<<" in l: err(g, n, "'<<' in a line (the addon reads it as a class filter): " + l[:60])
            m = re.match(r"^#(\S+)\s*(.*)$", l)
            if m:
                if m.group(1) not in STEP_TAGS: err(g, n, "unknown step tag #" + m.group(1))
                tags[m.group(1)] = m.group(2); continue
            text_ = None
            mm = re.search(r"\s*>>\s*(.*)$", l)
            body = l
            if mm: text_ = mm.group(1); body = l[:mm.start()]
            m = re.match(r"^\.(\S+)\s*(.*)$", body)
            if m:
                cmd, args = m.group(1), [a for a in re.sub(r"\s*,\s*", ",", m.group(2)).split(",") if a != ""]
                counts["commands"] += 1
                if cmd not in FUNCS: err(g, n, "command ." + cmd + " does not exist in the addon"); continue
                def num(i): return i < len(args) and re.fullmatch(r"-?\d+(\.\d+)?", args[i]) is not None
                if cmd == "goto":
                    if not (len(args) in (3, 4, 5) and all(num(i) for i in range(len(args)))): err(g, n, "bad .goto: " + l)
                    elif int(args[0]) not in MAPS: err(g, n, "unknown map in .goto: " + args[0])
                    elif not (0 <= float(args[1]) <= 100 and 0 <= float(args[2]) <= 100): err(g, n, "coordinates out of range: " + l)
                    els.append(("goto", int(args[0]), float(args[1]), float(args[2]), len(args)))
                    # a radius and no 'optional' argument: a place to reach, the step closes on arrival (functions.lua goto)
                    if len(args) == 4 and float(args[3]) > 0: completable += 1
                elif cmd in ("accept", "turnin"):
                    if not (len(args) == 1 and num(0) and text_): err(g, n, "bad ." + cmd + ": " + l)
                    else: els.append((cmd, int(args[0]))); completable += 1
                elif cmd == "complete":
                    if not (len(args) == 2 and num(0) and num(1) and int(args[1]) >= 1): err(g, n, "bad .complete: " + l)
                    elif text_: err(g, n, ".complete with >> text (the addon uses it as a format string): " + l)
                    else: els.append(("complete", int(args[0]), int(args[1]))); completable += 1
                elif cmd == "xp":
                    if not (len(args) == 1 and num(0) and 1 <= int(args[0]) <= 60): err(g, n, "bad .xp: " + l)
                    else: els.append(("xp", int(args[0]))); completable += 1
                elif cmd == "collect":
                    if not (len(args) == 3 and all(num(i) for i in range(3))): err(g, n, "bad .collect: " + l)
                    else: els.append(("collect", int(args[0]), int(args[1]), int(args[2]))); completable += 1
                elif cmd == "use":
                    if not (len(args) == 1 and num(0)): err(g, n, "bad .use: " + l)
                    else: els.append(("use", int(args[0])))
                elif cmd in ("target", "mob"):
                    if len(args) != 1: err(g, n, "." + cmd + " must name exactly one unit: " + l)
                    else: els.append((cmd, args[0]))
                else: err(g, n, "command not expected in these guides: ." + cmd)
            elif body.startswith("+"):
                els.append(("tick", body[1:])); completable += 1
            elif text_ is not None and body == "":
                els.append(("text", text_))
            else: err(g, n, "line not understood: " + l[:80])
        if not completable: err(g, n, "nothing to complete: the addon would pass this step at once")
        if "label" in tags:
            if tags["label"] in labels: err(g, n, "label used twice: " + tags["label"])
            labels[tags["label"]] = n
        if "completewith" in tags: wants.append((n, tags["completewith"]))
        parsed.append((els, tags))
        # a race- or class-limited quest only on steps for characters who can take it
        for e in els:
            if e[0] in ("accept", "turnin", "complete") and e[1] in D.Q:
                can = W.combos(e[1])
                for ch in CHARS:
                    if applies(whos[n - 1], ch) and ch not in can:
                        err(g, n, "%s is on a step shown to %s %s, who cannot take it" % (clean(D.Q[e[1]].get("1")), RACE_NAMES[ch[0]], CLASS_NAMES[ch[1]])); break
    for n, lab in wants:
        if lab == "next": continue
        if lab not in labels: err(g, n, "#completewith points at a missing label " + lab)
        elif labels[lab] <= n: err(g, n, "#completewith label comes before the step")
        else:
            # every character who sees the side step must also see the step that closes it
            for ch in CHARS:
                if applies(whos[n - 1], ch) and not applies(whos[labels[lab] - 1], ch):
                    err(g, n, "#completewith %s: its label step is hidden from %s %s" % (lab, RACE_NAMES[ch[0]], CLASS_NAMES[ch[1]])); break
    G.append(dict(g=g, head=head, steps=steps, whos=whos, parsed=parsed))

# ---------------------------------------------------------------- strict replay, once per race x class
# A dungeon whose runs are guides of their own links them with '#next': the replay follows each chain from its first
# guide, carrying the quest log along, as a player does who plays them in order.
seen_err = set(errors)
def err(g, n, msg, _e=errors):
    m_ = "%s step %s: %s" % (g, n, msg)
    if m_ not in seen_err: seen_err.add(m_); _e.append(m_)
by_name = {R_["g"]: R_ for R_ in G}
nxt = {R_["g"]: (R_["head"].get("next") or "").strip() or None for R_ in G}
for g_, t_ in nxt.items():
    if t_ and t_ not in by_name: err(g_, "header", "#next names no guide of this file: " + t_)
targets = {t_ for t_ in nxt.values() if t_}
chains, reached = [], set()
for R_ in G:
    if R_["g"] in targets: continue
    chain, t_ = [], R_["g"]
    while t_ and t_ in by_name and t_ not in chain: chain.append(t_); t_ = nxt[t_]
    if t_ in chain: err(t_, "header", "#next loops back to a guide already in its chain")
    chains.append(chain); reached |= set(chain)
for R_ in G:
    if R_["g"] not in reached: err(R_["g"], "header", "not reached from the first guide of any '#next' chain")
counts["chains"] = len(chains)
placed = set()
for chain in chains:
  for ci, ch in enumerate(CHARS):
    first = ci == 0
    log, done, worked = set(), set(), collections.defaultdict(int)
    for g in chain:
      parsed, whos = by_name[g]["parsed"], by_name[g]["whos"]
      gate, accepted_at = {}, {}
      for n, (els, tags) in enumerate(parsed, 1):
        if not applies(whos[n - 1], ch): continue
        xp_here = [e[1] for e in els if e[0] == "xp"]
        for e in els:
            if e[0] == "accept":
                q = e[1]; counts["pickups"] += first
                qq = D.Q.get(q)
                if not qq: err(g, n, "pickup of unknown quest %d" % q); continue
                r = M.hard_reject(q, allow_class=True) or (None if ch in W.combos(q) else "not for %s %s" % (RACE_NAMES[ch[0]], CLASS_NAMES[ch[1]]))
                if r: err(g, n, "pickup of a quest that cannot be taken (%s): %s" % (r, clean(qq.get("1"))))
                if q in log or q in done: err(g, n, "picked up twice: " + clean(qq.get("1")))
                a, grp, par = M.prereqs(q)
                if a and not any(x in done for x in a): err(g, n, "%s picked up before any of its prerequisites %s is handed in" % (clean(qq.get("1")), a))
                for x in grp:
                    if x not in done: err(g, n, "%s picked up before prerequisite %d is handed in" % (clean(qq.get("1")), x))
                if par and par not in log: err(g, n, "%s needs its parent quest %d in the log" % (clean(qq.get("1")), par))
                for x in qq.get("16") or []:
                    if x in log or x in done: err(g, n, "%s picked up although its exclusive twin %d was taken" % (clean(qq.get("1")), x))
                t = qq.get("27")
                if t and (t in log or t in done): err(g, n, "lead-in %s picked up after its target quest" % clean(qq.get("1")))
                req = qq.get("4") or 1
                gate[q] = (req, xp_here)
                log.add(q); accepted_at[q] = n
            elif e[0] == "complete":
                q = e[1]; counts["objective_lines"] += first
                if q not in log: err(g, n, "objective for a quest not in the log: %d" % q)
                nobj = len(M.objectives(q)) + (1 if (D.Q.get(q) or {}).get("9") else 0)
                if e[2] > max(nobj, 1): err(g, n, "objective number %d but the quest has %d" % (e[2], nobj))
                worked[q] += 1
            elif e[0] == "tick" and "part of" in e[1]:
                for q in log:
                    if clean(D.Q[q].get("1")) and clean(D.Q[q].get("1")).replace("--", "-") in e[1]: worked[q] += 1
            elif e[0] == "turnin":
                q = e[1]; counts["handins"] += first
                if q not in log: err(g, n, "hand-in of a quest not in the log: %d" % q); continue
                nobj = len(M.objectives(q)) + (1 if (D.Q.get(q) or {}).get("9") else 0)
                if nobj and not worked[q]:
                    err(g, n, "%s handed in with no objective step before it" % clean(D.Q[q].get("1")))
                log.discard(q); done.add(q)
        if (g, n) in placed: continue
        placed.add((g, n))
        # database re-check of this step's place
        gotos = [e for e in els if e[0] == "goto"]
        tgt = [e[1] for e in els if e[0] == "target"]
        for e in els:
            # in-run side steps have no place to check; open-world side steps (the NPC verdicts') do
            if e[0] not in ("accept", "turnin") or not gotos or re.search(r"_run\d+$", tags.get("completewith", "")): continue
            q = e[1]; qq = D.Q.get(q) or {}
            field = "2" if e[0] == "accept" else "3"
            ids_n = [x for x in (pos(qq.get(field), 0) or [])]
            ids_o = [x for x in (pos(qq.get(field), 1) or [])]
            ids_i = [x for x in (pos(qq.get(field), 2) or [])] if e[0] == "accept" else []
            m_, x_, y_ = gotos[0][1], gotos[0][2], gotos[0][3]
            hit = False
            for nid in ids_n:
                for a_, pts in ((D.N.get(nid) or {}).get("7") or {}).items():
                    if D.AREA2MAP.get(int(a_)) == m_ and any(p and abs(p[0] - x_) < 0.11 and abs(p[1] - y_) < 0.11 for p in pts): hit = True
            for oid in ids_o:
                for a_, pts in ((D.O.get(oid) or {}).get("4") or {}).items():
                    if D.AREA2MAP.get(int(a_)) == m_ and any(p and abs(p[0] - x_) < 0.11 and abs(p[1] - y_) < 0.11 for p in pts): hit = True
            if ids_i and any(c[0] == "collect" for c in els): hit = True      # item-started: the pin is on a mob that drops it
            counts["place_checks"] += 1
            if not hit: err(g, n, "%s of %s is not at one of the quest's %s" % (e[0], clean(qq.get("1")), "starters" if e[0] == "accept" else "finishers"))
            if tgt and ids_n and not any(clean((D.N.get(nid) or {}).get("1")) == tgt[0] for nid in ids_n) and not ids_o:
                err(g, n, "target %s is not a %s of %s" % (tgt[0], "starter" if e[0] == "accept" else "finisher", clean(qq.get("1"))))
      # level gates: a quest above the guide's own level step must carry its own level line
      lv = [e[1] for els, tags in parsed[:3] for e in els if e[0] == "xp"]
      base = lv[0] if lv else 0
      for q, (req, xp_here) in gate.items():
        if req > base and req not in xp_here: err(g, accepted_at[q], "%s needs level %d but the step has no level line (guide level %d)" % (clean(D.Q[q].get("1")), req, base))
        counts["level_checks"] += first
    for q in sorted(log): err(chain[-1], "end", "picked up but never handed in: %s (%d)" % (clean(D.Q[q].get("1")), q))
    counts["quests"] += len(done) if first else 0
def err(g, n, msg): errors.append("%s step %s: %s" % (g, n, msg))

for R_ in G:
    g, steps, whos, parsed = R_["g"], R_["steps"], R_["whos"], R_["parsed"]
    # NPC verdicts: a talk step at an NPC that needs a standing or a condition, or has no verdict, must print the
    # requirement and must not be able to hold the guide (a side step)
    for n, (els, tags) in enumerate(parsed, 1):
        tgt = [e[1] for e in els if e[0] == "target"]
        talk = [e for e in els if e[0] in ("accept", "turnin")]
        if not (tgt and talk): continue
        text = " ".join(e[1] for e in els if e[0] == "text")
        for e in talk:
            qq = D.Q.get(e[1]) or {}
            # every NPC the step targets (a run's step talks to several)
            ids = [x for x in (pos(qq.get("2" if e[0] == "accept" else "3"), 0) or []) if clean((D.N.get(x) or {}).get("1")) in tgt]
            for nid in ids:
                r = V.rule(nid)
                if not r: continue
                who_ = clean((D.N.get(nid) or {}).get("1"))
                counts["verdict_checks"] += 1
                key = re.sub(r"\s+", " ", clean(r["line"]))[:60]
                if key and key not in re.sub(r"\s+", " ", clean(text)): err(g, n, "talk step at %s (%s) does not print the requirement" % (who_, r["kind"]))
                if "completewith" not in tags: err(g, n, "talk step at %s (%s) is not a side step: it can hold the guide" % (who_, r["kind"]))
                if r["kind"] == "reputation" and any(V.disputed.get(x) == r.get("faction_id") for x in [t[1] for t in talk]) and "Sources disagree" not in text:
                    err(g, n, "talk step at %s: the sources disagree on the standing, and the step does not say so" % who_)
                break
    # content checks (5)
    last_zone, filtered_since = None, False
    for n, (els, tags) in enumerate(parsed, 1):
        raw = steps[n - 1]
        texts = [e[1] for e in els if e[0] == "text"]
        acc = {e[1] for e in els if e[0] == "accept"}
        tin = {e[1] for e in els if e[0] == "turnin"}
        done_here = {e[1] for e in els if e[0] == "complete"}
        for q in acc:
            if (D.Q.get(q) or {}).get("4", 1) and (D.Q[q].get("4") or 1) >= 60:
                err(g, n, "pickup of %s, which needs level 60 and pays no XP" % clean(D.Q[q].get("1")))
        for q in acc & tin:
            qq = D.Q.get(q) or {}
            st_, en_ = qq.get("2") or [], qq.get("3") or []
            same_place = (pos(st_, 0) and pos(st_, 0) == pos(en_, 0)) or (pos(st_, 1) and pos(st_, 1) == pos(en_, 1))
            if same_place and q not in done_here and not M.objectives(q) and not qq.get("9") and WORK.search(clean(" ".join(qq.get("8") or []))):
                err(g, n, "%s is picked up and handed in on one step, but its text says there is work to do" % clean(qq.get("1")))
        for t in texts:
            if "the The " in t: err(g, n, "doubled article: " + t[:70])
            for m_ in re.finditer(r"Speak with \|cRXP_[A-Z]+_(.+?)\|r", t):
                for nm in m_.group(1).split(", "):
                    hits = [nid for nid, rec in D.N.items() if clean(rec.get("1")) == nm]
                    if hits and all((D.N[h].get("6") or 0) >= 1 and not (D.N[h].get("10") or D.N[h].get("11")) for h in hits):
                        err(g, n, "\"Speak with %s\": an elite or boss that gives and takes no quest" % nm)
        once = [l for l in raw if l.startswith(">>|cRXP_WARN_Have in your bags") or l.startswith(".xp ")]
        if len(once) != len(set(once)): err(g, n, "the same bring or level line twice in one step")
        # travel lines: a step that says "Travel to Z" while everyone stands in Z already
        if whos[n - 1]:
            filtered_since = True; continue
        if any(l.startswith("#label") and re.search(r"_run\d+$", l) for l in raw) or any("Not here:" in t for t in texts):
            last_zone, filtered_since = None, False; continue
        gt = [e for e in els if e[0] == "goto"]
        if "completewith" in tags and re.search(r"_run\d+$", tags["completewith"]): continue
        for t in texts:
            m_ = re.match(r"\|cRXP_WARN_Travel to (.+?)(?: \((?:Eastern Kingdoms|Kalimdor)\))?\|r$", t)
            if m_ and last_zone == m_.group(1): err(g, n, "\"Travel to %s\" while everyone who saw the previous step is already there" % last_zone)
        if gt:
            last_zone, filtered_since = MAP2ZONE.get(gt[0][1], last_zone), False

print("checked: %d guides (%d #next chains), %d steps, %d commands, %d pickups, %d hand-ins, %d objective lines, %d place checks, %d level checks, %d quests handed in" % (
    counts["guides"], counts["chains"], counts["steps"], counts["commands"], counts["pickups"], counts["handins"], counts["objective_lines"], counts["place_checks"], counts["level_checks"], counts["quests"]))
print("NPC verdict checks (talk steps at NPCs that need a standing or a condition, or have no verdict): %d" % counts["verdict_checks"])
print("Lua compiled: %s" % ("yes" if counts["lua_compiled"] else "no"))
for w_ in warns: print("WARN", w_)
print("errors: %d" % len(errors))
for e in errors[:80]: print("  ", e)
sys.exit(1 if errors else 0)
