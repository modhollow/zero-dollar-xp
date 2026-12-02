Zero Dollar XP: free leveling and dungeon guides for WoW Forever (Alliance)
===========================================================================

What this is
------------
Three add-on files for the free RestedXP Guides add-on (RXPGuides), made for WoW Forever, Alliance only:

  CustomZoneGuides.lua     39 leveling guides, one or two per zone, on both continents, linked 1-60.
  CustomDungeonGuides.lua  37 dungeon quest guides for 27 dungeons, one per run, numbered in play order
                           (group "Zero Dollar XP Dungeon Quests (A)").
  AdaptiveQuests.lua       Makes guide steps follow your real quest log, and shows:
                             - a red line when a talk NPC is hostile to you or a quest is not offered
                               (the step is set aside, not skipped for good);
                             - "At your level about N XP each" on kill steps and hand-ins;
                             - a line when you open a guide saying how its plan fits your level.

Steps adapt to your race and class by themselves. Nothing to set.

This build is from 1 December 2026. It has been checked with the add-on's own code outside the game
and played in part. Please report anything that looks wrong.

You need
--------
- WoW Forever with RestedXP Guides (RXPGuides) installed. Made against RXPGuides v4.11.40.
  The version is on the bottom bar of the guide window.
- Questie is recommended (not required).

Install (1 minute)
------------------
1. Right-click the zip > Properties > tick "Unblock" (bottom of the General tab) > OK.
   This stops the "Windows protected your PC" warning. Then right-click the zip > Extract All.
2. Close World of Warcraft.
3. Double-click Install.bat.
   - It finds your WoW Forever RXPGuides folder by itself (or asks you to pick the World of Warcraft folder),
     backs up your current files, copies the three files in and tells the add-on to load them.
   - If Windows asks for administrator rights, say Yes (the game is usually under Program Files).
   - If you skipped step 1 and Windows shows "Windows protected your PC": More info > Run anyway.
4. Start the game. The guides are under "Zero Dollar XP Zone Guides (A)" (Eastern Kingdoms and Kalimdor) and
   "Zero Dollar XP Dungeon Quests (A)" in the guide list. Start with your starting zone; each guide loads the next.

To remove everything again: double-click Uninstall.bat (it takes the guides out of RXPGuides again).
To see what Install.bat would change without changing anything, run it from a command prompt as:  Install.bat -WhatIf

Install by hand (Mac, or if Install.bat does not work)
------------------------------------------------------
1. Copy the three files from "files" into  World of Warcraft\_forever_\Interface\AddOns\RXPGuides
2. Open RXPGuides.toc, RXPGuides_Vanilla.toc, RXPGuides_TBC.toc and RXPGuides_Mists.toc in a text editor.
   In each: under the line  functions.lua  add a line  AdaptiveQuests.lua
   and at the very end add these two lines:
     CustomZoneGuides.lua [AllowLoadGameType camelot]
     CustomDungeonGuides.lua [AllowLoadGameType camelot]
3. Start the game (a /reload is not enough the first time).

When RXPGuides updates
----------------------
An update of the add-on replaces its .toc files, so the guides vanish from the list. Run Install.bat again.

Useful commands
---------------
  /rxpa          adaptive-step settings and status
  /rxpa never    turn off all automatic step skipping, if something looks wrong
  /rxpa xp off   hide the "at your level" XP lines (/rxpa xp on to show them)
  /rxpxp         XP you got against the guide's plan (/rxpxp kills, /rxpxp all, /rxpxp reset)

Things to know
--------------
- Some quests are new in Forever and their data is thin. Steps for quests the game might not offer,
  or NPCs that need a reputation, are side steps that cannot hold the guide; they say what they need.
- Blackmaw Hold (Azshara) and its furbolgs need Timbermaw Hold Neutral. They are hostile before that.
- Known issues in this build:
  * Mount Hyjal: the only recorded way in is the flight from Everlook (Winterspring) to Tainted Foothills.
    If the flight is not offered on your first visit, skip Hyjal and go on to Silithus.
  * Zephras Isle: if the Constable does not offer his two quests, leave the island on the skycutter at the dock (65.8, 83.4).
  * Zone quests alone do not carry you to 60. Each guide's last step says how much XP the next guide expects
    and names other guides and dungeons that fit the gap.
- The guides keep your progress per guide. A new build of the file restarts each changed guide at step 1.

Uninstall
---------
Double-click Uninstall.bat. By hand: delete the three files and remove the lines added to the .toc files.

Reporting a problem
-------------------
Open an issue on the project page (below) with: the guide name and step number, a screenshot,
your level, race and class.

Licence and credits
-------------------
Free and open source. Source code and issue tracker: https://github.com/modhollow/zero-dollar-xp
  CustomZoneGuides.lua, CustomDungeonGuides.lua and the installer: GPLv3.
  AdaptiveQuests.lua: CC BY-NC-SA 4.0 (it is a module for RXPGuides, which uses that licence).
Quest data from QuestieDB by the Questie team (GPLv3). RXPGuides is made by RestedXP.
Licence texts: LICENSE.txt (GPLv3) and LICENSE-AdaptiveQuests.txt (CC BY-NC-SA 4.0,
https://creativecommons.org/licenses/by-nc-sa/4.0/).
Independent project, not made or endorsed by RestedXP or the Questie team.
