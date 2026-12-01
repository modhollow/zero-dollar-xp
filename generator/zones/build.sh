#!/bin/bash
# Deterministic full build: plans and writes the zone guides of both continents.
# usage: build.sh <data-dir> <questiedb-dir> <questie-dir> <rxpguides-dir> <out-dir>
#   data-dir       decoded QuestieDB data (quest.json, npc.json, object.json, item.json), made by decode.py
#   questiedb-dir  the QuestieDB addon folder (its support/ and src/corrections/ folders are read)
#   questie-dir    the Questie addon folder (Database/Corrections/QuestieQuestBlacklist.lua is read)
#   rxpguides-dir  the RXPGuides addon folder (DB/forever/flightData.lua is read)
# Output: CustomZoneGuides.lua, quests.csv, report.json, chain.json (the plan), log.txt, flow.txt (the 1-60 run).
# Optional: CZG_CACHE=<dir> keeps every planning and final zone build under a key of everything it reads, so a run
# with unchanged inputs reuses it (see "Build cache" in generate.py). Unset or empty: everything is built afresh.
# Optional: CZG_SEED=<chain.json of an earlier build> also tries that build's chain order when planning (the shorter plan
# wins). travel.json (made by travel_data.py) holds the map placement and flight points for the travel times.
# Optional: CZG_JOBS=<n> worker processes for the planning builds (default: one per core; 1 = none). The guides are
# the same for any value.
# When inputs.lock is next to this script (it is written for each release), the inputs are checked against it before
# and after the build; a difference is reported as a warning, because the guides will then differ from the release's.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DB="${1:?data dir}"; QDB="${2:?QuestieDB dir}"; QST="${3:?Questie dir}"; RXP="${4:?RXPGuides dir}"; OUT="${5:?out dir}"
mkdir -p "$OUT"
# Every setting that changes the output is pinned here: two runs give the same bytes.
export PYTHONHASHSEED=0 RXP_DIR="$RXP"
unset BATCH OPTIMIZE SERVICES DROP_FRAC DROP_LOW HUB_YD CZG_EXCLUDE CZG_ONLY CZG_PLAN CZG_CONFIG CZG_TRAVEL_SAME CZG_TRAVEL_SEA CZG_GRIND_EFF CZG_BEAM CZG_TABLE CZG_INDEX CZG_OTHER_INDEX CZG_DEBUG CZG_ONE_VISIT CZG_TIE CZG_PLAN_ONLY CZG_MIN_GAIN CZG_MAX_GAP CZG_QUEST_ABOVE CZG_GRIND_WEIGHT CZG_LOCAL
export CZG_CACHE="${CZG_CACHE-}"
LOCK="$HERE/inputs.lock"
unset CZG_ROUTE_TRIES          # the final builds' route searches (generate.py) are part of the output as well
unset CZG_KEEPBIND             # so is the hearthstone kept bound on the other continent
if [ -f "$LOCK" ]; then
    python3 "$HERE/inputs_lock.py" check "$LOCK" "$DB" "$QDB" "$QST" "$RXP" || echo "warning: the inputs differ from the release's (above)"
fi
python3 "$HERE/generate.py" "$DB" "$QDB" "$QST" "$OUT" > "$OUT/log.txt" 2>&1; rc=$?
echo "exit $rc" >> "$OUT/log.txt"; tail -1 "$OUT/log.txt"
[ $rc -eq 0 ] && [ -f "$HERE/flowsim.py" ] && python3 "$HERE/flowsim.py" "$OUT" > "$OUT/flow.txt" 2>&1
if [ $rc -eq 0 ] && [ -f "$LOCK" ]; then
    python3 "$HERE/inputs_lock.py" compare "$LOCK" "$OUT" || echo "warning: this build read other inputs than the release (above)"
fi
exit $rc
