#!/bin/bash
# Build the dungeon quest guides.
# usage: build.sh <questiedb-checkout> <questie-dir> <out-dir>
#   questiedb-checkout  a source checkout of QuestieDB (read as text; nothing in it is run)
#   questie-dir         the Questie addon folder or checkout
# Output: <out-dir>/data (the database as JSON, from qdb_static.py), CustomDungeonGuides.lua, DUNGEON-GUIDES.md,
# dungeon_plan.json, generate.log. Optional: DQ_CONFIRM=<dir> reads the NPC verdicts from another folder than confirm_data.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
QDB="${1:?QuestieDB checkout}"; QST="${2:?Questie dir}"; OUT="${3:?out dir}"
mkdir -p "$OUT/data"
export PYTHONHASHSEED=0
python3 -I -B "$HERE/qdb_static.py" "$QDB" "$OUT/data" > "$OUT/qdb_static.log" 2>&1 || { echo "qdb_static.py failed, see $OUT/qdb_static.log"; exit 1; }
python3 -I -B "$HERE/generate_dungeons.py" "$OUT/data" "$QDB" "$QST" "$OUT" > "$OUT/generate.log" 2>&1; rc=$?
head -1 "$OUT/generate.log"
exit $rc
