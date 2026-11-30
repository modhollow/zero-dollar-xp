# Notice

Zero Dollar XP: free leveling and dungeon guides for the RXPGuides addon on WoW Forever (Alliance).
<https://github.com/modhollow/zero-dollar-xp>

Independent project, not made or endorsed by RestedXP or the Questie team.
It is not affiliated with Blizzard Entertainment. World of Warcraft is a trademark of Blizzard Entertainment.

## Licences

| Part | Licence |
|---|---|
| Everything in this repository except `addon/AdaptiveQuests.lua` (the zone and dungeon guide files, the generators, the installer, the documentation) | GNU General Public License v3, see [LICENSE](LICENSE) |
| `addon/AdaptiveQuests.lua` | Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International, see [addon/LICENSE-AdaptiveQuests.md](addon/LICENSE-AdaptiveQuests.md) |

## Credits

### QuestieDB and Questie (GPLv3)

The guides are generated from the quest, NPC, object and item data of **QuestieDB** and from **Questie**'s
corrections (quest blacklist, drop tables, quest XP tables, Forever corrections), by the Questie team.
QuestieDB and Questie are licensed under the GNU General Public License v3; the generated guide files are
released under the same licence.

- QuestieDB: <https://github.com/Questie/QuestieDB>
- Questie: <https://github.com/Questie/Questie>

### RXPGuides by RestedXP (CC BY-NC-SA 4.0)

The guides are written in the guide format of **RXPGuides** by **RestedXP** and run inside that addon. The zone
generator reads the addon's flight data (`DB/forever/flightData.lua`) to measure flights.
`AdaptiveQuests.lua` hooks into the addon's own functions and follows its code; it is licensed under
CC BY-NC-SA 4.0, the licence of RXPGuides, with credit to RestedXP.

- RestedXP: <https://www.restedxp.com>

### Other sources

Facts the database does not hold (quest time limits, positions of a few NPCs, how some scripted quests work) come
from public pages such as warcraft.wiki.gg, classicdb.ch and dungeon guides on the web; each such note in
`generator/` names where it comes from.
