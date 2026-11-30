#!/bin/bash
# Deterministic full build: one process plans and writes the zone guides of both continents.
# usage: build.sh <data-dir> <questiedb-dir> <questie-dir> <rxpguides-dir> <out-dir>
#   data-dir       decoded QuestieDB data (quest.json, npc.json, object.json, item.json), made by decode.py
#   questiedb-dir  the QuestieDB addon folder (its support/ and src/corrections/ folders are read)
#   questie-dir    the Questie addon folder (Database/Corrections/QuestieQuestBlacklist.lua is read)
#   rxpguides-dir  the RXPGuides addon folder (DB/forever/flightData.lua is read)
# Output: CustomZoneGuides.lua, quests.csv, report.json, chain.json (the plan), log.txt, flow.txt (the 1-60 run).
# Optional: CZG_CACHE=<dir> keeps every planning and final zone build under a key of everything it reads, so a run
# with unchanged inputs reuses it (see "Build cache" in generate.py). Unset or empty: everything is built afresh.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DB="${1:?data dir}"; QDB="${2:?QuestieDB dir}"; QST="${3:?Questie dir}"; RXP="${4:?RXPGuides dir}"; OUT="${5:?out dir}"
mkdir -p "$OUT"
# Every setting that changes the output is pinned here: two runs give the same bytes.
export PYTHONHASHSEED=0 RXP_DIR="$RXP"
unset BATCH OPTIMIZE SERVICES DROP_FRAC DROP_LOW HUB_YD CZG_EXCLUDE CZG_ONLY CZG_PLAN CZG_CONFIG CZG_TRAVEL_SAME CZG_TRAVEL_SEA CZG_GRIND_EFF CZG_BEAM CZG_TABLE CZG_JOBS CZG_INDEX CZG_OTHER_INDEX CZG_DEBUG CZG_ONE_VISIT CZG_TIE CZG_PLAN_ONLY CZG_MIN_GAIN CZG_MAX_GAP CZG_QUEST_ABOVE
export CZG_CACHE="${CZG_CACHE-}"
python3 "$HERE/generate.py" "$DB" "$QDB" "$QST" "$OUT" > "$OUT/log.txt" 2>&1; rc=$?
echo "exit $rc" >> "$OUT/log.txt"; tail -1 "$OUT/log.txt"
[ $rc -eq 0 ] && [ -f "$HERE/flowsim.py" ] && python3 "$HERE/flowsim.py" "$OUT" > "$OUT/flow.txt" 2>&1
exit $rc
