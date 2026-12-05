#!/usr/bin/env bash
# Events from run_experiments.sh console logs (for a watcher such as Claude Code's Monitor): every alert, crash, failed run and pass boundary; progress every 30 runs.
# Usage: bash infra/local/watch_console.sh [experiment ...]   (default: pilot aa-test)
cd "$(dirname "$0")/../.." || exit 1
exps=("$@")
[ ${#exps[@]} -eq 0 ] && exps=(pilot aa-test)
files=()
for exp in "${exps[@]}"; do files+=("logs/${exp}-console.log"); done
mkdir -p logs
touch "${files[@]}"
tail -n 0 -F "${files[@]}" 2>/dev/null | awk '
/^==> / || /^$/ {next}
/^=== / {print; fflush(); next}
/finished [0-9]+, skipped/ {print "END " $0; fflush(); next}
/\[[0-9]+\/[0-9]+\]/ {
  if (match($0, /crashed [0-9]+/)) { c = substr($0, RSTART + 8, RLENGTH - 8) + 0; if (c > lastc) { print "CRASH " $0; fflush() }; lastc = c }
  if ($0 ~ / error \|/) { print "RUN-ERROR " $0; fflush() }
  if (match($0, /\[[0-9]+\//)) { k = substr($0, RSTART + 1, RLENGTH - 2) + 0; if (k % 30 == 0) { print "PROGRESS " $0; fflush() } }
  next
}
/Traceback|Error|Exception|error/ {print "ALERT " $0; fflush()}
'
