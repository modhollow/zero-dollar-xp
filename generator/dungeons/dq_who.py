"""Who can take a quest: race x class combinations, and the addon's "<<" filter for them.

Same rules as the zone generator: a quest's race and class fields, intersected
with those of the quests it cannot be had without (any one of preQuestSingle, all of preQuestGroup, the parent quest).
The filter is the addon's own (GuideLoader.lua 36-102 `applies`): "Paladin", "Human/Dwarf", "Dwarf Shaman".
Gnome Shaman does not exist on Forever (observed in play): it is not in the table.
"""
RACE_NAMES = {1: "Human", 4: "Dwarf", 8: "NightElf", 64: "Gnome", 4294967296: "Skyborne"}
CLASS_NAMES = {1: "Warrior", 2: "Paladin", 4: "Hunter", 8: "Rogue", 16: "Priest", 64: "Shaman", 128: "Mage",
               256: "Warlock", 1024: "Druid"}
# Alliance races and their classes on Forever (as in the zone generator, without Gnome Shaman)
RACE_CLASSES = {1: 1 | 2 | 4 | 8 | 16 | 128 | 256, 4: 1 | 2 | 4 | 8 | 16 | 64, 64: 1 | 8 | 16 | 128 | 256,
                8: 1 | 4 | 8 | 16 | 1024, 4294967296: 1 | 4 | 8 | 128 | 1024}
RACE_MASK = sum(RACE_NAMES)
CLASS_MASK = sum(CLASS_NAMES)
VALID = frozenset((r, c) for r in RACE_NAMES for c in CLASS_NAMES if c & RACE_CLASSES[r])


class Who:
    def __init__(self, D, prereqs):
        self.D, self.prereqs, self._c = D, prereqs, {}

    def combos(self, qid, depth=0):
        if qid in self._c: return self._c[qid]
        q = self.D.Q.get(qid) or {}
        if depth > 12: return VALID
        self._c[qid] = VALID                       # a cycle in the data: no limit from it
        R = (q.get("6") or 0) & RACE_MASK if q.get("6") else RACE_MASK
        C = (q.get("7") or 0) & CLASS_MASK if q.get("7") else CLASS_MASK
        out = frozenset((r, c) for r, c in VALID if r & R and c & C)
        a, g, p = self.prereqs(qid)
        single = [x for x in a if x in self.D.Q]
        if single: out &= frozenset().union(*[self.combos(x, depth + 1) for x in single])
        for x in g:
            if x in self.D.Q: out &= self.combos(x, depth + 1)
        if p in self.D.Q: out &= self.combos(p, depth + 1)
        self._c[qid] = out
        return out

    def tag(self, qid):
        """The step filter for a quest ("" = every Alliance character; None = nobody)."""
        C = self.combos(qid)
        if not C: return None
        if C == VALID: return ""
        rs = sorted({r for r, c in C}, key=lambda b: RACE_NAMES[b])
        cs = sorted({c for r, c in C}, key=lambda b: CLASS_NAMES[b])
        if C == frozenset(x for x in VALID if x[1] in cs): return "/".join(CLASS_NAMES[c] for c in cs)
        if C == frozenset(x for x in VALID if x[0] in rs): return "/".join(RACE_NAMES[r] for r in rs)
        return "/".join("%s %s" % (RACE_NAMES[r], CLASS_NAMES[c]) for r, c in sorted(C, key=lambda x: (RACE_NAMES[x[0]], CLASS_NAMES[x[1]])))

    @staticmethod
    def covers(tag):
        """The race x class combinations a step filter shows the step to (the addon's `applies`: alternatives split by
        '/', every word of one must match)."""
        if not tag: return VALID
        def fits(alt, r, c): return all(w == RACE_NAMES[r] or w == CLASS_NAMES[c] for w in alt.split())
        return frozenset((r, c) for r, c in VALID if any(fits(alt, r, c) for alt in tag.split("/")))

    @staticmethod
    def words(tag):
        parts = [p.replace("NightElf", "Night Elf") for p in tag.split("/")]
        return ", ".join(parts[:-1]) + " or " + parts[-1] if len(parts) > 1 else parts[0]
