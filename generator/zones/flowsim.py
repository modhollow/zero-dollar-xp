#!/usr/bin/env python3
"""The 1-60 run through a build's guides, from each starting zone.

usage: flowsim.py <build-dir> [--json out.json] [--quiet]

Reads report.json (a new build has one; a two-process build has ek/report.json and ka/report.json) and the "next
guide" links (from the report, else from the #name / #next lines of CustomZoneGuides.lua). For each starting zone it
follows the links and prints, per guide: the level the character has on arrival, the XP missing to the level the guide
is planned for and the hours of grinding that costs, the guide's XP and hours, and the level after it; then the totals
to level 60.

Model:
- a guide pays its planned XP whenever it is done. Rows where the character arrives a level or more above the plan
  are marked, because the real XP is then lower than planned;
- missing XP is ground at one mob of the character's level per 38 seconds (the kill and the walk to the next mob, the
  figure the guides and the plan export use; a build's report.json model overrides it): (45 + 5 * level) XP per kill;
- travel between guides is not in the guides' own hours. It is shown in its own column and is in the totals: the
  planner's own time for each leg (report.json: leg_in_hours of a chain guide when the guide before is the one the plan
  comes from, leg_out_hours of a starting zone), else the flat assumption (8 minutes on one continent, 20 with a sea
  crossing).
"""
import sys, os, re, json

XP_TO_NEXT = [0, 400, 900, 1400, 2100, 2800, 3600, 4500, 5400, 6500, 7600, 8800, 10100, 11400, 12900, 14400,
              16000, 17700, 19400, 21300, 23200, 25200, 27300, 29400, 31700, 34000, 36400, 38900, 41400,
              44300, 47400, 50800, 54500, 58600, 62800, 67100, 71600, 76100, 80800, 85700, 90700, 95800,
              101000, 106300, 111800, 117500, 123200, 129100, 135100, 141200, 147500, 153900, 160400,
              167100, 173900, 180800, 187900, 195000, 202300, 209800]
XP_AT = [0, 0]
for _l in range(1, 60): XP_AT.append(XP_AT[-1] + XP_TO_NEXT[_l])
XP_60 = XP_AT[60]
TRAVEL_SAME_MIN, TRAVEL_SEA_MIN, KILL_SEC = 8.0, 20.0, 38.0

def pos(level, pct=0.0): return XP_AT[level] + (XP_TO_NEXT[level] * pct / 100.0 if level < 60 else 0)
def level_of(x):
    L = 1
    while L < 60 and XP_AT[L + 1] <= x: L += 1
    return L, (100.0 * (x - XP_AT[L]) / XP_TO_NEXT[L] if L < 60 else 0.0)
def lv(x):
    L, p = level_of(x)
    return f"{L}+{p:.0f}%" if L < 60 else "60"
def rate(L): return (45 + 5 * L) / KILL_SEC * 3600          # XP per hour
def grind_hours(x0, x1):
    h, x = 0.0, x0
    while x < min(x1, XP_60) - 1e-9:
        L = level_of(x)[0]; step = min(x1, XP_AT[L + 1], XP_60) - x
        h += step / rate(L); x += step
    return h

def load(build):
    guides, model = {}, {}
    for sub, cont in (("", None), ("ek", "Eastern Kingdoms"), ("ka", "Kalimdor")):
        f = os.path.join(build, sub, "report.json")
        if not os.path.exists(f): continue
        data = json.load(open(f, encoding="utf-8"))
        model = data.get("model") or model
        for r in data["report"]:
            if r.get("status") != "ok": continue
            guides[r["title"]] = dict(title=r["title"], zone=r["zone"], arrive=r["arrive"], end=r["end"], pct=r["pct"],
                                      xp=r["xp"] + r["kill_xp"] + r["grind_xp"], hours=r["hours"], quests=r["quests"],
                                      continent=r.get("continent") or cont or "?", kind=r.get("kind"),
                                      next=r.get("next") if "next" in r else "?",
                                      leg_in=r.get("leg_in_hours"), leg_from=r.get("leg_from"), leg_out=r.get("leg_out_hours"))
    lua = os.path.join(build, "CustomZoneGuides.lua")
    if any(g["next"] == "?" for g in guides.values()):
        if not os.path.exists(lua): sys.exit(f"{build}: the report has no links and there is no CustomZoneGuides.lua to read them from")
        name = None
        for g in guides.values(): g["next"] = None
        for line in open(lua, encoding="utf-8", newline="").read().replace("\r", "").split("\n"):
            if line.startswith("#name "): name = line[6:]
            elif line.startswith("#next ") and name in guides: guides[name]["next"] = line[6:]
    if not guides: sys.exit(f"{build}: no report.json found")
    return guides, model

def run(guides, start):
    """Follow the links from a starting guide. -> (rows, totals)"""
    x, rows, seen, cont = 0, [], set(), guides[start]["continent"]
    hq = hg = ht = 0.0; gapxp = 0; name = start; notes = []; before = None
    while name and name in guides and name not in seen:
        seen.add(name); g = guides[name]
        need = pos(g["arrive"])
        gap = max(0, need - x); gh = grind_hours(x, x + gap)
        if name == start: travel = 0.0
        elif before == start and guides[before].get("leg_out") is not None: travel = guides[before]["leg_out"]
        elif g.get("leg_in") is not None and g.get("leg_from") == before: travel = g["leg_in"]
        else: travel = (TRAVEL_SAME_MIN if g["continent"] == cont else TRAVEL_SEA_MIN) / 60
        x_in = x + gap
        over = level_of(x_in)[0] - g["arrive"]
        flag = []
        if over >= 1: flag.append(f"{over} level{'s' if over > 1 else ''} above the plan")
        if x_in >= XP_60: flag.append("after level 60: wasted")
        paid = max(0, min(g["xp"], XP_60 - x_in))
        if paid < g["xp"] and x_in < XP_60: flag.append(f"{g['xp'] - paid:,} XP past level 60")
        hours = g["hours"] * (paid / g["xp"] if g["xp"] else 1) if x_in < XP_60 else 0.0
        rows.append(dict(guide=name, continent=g["continent"], plan=g["arrive"], level_in=lv(x), gap_xp=round(gap), grind_hours=round(gh, 2),
                         travel_hours=round(travel, 2), xp=g["xp"], hours=round(hours, 2), level_out=lv(x_in + paid), note="; ".join(flag)))
        x = x_in + paid; hq += hours; hg += gh; ht += travel; gapxp += gap; cont = g["continent"]; before = name
        nxt = g["next"]
        if nxt and nxt in guides and max(guides[nxt]["arrive"], guides[nxt]["end"]) < level_of(pos(g["end"], g["pct"]))[0]:      # a link into a guide whose range holds the level is fine
            notes.append(f"link to a lower level: {name} (ends at {g['end']}+{g['pct']}%) -> {nxt} (planned for {guides[nxt]['arrive']})")
        if nxt and nxt not in guides: notes.append(f"dangling link: {name} -> {nxt}")
        if nxt in seen: notes.append(f"loop: {name} -> {nxt}")
        name = nxt
    tail = grind_hours(x, XP_60)
    return rows, dict(start=start, guides=len(rows), guide_xp=sum(r["xp"] for r in rows), guide_hours=round(hq, 1), gap_xp=round(gapxp),
                      gap_grind_hours=round(hg, 1), travel_hours=round(ht, 1), end_level=lv(x), xp_short_of_60=round(max(0, XP_60 - x)),
                      longest_grind_hours=round(max([r["grind_hours"] for r in rows] + [tail]), 2),
                      grind_hours_to_60_after=round(tail, 1), total_hours=round(hq + hg + ht + tail, 1),
                      total_hours_without_travel=round(hq + hg + tail, 1), sea_crossings=sum(1 for a, b in zip(rows, rows[1:]) if a["continent"] != b["continent"]),
                      problems=notes)

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args: sys.exit(__doc__)
    build = args[0]
    out_json = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    quiet = "--quiet" in sys.argv
    guides, model = load(build)
    global KILL_SEC
    if model.get("kill_sec"): KILL_SEC = float(model["kill_sec"]) + float(model.get("grind_walk", 8))     # one kill time with the guides
    starts = sorted(t for t, g in guides.items() if g["arrive"] <= 5 and "(part" not in t or g["arrive"] <= 5 and "(part 1 " in t)
    linked = {g["next"] for g in guides.values() if g["next"]}
    result = dict(build=os.path.abspath(build), xp_1_to_60=XP_60, pure_grind_hours=round(grind_hours(0, XP_60), 1), chains={})
    print(f"Build: {len(guides)} guides, {sum(g['xp'] for g in guides.values()):,} XP planned in all; level 60 needs {XP_60:,} XP; "
          f"grinding it all takes {result['pure_grind_hours']} h in the model.")
    used = set()
    for s in starts:
        rows, tot = run(guides, s)
        result["chains"][s] = dict(rows=rows, totals=tot)
        used |= {r["guide"] for r in rows}
        if not quiet:
            print(f"\n== From {s}")
            print(f"{'#':>2} {'guide':<50} {'cont':<4} {'plan':>4} {'in':>7} {'gap XP':>8} {'grind h':>7} {'trav h':>6} {'XP':>8} {'hours':>5} {'out':>7}  note")
            for i, r in enumerate(rows, 1):
                print(f"{i:>2} {r['guide']:<50} {r['continent'][:4]:<4} {r['plan']:>4} {r['level_in']:>7} {r['gap_xp']:>8,} {r['grind_hours']:>7.1f} "
                      f"{r['travel_hours']:>6.1f} {r['xp']:>8,} {r['hours']:>5.1f} {r['level_out']:>7}  {r['note']}")
        print(f"-- {s}: {tot['guides']} guides, {tot['guide_xp']:,} XP in {tot['guide_hours']} h; gaps {tot['gap_xp']:,} XP = {tot['gap_grind_hours']} h of grinding; "
              f"travel {tot['travel_hours']} h, {tot['sea_crossings']} sea crossings; longest pure grind {tot['longest_grind_hours']} h; ends at {tot['end_level']}, {tot['xp_short_of_60']:,} XP short of 60 "
              f"(+{tot['grind_hours_to_60_after']} h). 1-60: {tot['total_hours']} h ({tot['total_hours_without_travel']} h without travel).")
        for p in tot["problems"]: print(f"   PROBLEM {p}")
    side = sorted(t for t in guides if t not in used)
    result["not_in_any_chain"] = side
    if side: print("\nGuides no chain reaches: " + ", ".join(side))
    if out_json:
        with open(out_json, "w", encoding="utf-8", newline="\n") as f: json.dump(result, f, indent=1)

if __name__ == "__main__":
    main()
