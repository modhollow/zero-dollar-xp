-- XP tracker: records the XP your character really receives and compares it with the plan above.
-- /rxpxp        report for the guide you last earned quest or kill XP in
-- /rxpxp all    one line per guide you have progress in
-- /rxpxp kills  what kills paid you, by your level and the mob's level, against the guide's formula
-- /rxpxp reset  forget everything recorded
do
    local _, addon = ...
    local fmt = string.format

    local function Say(msg, ...)
        local text = "|cff33ff99[Guide XP]|r " .. fmt(msg, ...)
        if type(addon) == "table" and addon.comms and addon.comms.PrettyPrint then
            addon.comms.PrettyPrint("%s", text)
        else
            print(text)
        end
    end

    local function Comma(n)
        local s = tostring(math.floor((n or 0) + 0.5))
        local out = s:reverse():gsub("(%d%d%d)", "%1,"):reverse()
        return (out:gsub("^,", ""):gsub("^%-,", "-"))
    end

    local function DB()
        if type(RXPCData) ~= "table" then return end
        local d = RXPCData.customGuideXP
        if type(d) ~= "table" then
            d = {quests = {}, guides = {}}
            RXPCData.customGuideXP = d
        end
        d.quests = d.quests or {}
        d.guides = d.guides or {}
        d.samples = d.samples or {}
        return d
    end

    -- Total XP earned since level 1.
    local function AbsoluteXP()
        local level, total = UnitLevel("player") or 1, 0
        for l = 1, level - 1 do total = total + (XP_TO_NEXT[l] or 0) end
        return total + (UnitXP("player") or 0)
    end

    -- The generator's formulas (generate.py: gray_level, zero_diff, mob_xp, adjusted_xp).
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
    local function MobXP(cl, ml)
        if ml >= cl then return (45 + 5 * cl) * (1 + 0.05 * math.min(ml - cl, 4)) end
        if ml <= GrayLevel(cl) then return 0 end
        -- Plain Classic formula below your level too (generate.py mob_xp), as observed in play: 125 XP per Gordunni
        -- Brute (level 42-43) at level 51, not rested; Classic gives 120-140, the old Forever reduction 102-121.
        return (45 + 5 * cl) * (1 - (cl - ml) / ZeroDiff(cl))
    end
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
    if type(addon) == "table" then addon.czgXPFormula = {MobXP = MobXP, QuestXP = QuestXP} end

    -- Forever pays full quest XP up to 5 levels above the quest, then 80%, 60%, and 50% from 8 above.
    local function WhyDifferent(plan, myLevel, got)
        local rule = plan.b and plan.ql and QuestXP(plan.b, plan.ql, myLevel)
        if rule and rule > 0 and math.abs(got - rule) <= math.max(10, rule * 0.05) then
            if myLevel > plan.l then
                return fmt("you are level %d, %d above the quest, so it is scaled down; the game's rule gives %s at your level",
                           myLevel, myLevel - (plan.ql or plan.q), Comma(rule))
            end
            return fmt("you are level %d, lower than the guide assumed, so it is scaled down less; the game's rule gives %s at your level",
                       myLevel, Comma(rule))
        end
        if rule and rule > 0 then
            return fmt("at your level %d the game's rule gives %s, so the guide's value for this quest is off; recorded", myLevel, Comma(rule))
        end
        return "the guide's value for this quest is off; recorded"
    end

    -- The guide you play: the open guide when it is one of these, else the one of the quest handed in.
    local titleIndex
    local function OpenGuideIndex()
        if not titleIndex then
            -- the addon's loader keeps "1-11 Dun Morogh" as "01-11 Dun Morogh"; index both forms
            titleIndex = {}
            for i, g in pairs(PLAN_GUIDES) do
                titleIndex[g.t] = i
                if type(addon) == "table" and type(addon.affix) == "function" then
                    local ok, n = pcall(string.gsub, g.t, "^(%d)-(%d%d?)", addon.affix)
                    if ok and type(n) == "string" then titleIndex[n] = i end
                end
            end
        end
        local guide = type(addon) == "table" and addon.currentGuide
        return guide and type(guide.name) == "string" and titleIndex[guide.name] or nil
    end

    -- The open guide's active step that kills this mob, and its plan numbers.
    local function PlanStepFor(name)
        local frame = type(addon) == "table" and addon.RXPFrame
        local steps = frame and frame.activeSteps
        if type(steps) ~= "table" then return end
        for _, step in ipairs(steps) do
            -- a step with several objectives: the one whose mobs (n) include this kill, else the first
            local kills, plan, named
            for _, el in ipairs(type(step) == "table" and step.elements or {}) do
                if type(el.mobs) == "table" then
                    for _, m in ipairs(el.mobs) do
                        if type(m) == "string" and m:gsub("::%d+$", "") == name then kills = true end
                    end
                end
                if not named and el.tag == "complete" and tonumber(el.questId) and tonumber(el.obj) then
                    local key = fmt("%d:%d", math.abs(el.questId), el.obj)
                    local p = PLAN_STEPS[key]
                    if p and p.same then p = PLAN_STEPS[p.same] end
                    if p and (p.k or 0) > 0 and (p.d or 0) > 0 then
                        plan = plan or p
                        for _, m in ipairs(type(p.n) == "table" and p.n or {}) do
                            if m == name then named = p end
                        end
                    end
                end
            end
            if kills and plan then return named or plan end
        end
    end

    local lastAbs, lastDelta, lastDeltaAt

    local function GuideRecord(d, index, amount)
        local g = d.guides[index]
        if not g then
            -- First XP recorded for this guide: count from just before it. The game may or may not have
            -- added it to your XP bar yet, and the bar's event may come before or after this one.
            local now = AbsoluteXP()
            local inBar = (lastAbs and now - lastAbs >= amount)                                   -- in the bar, its event still to come
                or (lastDeltaAt and GetTime() - lastDeltaAt < 1 and lastDelta == amount)          -- in the bar, its event just seen
            g = {quest = 0, count = 0, start = inBar and now - amount or now}
            d.guides[index] = g
        end
        return g
    end

    -- A race or class quest of the plan (addon.czgPlan.extra), not in the guide's numbers.
    local function ExtraQuest(questId)
        local p = type(addon) == "table" and addon.czgPlan
        local x = p and type(p.extra) == "table" and p.extra[tonumber(questId) or 0]
        if type(x) == "table" and tonumber(x.g) and tonumber(x.x) then return x end
    end

    local function OnTurnIn(questId, xpReward)
        local d = DB()
        local plan = PLAN_QUESTS[tonumber(questId) or 0]
        xpReward = tonumber(xpReward)
        -- at the level cap, or with XP turned off, a hand-in pays no XP: there is nothing to compare
        local cap = GetMaxPlayerLevel and GetMaxPlayerLevel()
        if xpReward == 0 and ((cap and (UnitLevel("player") or 0) >= cap) or (IsXPUserDisabled and IsXPUserDisabled())) then return end
        local extra = not plan and ExtraQuest(questId)
        if d and extra and xpReward then
            local g = GuideRecord(d, extra.g, xpReward)
            g.extraN, g.extraGot, g.extraPlan = (g.extraN or 0) + 1, (g.extraGot or 0) + xpReward, (g.extraPlan or 0) + extra.x
            d.current = extra.g
            return
        end
        if not (d and plan and xpReward) then return end
        local level = UnitLevel("player") or 0
        d.quests[questId] = {got = xpReward, level = level}
        local g = GuideRecord(d, plan.g, xpReward)
        g.quest = g.quest + xpReward
        g.count = g.count + 1
        g.lastLevel, g.planLevel = level, plan.l
        d.current = plan.g
        local diff = xpReward - plan.x
        if math.abs(diff) > math.max(10, plan.x * 0.05) then
            Say("%s gave %s XP; the guide expected %s at level %d (%s).", plan.n, Comma(xpReward), Comma(plan.x),
                plan.l, WhyDifferent(plan, level, xpReward))
        end
    end

    -- "Gordunni Brute dies, you gain 250 experience. (+125 exp Rested bonus)": the number includes the bonus.
    local function Secret(v)
        return type(addon) == "table" and type(addon.IsSecretValue) == "function" and addon.IsSecretValue(v) or false
    end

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

    local function OnKill(msg)
        local d = DB()
        if not d or Secret(msg) or type(msg) ~= "string" then return end
        local name, total, bonus = ParseKill(msg)
        if not name then return end
        local base = total - bonus
        -- in a group the kill's XP is shared out: count it, but keep it out of the comparison with the formula
        local grouped = (IsInGroup and IsInGroup()) or msg:find("group bonus", 1, true) ~= nil
        local level = UnitLevel("player") or 0
        -- the mob's level, when the kill is still targeted (the target's name or level may be secret: then unknown)
        local mobLevel
        pcall(function()
            if UnitExists("target") and UnitIsDead("target") then
                local n = UnitName("target")
                if Secret(n) or n ~= name then return end
                local l = UnitLevel("target")
                if not Secret(l) then mobLevel = tonumber(l) end
            end
        end)
        if mobLevel and mobLevel <= 0 then mobLevel = nil end
        if grouped then mobLevel = nil end
        local index = OpenGuideIndex()
        if not index then return end
        local g = GuideRecord(d, index, total)
        d.current = index
        g.rested = (g.rested or 0) + bonus
        local plan = not grouped and PlanStepFor(name)
        if plan then
            g.kills = (g.kills or 0) + 1
            g.killGot = (g.killGot or 0) + base
            g.killPlan = (g.killPlan or 0) + plan.d / plan.k
            g.killHere = (g.killHere or 0) + MobXP(level, mobLevel or plan.m)
        else
            g.otherKills = (g.otherKills or 0) + 1
            g.otherGot = (g.otherGot or 0) + base
        end
        if mobLevel then
            local key = fmt("%d:%d", level, mobLevel)
            local s = d.samples[key]
            if not s then
                local n = 0
                for _ in pairs(d.samples) do n = n + 1 end
                if n < 300 then s = {n = 0, got = 0} d.samples[key] = s end
            end
            if s then s.n, s.got = s.n + 1, s.got + base end
        end
    end

    local function OnXPUpdate()
        local now = AbsoluteXP()
        if lastAbs and now ~= lastAbs then lastDelta, lastDeltaAt = now - lastAbs, GetTime() end
        lastAbs = now
    end

    local function Report(index)
        local d = DB()
        local p, g = PLAN_GUIDES[index], d and d.guides[index]
        if not (p and g) then return Say("No hand-ins or kills recorded yet for a custom zone guide.") end
        local planned, n, off = 0, 0, {}
        for questId, rec in pairs(d.quests) do
            local q = PLAN_QUESTS[questId]
            if q and q.g == index then
                planned, n = planned + q.x, n + 1
                if math.abs(rec.got - q.x) > math.max(10, q.x * 0.05) then
                    off[#off + 1] = fmt("%s: got %s, guide %s (you %d, guide %d)", q.n, Comma(rec.got), Comma(q.x), rec.level, q.l)
                end
            end
        end
        table.sort(off)
        local gained = AbsoluteXP() - (g.start or AbsoluteXP())
        Say("%s", p.t)
        Say("  Hand-ins: %d of %d. You received %s XP; the guide expected %s for the same quests (%+d).", n, p.n,
            Comma(g.quest), Comma(planned), g.quest - planned)
        if g.lastLevel then
            Say("  At your latest hand-in you were level %d; the guide expected level %d.", g.lastLevel, g.planLevel or 0)
        end
        if (g.extraN or 0) > 0 then
            Say("  Race and class quests (not in the guide's numbers): %d handed in, %s XP; the plan gives %s for them at its levels.",
                g.extraN, Comma(g.extraGot), Comma(g.extraPlan))
        end
        if (g.kills or 0) > 0 then
            Say("  Kills on the guide's kill steps: %d, %s XP (rested bonus left out), about %s each. The guide planned %s each at its levels; the formula gives %s each at the levels you killed them.",
                g.kills, Comma(g.killGot), Comma(g.killGot / g.kills), Comma(g.killPlan / g.kills), Comma(g.killHere / g.kills))
            local dev = g.killHere > 0 and (g.killGot - g.killHere) / g.killHere or 0
            if math.abs(dev) > 0.1 and g.kills >= 5 then
                Say("  Your kills paid %d%% %s than the guide's formula says for your level. /rxpxp kills lists them by level.",
                    math.floor(math.abs(dev) * 100 + 0.5), dev > 0 and "more" or "less")
            end
        else
            Say("  No kills on the guide's kill steps recorded yet.")
        end
        if (g.otherKills or 0) > 0 then
            Say("  Other kills while in this guide: %d, %s XP.", g.otherKills, Comma(g.otherGot))
        end
        local other = math.max(0, gained - g.quest - (g.extraGot or 0) - (g.killGot or 0) - (g.otherGot or 0))
        Say("  Other XP since the first XP recorded here (exploring, rested bonus): about %s. The guide's kill and grind estimate for the whole guide is %s.",
            Comma(other), Comma(p.k))
        local rested = GetXPExhaustion and tonumber(GetXPExhaustion())
        if rested and rested > 0 then
            -- kill XP is doubled until the rested amount has been earned that way
            local each = MobXP(UnitLevel("player") or 1, UnitLevel("player") or 1)
            Say("  Rested: %s XP: kills pay double until it is used up (about %s kills of your level). The guide does not count it.",
                Comma(rested), Comma(math.ceil(rested / math.max(1, 2 * each))))
        else
            Say("  No rested XP. It builds while you are logged out, fastest in an inn or a city, and doubles kill XP until it is used up.")
        end
        for i = 1, math.min(#off, 8) do Say("  %s", off[i]) end
        if #off > 8 then Say("  ...and %d more quests that differed.", #off - 8) end
        if #off == 0 and n > 0 then Say("  Every hand-in matched the guide within 5%%.") end
    end

    local function Samples()
        local d = DB()
        local rows = {}
        for key, s in pairs(d.samples) do
            local L, ml = key:match("^(%d+):(%d+)$")
            L, ml = tonumber(L), tonumber(ml)
            if L and ml and s.n > 0 then rows[#rows + 1] = {L = L, ml = ml, n = s.n, each = s.got / s.n} end
        end
        if not rows[1] then return Say("No kills with a known mob level recorded yet (the mob must still be your target when it dies).") end
        table.sort(rows, function(a, b) if a.L ~= b.L then return a.L > b.L end return a.ml > b.ml end)
        Say("Kill XP by your level and the mob's level (rested bonus left out), against the guide's formula:")
        for i = 1, math.min(#rows, 20) do
            local r = rows[i]
            Say("  level %d on level %d: %d kill%s, %s XP each (formula %s)", r.L, r.ml, r.n, r.n == 1 and "" or "s",
                Comma(r.each), Comma(MobXP(r.L, r.ml)))
        end
        if #rows > 20 then Say("  ...and %d more.", #rows - 20) end
    end

    local frame = CreateFrame("Frame")
    frame:RegisterEvent("QUEST_TURNED_IN")
    frame:RegisterEvent("PLAYER_XP_UPDATE")
    frame:RegisterEvent("PLAYER_LEVEL_UP")
    frame:RegisterEvent("PLAYER_ENTERING_WORLD")
    pcall(frame.RegisterEvent, frame, "CHAT_MSG_COMBAT_XP_GAIN")
    frame:SetScript("OnEvent", function(_, event, a, b)
        if event == "QUEST_TURNED_IN" then
            OnTurnIn(a, b)
        elseif event == "CHAT_MSG_COMBAT_XP_GAIN" then
            pcall(OnKill, a)
        elseif event == "PLAYER_ENTERING_WORLD" then
            lastAbs = AbsoluteXP()
        else
            OnXPUpdate()
        end
    end)

    _G.SLASH_RXPGUIDEXP1 = "/rxpxp"
    _G.SlashCmdList.RXPGUIDEXP = function(msg)
        local d = DB()
        if not d then return Say("Not ready yet: try again in a moment.") end
        msg = (msg or ""):lower():match("^%s*(.-)%s*$")
        if msg == "reset" then
            RXPCData.customGuideXP = nil
            Say("Recorded XP cleared.")
        elseif msg == "kills" then
            Samples()
        elseif msg == "all" then
            local list = {}
            for index in pairs(d.guides) do list[#list + 1] = index end
            table.sort(list)
            for _, index in ipairs(list) do
                local g = d.guides[index]
                Say("%s: %d hand-ins, %s quest XP received; %d kills on its steps, %s XP.", PLAN_GUIDES[index] and PLAN_GUIDES[index].t or "?",
                    g.count or 0, Comma(g.quest), g.kills or 0, Comma(g.killGot or 0))
            end
            if not list[1] then Say("No hand-ins or kills recorded yet for a custom zone guide.") end
        else
            local index = OpenGuideIndex()
            if not (index and d.guides[index]) then index = d.current end
            Report(index)
        end
    end
end
