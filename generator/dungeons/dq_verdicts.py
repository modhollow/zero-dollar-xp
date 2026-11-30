"""NPC verdicts for the dungeon guides: who talks to an Alliance character, and on what condition.

Reads the NPC verdicts in confirm_data/ (the environment variable DQ_CONFIRM names another folder holding
npc_confirmed.json and faction_rules.json). Nothing is guessed here: an NPC the database marks friendly to the Alliance
('A' or 'AH') or that a verdict found friendly needs nothing; every other NPC the guides talk to gets the verdict's own
line for the step, or, with no verdict, a plain warning.

rule(nid) -> None, or a dict:
  kind      'reputation', 'condition', 'drop' or 'unconfirmed'
  name      the NPC's name
  line      the sentence for the step (the verdict's guide_line)
  short     a few words for steps that only mention the NPC, after its name ("needs Neutral with Timbermaw Hold")
  faction, standing, faction_id   for 'reputation'
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIRM_DIR = os.environ.get("DQ_CONFIRM", os.path.join(HERE, "confirm_data"))
FRIENDLY_MARKS = ("A", "AH")


class Verdicts:
    def __init__(self, D, folder=CONFIRM_DIR):
        self.D = D
        conf = json.load(open(os.path.join(folder, "npc_confirmed.json"), encoding="utf-8"))
        rules = json.load(open(os.path.join(folder, "faction_rules.json"), encoding="utf-8"))
        self.npc = {int(n["id"]): n for n in conf.get("npcs") or []}
        # verdicts in dq_config.VERDICTS for NPCs confirm_data has none for, or corrects
        from dq_config import VERDICTS
        for nid, v in VERDICTS.items():
            self.npc[int(nid)] = dict(v, id=nid)
        # per faction: the quests of the dungeon guides whose standing the sources disagree on, and how far short
        # the leveling guides leave a character (from the verdict's own text, never computed here)
        self.disputed = {}          # quest id -> faction id
        self.short_of = {}          # faction id -> "about 2,600 points (roughly 520 more furbolg kills)"
        for f in rules.get("factions") or []:
            fid = f.get("id")
            if not isinstance(fid, int):
                continue
            if f.get("sources_disagree"):
                for grp in f.get("quests_in_the_guides_that_need_a_standing_the_data_does_not_record") or []:
                    if str(grp.get("guide", "")).startswith("dungeon"):
                        for q in grp.get("quests") or []:
                            self.disputed[int(q["id"])] = fid
        for n in self.npc.values():
            req = n.get("requirement") or {}
            if isinstance(req, dict) and req.get("faction_id") and req.get("how_the_guides_get_there"):
                t = req["how_the_guides_get_there"]
                m = re.search(r"leaves about ([\d,]+)", t)
                k = re.search(r"roughly ([\d,]+) more ([a-z ]+?kills)", t)
                if m:
                    self.short_of[int(req["faction_id"])] = "about %s points%s" % (m.group(1), " (roughly %s more %s)" % (k.group(1), k.group(2)) if k else "")
        self.counts = {}

    def rule(self, nid):
        if nid is None:
            return None
        rec = self.D.N.get(nid) or {}
        if rec.get("13") in FRIENDLY_MARKS:
            return None
        v = self.npc.get(int(nid))
        name = re.sub(r"\s+", " ", str(rec.get("1") or (v or {}).get("npc") or "this NPC")).strip()
        if v is None:
            r = {"kind": "unconfirmed", "name": name,
                 "line": "Not confirmed that %s talks to an Alliance character: the database does not mark this NPC friendly. "
                         "Look at the name first: green or yellow, talk; red, go on without this step." % name,
                 "short": "is not confirmed to talk to you"}
        elif v.get("verdict") == "friendly":
            return None
        elif v.get("verdict") == "needs-reputation":
            req = v.get("requirement") or {}
            standing = str(req.get("standing") or "").split(" (")[0]
            r = {"kind": "reputation", "name": name, "line": str(v.get("guide_line") or ""), "faction": req.get("faction"),
                 "standing": standing, "faction_id": req.get("faction_id"),
                 "short": "needs %s with %s" % (standing, req.get("faction"))}
        elif v.get("verdict") == "needs-condition":
            r = {"kind": "condition", "name": name, "line": str(v.get("guide_line") or ""),
                 "short": "talks to you only under a condition, written on that NPC's step"}
        elif v.get("verdict") == "drop":
            r = {"kind": "drop", "name": name, "line": str(v.get("guide_line") or ""), "short": "is not for a leveling character"}
        else:
            r = {"kind": "unconfirmed", "name": name, "line": str(v.get("guide_line") or ("Not confirmed that %s talks to an Alliance character. "
                 "Look at the name first: green or yellow, talk; red, go on without this step." % name)),
                 "short": "is not confirmed to talk to you"}
        return r

    def disputed_line(self, quests, r):
        """The sentence about sources that disagree, when one of the step's quests is one they disagree on."""
        if not r or r.get("kind") != "reputation":
            return None
        if not any(self.disputed.get(q) == r.get("faction_id") for q in quests):
            return None
        return ("Sources disagree on the standing for the %s dungeon quests: two guides say %s, player reports passed on as "
                "unverified say Friendly. If %s does not offer or take the quest at %s, it needs Friendly: go on without it." % (
                    r["faction"], r["standing"], r["name"], r["standing"]))
