"""Per-dungeon and per-quest settings for the dungeon guides.

Everything here is something the database gets wrong or cannot say. Each entry says what it rests on.
Nothing in here is executed from the data; it is read by generate_dungeons.py, dq_model.py and
dq_verdicts.py.
"""

# ------------------------------------------------------------------ places the database has wrong
# npc id -> dungeon id it stands in. Mason Connery (264770) is in a cell in Zarla Ober's room at the end of
# Alcaz Prison (warcraft.wiki.gg "The Man in the Iron Chains"; warcrafttavern.com Alcaz Prison guide; his quest 96335
# is filed under Alcaz Prison and its objective is The Questioner in Alcaz Prison). The database spawn is zone 16550
# (The Drowned City) at -1,-1, which put a level 48 chain into the 35-40 Drowned City guide.
NPC_INSIDE = {264770: 16620}

# ------------------------------------------------------------------ NPC verdicts missing from confirm_data
# Same format as confirm_data/npc_confirmed.json.
VERDICTS = {
    262681: {"npc": "Ardin Grassman", "verdict": "friendly",
             "why": "every quest he gives or takes (95647, 95809) is Alliance-only by its own race field; warcraft.wiki.gg lists "
                    "his reaction as Alliance and Horde"},
    262465: {"npc": "Daewyn Songblade", "verdict": "friendly",
             "why": "quests 95772, 95795 Alliance-only by race; warcraft.wiki.gg reaction Alliance and Horde"},
    264770: {"npc": "Mason Connery", "verdict": "friendly",
             "why": "his quests 96335 and 96337 have no race limit; both Forever pages list them for both factions"},
    11555: {"npc": "Gorn One Eye", "verdict": "needs-reputation",
            "requirement": {"faction": "Timbermaw Hold", "faction_id": 576, "standing": "Neutral"},
            "why": "faction template 414 (Timbermaw Hold, hostile to players in QuestieDB's faction table); he stands in the "
                   "Timbermaw Hold tunnel among Timbermaw Warders, Mystics and Woodbenders (52-54) that attack below Neutral; his "
                   "quest is handed in to Gatekeeper Rageroar, who needs Neutral",
            "guide_line": "Needs Neutral with Timbermaw Hold; you start Hostile. Gorn One Eye stands in the Timbermaw Hold tunnel "
                          "(Felwood, north end) among furbolgs that attack below Neutral: do not go into the tunnel below Neutral, "
                          "go on without this step. Your standing is the Timbermaw Hold line in the reputation panel."},
}

# ------------------------------------------------------------------ quests left out
# quest -> why: not worth a leveling player's time. The two Jeziba armour quests need materials from Upper Blackrock
# Spire, a 10-player raid (Chromatic Carapace from Gyth, 10 Brilliant Chromatic Scales); the second Blackmaw Pouches
# needs a whole second run of Blackmaw Hold and has no XP on record.
DROP = {5166: "needs Upper Blackrock Spire raid materials", 5167: "needs Upper Blackrock Spire raid materials",
        96246: "needs a second run for no XP on record"}

# ------------------------------------------------------------------ chains the database does not link
# quest -> quests that have to be handed in first (added to its preQuestSingle list).
# Blackmaw Counter-Offensive starts with Report to Rageroar (Ekkal) and Timbermaw Reinforcements (Rageroar to
# Gorn One Eye); mobalytics.gg Blackmaw Hold guide ("Chain begins with Report to Rageroar from Ekkal"); 86752 was
# refused at Hostile in play.
PREREQ_ADD = {86814: [86798], 86798: [86752]}

# quest -> line: the giver is friendly, but offers the quest only at a standing. Its pickup is a side step that says
# so. Ekkal refused Report to Rageroar at Hostile in play.
QUEST_STANDING = {
    86752: "Ekkal offers Report to Rageroar only from Neutral with Timbermaw Hold (refused at Hostile in play); you start "
           "Hostile. Below Neutral go on without it: the Blackmaw Counter-Offensive chain starts here.",
}

# quest -> dungeon: the quest-starting item is taken inside that dungeon (its open-world droppers are rare or the
# database names only the dungeon's mobs first): the Feathered Charm Necklace drops from Impaan, Felfire Imps and
# Legashi Plaguebringers inside Blackmaw Hold.
START_INSIDE = {92070: 16554}

# ------------------------------------------------------------------ follow-ups past the dungeon hand-in
# dungeon -> {quest: mode}. "do": a normal part of the guide. "opt": in the guide, but every open-world step of it is a
# side step saying it is out of the way (the player decides). Prerequisites come with them.
FOLLOW = {
    1581: {92819: "do"},                       # Destruction in Deadmines (Alba Fairmoon at the exit, 135 XP)
    16611: {95161: "opt"},                     # Remember That I Love You (Duskwood, 175 XP)
    718: {3370: "opt"},                        # In Nightmares (Darnassus, 2,000 XP)
    717: {392: "do"},                          # The Curious Visitor (Stormwind, 590 XP)
    721: {2948: "do"},                         # Gnome Improvement (Ironforge, 2,750 XP)
    16544: {92459: "do"},                      # Friend of the Kirin Tor (265 XP)
    16550: {95798: "do", 95799: "do"},         # The Web of Magic (Dalaran), Findings for the Explorer's League (Ironforge)
    2100: {93604: "do", 93606: "do"},          # Agamaggan's Blood, Not on Squealing Terms (3,900 XP): see MOVED
    1337: {2501: "do"},                        # Badlands Reagent Run II (3,750 XP)
    16842: {94891: "do"},                      # News to Farholde (4,050 XP)
    1176: {2992: "do", 2993: "do", 2994: "do"},  # The Divination -> Return to the Hinterlands -> Saving Sharpbeak (10,500 XP)
    1477: {4144: "do"},                        # Bloodpetal Sprouts (3,950 XP)
    2057: {5344: "opt",                        # The Last Barov (8,300 XP, Horde territory)
           5538: "do", 5801: "do", 5803: "do", 5505: "do"},   # the Skeleton Key chain (20,000 XP)
    2017: {5264: "do"},
    1583: {5161: "do", 5162: "do", 5164: "do"},   # Haleh and Jeziba deliveries after The Matron Protectorate (7,920 XP)                        # Lord Maxwell Tyrosus (6,600 XP)
}

# dungeon -> {quest: why}: a quest of this dungeon that is done from another guide. Agamaggan's Blood (Razorfen Downs,
# 37-46) needs Rot and Regret, a Maraudon (46-55) quest, first: in the Razorfen Downs guide it pulled in the whole
# Shen'dralas chain and a Maraudon step that cannot be done at that level. The Maraudon guide does it (FOLLOW).
MOVED = {722: {93604: "its chain needs Rot and Regret first, a Maraudon quest: it is in the Maraudon guide"}}

# dungeon -> quests whose hand-in has to come before the first run (the dungeon's door needs it).
# Scholomance's gate needs the Skeleton Key (Classic; not checked on Forever).
RUN_NEEDS = {2057: [5505]}

# quests handed in first after the run they are finished in (the item decays). The Only Cure is More Green
# Glow: "the fallout is unstable and will collapse rather quickly".
URGENT = {2962}

# quest -> dungeon: the work is inside that dungeon, but the database has no objectives for the quest. The Horn of
# Xelthos: "Find The Horn of Xelthos inside of Shadowfang Keep. Then, return it to C's dead drop near Pyrewood Village."
OBJ_IN_DUNGEON = {78261: 209}

# quest -> text: part of the work is inside the dungeon although the database places all of it outside. A step in the
# run says what to do there; the open-world part comes after the run as a side step. Mother's Milk.
INSIDE_FIRST = {
    4866: "Let Mother Smolderweb (Lower Blackrock Spire) poison you, then leave the instance while still poisoned and go "
          "straight to Ragged John at Flame Crest (Burning Steppes).",
}

# ------------------------------------------------------------------ lines on steps
# quest -> line on its pickup step
NOTES = {
    3801: "Franclorn Forgewright is a ghost: he can only be seen and spoken to while you are dead. Die nearby and walk to him as a spirit (Classic behaviour, not checked on Forever).",
    971: "If you carry The Powers Below (the Darkshore book quest), hand it in to Gerrig Bonegrip first: he offers Knowledge in the Deeps only once it is gone.",
    95250: "Captain Truman stands inside Ruins of Lordaeron, on your left as you enter (warcraft.wiki.gg).",
    96335: "Mason Connery sits in a cell in Zarla Ober's room at the end of Alcaz Prison. Find him before you kill The Questioner: the key drops only while you have his quest.",
    2994: "Jintha'Alor is full of elite Vilebranch trolls (level 45-50) and Vile Priestess Hexx is at the top: bring a group.",
    5344: "Alexi Barov is at the Bulwark, between Western Plaguelands and Tirisfal Glades: Horde territory with Horde guards. Only worth it with a group or on a PvE realm.",
    5538: "Krinkle Goodsteel charges 15 gold for the mold (quest text).",
    5801: "Bring 2 Thorium Bars (quest text).",
    78261: "The quest text says to do this alone: go into Shadowfang Keep without a group.",
    5505: "Only one person in the group needs the key. If someone in your group already has one (or a rogue can open the gate), you can skip this chain; it pays about 20,000 XP anyway.",
}
# quest -> line on its level line, where the in-game journal gives another level than the database (not checked in play)
LEVEL_NOTE = {92432: "the in-game journal says 24 (not checked in play)."}
# quest -> line on every step of its work (objective steps, open world or inside)
OBJ_NOTES = {
    2952: "This second Sparklematic quest needs another Grime-Encrusted Object and 3 silver.",
    3520: "Kill Vale Screechers in Feralas, use Yeh'kinya's Bramble on the corpse to raise a Screecher Spirit, then talk to the spirit.",
    4743: "Emberstrife is an elite dragon in the Wyrmbog (Dustwallow Marsh): bring a group.",
    5803: "Araj the Summoner (Andorhal) is elite: bring help.",
    1654: "Bailor Stonehand in Thelsamar (Loch Modan) gives you the ore shipment. Thundris Windweaver in Auberdine (Darkshore) makes "
          "the Purified Kor Gem from a Corrupted Kor Gem, which drops from Blackfathom Tide Priestesses, Oracles and Sea Witches in "
          "Blackfathom Deeps (Classic behaviour, not checked on Forever).",
}
# item id -> where it comes from, for items the database has no source for
ITEM_SOURCE = {
    17758: "kill Maraudos and Veng (the Fourth and Fifth Khan, wandering ghost centaurs inside) and combine their gems into it",
    10662: "it fills during the Avatar of Hakkar event at the central shrine (use the Egg of Hakkar there)",
    12263: "use the Worg Carrier on Bloodaxe Worg Pups in Halycon's den (Lower Blackrock Spire)",
    260244: "pick the flowers at the Forlorn Gardens (Shen'dralas, Desolace) and make the bouquet from them (quest text)",
    18540: "loot a Felvine Shard after Alzzin the Wildshaper dies (Dire Maul East) and use the Reliquary of Purity on it (quest text)",
}
# item id -> NPC ids the database lists as droppers that do not drop it in a normal run. Captain Kromcrush turns
# friendly only after a tribute run (he must stay alive), so he is not a Gordok Shackle Key source.
DROP_EXCLUDE = {18250: [14325]}
# quest -> {item id: count} where the database objective has no count. The Gordok Ogre Suit asks for 4 Bolts of
# Runecloth (quest text).
COUNT = {5518: {14048: 4}}
# npc id -> False: the objective is a fight or an item use, not a talk, although the database marks the NPC friendly or
# gives the objective a talk, event or interact icon. Vectus (Dawn's Gambit) turns hostile; Prince Tortheldrin is the
# Dire Maul West boss of The Madness Within; the devilsaurs of Toxic Test are elites you stab with the Devilsaur Barb.
TALK = {10432: False, 11486: False, 6498: False, 6499: False, 6500: False}
# (quest, objective number) -> the instruction line, where the database's objective says the wrong thing: the
# Andorhal towers are marked with the Beacon Torch (quest text), the devilsaurs are stabbed with the Devilsaur Barb.
OBJ_LINE = {
    (9051, 1): "Stab a |cRXP_ENEMY_Devilsaur|r (elite) with the Devilsaur Barb",
    (5097, 1): "Mark |cRXP_PICK_Andorhal Tower One|r: stand in its doorway with the Beacon Torch",
    (5097, 2): "Mark |cRXP_PICK_Andorhal Tower Two|r: stand in its doorway with the Beacon Torch",
    (5097, 3): "Mark |cRXP_PICK_Andorhal Tower Three|r: stand in its doorway with the Beacon Torch",
    (5097, 4): "Mark |cRXP_PICK_Andorhal Tower Four|r: stand in its doorway with the Beacon Torch",
}

# dungeon -> line on the entrance step
ENTRANCE_NOTE = {
    16611: "Horde territory: the entrance is at the Ruins of Lordaeron in front of the Undercity gate. From Menethil Harbor "
           "take the road north over the Thandol Span and through Arathi Highlands to Southshore, then the road through Silverpine "
           "Forest and Tirisfal Glades (the Classic route; a quicker boat on Forever was not checked). On a PvP realm expect Horde players "
           "and Undercity guards at the gate.",
    16620: "The portal is in the basement of the large building on Alcaz Island, off the north-east coast of Dustwallow Marsh: "
           "from the dock take the hill path on the left. (Swimming to the island from the coast was not checked in play.)",
    1583: "Lower Blackrock Spire (LBRS) is a 5-player dungeon. Upper Blackrock Spire (UBRS) is a raid of up to 10 players, and its "
          "door opens only for a group with someone holding the Seal of Ascension (the Seal of Ascension quests in the Lower "
          "Blackrock Spire guides). The Upper Blackrock Spire guides need that group.",
    2557: "Dire Maul is three instances. East is open; West and North need the Crescent Key (from Pusillin in East) or someone "
          "who has it.",
    796: "Scarlet Monastery is four instances with their own doors: Graveyard, Library, Armory, Cathedral (the Cathedral door "
         "needs the key from the Library's end). Lines are marked with their wing.",
    2057: "The gate needs a Skeleton Key holder in the group (the key chain is in this guide before the run) or a rogue to open "
          "it (Classic; not checked on Forever). Eva Sarkhoff and Magistrate Marduke stand at the door: step out to them and go "
          "straight back in (same instance).",
}
# dungeon -> {name of an NPC, object or item source: wing}. The run step marks each line with its wing.
WINGS = {
    796: {"Houndmaster Loksey": "Library", "Arcanist Doan": "Library", "Mythology of the Titans": "Library",
          "Herod": "Armory", "Scarlet Commander Mograine": "Cathedral", "High Inquisitor Whitemane": "Cathedral",
          "Bloodmage Thalnos": "Graveyard", "Interrogator Vishas": "Graveyard", "The Lost Magic of the Runemasters": "Library"},
    2557: {"Pusillin": "East", "Alzzin the Wildshaper": "East", "Lethtendris": "East", "Zevrim Thornhoof": "East",
           "Hydrospawn": "East", "Isalien": "East", "Skeletal Remains of Telmius Dreamseeker": "East",
           "Immol'thar": "West", "Prince Tortheldrin": "West", "Tendris Warpwood": "West", "Illyanna Ravenoak": "West",
           "Magister Kalendris": "West", "The Prince's Chest": "West",
           "King Gordok": "North", "Captain Kromcrush": "North", "Knot Thimblejack": "North", "Guard Mol'dar": "North",
           "Stomper Kreeg": "North", "Guard Fengus": "North", "Guard Slip'kik": "North", "Cho'Rush the Observer": "North",
           "Gordok Bushwacker": "North", "Ogre Tannin Basket": "North", "Knot Thimblejack's Cache": "North"},
    1583: {"Pyroguard Emberseer": "UBRS", "Solakar Flamewreath": "UBRS", "Rookery Egg": "UBRS", "Goraluk Anvilcrack": "UBRS",
           "Warchief Rend Blackhand": "UBRS", "Gyth": "UBRS", "The Beast": "UBRS", "General Drakkisath": "UBRS",
           "Drakkisath's Brand": "UBRS", "Doomrigger's Coffer": "UBRS", "Jed Runewatcher": "UBRS", "Awbee": "UBRS",
           "Chromatic Elite Guard": "UBRS", "Chromatic Dragonspawn": "UBRS", "Lord Valthalak": "UBRS",
           "Highlord Omokk": "LBRS", "War Master Voone": "LBRS", "Overlord Wyrmthalak": "LBRS", "Mother Smolderweb": "LBRS",
           "Urok Doomhowl": "LBRS", "Halycon": "LBRS", "Gizrul the Slavener": "LBRS", "Quartermaster Zigris": "LBRS",
           "Shadow Hunter Vosh'gajin": "LBRS", "Bannok Grimaxe": "LBRS", "Spire Spider Egg": "LBRS", "Warosh": "LBRS",
           "Bijou": "LBRS", "Bijou's Belongings": "LBRS", "Scarshield Infiltrator": "LBRS"},
}
# dungeon -> its wings (tags of WINGS) in the order a group goes through them, with the menu name of each wing's guide.
# Every run of such a dungeon becomes one guide per wing it visits; a line with no wing goes with the first wing of
# its run. Dire Maul East is open and gives the Crescent Key that opens West and North (ENTRANCE_NOTE).
WING_GUIDES = {
    1583: [("LBRS", "Lower Blackrock Spire"), ("UBRS", "Upper Blackrock Spire")],
    2557: [("East", "Dire Maul (East)"), ("West", "Dire Maul (West)"), ("North", "Dire Maul (North)")],
}
# quest -> line on the step where the chain continues outside this guide (and follow-ups left as notes)
CONTINUES = {
    5848: "Of Love and Family continues with Find Myranda (Tirion Fordring, 4,950 XP) and Scarlet Subterfuge at Hearthglen; not in this guide.",
    205: "Brother Nimetz also gives Mai'Zoth (5,050 XP, Stranglethorn Vale) once both of his quests are done; not in this guide.",
}
# dungeon -> quest -> line on its pickup step (chains that cannot finish at this guide's level)
CHAIN_NOTES = {}

# ------------------------------------------------------------------ class quests
# A class quest is part of a guide when every other test passes, it needs less than level 60 (the epic mounts and
# Quel'Serrar are not leveling) and an Alliance character of that class exists. Its steps carry the addon's "<<"
# filter, as the zone guides' class steps do. Gnome Shaman does not exist on Forever (observed in play).
CLASS_MAX_REQ = 59
