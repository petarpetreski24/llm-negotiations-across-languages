#!/usr/bin/env bash
# Events from run_experiments.sh console logs (for a watcher such as Claude Code's Monitor): every alert, crash,
# failed run and pass boundary; progress every 30 runs.
# It ends when every named experiment has ended (its "all N runs logged" or "pass 3 ended" line), or when the
# process that started it is gone: a watcher whose monitor had timed out used to keep running, with the console logs
# open, until it was killed by hand (12 of them were left over from the pilot and the calibration, 5 Dec).
# Usage: bash infra/local/watch_console.sh [experiment ...]   (default: pilot aa-test)
cd "$(dirname "$0")/../.." || exit 1
exps=("$@")
[ ${#exps[@]} -eq 0 ] && exps=(pilot aa-test)
files=()
for exp in "${exps[@]}"; do files+=("logs/${exp}-console.log"); done
mkdir -p logs
touch "${files[@]}"
exec 3< <(tail -n 0 -F --pid="$PPID" "${files[@]}" 2>/dev/null)
tailpid=$!
awk -v exps="${exps[*]}" '
BEGIN { n = split(exps, e, " "); for (i = 1; i <= n; i++) want[e[i]] = 1 }
/^==> / || /^$/ {next}
/^=== / {
  print; fflush()
  if ($0 ~ /^=== [^ :]+(: all [0-9]+ runs logged| pass 3 ended)/) {
    split(substr($0, 5), w, /[ :]/)
    if ((w[1] in want) && !(w[1] in ended)) {
      ended[w[1]] = 1
      if (++k == n) { print "=== watcher: all " n " experiment(s) ended"; fflush(); exit }
    }
  }
  next
}
/finished [0-9]+, skipped/ {print "END " $0; fflush(); next}
/\[[0-9]+\/[0-9]+\]/ {
  if (match($0, /crashed [0-9]+/)) { c = substr($0, RSTART + 8, RLENGTH - 8) + 0; if (c > lastc) { print "CRASH " $0; fflush() }; lastc = c }
  if ($0 ~ / error \|/) { print "RUN-ERROR " $0; fflush() }
  if (match($0, /\[[0-9]+\//)) { k2 = substr($0, RSTART + 1, RLENGTH - 2) + 0; if (k2 % 30 == 0) { print "PROGRESS " $0; fflush() } }
  next
}
/Traceback|Error|Exception|error/ {print "ALERT " $0; fflush()}
' <&3
kill "$tailpid" 2>/dev/null
exit 0
