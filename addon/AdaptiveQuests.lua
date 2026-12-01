-- Zero Dollar XP: AdaptiveQuests.lua, a module for the RXPGuides addon by RestedXP (WoW Forever).
-- Licence: CC BY-NC-SA 4.0, as RXPGuides itself (see LICENSE-AdaptiveQuests.md); credit: RestedXP (RXPGuides).
-- Independent project, not made or endorsed by RestedXP or the Questie team.

--[[
AdaptiveQuests.lua (v5) - live quest-state adaptation for RXPGuides

Problem this solves
  Stock RXP evaluates quest conditions (.isOnQuest, .isQuestTurnedIn,
  .isQuestComplete, .questcount, .requires quest, negative quest IDs on
  .turnin/.complete, .accept flag 0x2, .skipOnQuest) once, when a step becomes
  active. If the condition fails the step is marked completed and the guide
  moves on for good. A .complete/.turnin for a quest that is not in your log
  just sits there with no hint that you never had the quest.

What this module does
  1. Missing-quest detection on the active step and a few steps ahead. The
     element gets a red marker, and the guide's own pickup step (following
     prerequisite gates back to the first missing link) is added to your
     active steps as a sticky "Recovery" step.
  2. A backlog instead of a permanent skip. Steps skipped because a quest was
     missing are remembered with the condition that would make them valid,
     and come back (lowest step first) when that condition becomes true.
  3. Live checks, debounced, on quest accept / turn-in / abandon / log update
     and level-up. State is saved per character, keyed by the guide's stable
     step IDs, so it survives /reload and guide reloads.
  4. During the first seconds after a loading screen, quest-based step skips
     are held back instead of applied, because the quest log is unreliable.

Added in v3: what only the game knows (the quest data cannot tell)
  5. A "talk to" NPC that is hostile to you. When the NPC of an active step is
     targeted, moused over or shows a nameplate and the game reports it as
     hostile, the step says so in red and, a few seconds later, is set aside.
     It is not done: it comes back when that NPC is seen not hostile, when a
     reputation rank goes up, or when you get one of its quests another way.
     Later steps at the same NPC are set aside without another trip.
  6. A pickup the game refuses. When a quest window is open on the step's
     quest giver and a quest the step wants is not offered, the step says so,
     that one pickup is set aside so the rest of the step can finish, and it
     comes back on level-up, on a reputation rank going up, or when a quest
     window offers it. The addon's own .isQuestOffered skip is recorded the
     same way, and so are the game's "not high enough level" messages.
  7. Steps that need a quest whose pickup is set aside stay hidden (their
     parts for that quest complete themselves) and come back with the quest.
  8. Level: a pickup whose required level a guide file registered
     (RegisterQuestLevels or RegisterQuestInfo) and the generator's "reach level N"
     steps show "Needs level N, you are level M".
  9. Standing at a step's pin for a while with its NPC never seen and no
     window opened gives a one-line hint; skipping the step by hand then sets
     it aside instead of dropping it. Whether an NPC is there cannot be asked
     of the game, so this is a hint and nothing more.
  Nothing here acts for the player: no targeting, no clicks, no protected
  calls. Every game function is looked up when used and called through pcall.

Added in v4: XP at the character's real level (guides with the generator's
plan export, addon.czgPlan; every other guide is left alone)
  10. Every kill or collect step says what a kill pays at your level next to
      the plan's figure ("At your level (52): about 85-104 XP each (planned
      164 at 47)"), grey and poor mobs said plainly; every counted hand-in
      gives the quest XP at your level by the game's rule; the closing step
      says where you stand against the next guide. All of it is recomputed
      on level-up, with the generator's own formulas.
  11. Opening a guide, and every level-up, gives one chat line: the plan's
      level against yours, what kills and quests of the rest of the guide
      pay, whether that still beats grinding, and a guide planned for your
      level when this one no longer fits. /rxpa xp shows it again;
      /rxpa xp off | on hides or shows the XP lines.

Added in v5: steps done out of order, and the chain of guides
  12. A pickup whose pre-quest was skipped says so before the walk to it
      (one red line, one chat line naming the quest and its step). The
      pre-quest's step comes back as a Recovery step when going back pays
      at least three quarters of what grinding would; otherwise the pickups
      that need it are set aside and come back if it is done after all.
      A pre-quest in another guide, or in none, is named with its guide or
      its giver. A quest the game will not offer any more (its exclusive
      partner or the quest its breadcrumb leads to is done) is never brought
      back. Every pickup shows the level it needs. /rxpa pre lists what
      waits in the rest of the guide.
  13. The closing step names the guide the addon will really open next: the
      first of the guide's "#next" list it still offers this character
      (a guide above its "#maxlevel" is passed over).
  14. "Reach level N" steps say how many kills of your level that takes, and
      how many with your rested XP. /rxpa go <zone | level> opens the guide
      of a zone, or the chain guide for a level.

Modes (settings panel, or /rxpa adapt | skip | never)
  adapt  default, described above
  skip   stock RXP behaviour, module inactive
  never  quest-based step conditions never auto-skip a step; the red lines of
         5, 6 and 8 still show, but nothing is set aside

For guide files
  #hostileok on a step: its NPC is meant to look hostile (a disguise, a duel);
      the hostile check leaves the step alone. "#czgtry note" does the same.
  #czgtry / #czgnote (written by the zone-guide generator): an optional pickup
      marked #czgtry is never pulled back as a Recovery step by a missing
      quest, and #czgnote steps (arrival, level, closing) never come back.
  addon.adaptive.RegisterQuestLevels({[questId] = level, ...}) at file scope.
  addon.adaptive.RegisterQuestInfo({[questId] = {p, g, pa, l, x, b, gd, w}, ...}):
      what the game checks before it offers each quest (see "Prerequisites
      the player skipped" below); without it Questie's database is used.

Slash: /rxpa  (status | adapt | skip | never | ignore <id> | unignore <id> | clear | rescan | pre | xp [on|off] | go <zone|level>)

Load after functions.lua and before GuideLoader.lua (see RXPGuides.toc).
]]

local _, addon = ...
local fmt, tinsert, ipairs, pairs, type, tonumber = string.format, table.insert, ipairs, pairs, type, tonumber
local abs = math.abs

local A = {}
addon.adaptive = A

local MARK = " |cffff6060[not in quest log]|r"
local MARK_PATTERN = MARK:gsub("%p", "%%%0")
local RECOVERY_TITLE = "|cffff9933Recovery|r"
local MAX_SURFACED = 3    -- never add more than this many extra sticky steps
local MAX_CHAIN_DEPTH = 6
local LOOKAHEAD = 8       -- steps ahead of the current one that are checked
local GRACE = 5           -- seconds after a loading screen before judging
local NOTE_COLOR = "|cffff4040"
local SETASIDE_DELAY = 4  -- seconds a red line stays on screen before its step part is set aside
local DIRECT_GAP = 2      -- a quest window opening this long after any other quest window event is a new conversation
local PASSING_WINDOW = 300 -- an NPC seen friendly this many seconds ago and hostile now is not a reputation matter
local HINT_RANGE = 10     -- yards from the pin that count as "standing at it"
local HINT_AFTER = 25     -- seconds there, NPC never seen, before the hint shows

---------------------------------------------------------------------------
-- Saved state (per character, inside RXPCData)
---------------------------------------------------------------------------
local pruned
local function DB()
    if not RXPCData then return end
    local d = RXPCData.adaptiveQuests
    if type(d) ~= "table" then
        d = {}
        RXPCData.adaptiveQuests = d
    end
    if d.mode == "off" then d.mode = "skip" end
    if d.mode ~= "skip" and d.mode ~= "never" then d.mode = "adapt" end
    d.ignore = d.ignore or {}
    d.guides = d.guides or {}
    if d.version ~= 3 then -- v1 keyed by step number; v2 builds before the fingerprint check
        d.guides = {}
        d.dismissed = nil
        d.version = 3
    end
    if not pruned then
        pruned = true
        for k, v in pairs(d.guides) do
            if type(v) ~= "table" or next(v) == nil then d.guides[k] = nil end
        end
        -- The custom guide file stamps RXPCData.czgBuild and empties d.guides when its guides
        -- change. Pickups dismissed by hand are keyed by guide name too, so they go with it.
        local build = RXPCData.czgBuild
        if d.build ~= build then
            d.dismissed = nil
            d.build = build
        end
    end
    return d
end

-- Guide header "#adaptive off" (module inactive for that guide) or "#adaptive norecover"
-- (backlog + loading grace only: no Recovery steps, no look-ahead, and "never" mode is not applied).
local function GuideOpt(guide)
    guide = guide or addon.currentGuide
    local v = guide and guide.adaptive
    return type(v) == "string" and v:lower() or nil
end

local function Mode()
    local d = DB()
    if not d then return "skip" end
    local opt = GuideOpt()
    if opt == "off" then return "skip" end
    if opt == "norecover" and d.mode == "never" then return "adapt" end
    return d.mode
end

function A.Enabled() return Mode() ~= "skip" end

local function GuideKey(guide)
    guide = guide or addon.currentGuide
    if not guide then return end
    return guide.key or fmt("%s\\%s", guide.group or "", guide.name or "")
end

local function Entries(guide)
    local d, key = DB(), GuideKey(guide)
    if not (d and key) then return end
    d.guides[key] = d.guides[key] or {}
    return d.guides[key]
end

local function Print(msg, ...)
    addon.comms.PrettyPrint("|cff33ff99[Adaptive]|r " .. msg, ...)
end

-- The quest log is not reliable for a few seconds after login/loading screens.
local readyAt = math.huge
function A.IsReady() return GetTime() >= readyAt end

---------------------------------------------------------------------------
-- Guarded game calls. Every game function used by the v3 features goes
-- through Game(): a function the client does not have, or one that raises,
-- reads as nil, and the feature that needed it stays silent.
---------------------------------------------------------------------------
local function Clean(v)
    -- ask before anything else is done with the value: a secret value may not even be compared
    if type(addon.IsSecretValue) == "function" and addon.IsSecretValue(v) then return nil end
    return v
end

local function Game(name, ...)
    local f = _G[name]
    if type(f) ~= "function" then return nil end
    local ok, a, b = pcall(f, ...)
    if not ok then return nil end
    return Clean(a), Clean(b)
end

local function NameOf(unit)
    local n = Game("UnitName", unit)
    if type(n) == "string" and n ~= "" then return n end
end

-- The v3 watchers run from game events and timers. A mistake in them must never interrupt
-- play, so they run protected; the first error after a login or /reload is shown once so it can be reported.
local function Guard(fn, ...)
    local ok, err = pcall(fn, ...)
    if not ok then
        A.errorCount = (A.errorCount or 0) + 1
        if not A.lastError then
            A.lastError = tostring(err)
            pcall(Print, "internal error in the new step checks (shown once, the guide keeps working): %s", A.lastError)
        end
    end
end

local function Later(delay, fn, ...)
    local n, args = select("#", ...), {...}
    C_Timer.After(delay, function() Guard(fn, unpack(args, 1, n)) end)
end

-- The level-up event can arrive before UnitLevel changes.
local levelSeen = 0
local function Level()
    local l = tonumber(Game("UnitLevel", "player")) or 0
    return l > levelSeen and l or levelSeen
end

--[[ Is this unit hostile to the player?  true / false / nil (cannot tell)
  UnitReaction(unit, "player"): 1-3 hated/hostile/unfriendly (will not talk), 4 neutral, 5-8 friendly.
  UnitIsEnemy("player", unit) is the fallback when UnitReaction is missing.
  "Attackable" is deliberately not enough: neutral (yellow) quest givers such as the goblin
  towns are attackable and still talk, so UnitCanAttack is only used to confirm, never to decide.
  Players, pets and corpses are never judged.                                              ]]
local function UnitHostile(unit)
    if not Game("UnitExists", unit) then return nil end
    if Game("UnitIsPlayer", unit) or Game("UnitPlayerControlled", unit) or Game("UnitIsDead", unit) then return nil end
    local friend = Game("UnitIsFriend", "player", unit)
    local reaction = Game("UnitReaction", unit, "player")
    if type(reaction) == "number" then
        if reaction >= 4 then return false end
        if friend then return nil end           -- the two calls disagree: do not guess
        return true
    end
    if type(_G.UnitIsEnemy) == "function" then
        local enemy = Game("UnitIsEnemy", "player", unit)
        if not enemy then return false end
        if friend then return nil end
        -- an "enemy" the game says cannot be attacked is contradictory without UnitReaction
        if type(_G.UnitCanAttack) == "function" and not Game("UnitCanAttack", "player", unit) then return nil end
        return true
    end
    return nil
end

---------------------------------------------------------------------------
-- Step identity. step.index changes whenever the guide is reloaded with
-- different filters, so saved entries use step.stepId (stable per guide line).
---------------------------------------------------------------------------
local stepMaps = setmetatable({}, {__mode = "k"})

local function StepKey(step)
    return step.stepId or ("i" .. tostring(step.index))
end

local function StepMap(guide)
    local m = stepMaps[guide]
    local steps = guide.steps
    if m and m.n == #steps and m.first == steps[1] and m.last == steps[#steps] then return m end
    m = {n = #steps, first = steps[1], last = steps[#steps], byKey = {}}
    for i, step in ipairs(steps) do
        local k = step.stepId or ("i" .. i)
        if m.byKey[k] == nil then m.byKey[k] = i end
    end
    stepMaps[guide] = m
    return m
end

local function IndexOf(guide, key)
    return key ~= nil and StepMap(guide).byKey[key] or nil
end

local function ActiveSteps()
    return addon.RXPFrame and addon.RXPFrame.activeSteps or {}
end

---------------------------------------------------------------------------
-- Live quest state
---------------------------------------------------------------------------
-- Conv applies the guide's quest conversion and mirror IDs, like .turnin does.
local function Conv(id)
    id = tonumber(id)
    if not id then return end
    return addon.GetQuestId(abs(id), nil, true)
end
local function OnQuest(id) id = Conv(id) return id and addon.IsOnQuest(id) and true or false end
local function TurnedIn(id, account) id = Conv(id) return id and addon.IsQuestTurnedIn(id, account) and true or false end
local function ReadyToTurnIn(id)
    id = Conv(id)
    return id and addon.IsOnQuest(id) and addon.IsQuestComplete(id) and true or false
end
-- .isOnQuest in the engine checks the raw ID only; match that for backlog conditions.
local function RawOnQuest(id)
    id = tonumber(id)
    return id and addon.IsOnQuest(abs(id)) and true or false
end
local function QName(id)
    local cid = Conv(id)
    local name = cid and addon.GetQuestName and addon.GetQuestName(cid)
    if not (name and name ~= "") then
        -- the client has not loaded that quest yet: the guide file's plan has its name
        local p = addon.czgPlan
        local q = type(p) == "table" and type(p.quests) == "table" and p.quests[abs(tonumber(id) or 0)]
        name = type(q) == "table" and type(q.n) == "string" and q.n or nil
    end
    return name and name ~= "" and name or fmt("quest %d", tonumber(id) or 0)
end

-- Questie's database functions take the quest id as their only argument: QuestieDB.GetQuest(questId).
local function QuestieQuest(id)
    local db = addon.questieDB
    if not (type(db) == "table" and type(db.GetQuest) == "function") then return nil end
    local ok, q = pcall(db.GetQuest, id)
    return ok and type(q) == "table" and q or nil
end

local function Repeatable(id)
    local db = addon.questieDB
    if type(db) == "table" and type(db.IsRepeatable) == "function" then
        local ok, r = pcall(db.IsRepeatable, id)
        if ok then return r and true or false end
    end
    local q = QuestieQuest(id)
    return q and q.IsRepeatable and true or false
end

-- Prerequisites of quests (filled further down, in the "prerequisites" section): what the guide file
-- registers with A.RegisterQuestInfo, else Questie's database. One table, so the main chunk keeps its locals.
local PRE = {info = {}, crumbs = {}, note = setmetatable({}, {__mode = "k"}), seen = setmetatable({}, {__mode = "k"}), stamp = 0}
A.prereq = PRE      -- for the tests and for other files

---------------------------------------------------------------------------
-- Guide index: which steps accept / turn in which quests, and which
-- labelled steps other steps depend on (#requires).
---------------------------------------------------------------------------
local ACCEPT = {accept = true, daily = true, acceptmultiple = true}
local TURNIN = {turnin = true, dailyturnin = true, turninmultiple = true}
local QUEST_PART = {accept = true, daily = true, acceptmultiple = true, turnin = true,
                    dailyturnin = true, turninmultiple = true, complete = true}
local indexCache = setmetatable({}, {__mode = "k"})

local function BuildIndex(guide)
    local idx = indexCache[guide]
    local steps = guide.steps or {}
    if idx and idx.n == #steps and idx.first == steps[1] and idx.last == steps[#steps] then return idx end
    idx = {accept = {}, turnin = {}, required = {}, n = #steps, first = steps[1], last = steps[#steps]}
    local requiredLabels = {}
    for i, step in ipairs(steps) do
        if type(step.requires) == "string" then
            for label in step.requires:gmatch("%s*([^;]+)%s*") do requiredLabels[label] = true end
        end
        for _, el in ipairs(step.elements or {}) do
            local kind = (ACCEPT[el.tag] and "accept") or (TURNIN[el.tag] and "turnin")
            if kind then
                for _, qid in ipairs(el.ids or {el.questId}) do
                    qid = tonumber(qid)
                    if qid then
                        qid = abs(qid)
                        idx[kind][qid] = idx[kind][qid] or {}
                        tinsert(idx[kind][qid], i)
                    end
                end
            end
        end
    end
    for i, step in ipairs(steps) do
        if step.label and requiredLabels[step.label] then idx.required[i] = true end
    end
    indexCache[guide] = idx
    return idx
end

-- Occurrence nearest to (and before) the current step, else the first one.
local function NearestBefore(list, current)
    if not list then return end
    local best
    for _, i in ipairs(list) do
        if i < current then best = i end
    end
    return best or list[1]
end

-- Quest gates the guide declares on a step that are not satisfied right now.
local function StepGates(step)
    local gates = {}
    for _, el in ipairs(step.elements or {}) do
        if el.tag == "isQuestTurnedIn" and not el.reverse and el.questIds then
            local any
            for _, id in ipairs(el.questIds) do any = any or TurnedIn(id, el.account) end
            if not any then tinsert(gates, el.questIds[1]) end
        elseif el.tag == "isOnQuest" and not el.reverse and el.questIds then
            local any
            for _, id in ipairs(el.questIds) do any = any or RawOnQuest(id) end
            if not any then tinsert(gates, el.questIds[1]) end
        elseif el.tag == "isQuestComplete" and not el.reverse and el.questId then
            if not ReadyToTurnIn(el.questId) then tinsert(gates, el.questId) end
        end
    end
    return gates
end

-- A stable description of a step, to notice when a guide file was regenerated and ids moved.
local function Fingerprint(step)
    for _, el in ipairs(step.elements or {}) do
        local id = el.questId or (el.questIds and el.questIds[1]) or (el.ids and el.ids[1])
        if id and el.tag then return el.tag .. ":" .. tostring(id) end
    end
    return ""
end

-- Pre-quests of `id` not handed in yet: every missing one of a group, every option of a single list
-- when none of them is done (Resolve takes the first option the guide can reach).
local function QuestiePrereqs(id, out)
    local single, group = PRE.Pre(id)
    if group then
        for _, p in ipairs(group) do
            if not PRE.Done(p) then tinsert(out, abs(p)) end
        end
    end
    if single and single[1] then
        local any
        for _, p in ipairs(single) do any = any or TurnedIn(p) end
        if not any then
            for _, p in ipairs(single) do tinsert(out, p) end
        end
    end
end

local function GuideDBPrereqs(guide, id, out)
    local group = (guide.group or ""):gsub("^%*", "")
    local qdb = addon.QuestDB and addon.QuestDB[group]
    local q = qdb and qdb[id]
    if not q then return end
    local prev = q.previousQuest
    if type(prev) == "number" then prev = {prev} end
    if type(prev) ~= "table" then return end
    if q.preQuestAny then
        for _, p in ipairs(prev) do if TurnedIn(p) then return end end
        if prev[1] then tinsert(out, prev[1]) end
    else
        for _, p in ipairs(prev) do
            if not TurnedIn(p) then tinsert(out, p) end
        end
    end
end

--[[ Work out the step the player should do next to get quest `id`.
Returns stepIndex, action ("accept"|"turnin"), questId, rootPrereq
  - quest in log   -> its turn-in step (used when resolving a prerequisite)
  - prereqs unmet  -> recurse into the first prerequisite the guide can resolve
  - otherwise      -> the guide's own accept step for it                    ]]
local function Resolve(guide, id, current, depth, seen)
    depth, seen = depth or 0, seen or {}
    id = tonumber(id)
    if not id or depth > MAX_CHAIN_DEPTH or seen[id] or TurnedIn(id) then return end
    -- a quest the game no longer offers (its exclusive partner, or what its breadcrumb leads to, is done)
    -- has no pickup worth bringing back
    if PRE.Gone(id) then return nil, nil, nil, nil, id end
    seen[id] = true
    local idx = BuildIndex(guide)

    if OnQuest(id) then
        return NearestBefore(idx.turnin[id], current), "turnin", id
    end

    local prereqs = {}
    local acceptIdx = NearestBefore(idx.accept[id], current)
    if acceptIdx and guide.steps[acceptIdx] then
        for _, p in ipairs(StepGates(guide.steps[acceptIdx])) do tinsert(prereqs, p) end
    end
    QuestiePrereqs(id, prereqs)
    GuideDBPrereqs(guide, id, prereqs)

    for _, p in ipairs(prereqs) do
        local s, action, qid = Resolve(guide, p, current, depth + 1, seen)
        if s then return s, action, qid, p end
    end

    if acceptIdx then
        local unmet = StepGates(guide.steps[acceptIdx])
        if unmet[1] then return nil, nil, nil, nil, unmet[1] end   -- locked behind a quest this guide cannot resolve
        return acceptIdx, "accept", id
    end
end

-- Is an accept for this quest waiting in a step that is active right now?
local origTitle = setmetatable({}, {__mode = "k"}) -- step -> original title (false = none); set on recovery steps

local function AcceptPendingInActive(id)
    for _, step in ipairs(ActiveSteps()) do
        for _, el in ipairs(step.elements or {}) do
            -- recovery steps don't count: the quest is still missing while one is showing
            if ACCEPT[el.tag] and not el.completed and origTitle[step] == nil then
                for _, q in ipairs(el.ids or {el.questId}) do
                    q = tonumber(q)
                    if q and abs(q) == id then return true end
                end
            end
        end
    end
    return false
end

-- Pickups known outside the current guide (only guides parsed since the last login or /reload).
local function OtherGuidePickup(guide, id)
    local list = addon.pickUpList and addon.pickUpList[id]
    if type(list) ~= "table" then return end
    local best
    for _, entry in ipairs(list) do
        if entry.name and (entry.group ~= guide.group or entry.name ~= guide.name) then
            if entry.group == guide.group then return entry end
            best = best or entry
        end
    end
    return best
end

---------------------------------------------------------------------------
-- Surfacing steps as sticky (the core "adapt instead of skip" mechanism)
---------------------------------------------------------------------------
local applied = setmetatable({}, {__mode = "k"})   -- step tables reset since the last login or /reload
local surfacedAt = setmetatable({}, {__mode = "k"})-- entry -> time it was surfaced
local stickyBefore = setmetatable({}, {__mode = "k"}) -- step -> whether it was sticky before the module touched it
-- v3: a side step (#completewith) closes by itself once the step it is tied to has been passed.
-- Brought back as a Recovery step for a pickup it would close again at once, so the tie is
-- taken off while it is on screen: step -> its completewith value.
local tieBefore = setmetatable({}, {__mode = "k"})

local function Retie(step)
    if tieBefore[step] ~= nil then
        step.completewith = tieBefore[step]
        tieBefore[step] = nil
    end
end

local function ResetStep(step)
    step.completed = nil
    step.hidewindow = nil
    for _, el in ipairs(step.elements or {}) do
        if not el.textOnly then
            el.completed = nil
            el.skip = nil
        end
    end
end

local function RestoreStep(step, e)
    step.sticky = e.wasSticky
    if origTitle[step] ~= nil then
        step.title = origTitle[step] or nil
        origTitle[step] = nil
    end
    Retie(step)
    applied[step] = nil
end

-- Re-apply sticky flags (needed after /reload or a guide reload). Runs before every SetStep.
local function ApplyFlags(guide)
    local entries = guide and Entries(guide)
    if not entries then return end
    -- flags left on cached step tables by an entry that no longer exists (mode change, /rxpa clear)
    for step in pairs(origTitle) do
        if step.index and guide.steps[step.index] == step then
            local e = entries[StepKey(step)]
            if not (e and e.surfaced) or not A.Enabled() then
                step.sticky = stickyBefore[step]
                step.title = origTitle[step] or nil
                origTitle[step], stickyBefore[step], applied[step] = nil, nil, nil
                Retie(step)
            end
        end
    end
    if not A.Enabled() then return end
    for key, e in pairs(entries) do
        local idx = IndexOf(guide, key)
        local step = idx and guide.steps[idx]
        if step and e.fp and e.fp ~= Fingerprint(step) then
            entries[key] = nil      -- the guide was regenerated and this id now names another step
            step = nil
        end
        if step and not e.surfaced then step = nil end
        if step then
            if not applied[step] then
                applied[step] = true
                ResetStep(step)
                surfacedAt[e] = surfacedAt[e] or GetTime()
            end
            if origTitle[step] == nil then
                origTitle[step] = step.title or false
                stickyBefore[step] = e.wasSticky
            end
            step.sticky = true
            step.title = fmt("%s (step %d)", RECOVERY_TITLE, idx)
            if (e.back or e.kind == "pickup") and step.completewith ~= nil and tieBefore[step] == nil then
                tieBefore[step] = step.completewith
                step.completewith = nil
            end
        end
    end
end

local refreshQueued, refreshAfterCombat, lastSetStep
function A.RequestRefresh(retries)
    if refreshQueued then return end
    refreshQueued = true
    C_Timer.After(0.1, function()
        refreshQueued = false
        local guide = addon.currentGuide
        if not guide or guide.empty then return end
        if InCombatLockdown() then
            refreshAfterCombat = true
            return
        end
        -- The engine is about to advance; a SetStep now would make it skip a step.
        if (addon.loadNextStep or addon.nextStep) and (retries or 0) < 50 then
            return A.RequestRefresh((retries or 0) + 1)
        end
        addon.SetStep(addon.GetGuideProgress(guide))
    end)
end

local function CountSurfaced(entries)
    local n = 0
    for _, e in pairs(entries) do if e.surfaced then n = n + 1 end end
    return n
end

-- Returns true, or false plus a reason ("cap" | "required" | "nostep").
local function Surface(guide, idx, entry)
    local entries = Entries(guide)
    local step = guide.steps[idx]
    if not (entries and step) then return false, "nostep" end
    local key = StepKey(step)
    local existing = entries[key]
    if existing and existing.surfaced then return true, "already" end
    if existing and existing.kind ~= "pickup" then return false, "gated" end   -- keep the backlog entry and its condition
    -- v3: the generator marks a pickup the game may refuse "#czgtry" and housekeeping steps "#czgnote".
    -- Such a pickup is optional by design: a missing quest must not pull it back as a Recovery step.
    if step.czgtry ~= nil or step.czgnote ~= nil then return false, "gated" end
    if BuildIndex(guide).required[idx] then return false, "required" end
    if CountSurfaced(entries) >= MAX_SURFACED then return false, "cap" end
    entry.surfaced = true
    entry.wasSticky = (existing and existing.wasSticky) or (step.sticky and true or nil)
    entry.fp = Fingerprint(step)
    entries[key] = entry
    surfacedAt[entry] = GetTime()
    RXPCData.stepSkip[idx] = nil
    ResetStep(step) -- now, so stale ticks are not mistaken for finished quest parts
    applied[step] = true
    A.RequestRefresh()
    return true
end

local function Unsurface(guide, key, e)
    local idx = IndexOf(guide, key)
    local step = idx and guide.steps[idx]
    e.surfaced = nil
    e.back = nil
    if step then
        RestoreStep(step, e)
        if e.wasSticky then RXPCData.stepSkip[idx] = true end
    end
end

-- Drop every recovery step and backlog entry for a guide.
local function ReleaseAll(guide)
    local entries = guide and Entries(guide)
    if not entries then return end
    for key, e in pairs(entries) do
        if e.surfaced then Unsurface(guide, key, e) end
        entries[key] = nil
    end
end

-- All quest parts (accept / turn in / complete) of a step are done.
local function QuestPartsDone(step)
    local any
    for _, el in ipairs(step.elements or {}) do
        if QUEST_PART[el.tag] and not el.textOnly then
            any = true
            if not el.completed then return false end
        end
    end
    return any or false
end

---------------------------------------------------------------------------
-- v3: pickups and steps that are set aside (not done, waiting to come back)
--
-- Extra fields an entry of any kind may carry:
--   rf     quest ids whose pickup in this step the game refused
--   at     character level at which the refused pickups are tried again
--   dq     quests this step has parts for whose pickup is set aside elsewhere
--   retry  something changed (reputation rank, the NPC was seen friendly,
--          /rxpa rescan): try the step again
--   back   the step is on screen again for that retry; it stays until it is
--          done or set aside again
-- Entry kinds added:
--   refused  the step waits only for its refused pickups (rf)
--   npc      the whole step waits for its NPC: npc = name, why = "hostile" or
--            "absent", ids = its pickups the character did not have,
--            lvl = character level when it was set aside
-- All of it lives in the per-guide entry table, so the existing pruning
-- (fingerprint, step gone, guide end, mode switch, new guide build) covers it.
---------------------------------------------------------------------------
A.questLevel = {}   -- quest id -> required level, registered by guide files; never saved

-- For guide files:  addon.adaptive.RegisterQuestLevels({[questId] = level, ...})
function A.RegisterQuestLevels(t)
    if type(t) ~= "table" then return end
    for id, lvl in pairs(t) do
        id, lvl = tonumber(id), tonumber(lvl)
        if id and lvl then A.questLevel[id] = lvl end
    end
end

local function Has(list, v)
    if type(list) ~= "table" then return false end
    for _, x in ipairs(list) do if x == v then return true end end
    return false
end
local function AddUnique(list, v) if not Has(list, v) then tinsert(list, v) end end
local function Drop(list, v)
    if type(list) ~= "table" then return end
    for i = #list, 1, -1 do if list[i] == v then table.remove(list, i) end end
end
local function AnyOnQuest(list)
    if type(list) ~= "table" then return false end
    for _, id in ipairs(list) do if RawOnQuest(id) then return true end end
    return false
end
local function Missing(id) return not (OnQuest(id) or TurnedIn(id)) end

-- Is the pickup of quest `id` set aside in this guide right now?
local function Deferred(guide, id)
    local entries = guide and Entries(guide)
    if not entries then return false end
    for _, e in pairs(entries) do
        if Has(e.rf, id) or (e.kind == "npc" and Has(e.ids, id)) or Has(e.pq, id) then return true end
    end
    return false
end

-- Is another step waiting because this NPC was hostile, with nothing since to suggest otherwise?
local function KnownHostile(guide, name, exceptKey)
    local entries = guide and name and Entries(guide)
    if not entries then return false end
    for key, e in pairs(entries) do
        if key ~= exceptKey and e.kind == "npc" and e.why == "hostile" and e.npc == name
            and not e.surfaced and not e.retry then
            return true
        end
    end
    return false
end

-- Level at which refused pickups are worth another try: the level the guide registered for
-- them when that is still ahead, otherwise the next level.
local function RetryLevel(ids)
    local lvl, at = Level(), nil
    for _, id in ipairs(ids) do
        local need = A.questLevel[id]
        local a = (need and need > lvl) and need or (lvl + 1)
        if not at or a < at then at = a end
    end
    return at or (lvl + 1)
end

-- Quests this step has work or a hand-in for whose pickup is set aside and still missing.
local function DeferredRest(guide, step)
    local out = {}
    for _, el in ipairs(step.elements or {}) do
        if (el.tag == "complete" or el.tag == "turnin") and el.questId and not el.ids then
            local id = abs(el.questId)
            if Missing(id) and Deferred(guide, id) then AddUnique(out, id) end
        end
    end
    return out
end

-- Remember that a step was passed with a part undone because quest `id` is set aside.
local function BacklogDeferred(guide, step, id)
    local entries = Entries(guide)
    if not (entries and step.index and guide.steps[step.index] == step) then return end
    local key = StepKey(step)
    local e = entries[key]
    if not e then
        entries[key] = {kind = "onquest", ids = {id}, wasSticky = step.sticky and true or nil, fp = Fingerprint(step)}
    elseif e.kind == "onquest" and not e.surfaced then
        AddUnique(e.ids, id)
    elseif not Has(e.rf, id) then
        e.dq = e.dq or {}
        AddUnique(e.dq, id)
    end
end

-- What an entry is about, for chat and /rxpa. For the kinds that existed before v3 this is the
-- name of the entry's first quest (the wording chat always had), or all of them with `all`.
local function Describe(e, all)
    local names = {}
    for _, id in ipairs(e.rf or {}) do AddUnique(names, QName(id)) end
    if e.kind == "npc" then
        tinsert(names, 1, tostring(e.npc or "?") .. (e.why == "hostile" and " was hostile" or " was not there"))
    elseif not names[1] then
        for _, id in ipairs(e.pq or e.ids or {e.qid}) do AddUnique(names, QName(id)) end
        if not all and not e.dq then return names[1] or QName(0) end
        for _, id in ipairs(e.dq or {}) do AddUnique(names, QName(id)) end
    end
    return table.concat(names, ", ")
end

---------------------------------------------------------------------------
-- v3: who a step talks to, and red notes inside a step
---------------------------------------------------------------------------
local nameCache = setmetatable({}, {__mode = "k"})

local function OriginalText(el)
    -- ReplaceColors keeps the guide's own text (with its RXP_ colour tags) in textReplaced[1]
    local t = type(el.textReplaced) == "table" and el.textReplaced[1]
    if type(t) ~= "string" then t = el.text end
    return type(t) == "string" and t or nil
end

--[[ Names a step talks to: {talk = set of NPC names, give = set of NPC and object names, first = name}
  talk: the step's .target names; without a .target, the names written in the friendly colour on a
        step that has a pickup or a hand-in.
  give: talk plus objects the step says to click (quest windows opened on an object show its name). ]]
local function StepNames(step)
    local c = nameCache[step]
    if c then return c end
    c = {talk = {}, give = {}}
    local function add(set, name)
        if type(name) ~= "string" then return end
        name = name:gsub("::%d+$", ""):gsub("^%s+", ""):gsub("%s+$", "")
        if name == "" or tonumber(name) then return end
        set[name] = true
        if set == c.talk then c.first = c.first or name end
    end
    local quest
    for _, el in ipairs(step.elements or {}) do
        if type(el.targets) == "table" then
            for _, t in ipairs(el.targets) do
                local name = t
                if type(addon.GetCreatureName) == "function" then
                    local ok, n = pcall(addon.GetCreatureName, t)
                    if ok and type(n) == "string" then name = n end
                end
                add(c.talk, name)
            end
        end
        if ACCEPT[el.tag] or TURNIN[el.tag] then quest = true end
    end
    if quest then
        for _, el in ipairs(step.elements or {}) do
            local text = OriginalText(el)
            if text then
                if not c.first then
                    for name in text:gmatch("|cRXP_FRIENDLY_([^|]+)|r") do add(c.talk, name) end
                end
                for name in text:gmatch("|cRXP_PICK_([^|]+)|r") do add(c.give, name) end
            end
        end
    end
    for name in pairs(c.talk) do c.give[name] = true end
    nameCache[step] = c
    return c
end

-- Put a red line on an element (appended to its text), or take it off again (msg = nil).
local function SetNote(el, msg)
    if type(el) ~= "table" then return end
    local new = msg and (NOTE_COLOR .. msg .. "|r") or nil
    if el.aqNote == new then return end
    local text = type(el.text) == "string" and el.text or ""
    if el.aqNote then
        local i, j = text:find("\n" .. el.aqNote, 1, true)
        if not i then i, j = text:find(el.aqNote, 1, true) end
        if i then text = text:sub(1, i - 1) .. text:sub(j + 1) end
    end
    if new then
        if text == "" then
            el.aqBare = true        -- the element had no line of its own (.target)
            text = new
        else
            text = text .. "\n" .. new
        end
    end
    el.aqNote = new
    if el.aqBare then
        if new then
            el.icon = addon.icons and addon.icons.error or nil
        else
            el.aqBare, el.icon = nil, nil
            if text == "" then text = nil end
        end
    end
    el.text = text
    if el.step then addon.UpdateStepText(el) end
end

-- The element that carries notes about the step as a whole: its .target line (which has no text
-- of its own), else its first plain text line. Elements with a job of their own (pickups, hand-ins,
-- objectives) are never used: they carry their own notes, and the engine rewrites some of them.
local function Holder(step)
    local firstText
    for _, el in ipairs(step.elements or {}) do
        if el.tag == "target" and (el.text == nil or el.aqBare) then return el end
        if not firstText and el.textOnly and not el.tag and type(el.text) == "string" then firstText = el end
    end
    return firstText
end

---------------------------------------------------------------------------
-- Backlog: remember skips caused by missing quests
---------------------------------------------------------------------------
local function Backlog(step, kind, ids, extra)
    if not (A.Enabled() and step and step.index and ids and ids[1]) then return end
    if step.czgnote ~= nil then return end      -- v3: the generator's arrival, level and closing steps never come back
    local guide = addon.currentGuide
    if not guide or guide.steps[step.index] ~= step then return end
    local entries = Entries(guide)
    local key = StepKey(step)
    if not entries or entries[key] then return end
    local clean = {}
    for _, id in ipairs(ids) do
        id = tonumber(id)
        if id then tinsert(clean, abs(id)) end
    end
    if not clean[1] then return end
    local e = {kind = kind, ids = clean, wasSticky = step.sticky and true or nil, fp = Fingerprint(step)}
    if extra then for k, v in pairs(extra) do e[k] = v end end
    entries[key] = e
end

local requiresCache = setmetatable({}, {__mode = "k"})

local function BaseSatisfied(e)
    local ids = e.ids or {}
    if e.kind == "refused" then
        return false
    elseif e.kind == "npc" then
        -- an NPC that was not there may have appeared with a new level; a hostile one does not change with level
        if e.why == "absent" and e.lvl and Level() > e.lvl then return true end
        return AnyOnQuest(ids)
    elseif e.kind == "questcount" then
        local n = 0
        for _, id in ipairs(ids) do
            if RawOnQuest(id) or (not e.ignoreTurnedIn and TurnedIn(id)) then n = n + 1 end
        end
        return n >= (e.total or 1)
    elseif e.kind == "requires" then
        -- IsGuideQuestActive can trigger a full quest sort; check at most every 10s
        local c = requiresCache[e]
        if c and GetTime() - c.t < 10 then return c.v end
        local v = false
        if addon.IsGuideQuestActive then
            for _, id in ipairs(ids) do v = v or (addon.IsGuideQuestActive(Conv(id)) and true or false) end
        end
        requiresCache[e] = {t = GetTime(), v = v}
        return v
    end
    for _, id in ipairs(ids) do
        if e.kind == "onquest" and RawOnQuest(id) then return true end
        if e.kind == "turnedin" and TurnedIn(id, e.account) then return true end
        if e.kind == "complete" and ReadyToTurnIn(id) then return true end
    end
    return false
end

-- The entry's own condition, or one of the v3 reasons to bring a step back.
local function Satisfied(e)
    if e.back or e.retry then return true end
    if e.rf and e.rf[1] and Level() >= (e.at or math.huge) then return true end
    if AnyOnQuest(e.dq) then return true end
    return BaseSatisfied(e)
end

-- A backlog entry that can never come true (every quest involved is already turned in).
local function Dead(e)
    if e.kind == "refused" then
        return not ((e.rf and e.rf[1]) or (e.dq and e.dq[1]))
    end
    if e.kind ~= "onquest" and e.kind ~= "complete" and e.kind ~= "jump" then return false end
    if (e.rf and e.rf[1]) or (e.dq and e.dq[1]) then return false end
    for _, id in ipairs(e.ids or {}) do
        if not TurnedIn(id) then return false end
    end
    return true
end

-- Drop what an entry no longer needs to wait for: refused pickups the character now has, and
-- deferred quests that are handed in.
local function Tidy(e)
    if e.rf then
        for i = #e.rf, 1, -1 do if not Missing(e.rf[i]) then table.remove(e.rf, i) end end
        if not e.rf[1] then e.rf, e.at = nil, nil end
    end
    if e.dq then
        for i = #e.dq, 1, -1 do if TurnedIn(e.dq[i]) then table.remove(e.dq, i) end end
        if not e.dq[1] then e.dq = nil end
    end
    -- pickups set aside for a missing pre-quest that the character now has after all
    if e.pq then
        for i = #e.pq, 1, -1 do if not Missing(e.pq[i]) then table.remove(e.pq, i) end end
        if not e.pq[1] then e.pq = nil end
    end
end

local ScrubNotes -- forward declaration (defined with the v3 watchers)

-- A step that was on screen as a Recovery step has left it. Keep what it still waits for:
-- pickups refused during this visit, and parts for quests whose pickup is set aside.
local function LeftScreen(guide, key, step, e, entries)
    local rf = {}
    for _, id in ipairs(e.rf or {}) do if Missing(id) then tinsert(rf, id) end end
    local dq = DeferredRest(guide, step)
    e.back, e.rf, e.at, e.dq, e.retry = nil, nil, nil, nil, nil
    if ScrubNotes then ScrubNotes(step) end
    if not (rf[1] or dq[1]) then return end
    local keep = entries[key]       -- nil when the entry was dropped; e when it went back to waiting
    if not keep then
        keep = {kind = rf[1] and "refused" or "onquest", wasSticky = e.wasSticky, fp = e.fp}
        if not rf[1] then
            keep.ids, dq = dq, {}
        end
        entries[key] = keep
    end
    if rf[1] then keep.rf, keep.at = rf, RetryLevel(rf) end
    if dq[1] then keep.dq = dq end
end

local announced = {} -- "guide:stepKey:questId" -> true | time of last capped attempt

local function ClearAnnounced(questId)
    local suffix = ":" .. tostring(questId)
    for k in pairs(announced) do
        if k:sub(-#suffix) == suffix then announced[k] = nil end
    end
end

local RecheckActive -- forward declaration

function A.Reevaluate()
    local guide = addon.currentGuide
    if not guide or guide.empty or not A.Enabled() or not A.IsReady() then return end
    local entries = Entries(guide)
    if not entries then return end
    if next(entries) == nil then return A.LookAhead() end

    local current = addon.GetGuideProgress(guide)
    local ignore = DB().ignore
    local changed, recheck
    local additions, revived, retried = {}, {}, {}

    -- lowest step first, so runs of skipped steps come back in guide order
    local order = {}
    for key, e in pairs(entries) do
        local idx = IndexOf(guide, key)
        if idx and guide.steps[idx] then
            tinsert(order, {idx = idx, key = key, e = e})
        else
            entries[key] = nil
        end
    end
    table.sort(order, function(a, b) return a.idx < b.idx end)

    for _, o in ipairs(order) do
        local idx, key, e = o.idx, o.key, o.e
        local step = guide.steps[idx]
        local wasSurfaced = e.surfaced
        if not wasSurfaced then Tidy(e) end

        if e.surfaced then
            if RXPCData.stepSkip[idx] then
                -- the engine retired it (completed, re-skipped, or ticked off by hand)
                local finished = QuestPartsDone(step) -- false when ticked off by hand
                RestoreStep(step, e)
                e.surfaced = nil
                if e.kind == "pickup" then
                    entries[key] = nil
                    local qid = e.qid
                    if finished and qid and not (TurnedIn(qid) or OnQuest(qid) or ignore[qid]) then
                        -- one link of a chain is done: look for the next one
                        ClearAnnounced(qid); recheck = true
                    elseif not finished and qid and not (TurnedIn(qid) or OnQuest(qid)) then
                        -- ticked off by hand: do not offer this quest again in this guide
                        local dd = DB()
                        dd.dismissed = dd.dismissed or {}
                        dd.dismissed[fmt("%s:%d", GuideKey(guide), qid)] = true
                    end
                elseif Satisfied(e) then
                    entries[key] = nil
                end -- else: condition is false again, keep waiting in the backlog
            elseif surfacedAt[e] and lastSetStep and lastSetStep > surfacedAt[e] and GetTime() - lastSetStep > 3
                    and not step.active and not refreshQueued and not refreshAfterCombat and not InCombatLockdown() then
                -- the engine will not show it (level or #requires); don't hold a slot
                Unsurface(guide, key, e); entries[key] = nil; changed = true
            elseif e.kind == "pickup" then
                local qid = e.qid
                local forIdx = IndexOf(guide, e.forKey)
                if (qid and ignore[qid]) or TurnedIn(qid) or OnQuest(qid) or QuestPartsDone(step) then
                    -- done (or a chain link is done): retire, and re-check what is still missing
                    local stillMissing = not (TurnedIn(qid) or OnQuest(qid) or ignore[qid])
                    Unsurface(guide, key, e); entries[key] = nil
                    if stillMissing then ClearAnnounced(qid); recheck = true end
                    changed = true
                elseif forIdx and current > forIdx then
                    -- player moved past the step that needed it: backlog that step instead
                    Unsurface(guide, key, e); entries[key] = nil
                    tinsert(additions, {e.forKey, {kind = "onquest", ids = {qid}}})
                    changed = true
                end
            elseif QuestPartsDone(step) then
                -- quest parts done; don't wait for one-off actions (fly, hearth) to fire again
                Unsurface(guide, key, e); entries[key] = nil
                changed = true
            elseif not Satisfied(e) then
                -- condition went false again (e.g. quest abandoned): back to the backlog
                Unsurface(guide, key, e); changed = true
            end
        elseif e.kind == "pickup" then
            entries[key] = nil -- leftover from a mode switch
        elseif idx > current or Dead(e) then
            entries[key] = nil -- upcoming steps are evaluated normally anyway
        elseif e.kind == "jump" then
            -- .skipOnQuest jumped over the pickup because you had the quest; you no longer do
            local qid = e.ids[1]
            if idx < current and not OnQuest(qid) and not TurnedIn(qid) then
                local toIdx = IndexOf(guide, e.toKey) or current
                local target
                for _, i in ipairs(BuildIndex(guide).accept[qid] or {}) do
                    if i > idx and i < toIdx and i < current then target = target or i end
                end
                entries[key] = nil
                if target and Surface(guide, target, {kind = "pickup", qid = qid}) then
                    Print("%s is no longer in your quest log. Its pickup (step %d) is back in your active steps.",
                          QName(qid), target)
                    changed = true
                end
            end
        elseif idx == current then
            -- v3: pickups the game refused on the step that is still the current one
            if e.rf and (e.retry or Level() >= (e.at or math.huge)) then
                local names = Describe({rf = e.rf})
                for _, el in ipairs(step.elements or {}) do
                    if el.tag == "accept" and el.questId and Has(e.rf, abs(el.questId)) then
                        el.completed, el.skip = nil, nil
                    end
                end
                e.rf, e.at, e.retry = nil, nil, nil
                ScrubNotes(step)
                if Dead(e) then entries[key] = nil end
                Print("Worth another try now: %s (step %d).", names, idx)
                changed = true
            end
        elseif idx < current and Satisfied(e) then
            local what = Describe(e)
            if BuildIndex(guide).required[idx] then
                entries[key] = nil
                Print("Step %d was skipped earlier and is valid now (%s), but other steps depend on it, so it can't be added automatically. Use the step list to go back to it.",
                      idx, what)
            elseif CountSurfaced(entries) < MAX_SURFACED then
                -- v3: a step that comes back for another try stays until it is done or set aside again
                local own = BaseSatisfied(e)
                if not own then e.back = true end
                e.rf, e.at, e.retry = nil, nil, nil
                ScrubNotes(step)
                e.surfaced = true
                surfacedAt[e] = GetTime()
                RXPCData.stepSkip[idx] = nil
                ResetStep(step)
                applied[step] = true
                changed = true
                tinsert(own and revived or retried, fmt("%d (%s)", idx, what))
            end
        end

        if wasSurfaced and not (entries[key] and entries[key].surfaced) then
            LeftScreen(guide, key, step, e, entries)
        end
    end

    for _, add in ipairs(additions) do
        entries[add[1]] = entries[add[1]] or add[2]
    end

    if revived[1] then
        Print("Skipped earlier, valid now, back in your active steps: step %s.", table.concat(revived, ", step "))
    end
    if retried[1] then
        Print("Set aside earlier, worth another try now, back in your active steps: step %s. Tick a step off if you do not want to go back for it.",
              table.concat(retried, ", step "))
    end
    if changed then A.RequestRefresh() end
    if recheck then Later(0.5, function() RecheckActive() end) end
    A.LookAhead()
    return changed
end

---------------------------------------------------------------------------
-- Missing-quest detection
---------------------------------------------------------------------------
-- Decide whether quest `id` being absent is a real problem for this element.
local function IsFlaggable(guide, id, tag)
    if Repeatable(id) then return false end
    local here = BuildIndex(guide).accept[id] ~= nil
    local other = not here and OtherGuidePickup(guide, id) or nil
    -- Turn-ins with no pickup anywhere are hand-in-only quests: never flag those.
    if TURNIN[tag] and not here and not other then return false end
    return true, here, other
end

-- Try to bring the pickup for `id` into the active steps. needStep is the step that needs it.
local function Recover(guide, id, needStep, current, ahead)
    if GuideOpt(guide) == "norecover" then return end
    local key = fmt("%s:%d", GuideKey(guide), id)
    local d = DB()
    if d.dismissed and d.dismissed[key] then return end
    local state = announced[key]
    if state == true then return end
    if type(state) == "number" and GetTime() - state < 3 then return end

    local sIdx, action, qid, viaPrereq, lockedBy = Resolve(guide, id, current)
    if not sIdx and lockedBy then
        announced[key] = true
        if not ahead then
            Print("%s isn't in your quest log. It needs %s first, which this guide does not cover.", QName(id), QName(lockedBy))
        end
        return
    end

    if sIdx and sIdx < current then
        -- going back must pay (prerequisites section): otherwise the quest is let go in this guide, said once
        local worth, w = PRE.Worth(guide, sIdx, viaPrereq or id)
        if not worth then
            announced[key] = true
            d.dismissed = d.dismissed or {}
            d.dismissed[key] = "worth"     -- let go: not worth going back (a hand skip stores true)
            Print("%s isn't in your quest log, and going back to step %d for it is not worth it: %s. Its steps pass by themselves; /rxpa rescan offers it again.",
                  QName(id), sIdx, PRE.WorthText(w))
            return
        end
        local ok, why = Surface(guide, sIdx, {kind = "pickup", qid = id, forKey = StepKey(needStep)})
        if ok and why == "already" then
            announced[key] = true      -- that step is already back, and its line was given
        elseif ok then
            announced[key] = true
            local lead = ahead and fmt("Step %d, coming up, needs %s, which", needStep.index, QName(id)) or QName(id)
            if viaPrereq then
                Print("%s isn't in your quest log. It needs %s first, so step %d (%s %s) was added to your active steps, marked Recovery.",
                      lead, QName(viaPrereq), sIdx, action == "turnin" and "turn in" or "accept", QName(qid))
            else
                Print("%s isn't in your quest log. Step %d (accept it) was added to your active steps, marked Recovery.",
                      lead, sIdx)
            end
        elseif why == "cap" then
            if not state then
                Print("%s isn't in your quest log (pickup is step %d). %d recovery steps are already active; it will be added when one is done.",
                      QName(id), sIdx, MAX_SURFACED)
            end
            announced[key] = GetTime() -- retry quietly
        elseif why == "gated" then
            announced[key] = true    -- that step is waiting on its own condition and will come back by itself
        else
            announced[key] = true
            Print("%s isn't in your quest log. Its pickup is step %d, but other steps depend on that step, so it can't be added automatically. Use the step list to go back to it.",
                  QName(id), sIdx)
        end
    elseif ahead then
        return -- nothing useful to say about an upcoming step
    elseif sIdx then
        announced[key] = true
        Print("%s isn't in your quest log yet. The guide %s at step %d.", QName(id),
              action == "turnin" and "turns in its prerequisite" or "picks it up later", sIdx)
    else
        announced[key] = true
        local other = OtherGuidePickup(guide, id)
        if other then
            Print("%s isn't in your quest log. It is picked up in another guide: %s. Pick it up there, or type /rxpa ignore %d.",
                  QName(id), tostring(other.name), id)
        else
            Print("%s isn't in your quest log, and the loaded guides have no pickup step for it. Pick it up manually, or type /rxpa ignore %d.",
                  QName(id), id)
        end
    end
end

local function CheckMissing(frame)
    if type(frame) ~= "table" or not A.Enabled() or addon.isHidden or not A.IsReady() then return end
    local el = frame.element
    local step = el and el.step
    if not (el and step and step.active and step.index and el.questId) then return end
    if el.ids or el.textOnly then return end -- multi-quest elements share one text line
    local guide = addon.currentGuide
    if not guide or guide.steps[step.index] ~= step then return end

    local id = abs(el.questId)
    local d = DB()
    local missing = not el.completed and not OnQuest(id) and not TurnedIn(id)
    -- A step the guide is skipping on purpose (its own quest gate is unmet) is not a missing quest.
    if missing and (step.completed or #StepGates(step) > 0) then missing = false end

    if missing and (d.ignore[id] or (d.dismissed and d.dismissed[fmt("%s:%d", GuideKey(guide), id)])) then
        addon.SetElementComplete(frame, true)
        return
    end
    -- the game will never offer this quest again (prerequisites section): its parts pass by themselves
    if missing and Mode() == "adapt" and PRE.Gone(id) then
        if type(el.text) == "string" and el.text:find(MARK, 1, true) then
            el.text = el.text:gsub(MARK_PATTERN, "")
            el.aqTip = nil
            addon.UpdateStepText(frame)
        end
        addon.SetElementComplete(frame, true)
        return
    end
    -- v3: the quest's pickup is set aside (the game refused it, or its NPC is hostile or not
    -- there), so this part cannot be done now. Let the step go on without it, and remember to
    -- bring the step back when the quest is in the log.
    if missing and Mode() == "adapt" and Deferred(guide, id) then
        if type(el.text) == "string" and el.text:find(MARK, 1, true) then
            el.text = el.text:gsub(MARK_PATTERN, "")
            el.aqTip = nil
            addon.UpdateStepText(frame)
        end
        BacklogDeferred(guide, step, id)
        addon.SetElementComplete(frame, true)
        return
    end
    if missing and (AcceptPendingInActive(id) or not IsFlaggable(guide, id, el.tag)) then
        missing = false
    end

    if not missing then
        if type(el.text) == "string" and el.text:find(MARK, 1, true) then
            el.text = el.text:gsub(MARK_PATTERN, "")
            el.aqTip = nil
            addon.UpdateStepText(frame)
        end
        return
    end

    if type(el.text) == "string" and not el.text:find(MARK, 1, true) then
        -- v4: the marker belongs to the element's own line, not to the XP line under it
        local at = el.aqXP and el.text:find("\n" .. el.aqXP, 1, true)
        el.text = at and (el.text:sub(1, at - 1) .. MARK .. el.text:sub(at)) or (el.text .. MARK)
        addon.UpdateStepText(frame)
    end
    if not el.aqTip or el.aqTipId ~= id then
        el.aqTipId = id
        el.aqTip = fmt("%s is not in your quest log.\n/rxpa ignore %d to skip it.", QName(id), id)
    end
    el.icon = addon.icons.error
    el.tooltip = el.aqTip

    Recover(guide, id, step, addon.GetGuideProgress(guide), false)
end

-- Look a few steps ahead, so you hear about a missing quest before you travel.
function A.LookAhead()
    local guide = addon.currentGuide
    if not guide or guide.empty or Mode() ~= "adapt" or addon.isHidden or not A.IsReady() then return end
    local current = addon.GetGuideProgress(guide)
    local idx = BuildIndex(guide)
    local ignore = DB().ignore
    for i = current + 1, math.min(current + LOOKAHEAD, #guide.steps) do
        local step = guide.steps[i]
        -- steps behind an unmet quest gate will be skipped and backlogged; leave those alone
        if step and not step.sticky and #StepGates(step) == 0 then
            for _, el in ipairs(step.elements or {}) do
                -- a pickup coming up whose pre-quest is missing: say so before the walk (prerequisites section)
                if el.tag == "accept" and el.questId and not el.ids and not el.textOnly then
                    local before = CountSurfaced(Entries(guide))
                    Guard(PRE.Check, guide, step, el, true)
                    if CountSurfaced(Entries(guide)) > before then return end -- one per pass
                end
                if (el.tag == "complete" or el.tag == "turnin") and el.questId and
                    not el.ids and not el.textOnly and not el.skipIfMissing then
                    local id = abs(el.questId)
                    if not ignore[id] and not OnQuest(id) and not TurnedIn(id) and not Deferred(guide, id)
                        and not PRE.Gone(id) then
                        local flag, here = IsFlaggable(guide, id, el.tag)
                        local pickedUpOnTheWay
                        for _, a in ipairs(idx.accept[id] or {}) do
                            if a >= current and a <= i then pickedUpOnTheWay = true end
                        end
                        if flag and here and not pickedUpOnTheWay then
                            local before = CountSurfaced(Entries(guide))
                            Recover(guide, id, step, current, true)
                            if CountSurfaced(Entries(guide)) > before then return end -- one per pass
                        end
                    end
                end
            end
        end
    end
end

local lookAheadQueued
local function ScheduleLookAhead()
    if lookAheadQueued then return end
    lookAheadQueued = true
    Later(0.5, function()
        lookAheadQueued = false
        if not InCombatLockdown() then A.LookAhead() end
    end)
end

---------------------------------------------------------------------------
-- v3: watching the game for what the quest data cannot know
---------------------------------------------------------------------------
local pendingHostile = setmetatable({}, {__mode = "k"}) -- step -> {npc, t}: red line showing, set-aside pending
local refusing = setmetatable({}, {__mode = "k"})       -- accept element -> time the game was seen not to offer it
local refuseWhy = setmetatable({}, {__mode = "k"})      -- accept element -> "level" when the game said so itself
local hinted = setmetatable({}, {__mode = "k"})         -- step -> time the "Not here?" hint went up
local gameSaid = setmetatable({}, {__mode = "k"})       -- step -> a quest error message of the game to show
local seenName = {}                                     -- NPC name -> last time a unit of that name was seen
local seenFriendly = {}                                 -- NPC name -> last time it was seen not hostile
local win = {t = -math.huge, any = -math.huge}          -- last quest-window event; last NPC window of any kind
local kickQueued, watchQueued

local function Kick()
    if kickQueued then return end
    kickQueued = true
    Later(0.3, function()
        kickQueued = false
        if not addon.isHidden then A.Reevaluate() end
    end)
end

-- The guide and mode when the v3 watchers may judge anything; nil otherwise.
local function Watching()
    local guide = addon.currentGuide
    if not guide or guide.empty or addon.isHidden or not A.IsReady() or not RXPCData then return nil end
    local mode = Mode()
    if mode == "skip" then return nil end
    return guide, mode
end

local function LiveStep(guide, step)
    return type(step) == "table" and step.index and guide.steps[step.index] == step and step.active and not step.tip
end

local function EntryOf(guide, step)
    local entries = Entries(guide)
    return entries and entries[StepKey(step)], entries
end

local function RefusedHere(guide, step, id)
    local e = EntryOf(guide, step)
    return e and Has(e.rf, id) or false
end

local function FrameOf(el)
    local frame = el.frame
    if type(frame) == "table" and frame.element == el then return frame end
    return el
end

---------------------------------------------------------------------------
-- Notes
---------------------------------------------------------------------------
local function RefusalText(id, final, why)
    local need, lvl = A.questLevel[id], Level()
    local reason
    local pre = PRE.Why and PRE.Why(id)     -- what the quest data says is missing (prerequisites section)
    if need and lvl < need then
        reason = fmt("needs level %d, you are level %d", need, lvl)
    elseif pre then
        reason = pre
    elseif why == "level" then
        reason = fmt("the game says your level is too low (you are level %d)", lvl)
    else
        reason = "your level, a reputation or an earlier quest"
    end
    return fmt("The game is not offering %s: %s.%s", QName(id), reason, final and " Skipping it for now" or "")
end

local function NoteAccept(guide, step, el, mode)
    local id = abs(el.questId)
    local msg
    if Missing(id) and not (el.skip and not el.completed) then
        if refusing[el] or RefusedHere(guide, step, id) then
            msg = RefusalText(id, mode == "adapt", refuseWhy[el])
        else
            local need, lvl = A.questLevel[id], Level()
            if need and lvl < need then msg = fmt("Needs level %d, you are level %d", need, lvl) end
        end
        -- a missing pre-quest, or a quest the game no longer offers (prerequisites section)
        msg = PRE.note[el] or msg
    end
    SetNote(el, msg)
end

-- A hand-in of this step is waiting for a quest whose pickup is set aside, and the step still has
-- pickups open. The quest giver may have nothing to offer until that hand-in is done; if it shows
-- no window at all there is nothing to detect, so the step says what to do. Returns the quest name.
local function Partial(guide, step, leaving)
    if not guide or Mode() ~= "adapt" or step.sticky then return nil end
    local open
    for _, el in ipairs(step.elements or {}) do
        -- when the step is being left, a pickup ticked off by hand still counts as not picked up
        if el.tag == "accept" and el.questId and not el.ids and not el.completed and (leaving or not el.skip)
            and Missing(abs(el.questId)) then
            open = true
        end
    end
    if not open then return nil end
    local rest = DeferredRest(guide, step)
    return rest[1] and QName(rest[1]) or nil
end

local function SyncHolder(step)
    local msg
    local p = pendingHostile[step]
    if p and p.passing then
        msg = fmt("%s is hostile to you right now", p.npc)
    elseif p then
        msg = fmt("%s is hostile to you: this step cannot be done now, probably reputation", p.npc)
    elseif gameSaid[step] then
        msg = gameSaid[step]
    elseif hinted[step] then
        msg = "Not here? Skip this step by hand; it will come back if the quest becomes available"
    else
        local quest = Partial(addon.currentGuide, step)
        if quest then
            msg = fmt("%s cannot be handed in yet, so there may be nothing to pick up here. If nothing is offered, skip this step by hand; it will come back", quest)
        end
    end
    SetNote(Holder(step), msg)
end

local function RefreshNotes(guide, step, mode)
    for _, el in ipairs(step.elements or {}) do
        if el.tag == "accept" and el.questId and not el.ids then
            NoteAccept(guide, step, el, mode)
        elseif el.tag == "xp" and step.czgnote == "level" and type(el.level) == "number" and not el.reverseLogic
            and not el.skipstep then
            -- the generator's "reach level N" step: say where the character stands
            local lvl = Level()
            SetNote(el, (not el.completed and lvl > 0 and lvl < el.level) and fmt("Needs level %d, you are level %d", el.level, lvl) or nil)
        end
    end
    SyncHolder(step)
end

-- Forget every note and pending judgement of a step (it is leaving the screen or starting afresh).
ScrubNotes = function(step)
    pendingHostile[step], hinted[step], gameSaid[step] = nil, nil, nil
    for _, el in ipairs(step.elements or {}) do
        refusing[el], refuseWhy[el] = nil, nil
        if el.aqNote then SetNote(el, nil) end
    end
end

---------------------------------------------------------------------------
-- 5. A talk step whose NPC is hostile
---------------------------------------------------------------------------
-- Set a whole step aside because of its NPC. why = "hostile" | "absent".
local function SetAsideStep(guide, step, npc, why, leaving)
    local entries = Entries(guide)
    if not entries then return end
    local key, idx = StepKey(step), step.index
    local old = entries[key]
    local ids = {}
    for _, el in ipairs(step.elements or {}) do
        if el.tag == "accept" and el.questId and not el.ids then
            local id = abs(el.questId)
            if Missing(id) then AddUnique(ids, id) end
        end
    end
    local new = {kind = "npc", npc = npc, why = why, ids = ids, lvl = Level(), fp = Fingerprint(step)}
    local dq = DeferredRest(guide, step)
    local onScreen
    if old then
        onScreen = old.surfaced
        if old.surfaced then Unsurface(guide, key, old) end
        new.wasSticky = old.wasSticky
        for _, id in ipairs(old.dq or {}) do AddUnique(dq, id) end
        if old.kind == "onquest" then
            for _, id in ipairs(old.ids or {}) do AddUnique(dq, id) end
        end
    else
        new.wasSticky = step.sticky and true or nil
    end
    if dq[1] then new.dq = dq end
    entries[key] = new
    ScrubNotes(step)
    if leaving then return end                  -- the engine is already moving past it
    if onScreen or new.wasSticky then
        if new.wasSticky then RXPCData.stepSkip[idx] = true end
        A.RequestRefresh()
    else
        step.completed = true                   -- lets the engine move on; the entry brings it back
        addon.updateSteps = true
    end
end

-- Hostility of a unit by that name the client can see right now: true / false / nil
local function SeenNow(name)
    for _, unit in ipairs({"target", "mouseover", "npc"}) do
        if NameOf(unit) == name then
            local h = UnitHostile(unit)
            if h ~= nil then return h end
        end
    end
end

local function TrySetAside(step)
    local p = pendingHostile[step]
    if not p then return end
    local guide, mode = Watching()
    if not guide or mode ~= "adapt" or not LiveStep(guide, step) or step.completed then
        pendingHostile[step] = nil
        SyncHolder(step)
        return
    end
    if InCombatLockdown() then      -- a fight may be part of the quest; decide when it is over
        p.combat = true
        return
    end
    if SeenNow(p.npc) == false then
        pendingHostile[step] = nil
        SyncHolder(step)
        return
    end
    pendingHostile[step] = nil
    local idx = step.index
    SetAsideStep(guide, step, p.npc, "hostile")
    local e = EntryOf(guide, step)
    Print("%s %s, so step %d cannot be done now (probably reputation). It is set aside, not done, and comes back when %s is no longer hostile.%s",
          p.npc, p.earlier and "was hostile to you at an earlier step" or "is hostile to you", idx, p.npc,
          (e and e.ids and e.ids[1]) and " Steps that need its quests stay hidden until then." or "")
end

local function FlagHostile(step, name, mode, earlier)
    local p = pendingHostile[step]
    if not p then
        p = {npc = name, t = GetTime(), earlier = earlier}
        -- Friendly a moment ago and hostile now is something the quest does (a duel, an ambush),
        -- not reputation: say so, and leave the step where it is.
        if seenFriendly[name] and GetTime() - seenFriendly[name] < PASSING_WINDOW then p.passing = true end
        pendingHostile[step] = p
        SyncHolder(step)
    end
    if mode == "adapt" and not p.timer and not p.passing then   -- (in "never" mode the line shows and nothing more happens)
        p.timer = true
        Later(SETASIDE_DELAY, TrySetAside, step)
    end
end

-- Steps whose NPC is meant to look hostile until the player does something (a disguise, a fight):
-- "#hostileok", or the generator's "#czgtry note" (its text says how to approach the NPC).
local function JudgesHostile(step)
    return step.hostileok == nil and step.czgtry ~= "note"
end

-- A unit came into view (target, mouseover, nameplate).
local function OnSight(unit)
    local guide, mode = Watching()
    if not guide then return end
    local name = NameOf(unit)
    if not name then return end
    -- only names the guide cares about right now: an active step's NPC, or one a step waits for
    local wanted
    for _, step in ipairs(ActiveSteps()) do
        if LiveStep(guide, step) and StepNames(step).talk[name] then wanted = true break end
    end
    if not wanted then
        for _, e in pairs(Entries(guide) or {}) do
            if e.kind == "npc" and e.npc == name then wanted = true break end
        end
    end
    if not wanted then return end
    local hostile = UnitHostile(unit)
    if hostile == nil then return end
    if not hostile then seenFriendly[name] = GetTime() end
    for _, step in ipairs(ActiveSteps()) do
        if LiveStep(guide, step) and StepNames(step).talk[name] then seenName[name] = GetTime() end
        if LiveStep(guide, step) and not step.completed and JudgesHostile(step) and StepNames(step).talk[name] then
            if hostile then
                FlagHostile(step, name, mode)
            elseif pendingHostile[step] and pendingHostile[step].npc == name then
                pendingHostile[step] = nil
                SyncHolder(step)
            end
        end
    end
    if not hostile then
        -- steps that were set aside because of this NPC are worth another try
        local any
        for _, e in pairs(Entries(guide) or {}) do
            if e.kind == "npc" and e.npc == name and not e.surfaced and not e.retry then
                e.retry = true
                any = true
            end
        end
        if any then Kick() end
    end
end

-- A step that just came up talks to an NPC another step found hostile: do not send the player there again.
local function CheckKnownHostile(guide, mode)
    for _, step in ipairs(ActiveSteps()) do
        if LiveStep(guide, step) and not step.completed and JudgesHostile(step) and not pendingHostile[step] then
            local e = EntryOf(guide, step)
            if not (e and e.back) then          -- a step that came back for another try gets its try
                for name in pairs(StepNames(step).talk) do
                    if KnownHostile(guide, name, StepKey(step)) then
                        FlagHostile(step, name, mode, true)
                        break
                    end
                end
            end
        end
    end
end

---------------------------------------------------------------------------
-- 6. A pickup the game does not offer
-- Offered quests are read the way the addon's own quest automation reads them
-- (RXPGuides.lua, addon:QuestAutomation) and .isQuestOffered does: the gossip
-- list by quest id, the older list calls and the greeting window by title,
-- and GetQuestID() for a quest shown on its own.
---------------------------------------------------------------------------
local function Pack(...) return {n = select("#", ...), ...} end

-- A window is open on something of this name: if an active step talks to it, it is there.
local function WindowOn(name)
    if not name then return end
    for _, step in ipairs(ActiveSteps()) do
        if type(step) == "table" and step.elements and StepNames(step).talk[name] then
            seenName[name] = GetTime()
            return
        end
    end
end

local function ReadWindow(event)
    local w = {ids = {}, titles = {}, act = {}}
    if event == "GOSSIP_SHOW" then
        local gi = _G.C_GossipInfo
        if type(gi) == "table" and type(gi.GetAvailableQuests) == "function" then
            local ok, list = pcall(gi.GetAvailableQuests)
            if not ok or type(list) ~= "table" then return nil end
            w.byId = true
            for _, q in pairs(list) do
                if type(q) == "table" then
                    local id, title = Clean(q.questID), Clean(q.title)
                    if id then w.ids[id] = true else w.byId = false end
                    if type(title) == "string" then w.titles[title] = true end
                end
            end
            if type(gi.GetActiveQuests) == "function" then
                local ok2, act = pcall(gi.GetActiveQuests)
                if ok2 and type(act) == "table" then
                    for _, q in pairs(act) do
                        if type(q) == "table" then
                            local aid, atitle = Clean(q.questID), Clean(q.title)
                            if aid then w.act[aid] = true end
                            if type(atitle) == "string" then w.act[atitle] = true end
                        end
                    end
                end
            end
        elseif type(_G.GetGossipAvailableQuests) == "function" then
            local ok, r = pcall(function() return Pack(_G.GetGossipAvailableQuests()) end)
            if not ok then return nil end
            for i = 1, r.n, 7 do
                local title = Clean(r[i])
                if type(title) ~= "string" then return nil end
                w.titles[title] = true
            end
            if type(_G.GetGossipActiveQuests) == "function" then
                local ok2, a = pcall(function() return Pack(_G.GetGossipActiveQuests()) end)
                if ok2 then
                    for i = 1, a.n, 6 do
                        local title = Clean(a[i])
                        if type(title) == "string" then w.act[title] = true end
                    end
                end
            end
        else
            return nil
        end
        w.frame = _G.GossipFrame
    elseif event == "QUEST_GREETING" then
        local n = tonumber(Game("GetNumAvailableQuests"))
        if not n then return nil end
        for i = 1, n do
            local title = Game("GetAvailableTitle", i)
            if type(title) ~= "string" then return nil end
            w.titles[title] = true
        end
        for i = 1, tonumber(Game("GetNumActiveQuests")) or 0 do
            local title = Game("GetActiveTitle", i)
            if type(title) == "string" then w.act[title] = true end
        end
        w.frame = _G.QuestFrame
    else
        local id = tonumber(Game("GetQuestID"))
        if not id or id == 0 then return nil end
        if event == "QUEST_DETAIL" then
            w.ids[id] = true
            local title = Game("GetTitleText")
            if type(title) == "string" then w.titles[title] = true end
        else
            w.act[id] = true
        end
        w.byId = true
        w.frame = _G.QuestFrame
    end
    return w
end

local function FrameTitle(frame)
    if type(frame) ~= "table" then return nil end
    local ok, text = pcall(function()
        if frame.NineSlice and type(frame.GetTitleText) == "function" then
            local fs = frame:GetTitleText()
            if type(fs) == "table" then return fs:GetText() end
        end
        if type(frame.TitleContainer) == "table" and type(frame.TitleContainer.TitleText) == "table" then
            return frame.TitleContainer.TitleText:GetText()
        end
        local name = type(frame.GetName) == "function" and frame:GetName()
        local fs = name and _G[name .. "NpcNameText"]
        if type(fs) == "table" and type(fs.GetText) == "function" then return fs:GetText() end
    end)
    text = ok and Clean(text) or nil
    if type(text) == "string" and text ~= "" then return text end
end

-- Name of what the quest window is open on: the "npc" unit, else the target when the window's
-- title agrees with it (as .isQuestOffered checks), else the title alone (objects have no unit).
local function WindowName(frame)
    local npc = NameOf("npc")
    if npc then return npc end
    local title = FrameTitle(frame)
    local target = NameOf("target")
    if target and not Game("UnitIsPlayer", "target") and (title == nil or title == target) then return target end
    return title
end

-- Does the window offer this pickup?  true / false / nil (cannot tell)
local function Offered(el, w)
    local raw = abs(el.questId)
    local id = Conv(raw) or raw
    if w.ids[id] or w.ids[raw] then return true end
    local title = type(el.title) == "string" and el.title ~= "" and el.title or nil
    if title and w.titles[title] then return true end
    if w.byId or title then return false end
    return nil
end

-- Is the window that of this step's quest giver? Its name, or one of the step's quests listed in it.
local function IsGiver(step, w, name)
    if name and StepNames(step).give[name] then return true end
    for _, el in ipairs(step.elements or {}) do
        if (el.tag == "accept" or el.tag == "turnin") and el.questId and not el.ids then
            local raw = abs(el.questId)
            local id = Conv(raw) or raw
            if w.ids[id] or w.act[id] or w.ids[raw] or w.act[raw] then return true end
            local title = type(el.title) == "string" and el.title ~= "" and el.title or nil
            if title and (w.titles[title] or w.act[title]) then return true end
        end
    end
    return false
end

-- A hand-in still open in the step may unlock its pickups, so nothing is judged before it is done.
local function PendingTurnIn(step)
    for _, el in ipairs(step.elements or {}) do
        if TURNIN[el.tag] and not el.completed and not el.skip then
            for _, q in ipairs(el.ids or {el.questId}) do
                if OnQuest(q) then return true end
            end
        end
    end
    return false
end

local function ApplyRefusal(step, el)
    if not refusing[el] then return end
    refusing[el] = nil
    local guide, mode = Watching()
    local id = abs(el.questId)
    if not guide or not LiveStep(guide, step) then return end
    if mode ~= "adapt" or not Missing(id) or el.completed or el.skip then
        NoteAccept(guide, step, el, mode)
        return
    end
    local e, entries = EntryOf(guide, step)
    if not e then
        e = {kind = "refused", wasSticky = step.sticky and true or nil, fp = Fingerprint(step)}
        entries[StepKey(step)] = e
    end
    e.rf = e.rf or {}
    AddUnique(e.rf, id)
    e.at = RetryLevel(e.rf)
    if not e.surfaced then e.retry = nil end
    NoteAccept(guide, step, el, mode)
    addon.SetElementComplete(FrameOf(el), true)
    local need, lvl = A.questLevel[id], Level()
    Print("The game is not offering %s (step %d)%s. It is set aside and comes back at level %d, when a reputation rank goes up, or when a quest giver offers it. Steps that need it stay hidden until then.",
          QName(id), step.index, (need and lvl < need) and fmt(": needs level %d, you are level %d", need, lvl) or "", e.at)
end

local function FlagRefused(guide, step, el, mode, why)
    local id = abs(el.questId)
    if refusing[el] or RefusedHere(guide, step, id) then return end
    refusing[el] = GetTime()
    refuseWhy[el] = why
    NoteAccept(guide, step, el, mode)
    if mode == "adapt" then Later(SETASIDE_DELAY, ApplyRefusal, step, el) end
end

-- The quest is offered after all: undo a refusal on a step that is on screen.
local function Unrefuse(guide, step, el, mode)
    local id = abs(el.questId)
    refusing[el], refuseWhy[el] = nil, nil
    local e, entries = EntryOf(guide, step)
    if e and Has(e.rf, id) then
        Drop(e.rf, id)
        if not e.rf[1] then e.rf, e.at = nil, nil end
        if not e.surfaced and Dead(e) then entries[StepKey(step)] = nil end
        el.skip = nil
        local frame = FrameOf(el)
        if frame ~= el then addon.SetElementIncomplete(frame) else el.completed = nil end
        addon.updateSteps = true
    end
    NoteAccept(guide, step, el, mode)
end

-- .isQuestOffered has just closed this step: record the pickups it was about as refused.
local function NotOffered(step, el)
    local guide, mode = Watching()
    if not guide or mode ~= "adapt" or type(el.ids) ~= "table" then return end
    if not (step.index and guide.steps[step.index] == step) then return end
    local ids = {}
    for _, a in ipairs(step.elements or {}) do
        if a.tag == "accept" and a.questId and not a.ids then
            local id = abs(a.questId)
            if (el.ids[id] or el.ids[a.questId]) and Missing(id) then AddUnique(ids, id) end
        end
    end
    if not ids[1] then return end
    local e, entries = EntryOf(guide, step)
    if not e then
        e = {kind = "refused", wasSticky = step.sticky and true or nil, fp = Fingerprint(step)}
        entries[StepKey(step)] = e
    end
    e.rf = e.rf or {}
    for _, id in ipairs(ids) do AddUnique(e.rf, id) end
    e.at = RetryLevel(e.rf)
    if not e.surfaced then e.retry = nil end
    ScrubNotes(step)
    Print("The game is not offering %s (step %d). It is set aside and comes back at level %d, when a reputation rank goes up, or when a quest giver offers it. Steps that need it stay hidden until then.",
          Describe({rf = ids}), step.index, e.at)
end

local function JudgeWindow(event)
    local now = GetTime()
    -- Is this window the start of a conversation? Not when a quest list is still on screen (the
    -- quest was picked from it), and not within moments of another quest window event (a list just
    -- closed for it, or it follows a hand-in).
    local fresh = now - win.t > DIRECT_GAP and win.last ~= "GOSSIP_SHOW" and win.last ~= "QUEST_GREETING"
    win.t, win.any, win.last = now, now, event
    local name = WindowName(event == "GOSSIP_SHOW" and _G.GossipFrame or _G.QuestFrame)
    WindowOn(name)
    if event == "QUEST_COMPLETE" then return end
    local guide, mode = Watching()
    if not guide then return end
    local w = ReadWindow(event)
    if not w then return end
    local isList = event == "GOSSIP_SHOW" or event == "QUEST_GREETING"

    -- Pickups set aside on steps that are not on screen: if this window offers one, bring its step back.
    local any
    for key, e in pairs(Entries(guide) or {}) do
        local idx = IndexOf(guide, key)
        local step = idx and guide.steps[idx]
        if step and not step.active and not e.retry then
            for _, id in ipairs(e.rf or {}) do
                local title = addon.GetQuestName and addon.GetQuestName(Conv(id) or id)
                if w.ids[id] or (title and w.titles[title]) then
                    e.retry = true
                    any = true
                    break
                end
            end
            if e.kind == "npc" and e.why == "absent" and name and e.npc == name then
                e.retry = true      -- the window is open on the NPC that was not there
                any = true
            end
        end
    end
    if any then Kick() end

    -- A quest opened from a list, or offered straight after a hand-in, says nothing about the others.
    if not isList and not fresh then return end

    for _, step in ipairs(ActiveSteps()) do
        if LiveStep(guide, step) and not step.completed and IsGiver(step, w, name) and not PendingTurnIn(step) then
            for _, el in ipairs(step.elements or {}) do
                if el.tag == "accept" and el.questId and not el.ids and Missing(abs(el.questId)) then
                    local offered = Offered(el, w)
                    if offered then
                        Unrefuse(guide, step, el, mode)
                    elseif offered == false and not el.completed and not el.skip then
                        FlagRefused(guide, step, el, mode)
                    end
                end
            end
        end
    end
end

-- The game's own refusal messages for quests (UI_ERROR_MESSAGE).
local function OnQuestError(a, b)
    local msg = type(b) == "string" and b or (type(a) == "string" and a) or nil
    msg = Clean(msg)
    if not msg then return end
    local function is(global)
        local g = _G[global]
        return type(g) == "string" and g == msg
    end
    local kind
    if is("ERR_QUEST_FAILED_LOW_LEVEL") then kind = "level"
    elseif is("ERR_QUEST_NEED_PREREQS") or is("ERR_QUEST_FAILED_WRONG_RACE") then kind = "refused"
    elseif is("ERR_QUEST_LOG_FULL") then kind = "full"
    else return end
    local guide, mode = Watching()
    if not guide then return end
    -- the quest on show, if a quest window is open; otherwise the only pickup still open
    local shown = tonumber(Game("GetQuestID"))
    local open, match = {}, nil
    for _, step in ipairs(ActiveSteps()) do
        if LiveStep(guide, step) and not step.completed then
            for _, el in ipairs(step.elements or {}) do
                if el.tag == "accept" and el.questId and not el.ids and not el.completed and not el.skip
                    and Missing(abs(el.questId)) then
                    tinsert(open, {step = step, el = el})
                    local raw = abs(el.questId)
                    if shown and shown ~= 0 and (shown == raw or shown == Conv(raw)) then match = open[#open] end
                end
            end
        end
    end
    if not open[1] then return end
    if not match and #open == 1 and not (shown and shown ~= 0) then match = open[1] end
    if kind == "full" then
        local step = (match or open[1]).step
        gameSaid[step] = "Your quest log is full: make room, then pick this up"
        SyncHolder(step)
    elseif match then
        FlagRefused(guide, match.step, match.el, mode, kind == "level" and "level" or nil)
    else
        local step = open[1].step
        gameSaid[step] = "The game says: " .. msg
        SyncHolder(step)
    end
end

---------------------------------------------------------------------------
-- Reputation: a rank going up is a reason to try set-aside steps again
---------------------------------------------------------------------------
local repSeen

local function ReadRep()
    local out = {}
    local n = tonumber(Game("GetNumFactions"))
    if n and type(_G.GetFactionInfo) == "function" then
        for i = 1, n do
            local ok, name, _, standing, _, _, _, _, _, isHeader = pcall(_G.GetFactionInfo, i)
            name, standing = Clean(name), Clean(standing)
            if ok and type(name) == "string" and type(standing) == "number" and not isHeader then out[name] = standing end
        end
        return out
    end
    local cr = _G.C_Reputation
    if type(cr) == "table" and type(cr.GetNumFactions) == "function" and type(cr.GetFactionDataByIndex) == "function" then
        local ok, m = pcall(cr.GetNumFactions)
        if not ok or type(m) ~= "number" then return nil end
        for i = 1, m do
            local ok2, d = pcall(cr.GetFactionDataByIndex, i)
            if ok2 and type(d) == "table" and type(d.name) == "string" and type(d.reaction) == "number" and not d.isHeader then
                out[d.name] = d.reaction
            end
        end
        return out
    end
    return nil
end

local function RetryAll()
    local guide = addon.currentGuide
    local entries = guide and Entries(guide)
    if not entries then return 0 end
    local n = 0
    for _, e in pairs(entries) do
        if not e.surfaced and not e.retry and ((e.rf and e.rf[1]) or e.kind == "npc") then
            e.retry = true
            n = n + 1
        end
    end
    if n > 0 then Kick() end
    return n
end

-- Compare reputation ranks with the last look. Factions that are not listed now (collapsed
-- headers) keep their last known rank, and a faction seen for the first time is not a change.
local function CheckRep()
    local now = ReadRep()
    if not now then return end
    local up
    if repSeen then
        for name, standing in pairs(now) do
            if repSeen[name] and standing > repSeen[name] then up = true end
        end
    else
        repSeen = {}
    end
    for name, standing in pairs(now) do repSeen[name] = standing end
    if up and Watching() then RetryAll() end
end

---------------------------------------------------------------------------
-- 9. Standing at the pin with nobody there
-- Presence of an NPC cannot be asked of the game without targeting it, which
-- addons may not do. So this is only a hint, and only after the player has
-- stood at the step's pin for a while without the NPC ever being targeted,
-- moused over, shown by nameplate, or any NPC window opening.
---------------------------------------------------------------------------
local HBD = _G.LibStub and _G.LibStub("HereBeDragons-2.0", true)
local hint = {}

-- Yards to the step's nearest arrow pin, measured the way the addon's arrow does (map.lua).
local function DistanceToPin(step)
    if type(HBD) ~= "table" or type(HBD.GetPlayerWorldPosition) ~= "function" or type(HBD.GetWorldVector) ~= "function" then return nil end
    local ok, x, y, instance = pcall(HBD.GetPlayerWorldPosition, HBD)
    if not ok or type(x) ~= "number" or type(y) ~= "number" then return nil end
    local best
    for _, el in ipairs(step.elements or {}) do
        if el.arrow and type(el.wx) == "number" and type(el.wy) == "number" and (el.instance == nil or el.instance == instance) then
            local ok2, _, dist = pcall(HBD.GetWorldVector, HBD, instance, x, y, el.wx, el.wy)
            if ok2 and type(dist) == "number" and (not best or dist < best) then best = dist end
        end
    end
    return best
end

-- Does the step still need its NPC or object: an open pickup or hand-in, or any open part of a
-- step that names an NPC to talk to?
local function NeedsGiver(step)
    local talks = StepNames(step).first
    for _, el in ipairs(step.elements or {}) do
        if not el.textOnly and not el.completed and not el.skip
            and (ACCEPT[el.tag] or TURNIN[el.tag] or talks) then
            return true
        end
    end
    return false
end

local function HintTick()
    local guide = Watching()
    if not guide then hint.step = nil return end
    local step = guide.steps[addon.GetGuideProgress(guide)]
    if not (LiveStep(guide, step) and not step.completed) then hint.step = nil return end
    local now = GetTime()
    local seen = -math.huge             -- last time a unit, or a window, of this step's NPC was seen
    for name in pairs(StepNames(step).talk) do
        if seenName[name] and seenName[name] > seen then seen = seenName[name] end
    end
    if hinted[step] then
        if seen > hinted[step] or win.any > hinted[step] then   -- somebody is there after all
            hinted[step] = nil
            SyncHolder(step)
        end
        return
    end
    if hint.step ~= step then hint.step, hint.first, hint.since = step, now, now end
    if seen >= hint.first then return end       -- the NPC has been seen while this step was up: it is there
    local dist = NeedsGiver(step) and DistanceToPin(step)
    if not dist or dist > HINT_RANGE or win.any >= hint.since or pendingHostile[step] or InCombatLockdown()
        or Game("UnitIsDeadOrGhost", "player") or Game("UnitOnTaxi", "player") or Game("UnitIsAFK", "player") then
        hint.since = now
        return
    end
    if now - hint.since >= HINT_AFTER then
        hinted[step] = now
        SyncHolder(step)
    end
end

-- A hinted step is being left by hand with its talk parts undone: set it aside instead of dropping it.
-- A step is being left by hand, its talk parts undone, while it was showing the "Not here?" hint
-- or the "may be nothing to pick up" note: set it aside instead of dismissing its pickups.
local function LeavingHinted(guide, step, target)
    if step.sticky or Mode() ~= "adapt" or not A.IsReady() then return false end
    if type(target) ~= "number" or not step.index or target <= step.index then return false end
    if guide.steps[step.index] ~= step or not (hinted[step] or Partial(guide, step, true)) then return false end
    local undone
    for _, el in ipairs(step.elements or {}) do
        if (ACCEPT[el.tag] or TURNIN[el.tag]) and not el.completed then undone = true end
    end
    local e = EntryOf(guide, step)
    if not undone or (e and (e.surfaced or e.kind == "npc")) then return false end
    local names = StepNames(step)
    local npc = names.first or next(names.give) or "the quest giver"
    SetAsideStep(guide, step, npc, "absent", true)
    Print("Step %d (%s) is set aside, not dropped: it comes back when its quests can be had (your next level, a reputation rank, or %s showing up).",
          step.index, npc, npc)
    return true
end

---------------------------------------------------------------------------
-- v4: XP at the character's real level (the plan was made for another level)
--
-- The guide file exports the generator's plan as addon.czgPlan:
--   steps["quest:objective"] = {g, l = plan level, m = mob level the plan uses, lo, hi, k = kills,
--                               x = kill XP counted, d = kill XP paid at the plan level}
--                               or {g, same = "quest:first objective"} on the other lines of a step
--   quests[id] = {x = planned XP, l = plan level at hand-in, q, g, b = base XP, ql = level the XP is
--                 scaled from, n = name}
--   guides[i]  = {t = title, a = arrival level, q, k, n}  (optional h = hours, the guide's time estimate)
--   grind      = {sec = seconds per kill, eff = share}    (optional; the generator's grind model)
-- With it, every kill or collect step and every hand-in says what it pays at the character's level,
-- and opening a guide or levelling up gives one chat line comparing the plan with the character.
-- Without it (any other guide) nothing here does anything.
---------------------------------------------------------------------------

-- v4: what the rest of the file needs from the function below. It is a function of its own because
-- the file's main chunk is close to Lua 5.1's limit of 200 local variables.
local XP = {state = {}}
XP.Setup = function()
    local xpState = XP.state     -- guide last annotated, level it was annotated for, last verdict key
    -- The generator's formulas (generate.py: gray_level, zero_diff, mob_xp, adjusted_xp), line for line.
    -- Keep them in step with generate.py.
    local function GrayLevel(cl)
        if cl <= 5 then return 0 end
        if cl <= 39 then return cl - math.floor(cl / 10) - 5 end
        if cl <= 59 then return cl - math.floor(cl / 5) - 1 end
        return cl - 9
    end

    local ZERO_DIFF = {{7, 5}, {9, 6}, {11, 7}, {15, 8}, {19, 9}, {29, 11}, {39, 12}, {44, 13}, {49, 14}, {54, 15}, {59, 16}}
    local function ZeroDiff(cl)
        for _, t in ipairs(ZERO_DIFF) do
            if cl <= t[1] then return t[2] end
        end
        return 17
    end

    -- XP for one normal open-world kill of a mob of level ml by a character of level cl.
    local function MobXP(cl, ml)
        if ml >= cl then return (45 + 5 * cl) * (1 + 0.05 * math.min(ml - cl, 4)) end
        if ml <= GrayLevel(cl) then return 0 end
        -- Plain Classic formula below your level too (generate.py mob_xp), as observed in play: 125 XP per Gordunni
        -- Brute (level 42-43) at level 51, not rested; Classic gives 120-140, the old Forever reduction 102-121.
        return (45 + 5 * cl) * (1 - (cl - ml) / ZeroDiff(cl))
    end

    -- Quest XP at character level L: base XP b of a quest whose XP is scaled from level ql (Forever's rule:
    -- full up to 5 levels above it, then 80%, 60%, and 50% from 8 above), rounded as the game rounds it.
    local function QuestXP(b, ql, L)
        if not (b and ql) or ql <= 0 or b <= 0 then return 0 end
        local mult = math.max(5, math.min(10, 2 * (ql - L) + 20))
        local xp = b * mult / 10
        if xp <= 100 then xp = 5 * math.floor((xp + 2) / 5)
        elseif xp <= 500 then xp = 10 * math.floor((xp + 5) / 10)
        elseif xp <= 1000 then xp = 25 * math.floor((xp + 12) / 25)
        else xp = 50 * math.floor((xp + 25) / 50) end
        return xp
    end
    A.MobXP, A.QuestXP = MobXP, QuestXP

    local GRIND_SEC, GRIND_EFF = 38, 1.0    -- generate.py: KILL_SEC 30 + GRIND_WALK 8, CZG_GRIND_EFF 1.0 (used unless the plan says)
    local EFF_KEEP = 0.75                   -- generate.py: a quest is kept while it pays three quarters of grinding
    local XP_COLOR, XP_POOR = "|cff8fd3ff", "|cffff9933"

    local function Round(n) return math.floor((n or 0) + 0.5) end
    local function Comma(n)
        local s = tostring(Round(n))
        local out = s:reverse():gsub("(%d%d%d)", "%1,"):reverse()
        return (out:gsub("^,", ""):gsub("^%-,", "-"))
    end

    local function Plan()
        local p = addon.czgPlan
        if type(p) == "table" and type(p.steps) == "table" and type(p.quests) == "table" and type(p.guides) == "table" then
            return p
        end
    end

    -- Race and class. The guide loader already drops steps and lines that carry
    -- a race or class filter (`<< Human`, `<< Warrior`) for any other character, so what is summed from the
    -- guide's own steps is what this character can do. The plan's race and class quests are not in
    -- `quests` (its numbers are for any race and class); they are in
    --   extra[questId] = {g, x = hand-in XP and k = kill XP at the plan level, w = the step filter}
    -- (and, if the plan file gives them, b, ql and l as in `quests`, so that the hand-in can be scaled).
    -- An entry with a filter counts only when the addon's own `applies` says it is for this character.
    local function ForThisCharacter(kind, id, entry)
        if type(entry) == "table" and type(entry.w) == "string" and entry.w ~= "" and type(addon.applies) == "function" then
            local ok, yes = pcall(addon.applies, entry.w)
            if ok then return yes and true or false end
        end
        return true
    end
    A.xpForCharacter = ForThisCharacter     -- replaceable from outside for the same purpose

    -- The race or class quest `id`, when it is one this character can take.
    local function Extra(p, id)
        local x = type(p.extra) == "table" and p.extra[id]
        if type(x) ~= "table" or not tonumber(x.x) then return nil end
        if not ForThisCharacter("extra", id, x) then return nil end
        return x
    end
    local function Scalable(x) return tonumber(x.b) and tonumber(x.ql) and tonumber(x.l) and true or false end

    -- Guide names as the addon keeps them: its loader writes "1-11 Dun Morogh" as "01-11 Dun Morogh".
    local function NormName(name)
        if type(name) ~= "string" then return nil end
        name = name:gsub("^.-\\", "")      -- a "#next" may carry its group in front
        if type(addon.affix) == "function" then
            local ok, n = pcall(string.gsub, name, "^(%d)-(%d%d?)", addon.affix)
            if ok and type(n) == "string" then name = n end
        end
        return name
    end

    -- Which plan guide a loaded guide is: by its title (the generator writes #name from guides[i].t).
    local planIndexCache = setmetatable({}, {__mode = "k"})
    local function PlanGuide(guide)
        local p = Plan()
        if not (p and guide and type(guide.name) == "string") then return nil end
        local c = planIndexCache[guide]
        if c == nil then
            c = false
            local name = NormName(guide.name)
            for i, g in pairs(p.guides) do
                if type(g) == "table" and NormName(g.t) == name then c = i break end
            end
            planIndexCache[guide] = c
        end
        return c or nil, c and p.guides[c] or nil
    end

    -- Plan entry of a .complete line (following "same" to the line that carries the numbers).
    local function StepEntry(p, el)
        if el.tag ~= "complete" or not tonumber(el.questId) or not tonumber(el.obj) then return end
        local key = fmt("%d:%d", abs(el.questId), el.obj)
        local e = p.steps[key]
        if type(e) == "table" and type(e.same) == "string" then key, e = e.same, p.steps[e.same] end
        if type(e) ~= "table" or not tonumber(e.k) or not tonumber(e.d) or not tonumber(e.m) or not tonumber(e.l) then return end
        if not ForThisCharacter("step", key, e) then return end
        return key, e
    end

    local function QuestEntry(p, el)
        if not TURNIN[el.tag] or el.ids or not tonumber(el.questId) then return end
        local id = abs(el.questId)
        local q = p.quests[id]
        if type(q) ~= "table" or not tonumber(q.b) or not tonumber(q.ql) or not tonumber(q.l) then return end
        if not ForThisCharacter("quest", id, q) then return end
        return id, q
    end

    -- A hand-in of a race or class quest of this character: id, its extra entry.
    local function ExtraHandIn(p, el)
        if not TURNIN[el.tag] or el.ids or not tonumber(el.questId) then return end
        local id = abs(el.questId)
        if p.quests[id] then return end
        local x = Extra(p, id)
        if x then return id, x end
    end

    local function PlannedQuestXP(q)
        local x = tonumber(q.x) or 0
        return x > 0 and x or QuestXP(q.b, q.ql, q.l)
    end

    -- Base XP (rested bonus left out) of the last kill of each mob name, since the last login or /reload.
    local lastKill = {}

    local function MobNames(step)
        local out = {}
        for _, el in ipairs(step.elements or {}) do
            if type(el.mobs) == "table" then
                for _, m in ipairs(el.mobs) do
                    if type(m) == "string" then out[#out + 1] = m:gsub("::%d+$", "") end
                end
            end
        end
        return out
    end

    -- The line under which a step's kill figure goes: the generator's "About N kills, +X XP" line, else
    -- the step's first plain text line.
    local function KillHolder(step)
        local first
        for _, el in ipairs(step.elements or {}) do
            if el.textOnly and not el.tag and type(el.text) == "string" and el.text ~= "" and not el.aqBare then
                local t = OriginalText(el) or ""
                if t:find("About [%d,]+ kills?") then return el end
                first = first or el
            end
        end
        return first
    end

    -- An informational line appended to an element's text (kept apart from the red notes of v3).
    -- quiet: change the text only; the addon's own rolling refresh redraws the step a few seconds later
    local function SetXPNote(el, msg, poor, quiet)
        if type(el) ~= "table" then return end
        local new = msg and ((poor and XP_POOR or XP_COLOR) .. msg .. "|r") or nil
        local text = type(el.text) == "string" and el.text or ""
        if el.aqXP == new and (not new or text:find(new, 1, true)) then return end
        if el.aqXP then
            local i, j = text:find("\n" .. el.aqXP, 1, true)
            if not i then i, j = text:find(el.aqXP, 1, true) end
            if i then text = text:sub(1, i - 1) .. text:sub(j + 1) end
        end
        if new then
            if text == "" then return end           -- never on an element without a line of its own
            text = text .. "\n" .. new
        end
        el.aqXP = new
        el.text = text
        if el.step and not quiet then addon.UpdateStepText(el) end
    end

    -- Quests of the guide's optional elite pickups ("#czgtry elite"): their mobs are counted as normal mobs.
    local eliteCache = setmetatable({}, {__mode = "k"})
    local function EliteQuests(guide)
        local c = eliteCache[guide]
        if c then return c end
        c = {}
        for _, step in ipairs(guide and guide.steps or {}) do
            if step.czgtry == "elite" then
                for _, el in ipairs(step.elements or {}) do
                    if ACCEPT[el.tag] and tonumber(el.questId) then c[abs(el.questId)] = true end
                end
            end
        end
        eliteCache[guide] = c
        return c
    end

    local function KillLine(p, guide, step, L)
        local seen, kills, paidPlan, paidHere, lo, hi, planLevel = {}, 0, 0, 0, 0, 0, nil
        local elite
        for _, el in ipairs(step.elements or {}) do
            local key, e = StepEntry(p, el)
            if key and not seen[key] and e.k > 0 and e.d > 0 then
                seen[key] = true
                if EliteQuests(guide)[abs(el.questId)] then elite = true end
                local per = MobXP(L, e.m)
                kills, paidPlan, paidHere = kills + e.k, paidPlan + e.d, paidHere + per * e.k
                local a, b = per, per
                if tonumber(e.lo) and tonumber(e.hi) and e.lo > 0 and e.hi >= e.lo then a, b = MobXP(L, e.lo), MobXP(L, e.hi) end
                lo, hi = lo + math.min(a, b) * e.k, hi + math.max(a, b) * e.k
                planLevel = planLevel and math.min(planLevel, e.l) or e.l
            end
        end
        if kills <= 0 then return end
        local planned, here = paidPlan / kills, paidHere / kills
        lo, hi = lo / kills, hi / kills
        local last
        for _, name in ipairs(MobNames(step)) do
            local k = lastKill[name]
            if k and (not last or k.t > last.t) then last = k end
        end
        local tail = last and fmt("; your last kill here gave %s", Comma(last.xp)) or ""
        if hi <= 0 then
            return fmt("At your level (%d) these mobs are grey: no XP from them (planned %s each at %d)%s", L, Comma(planned), planLevel, tail), true
        end
        if elite then
            -- not confirmed in play on Forever, so the line says so
            tail = "; counted as normal mobs: an elite pays double in Classic (not confirmed on Forever)" .. tail
        end
        local each = (Round(hi) - Round(lo) >= 5) and fmt("%s-%s", Comma(lo), Comma(hi)) or Comma(here)
        if math.abs(here - planned) <= math.max(1, planned * 0.05) then
            return fmt("At your level (%d): about %s XP each, as planned%s", L, each, tail), false
        end
        local poor = here < planned * 0.5
        return fmt("At your level (%d): about %s XP each (planned %s at %d)%s%s", L, each, Comma(planned), planLevel,
                   poor and ": these mobs give little XP at your level" or "", tail), poor
    end

    local function HandInLine(q, L)
        local here, planned = QuestXP(q.b, q.ql, L), PlannedQuestXP(q)
        if here == planned then return fmt("At your level (%d): +%s XP, as planned", L, Comma(here)), false end
        local why = ""
        local above = L - q.ql
        if here < planned and above >= 6 then
            local pct = math.max(5, math.min(10, 2 * (q.ql - L) + 20)) * 10
            why = fmt(": you are %d levels above the quest, so it pays %d%%", above, pct)
        elseif here > planned then
            why = ": you are lower than the plan, so it pays more"
        end
        return fmt("At your level (%d): +%s XP (planned %s at %d)%s", L, Comma(here), Comma(planned), q.l, why), here < planned * 0.6
    end

    -- The guide's own time estimate in hours: the plan's guides[i].h when the guide file exports it, else
    -- the generator's sentence "Total about N XP in roughly H hours" in the guide's first steps.
    local hoursCache = setmetatable({}, {__mode = "k"})
    local function GuideHours(guide, pg)
        if pg and tonumber(pg.h) and pg.h > 0 then return pg.h end
        local c = hoursCache[guide]
        if c == nil then
            c = false
            for i = 1, math.min(#guide.steps, 6) do
                for _, el in ipairs(guide.steps[i].elements or {}) do
                    local t = OriginalText(el)
                    local h = t and t:match("XP in roughly ([%d%.]+) hours?")
                    if h and tonumber(h) and tonumber(h) > 0 then c = tonumber(h) break end
                end
                if c then break end
            end
            hoursCache[guide] = c
        end
        return c or nil
    end

    local function GrindPerHour(p, L)
        local g = type(p.grind) == "table" and p.grind or {}
        local sec = tonumber(g.sec) or GRIND_SEC
        local eff = tonumber(g.eff) or GRIND_EFF
        return MobXP(L, L) / sec * eff * 3600
    end

    -- What the rest of the guide pays, at the plan's levels and at level L.
    local function Remaining(p, guide, L)
        local cur = addon.GetGuideProgress(guide) or 1
        local r = {planK = 0, hereK = 0, planQ = 0, hereQ = 0, counted = 0, total = 0, extra = 0, extraXP = 0, flat = 0, flatN = 0}
        local seenS, seenQ, allS, allQ, seenX = {}, {}, {}, {}, {}
        for i, step in ipairs(guide.steps) do
            local live = i >= cur and not step.completed
            for _, el in ipairs(step.elements or {}) do
                local key, e = StepEntry(p, el)
                local qid = key and abs(el.questId)
                if key and e.k > 0 and (tonumber(e.x) or 0) <= 0 and Extra(p, qid) then
                    -- the kills of a race or class quest of this character: not in the guide's own numbers
                    if live and not seenS[key] and not TurnedIn(qid) then
                        seenS[key] = true
                        r.planK, r.hereK = r.planK + e.d, r.hereK + MobXP(L, e.m) * e.k
                        r.extraXP = r.extraXP + e.d
                        if not seenX[qid] then seenX[qid] = true r.extra = r.extra + 1 end
                        r.level = r.level or e.l
                    end
                elseif key and e.k > 0 and (tonumber(e.x) or 0) > 0 then
                    if not allS[key] then allS[key] = true r.total = r.total + e.x end
                    if live and not seenS[key] and not TurnedIn(abs(el.questId)) then
                        seenS[key] = true
                        r.planK, r.hereK = r.planK + e.d, r.hereK + MobXP(L, e.m) * e.k
                        r.counted = r.counted + e.x
                        r.level = r.level or e.l
                    end
                end
                local id, q = QuestEntry(p, el)
                if id then
                    local x = PlannedQuestXP(q)
                    if not allQ[id] then allQ[id] = true r.total = r.total + x end
                    if live and not seenQ[id] and not TurnedIn(id) then
                        seenQ[id] = true
                        r.planQ, r.hereQ = r.planQ + x, r.hereQ + QuestXP(q.b, q.ql, L)
                        r.counted = r.counted + x
                        r.level = r.level or q.l
                    end
                end
                local xid, xq = ExtraHandIn(p, el)
                if xid and live and not seenQ[xid] and not TurnedIn(xid) then
                    seenQ[xid] = true
                    if not seenX[xid] then seenX[xid] = true r.extra = r.extra + 1 end
                    r.extraXP = r.extraXP + xq.x
                    if Scalable(xq) then
                        r.planQ, r.hereQ = r.planQ + xq.x, r.hereQ + QuestXP(xq.b, xq.ql, L)
                        r.level = r.level or xq.l
                    else
                        -- no XP level in the plan data: counted at the plan's figure, kept out of the percentage
                        r.flat, r.flatN = r.flat + xq.x, r.flatN + 1
                    end
                end
            end
        end
        return r
    end

    -- The loaded guide of a plan title (in `group` when given, else the first of that name).
    local function FindGuide(name, group)
        name = NormName(name)
        if not name then return nil end
        if group and type(addon.GetGuideTable) == "function" then
            local ok, g = pcall(addon.GetGuideTable, group, name)
            if ok and type(g) == "table" then return g end
        end
        for _, g in pairs(type(addon.guides) == "table" and addon.guides or {}) do
            if type(g) == "table" and g.name == name and (not group or g.group == group) then return g end
        end
        if group then return FindGuide(name) end
    end

    -- Would the addon offer this plan guide to this character now? A guide carries "#maxlevel": above it the addon
    -- leaves the guide out of its list and passes over it at the end of the guide before it.
    local function Offered(entry, group)
        local g = FindGuide(entry.t, group)
        if not g or type(addon.IsGuideActive) ~= "function" then return true end     -- not known here: as before
        local ok, yes = pcall(addon.IsGuideActive, g)
        return not ok or (yes and true or false)
    end

    -- The guide the addon opens when `guide` ends: the first guide of its "#next A;B;C" list that it offers this
    -- character, else the last one listed (the addon's own rule). -> plan index, plan entry, names passed over
    local function NextOf(p, guide)
        if type(guide.next) ~= "string" then return end
        local found, passed, last = nil, {}, nil
        for raw in guide.next:gmatch("[^;]+") do
            raw = raw:match("^%s*(.-)%s*$")
            local group = raw:match("^(.-)\\") or guide.group
            local name = NormName(raw)
            for i, g in pairs(p.guides) do
                if type(g) == "table" and NormName(g.t) == name then
                    last = {i = i, g = g}
                    if Offered(g, group) then found = last else passed[#passed + 1] = g.t end
                    break
                end
            end
            if found then break end
        end
        found = found or last
        if found and passed[#passed] == found.g.t then passed[#passed] = nil end
        if found then return found.i, found.g, passed end
    end

    -- A guide of the chain planned near level L, preferring the first one after this guide; never one the addon
    -- no longer offers this character (above its "#maxlevel").
    local function GuideForLevel(p, index, L, group)
        local best, bestScore
        for i, g in pairs(p.guides) do
            local a = type(g) == "table" and tonumber(g.a)
            if a and i ~= index and a > 1 and a <= L + 1 and a >= L - 2 and Offered(g, group) then
                local score = (i > index and 0 or 1000) + math.abs(a - L) * 100 + i / 1000
                if not bestScore or score < bestScore then best, bestScore = i, score end
            end
        end
        return best and p.guides[best] or nil
    end

    local function Pct(a, b) return b > 0 and Round(100 * a / b) or 100 end

    -- One line: the plan's level against the character's, what the rest of the guide pays, and grinding.
    local function Verdict(guide, L)
        local p = Plan()
        local index, pg = PlanGuide(guide)
        if not (p and index) then return end
        local r = Remaining(p, guide, L)
        if not r.level then return nil, "done" end
        local parts = {}
        local kp, qp = Pct(r.hereK, r.planK), Pct(r.hereQ, r.planQ)
        local asPlanned = math.abs(L - r.level) <= 1 and kp >= 95 and kp <= 105 and qp >= 95
        if asPlanned then
            parts[1] = fmt("Planned for %d, you are %d: XP as planned", r.level, L)
        else
            local what = {}
            if r.planK > 0 then what[#what + 1] = fmt("kills pay about %d%%", kp) end
            if r.planQ > 0 then what[#what + 1] = qp >= 100 and "quests in full" or fmt("quests about %d%%", qp) end
            parts[1] = fmt("Planned for %d, you are %d: %s", r.level, L, table.concat(what, ", "))
            if L < r.level - 1 then parts[1] = parts[1] .. " (the mobs will be harder and some quests may not be offered yet)" end
        end
        if r.extra > 0 then
            parts[1] = parts[1] .. fmt(" (with %d race or class quest%s for you, about %s XP at the plan's levels%s)", r.extra,
                r.extra == 1 and "" or "s", Comma(r.extraXP),
                r.flatN > 0 and fmt("; %d of them counted at the plan's figure, as the plan data has no XP level for %s", r.flatN, r.flatN == 1 and "it" or "them") or "")
        end
        local hours, losing = GuideHours(guide, pg), false
        if hours and r.total > 0 and r.counted > 0 then
            -- the guide's time covers its own numbers; race and class quests are taken to cost time at the
            -- guide's own rate at the plan's levels
            local left = hours * (r.counted + r.extraXP) / r.total
            local rate, grind = (r.hereK + r.hereQ + r.flat) / left, GrindPerHour(p, L)
            if grind > 0 then
                local ratio = rate / grind
                if ratio >= 1 then
                    parts[#parts + 1] = fmt("the rest of the guide still beats grinding (about %s XP an hour against %s)", Comma(rate), Comma(grind))
                elseif ratio >= EFF_KEEP then
                    parts[#parts + 1] = fmt("the rest of the guide is about as good as grinding mobs of your level (%s XP an hour against %s)", Comma(rate), Comma(grind))
                else
                    losing = true
                    parts[#parts + 1] = fmt("grinding mobs of your level pays more (about %s XP an hour against %s for the rest of the guide)", Comma(grind), Comma(rate))
                end
            end
        end
        if L >= r.level + 3 or (r.planK > 0 and kp < 70) or losing then
            local nextG = GuideForLevel(p, index, L, guide.group)
            if nextG then parts[#parts + 1] = fmt("consider the next guide: %s (planned for %d)", nextG.t, nextG.a) end
        end
        return table.concat(parts, "; ")
    end
    A.XPVerdict = function(guide, L) return Verdict(guide or addon.currentGuide, L or Level()) end

    -- The closing step (".zone" to the next guide, ".xp" when the plan is short of its level): where the
    -- character stands against the next guide's level.
    local function ClosingLine(p, guide, step, L)
        local closing
        for _, el in ipairs(step.elements or {}) do
            if el.tag == "zone" or (el.tag == "xp" and step.czgnote == nil) then closing = true end
        end
        if not closing then return end
        -- "#next A;B;C": the guide the addon will open, after the ones this character is past
        local ni, ng, passed = NextOf(p, guide)
        if not (ng and tonumber(ng.a)) then return end
        local a = ng.a
        local over = passed and passed[1] and fmt(" (the chain passes over %s: you are past %s)", table.concat(passed, ", "),
                                                    #passed == 1 and "its level" or "their levels") or ""
        if L >= a + 3 then
            local other = GuideForLevel(p, ni - 0.5, L, guide.group)
            local tail = other and other.t ~= ng.t and fmt(": consider %s (planned for %d)", other.t, other.a) or ""
            return fmt("You are level %d; %s is planned for %d, so its mobs and quests pay less%s%s", L, ng.t, a, tail, over), true
        end
        return fmt("You are level %d; %s is planned for %d%s", L, ng.t, a, over), false
    end

    local function TimeText(sec)
        if sec < 5400 then return fmt("%d min", math.max(1, Round(sec / 60))) end
        return fmt("%.1f h", sec / 3600)
    end

    -- Kills of mobs of your own level from now to level `target` and `extra` XP into it (negative: that much XP
    -- before it): kills with the rested pool R (kill XP doubled until R XP has been earned that way), their time at
    -- the plan's grind, and the kills without rest. nil when the character is there already.
    local function KillsTo(p, target, R, extra)
        local L, toNext = Level(), p.xpToNext
        if L <= 0 or not tonumber(target) or type(toNext) ~= "table" then return end
        target, extra = math.min(target, 60), extra or 0
        local have = tonumber((Game("UnitXP", "player"))) or 0
        local need = {}                                 -- level -> XP still to earn in it
        for l = L, target - 1 do need[l] = tonumber(toNext[l]) or 0 end
        if extra > 0 then need[target] = extra
        elseif extra < 0 and need[target - 1] then need[target - 1] = need[target - 1] + extra end
        if not need[L] then return end                  -- past the target level
        need[L] = need[L] - have
        local kills, plain = 0, 0
        R = math.max(0, R or 0)
        for l = L, target do
            local n, xp = need[l] or 0, MobXP(l, l)
            if n > 0 and xp > 0 then
                local doubled = math.min(n, R)
                R = R - doubled
                kills, plain = kills + doubled / (2 * xp) + (n - doubled) / xp, plain + n / xp
            end
        end
        if kills <= 0 then return end
        local g = type(p.grind) == "table" and p.grind or {}
        local sec = (tonumber(g.sec) or GRIND_SEC) / math.max(0.1, tonumber(g.eff) or GRIND_EFF)
        return math.ceil(kills), math.ceil(kills) * sec, math.ceil(plain)
    end

    local function Rested()
        local r = tonumber((Game("GetXPExhaustion"))) or 0
        return r > 0 and r or 0
    end

    -- A "reach level N" line (.xp N, .xp N.f for a share into level N, .xp N+x / N-x for XP into or before it) the
    -- character has not reached: the kills it takes, and what rested XP does to them. Not on an ".xp N,1" line: that
    -- one only closes its step from level N on (the closing step's way out), it asks for no grinding.
    local function GrindText(p, el, L)
        if el.tag ~= "xp" or type(el.level) ~= "number" or el.reverseLogic or el.skipstep or el.completed then return end
        local x = tonumber(el.xp) or 0
        local extra = (x > 0 and x < 1) and x * (tonumber(p.xpToNext and p.xpToNext[el.level]) or 0) or x
        local R = Rested()
        local kills, sec, plain = KillsTo(p, el.level, R, extra)
        if not kills then return end
        local to = (x > 0 and x < 1) and fmt("level %d (%d%%)", el.level, Round(x * 100)) or fmt("level %d", el.level)
        if R > 0 and plain > kills then
            return fmt("Rested: %s XP (kills pay double until it is used up): about %s kills (%s) to reach %s instead of %s",
                       Comma(R), Comma(kills), TimeText(sec), to, Comma(plain))
        end
        return fmt("About %s kills of your level (%s) to reach %s. Rested XP doubles kill XP: it builds while you are logged out, fastest in an inn or a city",
                   Comma(kills), TimeText(sec), to)
    end

    local function GrindLines(p, step, L, quiet)
        for _, el in ipairs(step.elements or {}) do
            if el.tag == "xp" then SetXPNote(el, GrindText(p, el, L), nil, quiet) end
        end
    end

    local function XPLines(p, guide, step, L, quiet)
        GrindLines(p, step, L, quiet)
        if step.czgnote == "level" or step.czgnote == "bridge" then return end
        local line, poor = KillLine(p, guide, step, L)
        SetXPNote(KillHolder(step), line, poor, quiet)
        for _, el in ipairs(step.elements or {}) do
            local id, q = QuestEntry(p, el)
            if id then
                local msg, low = HandInLine(q, L)
                SetXPNote(el, msg, low, quiet)
            end
            local xid, xq = ExtraHandIn(p, el)
            if xid then
                if Scalable(xq) then
                    local msg, low = HandInLine(xq, L)
                    SetXPNote(el, msg, low, quiet)
                else
                    SetXPNote(el, fmt("Your race or class quest: planned +%s XP at the plan's level; the plan data has no XP level for it, so it is not worked out for level %d",
                                      Comma(xq.x), L), nil, quiet)
                end
            end
        end
        if step.index == #guide.steps then
            local cl, cpoor = ClosingLine(p, guide, step, L)
            if cl then SetXPNote(Holder(step) or KillHolder(step), cl, cpoor, quiet) end
        end
    end

    local function XPOff()
        local d = DB()
        return not d or d.xp == "off"
    end

    -- At the level cap, or with XP turned off, kills and quests pay no XP: no line has anything to say.
    local function NoXP(L)
        local cap = tonumber(Game("GetMaxPlayerLevel"))
        if cap and cap > 0 and L >= cap then return true end
        return Game("IsXPUserDisabled") and true or false
    end

    local function ScrubXP(guide)
        if not guide or not guide.steps then return end
        for _, step in ipairs(guide.steps) do
            for _, el in ipairs(step.elements or {}) do
                if el.aqXP then SetXPNote(el, nil) end
            end
        end
        xpState.annotated, xpState.level = nil, nil
    end

    -- After every step change, level-up and loading screen.
    local function XPRefresh(guide, force)
        local p = Plan()
        if not (p and guide and guide.steps and PlanGuide(guide)) then return end
        local L = Level()
        if XPOff() or Mode() == "skip" or (L > 0 and NoXP(L)) then
            if xpState.annotated == guide then ScrubXP(guide) end
            return
        end
        if L <= 0 then return end
        if force or xpState.annotated ~= guide or xpState.level ~= L then
            -- every step gets its lines; only the steps near the current one are redrawn at once, so a level-up
            -- does not redraw a hundred steps in one frame
            local cur = addon.GetGuideProgress(guide) or 1
            for i, step in ipairs(guide.steps) do
                XPLines(p, guide, step, L, not step.active and (i < cur - 1 or i > cur + 15))
            end
            xpState.annotated, xpState.level = guide, L
        else
            for _, step in ipairs(ActiveSteps()) do
                if step.index and guide.steps[step.index] == step then XPLines(p, guide, step, L) end
            end
        end
        local key = fmt("%s:%d", GuideKey(guide) or "?", L)
        if xpState.verdict ~= key and A.IsReady() then
            xpState.verdict = key
            local v = Verdict(guide, L)
            if v then addon.comms.PrettyPrint("|cff33ff99[Guide XP]|r %s.", v) end
        end
    end

    -- "Gordunni Brute dies, you gain 104 experience. (+104 exp Rested bonus)": the base XP of the kill.
    -- The kill message as this client writes it: COMBATLOG_XPGAIN_FIRSTPERSON is "%s dies, you gain %d experience."
    -- in English; other languages word and order it differently. The English form stays the fallback.
    local killPattern, killSwapped
    local function ParseKill(msg)
        if killPattern == nil then
            killPattern = false
            local f = _G.COMBATLOG_XPGAIN_FIRSTPERSON
            local s, d = type(f) == "string" and f:find("%%%d?%$?s"), type(f) == "string" and f:find("%%%d?%$?d")
            if s and d then
                killSwapped = d < s
                f = f:gsub("%%%d?%$?s", "\1"):gsub("%%%d?%$?d", "\2")
                f = f:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0")
                killPattern = "^" .. f:gsub("\1", "(.-)"):gsub("\2", "(%%d+)")
            end
        end
        local name, total
        if killPattern then
            name, total = msg:match(killPattern)
            if killSwapped then name, total = total, name end
        end
        if not (name and name ~= "" and tonumber(total)) then name, total = msg:match("^(.+) dies, you gain (%d+) experience") end
        total = tonumber(total)
        if not (name and name ~= "" and total) then return nil end
        local bonus = 0      -- rested and group bonuses: "(+125 exp Rested bonus)", "(+20 group bonus)"
        for n in msg:gmatch("%(%+(%d+)") do bonus = bonus + tonumber(n) end
        return name, total, bonus
    end

    local function OnKillXP(msg)
        msg = Clean(msg)
        if type(msg) ~= "string" then return end
        local name, total, bonus = ParseKill(msg)
        if not name then return end
        -- in a group the kill's XP is shared out, so it says nothing about what a kill pays alone
        if Game("IsInGroup") or msg:find("group bonus", 1, true) then return end
        lastKill[name] = {xp = total - bonus, t = GetTime()}
        local guide = addon.currentGuide
        local p = Plan()
        if not (p and guide and guide.steps and PlanGuide(guide)) or XPOff() or Mode() == "skip" then return end
        local L = Level()
        for _, step in ipairs(ActiveSteps()) do
            if step.index and guide.steps[step.index] == step then
                GrindLines(p, step, L)          -- a grind step's kill count, with what is left of the rested pool
                for _, m in ipairs(MobNames(step)) do
                    if m == name then XPLines(p, guide, step, L) break end
                end
            end
        end
    end
    XP.Refresh, XP.OnKill, XP.Scrub, XP.Verdict, XP.NoXP = XPRefresh, OnKillXP, ScrubXP, Verdict, NoXP

    -- For the prerequisites section: a plan quest's hand-in XP at level L, the planned kills of its
    -- objectives, and what grinding pays per hour at L. nil when the guide file has no plan.
    XP.QuestAt = function(id, L)
        local p = Plan()
        local q = p and (p.quests[id] or Extra(p, id))
        if type(q) ~= "table" then return nil end
        if Scalable(q) then return QuestXP(q.b, q.ql, L) end
        return tonumber(q.x)
    end
    XP.KillsOf = function(id)
        local p = Plan()
        if not p then return 0 end
        local n, prefix = 0, tostring(id) .. ":"
        for key, e in pairs(p.steps) do
            if type(key) == "string" and key:sub(1, #prefix) == prefix and type(e) == "table" then n = n + (tonumber(e.k) or 0) end
        end
        return n
    end
    XP.GrindAt = function(L)
        local p = Plan()
        return p and GrindPerHour(p, L) or nil
    end
    -- The plan's running speed at level L in yards a second (it rides from its mount level).
    XP.Speed = function(L)
        local p = Plan()
        local g = p and type(p.grind) == "table" and p.grind or {}
        if tonumber(g.mount) and tonumber(g.myps) and (L or 0) >= g.mount then return g.myps end
        return tonumber(g.yps) or 7
    end

    -- /rxpa xp: the rested pool, and the kills to the level an active step asks for.
    XP.RestedText = function(guide)
        local p, L = Plan(), Level()
        if not p or L <= 0 then return nil end
        for _, step in ipairs(ActiveSteps()) do
            if not guide or (step.index and guide.steps[step.index] == step) then
                for _, el in ipairs(step.elements or {}) do
                    local t = GrindText(p, el, L)
                    if t then return t end
                end
            end
        end
        local R = Rested()
        if R <= 0 then return nil end
        local xp = MobXP(L, L)
        return fmt("Rested: %s XP: kills pay double until it is used up (about %s kills of your level)", Comma(R),
                   Comma(math.ceil(R / math.max(1, 2 * xp))))
    end

    -- /rxpa go <zone words | level>: open the plan guide that fits. -> message
    XP.Go = function(arg)
        local p = Plan()
        if not p then return "No guide file with a plan is loaded." end
        local group = addon.currentGuide and PlanGuide(addon.currentGuide) and addon.currentGuide.group or nil
        local L, best = tonumber(arg), nil
        local function Fits(g)      -- a starting zone is for the races it is planned for
            if not (type(g.w) == "string" and g.w ~= "" and type(addon.applies) == "function") then return true end
            local ok, yes = pcall(addon.applies, g.w)
            return not ok or (yes and true or false)
        end
        if L then
            -- the chain guide planned for the highest level up to L (ties: the earlier one); below the chain, the
            -- starting zone of this character's race
            for i, g in pairs(p.guides) do
                local a = type(g) == "table" and tonumber(g.a)
                if a and a <= L and (g.c == nil or g.c == "chain") and a > 1 and
                   (not best or a > best.g.a or (a == best.g.a and i < best.i)) then best = {i = i, g = g} end
            end
            if not best then
                for i, g in pairs(p.guides) do
                    if type(g) == "table" and tonumber(g.a) == 1 and (g.c == nil or g.c == "start") and Fits(g) and
                       (not best or i < best.i) then best = {i = i, g = g} end
                end
            end
            if not best then return fmt("No guide of the plan starts at or below level %d.", L) end
        else
            local words = {}
            for w in tostring(arg or ""):lower():gmatch("%S+") do words[#words + 1] = w end
            if not words[1] then return "Usage: /rxpa go <zone> or /rxpa go <level>, for example /rxpa go feralas or /rxpa go 30" end
            local mine = Level()
            for i, g in pairs(p.guides) do
                local t = type(g) == "table" and type(g.t) == "string" and g.t:lower()
                local all = t and true
                for _, w in ipairs(words) do all = all and t:find(w, 1, true) ~= nil end
                if all and Fits(g) then
                    -- several (a zone in two parts): the one planned nearest below your level, else the lowest
                    local a = tonumber(g.a) or 0
                    local score = (a <= mine and (mine - a) or (1000 + a)) * 1000 + i
                    if not best or score < best.score then best = {i = i, g = g, score = score} end
                end
            end
            if not best then return fmt("No guide of the plan has \"%s\" in its name.", tostring(arg)) end
        end
        local guide = FindGuide(best.g.t, group)
        if not (guide and type(addon.LoadGuide) == "function") then return fmt("%s is not loaded.", best.g.t) end
        local ok = pcall(addon.LoadGuide, addon, guide)
        if not ok then return fmt("%s could not be opened.", best.g.t) end
        return fmt("Opened %s (planned for level %d).", best.g.t, tonumber(best.g.a) or 0)
    end
end
XP.Setup()

---------------------------------------------------------------------------
-- After every step change: notes back in place, and no second trip to a hostile NPC
---------------------------------------------------------------------------
local function AfterStepChange()
    watchQueued = false
    local guide = addon.currentGuide
    if not guide or guide.empty then return end
    if Mode() == "skip" then
        for _, step in ipairs(ActiveSteps()) do ScrubNotes(step) end
        XP.Refresh(guide)   -- v4: takes its lines off again
        return
    end
    XP.Refresh(guide)       -- v4: XP at the character's level
    local g, mode = Watching()
    if not g then return end
    -- the player went back to a step that had been set aside for its NPC: judge it afresh
    local current = guide.steps[addon.GetGuideProgress(guide)]
    if LiveStep(guide, current) and not current.completed then
        local e, entries = EntryOf(guide, current)
        if e and e.kind == "npc" and not e.surfaced then entries[StepKey(current)] = nil end
    end
    for _, step in ipairs(ActiveSteps()) do
        if LiveStep(guide, step) then RefreshNotes(guide, step, mode) end
    end
    CheckKnownHostile(guide, mode)
    -- a Recovery step the engine has just retired (by something that is not a quest event, such as
    -- setting the hearthstone): tidy its entry now instead of at the next quest event
    for key, e in pairs(Entries(guide) or {}) do
        local idx = e.surfaced and IndexOf(guide, key)
        if idx and RXPCData.stepSkip[idx] then
            Kick()
            break
        end
    end
end

local function ScheduleWatch()
    if watchQueued then return end
    watchQueued = true
    Later(0.2, AfterStepChange)
end

-- Runs whenever the addon evaluates a pickup of an active step.
local function AcceptPost(self, el)
    local guide, mode = Watching()
    local step = el.step
    if not guide or el.ids or not el.questId or not LiveStep(guide, step) then return end
    local id = abs(el.questId)
    if not Missing(id) then
        refusing[el], refuseWhy[el] = nil, nil
        local e, entries = EntryOf(guide, step)
        if e and Has(e.rf, id) then
            Drop(e.rf, id)
            if not e.rf[1] then e.rf, e.at = nil, nil end
            if not e.surfaced and Dead(e) then entries[StepKey(step)] = nil end
        end
    elseif mode == "adapt" and not el.completed and RefusedHere(guide, step, id) then
        addon.SetElementComplete(self, true)    -- still set aside: keep the rest of the step moving
    end
    PRE.Check(guide, step, el, false)           -- a missing pre-quest, or a quest no longer offered
    NoteAccept(guide, step, el, mode)
end

---------------------------------------------------------------------------
-- Prerequisites the player skipped
--
-- A guide file can register what the game checks before it offers a quest (the generator knows it
-- from the database the guide was planned with):
--   addon.adaptive.RegisterQuestInfo({[questId] = {p = {...}, g = {...}, pa = id, l = level,
--                                      x = {...}, b = id, gd = "guide", w = "giver|zone|x,y|level"}, ...})
--   p   pre-quests, one of them is enough      g   pre-quests, all of them
--   pa  a quest that must be in the log         l   required level
--   x   quests of which only one can be done    b   the quest this breadcrumb leads to
--   gd  the guide that hands the quest in (on a pre-quest a guide needs from another guide)
--   w   where a quest that no guide covers starts (on that quest's own entry)
-- Several files may register the same quest: fields already known are kept, missing ones are added.
-- Without it Questie's database, when installed, gives the same fields; with neither, nothing here acts.
--
-- On the pickup step, and on pickups up to 8 steps ahead, those fields are checked against the
-- quest log:
--   - a pre-quest this guide does earlier and the player skipped: its step comes back as a Recovery
--     step when the detour pays (the XP of the quests it opens, against the time to go there and do
--     them, compared with grinding); otherwise the pickup is set aside, its later steps pass by
--     themselves, and it comes back if the pre-quest is done after all;
--   - a pre-quest skipped by hand: the pickup is set aside the same way, without asking again;
--   - a pre-quest no guide here covers: who gives it, where, from what level; the pickup is set aside;
--   - a quest the game will not offer any more (a quest exclusive with it, or the quest a breadcrumb
--     leads to, is done or in the log): said once, skipped with every step that needs it.
-- One red line on the pickup, one chat line per pickup, /rxpa pre for the rest of the guide.
---------------------------------------------------------------------------
do
    local info, crumbsOf = PRE.info, PRE.crumbs
    local fromDB = {}               -- quest id -> fields read from Questie's database (false: none)
    local said = {}                 -- "guide:quest" -> true once the chat line about it was given
    local covered = {}              -- "guide:quest" -> true: a chat line has already named this pickup
    local needers = setmetatable({}, {__mode = "k"})    -- guide -> quest id -> quests of the guide that need it
    -- the generator's time model (running speed from the plan, 38 s a kill) and its rule to keep a quest at 75%
    -- of grinding
    local KILL_SEC, TALK_SEC, KEEP = 38, 20, 0.75

    local function Num(n)
        local s = tostring(math.floor((n or 0) + 0.5))
        return (s:reverse():gsub("(%d%d%d)", "%1,"):reverse():gsub("^,", ""))
    end

    -- A list of quest ids from the data (a table, a single number, or nothing).
    local function List(v)
        if type(v) == "number" then return v ~= 0 and {v} or nil end
        if type(v) ~= "table" then return nil end
        local out = {}
        for _, x in ipairs(v) do
            x = tonumber(x)
            if x and x ~= 0 then out[#out + 1] = x end
        end
        return out[1] and out or nil
    end

    function A.RegisterQuestInfo(t)
        if type(t) ~= "table" then return end
        for id, r in pairs(t) do
            id = tonumber(id)
            if id and type(r) == "table" then
                local cur = info[id]
                if cur then
                    for k, v in pairs(r) do if cur[k] == nil then cur[k] = v end end
                    r = cur
                else
                    info[id] = r
                end
                if tonumber(r.l) and not A.questLevel[id] then A.questLevel[id] = tonumber(r.l) end
                local b = tonumber(r.b)
                if b then
                    crumbsOf[b] = crumbsOf[b] or {}
                    AddUnique(crumbsOf[b], id)
                end
            end
        end
    end

    -- Questie's one-field read (QuestieDB.QueryQuestSingle), else the QuestieDB library's own.
    local function Query()
        local db = addon.questieDB
        if type(db) == "table" and type(db.QueryQuestSingle) == "function" then return db.QueryQuestSingle end
        local lib = _G.LibQuestieDB
        if type(lib) == "table" and type(lib.Quest) == "table" and type(lib.Quest.Get) == "function" then return lib.Quest.Get end
    end

    local function FromDatabase(id)
        local c = fromDB[id]
        if c ~= nil then return c or nil end
        c = false
        local q = Query()
        if q then
            local function get(k)
                local ok, v = pcall(q, id, k)
                if ok then return Clean(v) end
            end
            local r = {p = List(get("preQuestSingle")), g = List(get("preQuestGroup")), x = List(get("exclusiveTo")),
                       cb = List(get("breadcrumbs")), pa = tonumber(get("parentQuest")), b = tonumber(get("breadcrumbForQuestId")),
                       l = tonumber(get("requiredLevel"))}
            if r.pa == 0 then r.pa = nil end
            if r.b == 0 then r.b = nil end
            if r.l == 0 then r.l = nil end
            if next(r) then c = r end
        else
            local qq = QuestieQuest(id)     -- an older Questie: the pre-quest lists of its quest object
            if qq then c = {p = List(qq.preQuestSingle), g = List(qq.preQuestGroup)} end
        end
        fromDB[id] = c
        return c or nil
    end

    function PRE.Info(id)
        id = tonumber(id)
        if not id then return nil end
        id = abs(id)
        return info[id] or FromDatabase(id)
    end
    function PRE.Pre(id)
        local r = PRE.Info(id)
        if r then return r.p, r.g, r.pa end
    end
    -- A pre-quest of a group also counts as done when a quest exclusive with it is handed in (the game's rule).
    function PRE.Done(p)
        p = abs(tonumber(p) or 0)
        if TurnedIn(p) then return true end
        local r = PRE.Info(p)
        for _, x in ipairs(r and r.x or {}) do
            if TurnedIn(x) then return true end
        end
        return false
    end

    -- Why the game will not offer quest `id` any more: "excl", x (a quest exclusive with it is done or in
    -- the log), "crumb", t (the quest this breadcrumb leads to is done or in the log), "gonepre", p (a
    -- pre-quest that can no longer be had). nil while it can still be had.
    function PRE.Gone(id, depth)
        id = abs(tonumber(id) or 0)
        if id == 0 or OnQuest(id) or TurnedIn(id) then return nil end
        local r = PRE.Info(id)
        if not r then return nil end
        for _, x in ipairs(r.x or {}) do
            if x ~= id and (TurnedIn(x) or OnQuest(x)) then return "excl", x end
        end
        local b = tonumber(r.b)
        if b and (TurnedIn(b) or OnQuest(b)) then return "crumb", b end
        depth = (depth or 0) + 1
        if depth > MAX_CHAIN_DEPTH then return nil end
        for _, p in ipairs(r.g or {}) do
            if not PRE.Done(p) and PRE.Gone(p, depth) then return "gonepre", abs(p) end
        end
        if r.p and r.p[1] then
            for _, p in ipairs(r.p) do
                if TurnedIn(p) or not PRE.Gone(p, depth) then return nil end
            end
            return "gonepre", r.p[1]
        end
        return nil
    end

    -- What keeps quest `id` from being offered, by the data: {kind = "pre"|"parent"|"held"|"level"|gone kind, ...}.
    function PRE.Blockers(id)
        id = abs(tonumber(id) or 0)
        local r = PRE.Info(id)
        if not r then return nil end
        local gone, by = PRE.Gone(id)
        if gone then return {{kind = gone, id = by}} end
        local out = {}
        if r.p and r.p[1] then
            local any
            for _, p in ipairs(r.p) do any = any or TurnedIn(p) end
            if not any then out[#out + 1] = {kind = "pre", ids = r.p} end
        end
        for _, p in ipairs(r.g or {}) do
            if not PRE.Done(p) then out[#out + 1] = {kind = "pre", ids = {abs(p)}} end
        end
        local pa = tonumber(r.pa)
        if pa and not OnQuest(pa) then out[#out + 1] = {kind = "parent", ids = {pa}} end
        for _, c in ipairs(crumbsOf[id] or r.cb or {}) do
            if OnQuest(c) then out[#out + 1] = {kind = "held", id = c} end
        end
        local need = A.questLevel[id] or tonumber(r.l)
        if need and need > Level() then out[#out + 1] = {kind = "level", lvl = need} end
        return out[1] and out or nil
    end

    -- The option of a pre-quest list to send the player to: one in the log, else one this guide covers.
    local function Pick(guide, ids)
        for _, p in ipairs(ids) do if OnQuest(p) then return p end end
        local idx = BuildIndex(guide)
        for _, p in ipairs(ids) do if idx.accept[p] or idx.turnin[p] then return p end end
        return ids[1]
    end

    -- The guide that hands pre-quest p in, by the guide file (gd), when it is not this one.
    local function OtherGuide(guide, p)
        local r = PRE.Info(p)
        local gd = r and type(r.gd) == "string" and r.gd
        if not gd then return nil end
        local name = gd
        if type(addon.affix) == "function" then
            local ok, n = pcall(string.gsub, gd, "^(%d)-(%d%d?)", addon.affix)
            if ok and type(n) == "string" then name = n end
        end
        if name == guide.name then return nil end
        return gd
    end

    -- Where a quest no guide covers starts: the guide file's text, else Questie's giver and spawn.
    local function Where(p)
        local r = PRE.Info(p)
        if r and type(r.w) == "string" then
            local giver, zone, xy, lvl = r.w:match("^([^|]*)|([^|]*)|([^|]*)|?(%d*)")
            if giver and giver ~= "" then
                return fmt("%s%s%s%s", giver, zone ~= "" and (" in " .. zone) or "",
                           xy ~= "" and fmt(" (%s)", (xy:gsub(",", ", "))) or "", lvl ~= "" and fmt(", from level %s", lvl) or "")
            end
        end
        local q, db = Query(), addon.questieDB
        if not (q and type(db) == "table" and type(db.QueryNPCSingle) == "function") then return nil end
        local ok, by = pcall(q, p, "startedBy")
        local npc = ok and type(by) == "table" and type(by[1]) == "table" and tonumber(by[1][1])
        if not npc then return nil end
        local _, name = pcall(db.QueryNPCSingle, npc, "name")
        local _, spawns = pcall(db.QueryNPCSingle, npc, "spawns")
        name = Clean(name)
        if type(name) ~= "string" then return nil end
        local zone, pt
        if type(spawns) == "table" then
            for z, pts in pairs(spawns) do
                if type(pts) == "table" and type(pts[1]) == "table" then zone, pt = z, pts[1] break end
            end
        end
        local zname
        if zone and type(_G.C_Map) == "table" and type(_G.C_Map.GetAreaInfo) == "function" then
            local ok2, n = pcall(_G.C_Map.GetAreaInfo, zone)
            if ok2 and type(Clean(n)) == "string" then zname = n end
        end
        local lvl = tonumber((select(2, pcall(q, p, "requiredLevel"))))
        return fmt("%s%s%s%s", name, zname and (" in " .. zname) or "",
                   pt and fmt(" (%.1f, %.1f)", pt[1] or 0, pt[2] or 0) or "", (lvl and lvl > 0) and fmt(", from level %d", lvl) or "")
    end

    -- Quests of this guide that need quest p, directly or through others (p first), not done yet.
    local function Opens(guide, p)
        local rev = needers[guide]
        if not rev then
            rev = {}
            for qid in pairs(BuildIndex(guide).accept) do
                local single, group = PRE.Pre(qid)
                for _, x in ipairs(single or {}) do rev[x] = rev[x] or {} tinsert(rev[x], qid) end
                for _, x in ipairs(group or {}) do x = abs(x) rev[x] = rev[x] or {} tinsert(rev[x], qid) end
            end
            needers[guide] = rev
        end
        local out, seen, todo = {}, {[p] = true}, {p}
        while todo[1] do
            local x = table.remove(todo, 1)
            if Missing(x) then out[#out + 1] = x end
            for _, y in ipairs(rev[x] or {}) do
                if not seen[y] then seen[y] = true tinsert(todo, y) end
            end
        end
        return out
    end

    -- Is going back to step `back` for pre-quest p worth it? The XP of every quest it opens in this guide,
    -- against the time to walk there and back, kill and talk for them, compared with grinding at your
    -- level (the generator's rule: keep what pays three quarters of grinding). Without the guide's plan,
    -- or without a position, it is offered as before.
    local function Worth(guide, back, p)
        local L = Level()
        local grind = XP.GrindAt and XP.GrindAt(L)
        if not (grind and grind > 0 and L > 0) then return true end
        local xp, kills, n, quests = 0, 0, 0, Opens(guide, p)
        for _, q in ipairs(quests) do
            local x = XP.QuestAt(q, L)
            if x then xp, n = xp + x, n + 1 end
            kills = kills + XP.KillsOf(q)
        end
        if n == 0 then return true end
        local dist = guide.steps[back] and DistanceToPin(guide.steps[back])
        -- no position, or one no continent has (the position could not be read): offered as before
        if not dist or dist > 20000 then return true, {xp = xp, n = #quests} end
        local sec = 2 * dist / (XP.Speed and XP.Speed(L) or 7) + kills * KILL_SEC + #quests * 2 * TALK_SEC
        local then_ = grind * sec / 3600
        return xp >= KEEP * then_, {xp = xp, n = #quests, sec = sec, grind = then_}
    end
    PRE.Worth = Worth
    local function WorthText(w)
        if not w then return "" end
        local s = fmt("about %s XP for %d quest%s", Num(w.xp), w.n, w.n == 1 and "" or "s")
        if w.sec then
            s = s .. fmt(" in roughly %d minute%s, where grinding pays about %s", math.max(1, math.floor(w.sec / 60 + 0.5)),
                         math.floor(w.sec / 60 + 0.5) == 1 and "" or "s", Num(w.grind))
        end
        return s
    end
    PRE.WorthText = WorthText

    -- Set the pickup aside until pre-quest p is handed in: the step's backlog entry brings it back then,
    -- and the quest's later parts pass by themselves meanwhile (Deferred).
    local function SetAside(guide, step, el, p, kind)
        if Mode() ~= "adapt" or not (step.index and guide.steps[step.index] == step) then return end
        local entries = Entries(guide)
        if not entries then return end
        local key = StepKey(step)
        local e = entries[key]
        if not e then
            e = {kind = kind or "turnedin", ids = {p}, wasSticky = step.sticky and true or nil, fp = Fingerprint(step)}
            entries[key] = e
        end
        e.pq = e.pq or {}
        AddUnique(e.pq, abs(el.questId))
        if step.active and not el.completed then addon.SetElementComplete(FrameOf(el), true) end
    end

    -- The pickups from here on that wait for pre-quest p ("Name (step n)", at most four named).
    local function Affected(guide, p, id, at)
        local idx, current, found, out = BuildIndex(guide), addon.GetGuideProgress(guide), {}, {}
        local list = Opens(guide, p)
        if not Has(list, id) then tinsert(list, 1, id) end
        for _, q in ipairs(list) do
            if q ~= p then
                local s
                for _, i in ipairs(idx.accept[q] or {}) do if i >= math.min(current, at or current) then s = s or i end end
                if s then
                    covered[fmt("%s:%d", GuideKey(guide) or "", q)] = true
                    found[#found + 1] = {s, q}
                end
            end
        end
        table.sort(found, function(x, y) return x[1] < y[1] end)
        for i = 1, math.min(#found, 4) do out[i] = fmt("%s (step %d)", QName(found[i][2]), found[i][1]) end
        if #found > 4 then out[#out + 1] = fmt("%d more", #found - 4) end
        return table.concat(out, ", ")
    end

    local function Say(guide, id, msg, ...)
        local k = fmt("%s:%s", GuideKey(guide) or "", tostring(id))
        if said[k] then return end
        said[k] = true
        Print(msg, ...)
    end

    -- Pre-quest p of pickup el (quest id, on `step`) is missing: say what to do, and do it.
    -- ahead: the step is still to come (say it, act when it is reached); gated: the engine has passed the step.
    local function Explain(guide, step, el, p, ahead, gated)
        local id = abs(el.questId)
        local d = DB()
        local current = addon.GetGuideProgress(guide)
        local act = not ahead       -- a gated step already has its backlog entry: the set-aside adds to it
        local optional = step.czgtry ~= nil   -- an optional pickup (#czgtry): never a Recovery step for it
        local adapt = Mode() == "adapt"
        local lead = gated and fmt("Step %d (%s) was skipped: it needs %s", step.index, QName(id), QName(p))
                   or fmt("%s%s (step %d) needs %s first", ahead and "Coming up: " or "", QName(id), step.index, QName(p))
        local idx = BuildIndex(guide)
        local at = NearestBefore(idx.accept[p], current)
        local gone = d.dismissed and d.dismissed[fmt("%s:%d", GuideKey(guide), p)]
        if gone == "worth" then
            PRE.note[el] = fmt("Needs %s first, which was let go (not worth going back): set aside", QName(p))
            Say(guide, p, "%s, which was let go as not worth going back for. Set aside with it: %s.", lead, Affected(guide, p, id, step.index))
            if act then SetAside(guide, step, el, p) end
            return
        elseif gone or d.ignore[p] then
            PRE.note[el] = fmt("Needs %s first, which you skipped%s: set aside", QName(p), at and fmt(" at step %d", at) or "")
            Say(guide, p, "You skipped %s by hand%s. Set aside until you do it, as they need it: %s. /rxpa rescan offers %s again.",
                QName(p), at and fmt(" (step %d)", at) or "", Affected(guide, p, id, step.index), QName(p))
            if act then SetAside(guide, step, el, p) end
            return
        end
        if Deferred(guide, p) then
            PRE.note[el] = fmt("Needs %s first, which is set aside: set aside too", QName(p))
            if not covered[fmt("%s:%d", GuideKey(guide) or "", id)] then
                Say(guide, p, "%s, which is set aside (/rxpa lists why). It waits for it.", lead)
            end
            if act then SetAside(guide, step, el, p) end
            return
        end
        local sIdx, action, qid = Resolve(guide, p, current)
        if sIdx and sIdx < current then
            local worth, w = Worth(guide, sIdx, p)
            if optional then
                -- optional pickups do not pull anything back: say it on the step only
                PRE.note[el] = fmt("Needs %s first (step %d): set aside", QName(p), sIdx)
                if act then SetAside(guide, step, el, p) end
            elseif worth and not adapt then
                PRE.note[el] = fmt("Needs %s first (step %d)", QName(p), sIdx)
            elseif worth then
                local ok, why = Surface(guide, sIdx, {kind = "pickup", qid = id, forKey = StepKey(step)})
                if ok then
                    PRE.note[el] = fmt("Needs %s first: step %d is back as a Recovery step", QName(p), sIdx)
                    Say(guide, p, "%s, which you have not done. Step %d (%s %s) is back in your active steps, marked Recovery%s. It opens: %s.",
                        lead, sIdx, action == "turnin" and "turn in" or "accept", QName(qid), w and (": " .. WorthText(w)) or "",
                        Affected(guide, p, id, step.index))
                elseif why == "cap" then
                    PRE.note[el] = fmt("Needs %s first (step %d)", QName(p), sIdx)
                    Say(guide, p, "%s (step %d). %d Recovery steps are already active; it is added when one is done.", lead, sIdx, MAX_SURFACED)
                else
                    PRE.note[el] = fmt("Needs %s first (step %d)", QName(p), sIdx)
                    Say(guide, p, "%s (step %d). Other steps depend on that step, so go back to it with the step list.", lead, sIdx)
                end
            else
                PRE.note[el] = fmt("Needs %s first (step %d): not worth going back, set aside", QName(p), sIdx)
                Say(guide, p, "%s, which you have not done (step %d). Going back for it is not worth it: %s. Set aside until you do it: %s.",
                    lead, sIdx, WorthText(w), Affected(guide, p, id, step.index))
                if act then SetAside(guide, step, el, p) end
            end
        elseif sIdx then
            -- the guide does it later on (or on this very step, before the pickup): nothing is wrong
            if sIdx ~= step.index then PRE.note[el] = fmt("Needs %s first: the guide does it at step %d", QName(p), sIdx) end
        else
            local other = OtherGuidePickup(guide, p)
            other = other and tostring(other.name) or OtherGuide(guide, p)
            local where = not other and Where(p)
            PRE.note[el] = fmt("Needs %s first%s: set aside", QName(p),
                               other and fmt(" (%s)", other) or where and (": " .. where) or "")
            Say(guide, p, "%s, which %s. It is set aside and comes back when you have done it.", lead,
                other and ("is in another guide: " .. other) or
                where and ("no guide here covers: it starts with " .. where) or "no guide here covers")
            if act then SetAside(guide, step, el, p) end
        end
    end

    -- A pickup on `step`: check its prerequisites (ahead = the step is still to come).
    function PRE.Check(guide, step, el, ahead)
        if not (guide and step and type(el) == "table" and el.questId) or el.ids or el.textOnly then return end
        local mode = Mode()
        if mode == "skip" or not A.IsReady() then return end
        -- the addon redraws a step many times; nothing changes between two quest-log, level or step events
        local memo = PRE.stamp * 2 + (ahead and 1 or 0)
        if PRE.seen[el] == memo then return end
        PRE.seen[el] = memo
        local id = abs(el.questId)
        if not Missing(id) or (el.skip and not el.completed) then PRE.note[el] = nil return end
        local d = DB()
        if d.ignore[id] or (d.dismissed and d.dismissed[fmt("%s:%d", GuideKey(guide), id)]) then return end
        local b = PRE.Blockers(id)
        local first = b and b[1]
        if not first or first.kind == "level" then PRE.note[el] = nil return end
        local act = not ahead and mode == "adapt"
        if first.kind == "excl" or first.kind == "crumb" or first.kind == "gonepre" then
            local by = first.id
            if first.kind == "excl" then
                PRE.note[el] = fmt("Cannot be done any more: you did %s", QName(by))
                Say(guide, id, "%s%s (step %d) cannot be done any more: you %s %s, and only one of the two can be done. It is skipped, and so are the steps that need it.",
                    ahead and "Coming up: " or "", QName(id), step.index, TurnedIn(by) and "did" or "took", QName(by))
            elseif first.kind == "crumb" then
                PRE.note[el] = fmt("Closed: you already have %s, the quest it leads to", QName(by))
                Say(guide, id, "%s%s (step %d) is closed: you already have %s, the quest it leads to. It is skipped.",
                    ahead and "Coming up: " or "", QName(id), step.index, QName(by))
            else
                PRE.note[el] = fmt("Cannot be done any more: it needs %s, which can no longer be done", QName(by))
                Say(guide, id, "%s%s (step %d) cannot be done any more: it needs %s, which the game no longer offers. It is skipped.",
                    ahead and "Coming up: " or "", QName(id), step.index, QName(by))
            end
            if act and step.active and not el.completed then addon.SetElementComplete(FrameOf(el), true) end
            return
        end
        if first.kind == "held" then
            PRE.note[el] = fmt("Hand in %s first: the game does not offer this quest while it is in your quest log", QName(first.id))
            return
        end
        -- a missing pre-quest (or a quest that must be in the log)
        local p = Pick(guide, first.ids)
        -- the step hands it in itself, before the pickup: the hand-in's own marker and Recovery step cover it,
        -- unless that pre-quest was skipped by hand or set aside (then its hand-in passes by itself)
        local dd = DB()
        local skipped = (dd.dismissed and dd.dismissed[fmt("%s:%d", GuideKey(guide), p)]) or dd.ignore[p] or Deferred(guide, p)
        if not skipped then
            for _, x in ipairs(step.elements or {}) do
                if TURNIN[x.tag] and tonumber(x.questId) and abs(x.questId) == p then PRE.note[el] = nil return end
            end
        end
        if OnQuest(p) then
            local t = NearestBefore(BuildIndex(guide).turnin[p], addon.GetGuideProgress(guide))
            PRE.note[el] = fmt("Hand in %s first%s", QName(p), t and fmt(" (step %d)", t) or "")
            return
        end
        Explain(guide, step, el, p, ahead, false)
    end

    -- The engine has passed a pickup step whose gate quests (.isQuestTurnedIn / .isOnQuest) are missing.
    -- When the guide does such a quest earlier, the player skipped it: say so, as for any pickup.
    function PRE.Gated(step, ids)
        local guide = addon.currentGuide
        if not (guide and step.index and guide.steps[step.index] == step) or Mode() == "skip" then return end
        local idx = BuildIndex(guide)
        for _, el in ipairs(step.elements or {}) do
            if ACCEPT[el.tag] and el.questId and not el.ids and Missing(abs(el.questId)) then
                for _, p in ipairs(ids or {}) do
                    p = abs(tonumber(p) or 0)
                    local earlier = NearestBefore(idx.accept[p], step.index) or NearestBefore(idx.turnin[p], step.index)
                    -- done earlier in this guide, or in another guide of the file (gd)
                    if Missing(p) and ((earlier and earlier < step.index) or
                                       (not idx.accept[p] and not idx.turnin[p] and OtherGuide(guide, p))) then
                        Explain(guide, step, el, p, false, true)
                        return
                    end
                end
            end
        end
    end

    -- One line of /rxpa pre: why the pickup of `id` is held back.
    local function Reason(guide, id, b)
        local f = b[1]
        if f.kind == "excl" then return fmt("cannot be done any more (you did %s)", QName(f.id)) end
        if f.kind == "crumb" then return fmt("closed (you already have %s)", QName(f.id)) end
        if f.kind == "gonepre" then return fmt("cannot be done any more (needs %s)", QName(f.id)) end
        if f.kind == "held" then return fmt("hand in %s first", QName(f.id)) end
        if f.kind == "level" then return fmt("needs level %d (you are %d)", f.lvl, Level()) end
        local p = Pick(guide, f.ids)
        local idx = BuildIndex(guide)
        local at = NearestBefore(idx.accept[p], addon.GetGuideProgress(guide))
        local d = DB()
        local dk = d.dismissed and d.dismissed[fmt("%s:%d", GuideKey(guide), p)]
        local how = dk == "worth" and "let go, not worth going back" or dk and "skipped by hand" or
                    Deferred(guide, p) and "set aside" or OnQuest(p) and "in your log, not handed in" or "not done"
        return fmt("needs %s first (%s%s)", QName(p), at and fmt("step %d, ", at) or "", how)
    end

    -- /rxpa pre: the pickups from here to the end of the guide that wait for something.
    function PRE.Report(guide)
        local current, n = addon.GetGuideProgress(guide), 0
        for i = 1, #guide.steps do
            for _, el in ipairs(guide.steps[i].elements or {}) do
                if ACCEPT[el.tag] and el.questId and not el.ids then
                    local id = abs(el.questId)
                    -- behind: what was set aside or can no longer be done; from here on: what waits
                    local b = Missing(id) and (i >= current or Deferred(guide, id) or PRE.Gone(id)) and PRE.Blockers(id)
                    if b then
                        n = n + 1
                        if n <= 12 then Print("  step %d %s: %s", i, QName(id), Reason(guide, id, b)) end
                    end
                end
            end
        end
        if n > 12 then Print("  ... and %d more.", n - 12) end
        if n == 0 then Print("  Nothing ahead in this guide waits for a quest, a level or a choice you made.") end
        return n
    end

    -- For a refusal in a quest window: the reason the data gives, or nil.
    function PRE.Why(id)
        local b = PRE.Blockers(id)
        local f = b and b[1]
        if not f then return nil end
        if f.kind == "pre" or f.kind == "parent" then
            return fmt("it needs %s first", QName(f.ids and f.ids[1] or f.id))
        elseif f.kind == "excl" then
            return fmt("you did %s, and only one of the two can be done", QName(f.id))
        elseif f.kind == "crumb" then
            return fmt("you already have %s, the quest it leads to", QName(f.id))
        elseif f.kind == "held" then
            return fmt("hand in %s first", QName(f.id))
        end
    end

    function PRE.Forget()
        for k in pairs(said) do said[k] = nil end
        for k in pairs(covered) do covered[k] = nil end
    end
end

---------------------------------------------------------------------------
-- Hooks
---------------------------------------------------------------------------
local F = addon.functions
local needRecheck

-- Wrap a step-level auto-skip condition: let it run, then either hold the skip
-- back (loading-screen grace, or "never" mode) or record it in the backlog.
local function WrapStepSkip(tag, classify, revertable)
    local orig = F[tag]
    if type(orig) ~= "function" then return end
    F[tag] = function(self, ...)
        if type(self) ~= "table" then return orig(self, ...) end -- parse time
        local el = self.element
        local step = el and el.step
        local before = step and step.completed
        local a, b = orig(self, ...)
        if step and step.active and not before and step.completed then
            local mode = Mode()
            local kind, ids, extra = classify(el, step)
            if kind and mode ~= "skip" then
                if revertable and (mode == "never" or not A.IsReady()) then
                    step.completed = before
                    el.tooltipText = nil
                    if mode ~= "never" then needRecheck = true end
                else
                    Backlog(step, kind, ids, extra)
                    -- a pickup step passed because a quest it is gated on was skipped earlier: say so
                    if kind == "turnedin" or kind == "onquest" then Guard(PRE.Gated, step, ids) end
                end
            end
        end
        return a, b
    end
end

WrapStepSkip("isOnQuest", function(el)
    if not el.reverse then return "onquest", el.questIds end
end, true)
WrapStepSkip("isQuestTurnedIn", function(el)
    -- isQuestAvailable routes through here with reverse=true; that skip is legitimate
    if not el.reverse and el.tag == "isQuestTurnedIn" then
        return "turnedin", el.questIds, {account = el.account}
    end
end, true)
WrapStepSkip("isQuestComplete", function(el)
    if not el.reverse and el.tag == "isQuestComplete" then return "complete", {el.questId} end
end, true)
WrapStepSkip("questcount", function(el)
    if not el.reverse and el.ids and el.ids[1] then
        return "questcount", el.ids, {total = el.total, ignoreTurnedIn = el.ignoreTurnedInQuests}
    end
end, true)
WrapStepSkip("requires", function(el)
    if el.mode == "quest" and not el.reverse then return "requires", el.args end
end, false)
WrapStepSkip("skipOnQuest", function(el)
    local guide = addon.currentGuide
    local to = addon.nextStep and guide and guide.steps[addon.nextStep]
    if el.id and to then return "jump", {el.id}, {toKey = StepKey(to)} end
end, false)

-- Element-level skips (negative quest IDs, accept flag 0x2) plus missing detection.
local function WrapElement(tag, post)
    local orig = F[tag]
    if type(orig) ~= "function" then return end
    F[tag] = function(self, ...)
        if type(self) ~= "table" then return orig(self, ...) end
        local el = self.element
        local wasComplete = el and el.completed
        local a, b = orig(self, ...)
        if el and el.step and el.step.active then post(self, el, wasComplete) end
        return a, b
    end
end

local function QuestElementPost(self, el, wasComplete)
    local id = el.questId and abs(el.questId)
    if not id then return end
    if el.completed and not wasComplete and not A.IsReady() and (el.skipIfMissing or el.skipIfIncomplete)
            and not TurnedIn(id) and Mode() ~= "skip" then
        el.completed, el.skip = nil, nil      -- the quest log is not trustworthy yet; decide again after the grace
        needRecheck = true
        return
    end
    if el.completed and not wasComplete then
        if el.skipIfMissing and not OnQuest(id) and not TurnedIn(id) then
            Backlog(el.step, "onquest", {id})
        elseif el.skipIfIncomplete and OnQuest(id) and not TurnedIn(id) and not ReadyToTurnIn(id) then
            Backlog(el.step, "complete", {id})
        end
    elseif not el.skipIfMissing and el.tag == "turnin" then
        CheckMissing(self)
    end
end

WrapElement("turnin", QuestElementPost)
WrapElement("accept", function(self, el, wasComplete)
    if el.requiredTurnIn and el.completed and not wasComplete and
        not TurnedIn(el.requiredTurnIn) and not OnQuest(el.questId) then
        Backlog(el.step, "turnedin", {el.requiredTurnIn})
    end
    Guard(AcceptPost, self, el)     -- v3: refused pickups and level notes
end)
WrapElement("complete", function(self, el, wasComplete)
    if el.skipIfMissing then QuestElementPost(self, el, wasComplete) end
end)

-- v3: the addon's own .isQuestOffered closes its step for good when the NPC's quest list lacks
-- the quest. Keep that, but remember the pickup as set aside, so it comes back like any other
-- refused pickup (level-up, reputation rank, or a quest window offering it).
-- On this client the texts of a quest giver's or innkeeper's window can be hidden (secret) values; the
-- addon's own .isQuestOffered and .home checks then raise an error when they compare them. They could
-- not have decided anything, and the module's own window check covers refused pickups, so only that kind
-- of error is dropped here; any other error is passed on unchanged.
do
    local function Passed(ok, ...)
        if ok then return true, ... end
        local err = ...
        if type(err) == "string" and err:find("secret", 1, true) then return false end
        error(err, 0)
    end
    local orig = F.isQuestOffered
    if type(orig) == "function" then
        F.isQuestOffered = function(self, ...)
            if type(self) ~= "table" then return orig(self, ...) end -- parse time
            local el = self.element
            local step = el and el.step
            local before = step and step.completed
            local ok, a, b = Passed(pcall(orig, self, ...))
            if not ok then return end
            if step and step.active and not before and step.completed then Guard(NotOffered, step, el) end
            return a, b
        end
    end
    local origHome = F.home
    if type(origHome) == "function" then
        F.home = function(self, ...)
            if type(self) ~= "table" then return origHome(self, ...) end -- parse time
            local ok, a, b = Passed(pcall(origHome, self, ...))
            if ok then return a, b end
        end
    end
end

-- .complete builds its text in UpdateQuestCompletionData, which the engine also
-- calls on its own from the update queue, so missing detection hooks in there.
do
    local origUQCD = addon.UpdateQuestCompletionData
    addon.UpdateQuestCompletionData = function(self, ...)
        local a, b = origUQCD(self, ...)
        local el = type(self) == "table" and self.element
        if el and el.tag == "complete" and not el.skipIfMissing and not el.textOnly then
            CheckMissing(self)
        end
        return a, b
    end
end

-- Re-apply sticky flags before every step change; release everything at guide end,
-- because a leftover sticky step blocks the automatic move to the next guide.
do
    local origSetStep = addon.SetStep
    local function BeforeSetStep(guide, n, n2)
        local target = type(n) == "table" and n2 or n
        -- accept elements ticked off by hand (skip set, never completed) on the steps being left
        for _, step in ipairs(ActiveSteps()) do
            -- a step that stays on screen is not being left: a tick can still be taken back there
            local leaving = type(target) == "number" and step.index and target > step.index
            -- v3: a step skipped by hand while the "Not here?" hint was up is set aside, not dismissed
            if leaving and not LeavingHinted(guide, step, target) then
                for _, el in ipairs(step.elements or {}) do
                    local qid = ACCEPT[el.tag] and not el.ids and tonumber(el.questId)
                    if qid and el.skip and not el.completed then
                        qid = abs(qid)
                        if not (OnQuest(qid) or TurnedIn(qid)) then
                            local dd = DB()
                            dd.dismissed = dd.dismissed or {}
                            dd.dismissed[fmt("%s:%d", GuideKey(guide), qid)] = true
                        end
                    end
                end
            end
        end
        if type(target) == "number" and target > #guide.steps and not guide.loop then
            local names, left = {}, {}
            for _, e in pairs(Entries(guide) or {}) do
                if e.surfaced then
                    tinsert(names, QName(e.qid or (e.ids and e.ids[1]) or (e.rf and e.rf[1]) or 0))
                elseif (e.rf and e.rf[1]) or e.kind == "npc" then
                    tinsert(left, Describe(e))
                end
            end
            table.sort(names)
            table.sort(left)
            if names[1] then
                Print("End of this guide. Recovery steps left unfinished and now released: %s.", table.concat(names, ", "))
            end
            if left[1] then
                Print("End of this guide. Set aside and never done here: %s.", table.concat(left, "; "))
            end
            ReleaseAll(guide)
        end
        ApplyFlags(guide)
    end
    addon.SetStep = function(n, n2, loopback)
        local guide = addon.currentGuide
        if guide and guide.steps and A.Enabled() then
            -- the module's bookkeeping must never keep the guide from moving on
            Guard(BeforeSetStep, guide, n, n2)
            PRE.stamp = PRE.stamp + 1     -- the prerequisite checks look again after a step change
        end
        local r = origSetStep(n, n2, loopback)
        lastSetStep = GetTime()
        ScheduleLookAhead()
        ScheduleWatch()
        return r
    end
end

-- Re-run the quest checks of every active element (after the loading grace, or
-- when a recovery step finished and the next link of a chain is needed).
local RECHECK = {isOnQuest = true, isQuestTurnedIn = true, isQuestComplete = true, questcount = true,
                 complete = true, turnin = true, accept = true}
RecheckActive = function()
    if addon.isHidden then needRecheck = true return end -- the addon will not skip while hidden; try again later
    needRecheck = false
    for _, step in ipairs(ActiveSteps()) do
        for _, el in ipairs(step.elements or {}) do
            local fn = el.tag and RECHECK[el.tag] and addon.functions[el.tag]
            if fn then
                el.element = el
                local frame = el.frame
                if not (type(frame) == "table" and frame.element == el) then frame = el end
                pcall(fn, frame, "AdaptiveRecheck")
            end
        end
    end
end
A.RecheckActive = RecheckActive

---------------------------------------------------------------------------
-- Mode switching and settings panel entry
---------------------------------------------------------------------------
function A.SetMode(mode)
    local d = DB()
    if not d then return end
    if mode ~= "skip" and mode ~= "never" then mode = "adapt" end
    d.mode = mode
    if mode == "skip" then
        if addon.currentGuide then ReleaseAll(addon.currentGuide) end
        d.guides = {}            -- every guide, not only the one that is open
    end
    wipe(announced)
    A.RequestRefresh()
end

do
    local function FindGroup(t, depth)
        if type(t) ~= "table" or type(t.args) ~= "table" or depth > 6 then return end
        if t.args.disableAutoSkip then return t.args end
        for _, v in pairs(t.args) do
            local r = FindGroup(v, depth + 1)
            if r then return r end
        end
    end
    local function Inject(optionsTable)
        local args = FindGroup(optionsTable, 0)
        if not args or args.adaptiveQuestMode then return end
        args.adaptiveQuestMode = {
            name = "Missing quest handling",
            desc = "Adapt: steps skipped because you lack a quest come back when you get it, and missing quests pull their pickup step into your active steps.\n" ..
                   "Skip: default RXP behaviour.\nNever: quest-based conditions never auto-skip a step.",
            type = "select",
            width = args.disableAutoSkip.width,
            order = 10.3,
            values = {adapt = "Adapt", skip = "Skip (RXP default)", never = "Never skip quest steps"},
            get = function() return Mode() end,
            set = function(_, value) A.SetMode(value) end,
        }
    end
    local AceConfig = _G.LibStub and _G.LibStub("AceConfig-3.0", true)
    if AceConfig and type(AceConfig.RegisterOptionsTable) == "function" then
        local origRegister = AceConfig.RegisterOptionsTable
        AceConfig.RegisterOptionsTable = function(self, name, options, ...)
            if name == addon.title and type(options) == "table" then
                pcall(Inject, options)
                AceConfig.RegisterOptionsTable = origRegister   -- the addon's table is in: leave the shared library as it was
            end
            return origRegister(self, name, options, ...)
        end
    end
end

---------------------------------------------------------------------------
-- Events
---------------------------------------------------------------------------
local ev = CreateFrame("Frame")
for _, e in ipairs({"QUEST_ACCEPTED", "QUEST_TURNED_IN", "QUEST_REMOVED",
                    "QUEST_LOG_UPDATE", "PLAYER_LEVEL_UP", "PLAYER_REGEN_ENABLED",
                    "PLAYER_ENTERING_WORLD"}) do
    pcall(ev.RegisterEvent, ev, e)
end
local pending
ev:SetScript("OnEvent", function(_, event, arg1)
    PRE.stamp = PRE.stamp + 1         -- quest log or level changed: the prerequisite checks look again
    if event == "PLAYER_ENTERING_WORLD" then
        readyAt = GetTime() + GRACE
        Later(GRACE + 0.5, function()
            if not A.IsReady() then return end -- another loading screen started
            -- No forced SetStep here: that would wipe partial progress on the current step.
            RecheckActive()
            A.Reevaluate()
        end)
        return
    elseif event == "PLAYER_REGEN_ENABLED" then
        if refreshAfterCombat then
            refreshAfterCombat = false
            A.RequestRefresh()
        end
        return
    end
    if event == "QUEST_REMOVED" and arg1 then
        ClearAnnounced(arg1) -- abandoned: let missing detection offer the pickup again
    end
    if pending then return end
    pending = true
    Later(1, function()
        pending = false
        if addon.isHidden then return end
        if needRecheck and A.IsReady() then RecheckActive() end
        A.Reevaluate()
    end)
end)

-- v3 watchers: a frame of their own, so the handler above stays exactly as it was.
do
    local repQueued
    local function OnWatchEvent(event, a, b)
        if event == "PLAYER_TARGET_CHANGED" then
            OnSight("target")
        elseif event == "UPDATE_MOUSEOVER_UNIT" then
            OnSight("mouseover")
        elseif event == "NAME_PLATE_UNIT_ADDED" then
            if type(a) == "string" then OnSight(a) end
        elseif event == "UNIT_FACTION" then
            if a == "target" or a == "mouseover" or (type(a) == "string" and a:find("^nameplate")) then OnSight(a) end
        elseif event == "GOSSIP_SHOW" or event == "QUEST_GREETING" or event == "QUEST_DETAIL"
            or event == "QUEST_PROGRESS" or event == "QUEST_COMPLETE" then
            JudgeWindow(event)
        elseif event == "GOSSIP_CLOSED" or event == "QUEST_FINISHED" or event == "QUEST_ACCEPTED"
            or event == "QUEST_TURNED_IN" then
            win.t, win.last = GetTime(), event
        elseif event == "MERCHANT_SHOW" or event == "TAXIMAP_OPENED" or event == "TRAINER_SHOW" then
            win.any = GetTime()
            WindowOn(NameOf("npc") or NameOf("target"))
        elseif event == "UI_ERROR_MESSAGE" then
            OnQuestError(a, b)
        elseif event == "CHAT_MSG_COMBAT_XP_GAIN" then
            XP.OnKill(a)
        elseif event == "UPDATE_FACTION" then
            if not repQueued then
                repQueued = true
                Later(1, function() repQueued = false CheckRep() end)
            end
        elseif event == "PLAYER_LEVEL_UP" then
            local l = tonumber(a)
            if l and l > levelSeen then levelSeen = l end
            needRecheck = true      -- level notes on the active pickups
            Later(1.2, AfterStepChange)
        elseif event == "PLAYER_REGEN_ENABLED" then
            Later(0.5, function()
                local waiting = {}
                for step, p in pairs(pendingHostile) do
                    if p.combat then tinsert(waiting, step) end
                end
                for _, step in ipairs(waiting) do
                    pendingHostile[step].combat = nil
                    TrySetAside(step)
                end
            end)
        elseif event == "PLAYER_ENTERING_WORLD" then
            hint.step = nil
            Later(GRACE + 0.6, function()
                if not A.IsReady() then return end
                CheckRep()          -- the ranks to compare later changes with
                AfterStepChange()
            end)
        end
    end

    local watch = CreateFrame("Frame")
    for _, e in ipairs({"PLAYER_TARGET_CHANGED", "UPDATE_MOUSEOVER_UNIT", "NAME_PLATE_UNIT_ADDED", "UNIT_FACTION",
                        "GOSSIP_SHOW", "QUEST_GREETING", "QUEST_DETAIL", "QUEST_PROGRESS", "QUEST_COMPLETE",
                        "GOSSIP_CLOSED", "QUEST_FINISHED", "QUEST_ACCEPTED", "QUEST_TURNED_IN",
                        "MERCHANT_SHOW", "TAXIMAP_OPENED", "TRAINER_SHOW", "UI_ERROR_MESSAGE",
                        "UPDATE_FACTION", "PLAYER_LEVEL_UP", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD",
                        "CHAT_MSG_COMBAT_XP_GAIN"}) do
        pcall(watch.RegisterEvent, watch, e)    -- an event this client does not have is simply not watched
    end
    watch:SetScript("OnEvent", function(_, event, a, b) Guard(OnWatchEvent, event, a, b) end)

    if type(C_Timer.NewTicker) == "function" then
        pcall(C_Timer.NewTicker, 1, function() Guard(HintTick) end)
    end
end

---------------------------------------------------------------------------
-- Slash command
---------------------------------------------------------------------------
_G.SLASH_RXPADAPTIVE1 = "/rxpa"
_G.SlashCmdList.RXPADAPTIVE = function(msg)
    local d = DB()
    if not d then return Print("Not ready yet: try again in a moment.") end
    local cmd, arg = (msg or ""):match("^%s*(%S*)%s*(.-)%s*$")
    cmd = cmd:lower()
    if cmd == "on" then cmd = "adapt" elseif cmd == "off" then cmd = "skip" end
    local guide = addon.currentGuide
    local entries = guide and Entries(guide)

    if cmd == "adapt" or cmd == "skip" or cmd == "never" then
        A.SetMode(cmd)
        Print("Mode: %s.", cmd == "adapt" and "adapt" or cmd == "skip" and "skip (stock RXP behaviour)" or
              "never skip quest steps")
    elseif cmd == "ignore" or cmd == "unignore" then
        local id = tonumber(arg)
        if not id then return Print("Usage: /rxpa %s <questId>", cmd) end
        id = abs(id)            -- quest ids are compared as positive numbers
        d.ignore[id] = cmd == "ignore" or nil
        ClearAnnounced(id)
        Print("%s %s.", QName(id), cmd == "ignore" and "will be treated as skipped" or "is tracked again")
        A.Reevaluate()
        RecheckActive()
    elseif cmd == "clear" then
        if guide then ReleaseAll(guide) end
        wipe(announced)
        PRE.Forget()
        PRE.stamp = PRE.stamp + 1
        -- pickups skipped by hand in this guide only (keyed "<guide key>:<quest id>")
        if d.dismissed and guide then
            local prefix = GuideKey(guide) .. ":"
            for k in pairs(d.dismissed) do
                if type(k) == "string" and k:sub(1, #prefix) == prefix then d.dismissed[k] = nil end
            end
            if next(d.dismissed) == nil then d.dismissed = nil end
        end
        Print("Recovery steps and backlog cleared for this guide.")
        A.RequestRefresh()
    elseif cmd == "xp" then
        -- v4: the level verdict on demand; "/rxpa xp off" takes the XP lines away, "on" brings them back
        arg = arg:lower()
        if arg == "off" then
            d.xp = "off"
            XP.Scrub(guide)
            Print("XP lines are off. /rxpa xp on brings them back.")
        elseif arg == "on" then
            d.xp = nil
            XP.state.verdict = nil
            if guide then XP.Refresh(guide, true) end
            Print("XP lines are on.")
        elseif XP.NoXP(Level()) then
            Print("Kills and quests give no XP at your level (the level cap, or XP is turned off).")
        else
            local v, why = nil, nil
            if guide then v, why = XP.Verdict(guide, Level()) end
            Print("%s", v and (v .. ".") or why == "done" and "Nothing the plan counts is left in this guide." or
                  "This guide has no plan data, so there is nothing to compare with.")
            local rested = XP.RestedText(guide)
            if rested then Print("%s.", rested) end
        end
    elseif cmd == "go" then
        -- jump in: open the plan guide of a zone or a level
        Print("%s", XP.Go(arg))
    elseif cmd == "pre" then
        -- the pickups ahead that wait for a quest, a level or a choice made earlier
        if not guide then return Print("No guide is open.") end
        Print("Pickups of this guide that wait for something, or were let go:")
        PRE.Report(guide)
    elseif cmd == "rescan" then
        wipe(announced)
        PRE.Forget()
        PRE.stamp = PRE.stamp + 1
        d.dismissed = nil
        local again = RetryAll()    -- v3: steps and pickups that were set aside get another try
        RecheckActive()
        A.Reevaluate()
        Print("Rescanned your quest log against the active and upcoming steps.")
        if again > 0 then Print("%d set-aside step(s) will be tried again.", again) end
    else
        local now = Mode()      -- a guide can switch the module off for itself ("#adaptive off")
        Print("Mode: %s%s", d.mode, now ~= d.mode and fmt(" (this guide: %s)", now) or "")
        local n = 0
        if entries and guide then
            local lines = {}
            for key, e in pairs(entries) do
                n = n + 1
                local kind = e.kind
                if kind == "refused" or (e.rf and e.rf[1]) then kind = "not offered by the game"
                elseif kind == "npc" then kind = "set aside" end
                tinsert(lines, {IndexOf(guide, key) or 0, fmt("  step %s: %s%s [%s]", tostring(IndexOf(guide, key) or "?"), kind,
                      e.surfaced and " (active)" or " (waiting)", Describe(e, true))})
            end
            table.sort(lines, function(a, b) return a[1] < b[1] end)
            for _, l in ipairs(lines) do Print("%s", l[2]) end
        end
        if n == 0 then Print("  No skipped or recovered steps for this guide.") end
        Print("Commands: /rxpa adapt | skip | never | ignore <id> | unignore <id> | clear | rescan | pre | xp [on | off] | go <zone | level>")
    end
end
