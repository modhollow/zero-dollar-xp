# Zero Dollar XP

Free leveling and dungeon guides for the **RXPGuides** addon on **WoW Forever** (Alliance).
A free alternative to RestedXP's paid guides: install it next to the free RXPGuides addon and level 1-60
with zone guides on both continents, dungeon quest guides, and steps that follow your real quest log.

Independent project, not made or endorsed by RestedXP or the Questie team.

## What you get

- **Zone guides, 1-60, Eastern Kingdoms and Kalimdor.** 39 guides, one or two per zone, linked into one chain
  that plays as one guide: when a guide ends, the addon opens the next one, and passes over zones you have
  out-levelled. They are in the guide list under **Zero Dollar XP Zone Guides (A)**. A new character gets its
  race's starting zone (Elwynn Forest, Dun Morogh, Teldrassil or Zephras Isle) opened by itself; a character with
  no guide open gets the chain guide for its level. A guide you have out-levelled is left out of the guide list
  (the addon's option "Skip overleveled steps", under Guide Routing, shows them all again).
- **With a group: dungeon parts.** Every dungeon whose quests have XP on record can be part of the chain, from The
  Deadmines and Wailing Caverns to Stratholme and Scholomance. Each sits in front of the first grind stop of a gap
  that fits its level band. Tick a dungeon in the addon's options (Guide Routing, Dungeons) and its quests, the run
  and the hand-ins appear there; the grind stops after it then tick themselves off once you have the level. Untick
  it to leave it out; playing alone, leave them unticked. The end of the guide before each such gap names the
  dungeons that fit it, one short line each, with what they are worth against grinding at that level (run times
  are assumed, not measured), and the first chain guide names the ones to tick for leveling in a group. Between the
  runs, a part's pickups and hand-ins are put in a travel order (one continent, then the other, nearest first)
  where that is shorter than the dungeon guide's quest-by-quest order; a step never comes before a step of the
  same quest chain that it follows there.
- **Dungeon quest guides.** 27 dungeons in 37 guides, under **Zero Dollar XP Dungeon Quests (A)**: every Alliance
  quest for the dungeon, the quests that have to be done first, the run itself and the hand-ins. One guide per run:
  a dungeon that takes more than one run (Gnomeregan, Blackrock Depths, Scholomance, Stratholme) has a guide for
  each, and Blackrock Spire and Dire Maul have one for each wing (Lower and Upper Blackrock Spire; Dire Maul East,
  West and North). The list numbers them in play order, lowest level first ("22. Blackrock Depths",
  "23. Blackrock Depths", "31. Lower Blackrock Spire"); finishing one opens the dungeon's next guide. Nothing in
  these guides skips itself: a step ends when you do it or tick it. Inside, one step lists the run's pickups,
  objectives and hand-ins, one line each, and each line ticks itself; no more than three steps are on screen at once.
- **The adaptive module** (`AdaptiveQuests.lua`). Guide steps follow your real quest log instead of skipping
  for good when a condition fails, and the guide tells you what only the game knows:
  - **Hostile NPC warning:** when the NPC of a "talk to" step is hostile to you, the step says so in red and is
    set aside. It comes back when the NPC is seen friendly or your reputation goes up.
  - **Refused quest warning:** when a quest giver does not offer the quest a step wants (level, reputation, a
    missing earlier quest), the step says so and that pickup is set aside; it comes back on level-up, on a
    reputation rank, or when the quest is offered.
  - **Live XP at your level:** kill and collect steps show what a kill pays at your level next to the guide's
    plan ("At your level (52): about 85-104 XP each"), hand-ins show the quest XP at your level, and opening a
    guide gives one chat line comparing the guide's planned level with yours.
  - **Race and class aware:** steps and quests for other races and classes are hidden; class quests show only
    to that class. Nothing to set.
- **XP tracker** (`/rxpxp`): records the XP your character really gets and compares it with the guide's plan.

The guides are tested with the addon's own code outside the game (parser, step commands, quest order replay)
and in play. Not every guide has been played through from start to end yet: please report anything that looks
wrong (see [Reporting a problem](#reporting-a-problem)).

## Install

You need WoW Forever with **RestedXP Guides (RXPGuides)** installed (made against RXPGuides v4.11.40; the
version is on the bottom bar of the guide window). Questie is recommended but not required.

### Windows (installer)

1. Download `ZeroDollarXP.zip` from the [Releases](https://github.com/modhollow/zero-dollar-xp/releases) page.
2. Right-click the zip > **Properties** > tick **Unblock** (bottom of the General tab) > **OK**.
   This stops the "Windows protected your PC" warning. Then right-click the zip > **Extract All**.
3. Close World of Warcraft.
4. Double-click **Install.bat** in the extracted folder.
   - It finds the RXPGuides folder of WoW Forever by itself (or asks you to pick your World of Warcraft folder),
     backs up your current files, copies the three guide files in and tells the addon to load them.
   - If Windows asks for administrator rights, say Yes (the game is usually under Program Files).
   - If you skipped step 2 and Windows shows "Windows protected your PC": **More info** > **Run anyway**.
   - To see what it would change without changing anything, run `Install.bat -WhatIf` from a command prompt in
     that folder.
5. Start the game (a `/reload` is not enough the first time) and pick a guide from the two groups above.

To remove everything again, double-click **Uninstall.bat**: it takes the guides out of RXPGuides again.

When RXPGuides updates, it replaces its `.toc` files and the guides vanish from the list: run Install.bat again.

### By hand (Windows, if Install.bat does not work)

1. Copy `CustomZoneGuides.lua`, `CustomDungeonGuides.lua` and `AdaptiveQuests.lua` (from the zip's `files`
   folder, or from `addon/` in this repository) into
   `World of Warcraft\_forever_\Interface\AddOns\RXPGuides`.
2. Open `RXPGuides.toc`, `RXPGuides_Vanilla.toc`, `RXPGuides_TBC.toc` and `RXPGuides_Mists.toc` in that folder
   with a text editor. In each one, add the line `AdaptiveQuests.lua` directly under the line `functions.lua`,
   and add these two lines at the very end:

   ```
   CustomZoneGuides.lua [AllowLoadGameType camelot]
   CustomDungeonGuides.lua [AllowLoadGameType camelot]
   ```
3. Start the game (a `/reload` is not enough the first time).

### Mac (by hand)

The installer is for Windows only. On a Mac, do the same as above by hand:

1. Open your World of Warcraft folder (usually `/Applications/World of Warcraft`), then
   `_forever_/Interface/AddOns/RXPGuides`.
2. Copy the three `.lua` files from the zip's `files` folder into it.
3. Edit the four `.toc` files with TextEdit (Format > Make Plain Text) exactly as in step 2 of the Windows
   instructions above, and save them as plain text.
4. Start the game.

To uninstall by hand, delete the three files and remove the three lines you added to the `.toc` files.

## Commands

| Command | What it does |
|---|---|
| `/rxpa` | Settings and status of the adaptive module |
| `/rxpa never` | Turn off all automatic step skipping, if something looks wrong (the red lines still show). `/rxpa adapt` turns it back on |
| `/rxpa xp off` | Hide the "at your level" XP lines (`/rxpa xp on` shows them again) |
| `/rxpxp` | XP you got against the guide's plan, for the guide you last earned XP in (`/rxpxp all`: one line per guide; `/rxpxp reset`: forget it all) |
| `/rxpxp kills` | What kills paid you, by your level and the mob's level, against the guide's formula |

## Known issues

- **Mount Hyjal:** the only recorded way in is the flight from Everlook (Winterspring) to Tainted Foothills.
  If that flight is not offered on your first visit, skip Hyjal and go on to Silithus.
- **Zephras Isle:** if the Constable does not offer his two quests, leave the island on the skycutter at the
  dock (65.8, 83.4).
- **Zone quests alone do not reach 60.** Each guide's last step says how much XP the next guide expects and
  names other guides and dungeons that fill the gap.
- Some quests are new in Forever and their data is thin. Steps for quests the game might not offer, or NPCs that
  need a reputation, are side steps that cannot hold the guide; they say what they need.
- Blackmaw Hold (Azshara) and its furbolgs need Timbermaw Hold Neutral; they are hostile before that.
- The guides keep your progress per guide. A new version of a guide file restarts each changed guide at step 1;
  if your guide was renamed or merged into another one, the guide that took its place opens.

## Reporting a problem

Open an [issue](https://github.com/modhollow/zero-dollar-xp/issues) with the guide name and step number, a
screenshot, and your level, race and class.

## Building from source

The files in `addon/` are generated. You only need this section if you want to change the guides.

### Requirements

- Python 3.12 or newer (the files were built with Python 3.13; older versions add up floating-point numbers
  differently and give other guides). The zone data decoder also needs `cbor2` (`pip install cbor2`), and the
  dungeon check needs `lupa` (`pip install lupa`) for its Lua compile step.
- For the zone guides: the **installed addon data**, that is the `QuestieDB`, `Questie` and `RXPGuides`
  folders from `World of Warcraft/_forever_/Interface/AddOns` (copies are fine; nothing in them is run).
- For the dungeon guides: a **QuestieDB source checkout** (`git clone https://github.com/Questie/QuestieDB`;
  the current files were built from commit `46d104c`, QuestieDB 1.1.7) and the Questie addon folder.
- bash (Linux, macOS, or Git Bash / WSL on Windows) for the build scripts.

In the commands below, `ADDONS` is your `_forever_/Interface/AddOns` folder (or a copy of it).

### Zone guides

```sh
ADDONS="/path/to/World of Warcraft/_forever_/Interface/AddOns"

# 1. Decode the database that ships inside the QuestieDB addon into JSON (a few seconds)
mkdir -p build/db
python3 generator/zones/decode.py "$ADDONS/QuestieDB/QuestieDB_Forever.toc" build/db

# 2. Plan and write the guides of both continents (deterministic; about 50 minutes with CZG_JOBS=3 and
#    CZG_CACHE set: each guide's final build is chosen from several route searches, which then run on the
#    worker processes too; without CZG_CACHE they run in one process and the build takes longer)
bash generator/zones/build.sh build/db "$ADDONS/QuestieDB" "$ADDONS/Questie" "$ADDONS/RXPGuides" build/zones
```

`build/zones/CustomZoneGuides.lua` is the guide file; `log.txt`, `report.json`, `chain.json` and `flow.txt`
describe the plan (`flow.txt` is the 1-60 run from each starting zone, printed by `flowsim.py`).

Settings (environment variables):

| Variable | Meaning |
|---|---|
| `CZG_CACHE=<dir>` | Keep every planning and zone build on disk, so a rerun with unchanged inputs is fast. Unset or empty: no cache |
| `CZG_ONLY="Zone A,Zone B"` | Build only these zones (a quick test; the cross-guide rules are off). Run `generate.py` directly for this, as `build.sh` clears it |
| `CZG_JOBS=<n>` | Worker processes for the planning builds (default: one per core; 1 = none). The guides are the same for any value |
| `CZG_ROUTE_TRIES=<n>` | Route searches the final build of each guide makes besides the plain one (default 6; 0 = only the plain one, a quicker build; `build.sh` clears it). With `CZG_CACHE` set they run on the worker processes too |
| `CZG_CONFIG=<files>` | Zone configuration files to use instead of `kalimdor_all.json` |
| `RXP_DIR=<dir>` | The RXPGuides folder, when running `generate.py` directly (`build.sh` sets it from its fourth argument) |
| `CZG_DUNGEON_GUIDES=<file>` | The dungeon guide file the zone guides take their dungeon parts from (default `addon/CustomDungeonGuides.lua`). When both change, build the dungeon guides first |

Running the generator directly: `PYTHONHASHSEED=0 python3 generator/zones/generate.py <data-dir> <questiedb-dir> <questie-dir> <out-dir>`
(`build.sh` sets `PYTHONHASHSEED=0` and clears the other settings; set `RXP_DIR` yourself).

`report.json` and `chain.json` list every file a build read, with its SHA-1, and the QuestieDB, Questie and
RXPGuides versions; line 4 of the guide file carries two hashes over those files.

Data the quest database does not hold lives in two files next to the generator: `kalimdor_all.json` (Kalimdor
zones, flight points, hand-written notes, chain rules) and `who_and_when.json` (which NPCs may be hostile and when
the game gives a quest, and spawn records that are not where an NPC or object stands; every entry says where the
fact comes from). `xp_tracker.lua` is copied into the guide file.
`trainers.json` (made from the decoded database by `python3 generator/zones/trainer_data.py build/db`) lists the
Alliance class trainers and the class teleports: the guides place optional class training steps and teleport notes
on the way, filtered by class. They are not in the plan's numbers, which stay the same for every class.

### Reproducing a release

`generator/zones/inputs.lock` lists every file the zone guides of a release were built from, with its SHA-1, and
the addon versions. QuestieDB can change its data without changing its version number, so the hashes decide.
Check your copies before a build (`build.sh` does this too, before and after the build, and warns):

```sh
python3 generator/zones/inputs_lock.py check generator/zones/inputs.lock build/db "$ADDONS/QuestieDB" "$ADDONS/Questie" "$ADDONS/RXPGuides"
```

If it lists differences, the guides you build will differ from the release. The QuestieDB and Questie files of a
release, and the decoded database, are attached to that release as `zone-inputs-vX.Y.zip`. After a release build,
`inputs_lock.py write generator/zones/inputs.lock <build-out-dir> "$ADDONS/QuestieDB"` writes the lock.

### Dungeon guides

```sh
bash generator/dungeons/build.sh /path/to/QuestieDB "$ADDONS/Questie" build/dungeons

# optional: check the finished file (parser rules, a strict replay for every race and class, database places)
python3 -I generator/dungeons/verify_dungeons.py build/dungeons/CustomDungeonGuides.lua build/dungeons/data \
    /path/to/QuestieDB "$ADDONS/Questie" "$ADDONS/RXPGuides"
```

The check compiles the guide file only when `lupa` is installed for that Python; `-I` ignores packages installed
with `pip install --user`, so install `lupa` for all users or leave out `-I`. Without it the summary says the file
was not compiled.

`build.sh` first converts the QuestieDB checkout to JSON with `qdb_static.py` (it reads the Lua files as text and
runs none of them), then writes `CustomDungeonGuides.lua`, `DUNGEON-GUIDES.md` (an overview of every guide and
what it leaves out) and `dungeon_plan.json`. A dungeon with more than one run is planned as one route and then cut
into a guide per run (and per wing, `WING_GUIDES` in `dq_config.py`), linked by `#next`; each guide's header also
names its dungeon (`#zdxdungeon`), which the zone guide build reads to put the dungeon's guides together again as one
dungeon part. The check replays linked guides as one. Settings per dungeon and quest are in `dq_config.py`; NPC verdicts
(who talks to an Alliance character, and on what condition) are in `confirm_data/` (`DQ_CONFIRM=<dir>` reads them
from another folder).

### Release zip

`installer/` holds `Install.bat`, `Uninstall.bat`, `install.ps1` and the `README.txt` that goes into the zip.
The release zip is that folder, the two licence texts and a `files/` folder with the three files from `addon/`:

```
ZeroDollarXP/
  Install.bat  Uninstall.bat  install.ps1  README.txt  LICENSE.txt  LICENSE-AdaptiveQuests.txt
  files/  CustomZoneGuides.lua  CustomDungeonGuides.lua  AdaptiveQuests.lua
```

`python3 tools/make_release.py --date YYYY-MM-DD` builds `ZeroDollarXP.zip` from the checkout, the same bytes
every time, and prints its SHA-256. It refuses files with the wrong line endings and a `README.txt` whose
"This build is from" date is not the given date, so set that line first.

Run from a clone of this repository, `installer/Install.bat` installs straight from `addon/` when there is no
`files/` folder next to it.

## Repository layout

```
addon/                 the three files that go into the RXPGuides folder
  LICENSE-AdaptiveQuests.md
installer/             Windows installer and the README of the release zip
generator/zones/       zone guide generator (generate.py, build.sh, decode.py, flowsim.py, inputs_lock.py, xp_tracker.lua, data files)
generator/dungeons/    dungeon guide generator (generate_dungeons.py, dq_*.py, qdb_static.py, verify_dungeons.py, ...)
tools/                 make_release.py (the release zip)
LICENSE                GPLv3
NOTICE.md              credits and licences in detail
```

## Licence

- Everything in this repository **except `addon/AdaptiveQuests.lua`** is under the
  **GNU General Public License v3** ([LICENSE](LICENSE)). The guides are made from QuestieDB data, which is GPLv3.
- **`addon/AdaptiveQuests.lua`** is a module for RXPGuides and is under
  **Creative Commons Attribution-NonCommercial-ShareAlike 4.0** (CC BY-NC-SA 4.0), the licence of RXPGuides
  itself ([addon/LICENSE-AdaptiveQuests.md](addon/LICENSE-AdaptiveQuests.md)). Credit: RestedXP (RXPGuides).

See [NOTICE.md](NOTICE.md) for details.

## Credits

- **QuestieDB** and **Questie** by the Questie team: the quest, NPC, object and item data, drop tables and
  corrections the guides are built from (GPLv3). <https://github.com/Questie/QuestieDB>
- **RXPGuides** by **RestedXP**: the addon these guides run in, its guide format and flight data
  (CC BY-NC-SA 4.0).
- Facts not in the database (quest timers, NPC positions, how some quests work) are taken from public pages such
  as warcraft.wiki.gg and classicdb.ch, named in the generator's notes where they are used.

## Disclaimer

Independent project, not made or endorsed by RestedXP or the Questie team. It is not affiliated with Blizzard
Entertainment; World of Warcraft is a trademark of Blizzard Entertainment. The guides are free and come with no
warranty (see the licences).
