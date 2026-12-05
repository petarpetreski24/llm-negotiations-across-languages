#!/usr/bin/env bash
# Run the pilot, then the A/A test; each up to 3 passes, so runs that crashed are redone (the runner skips
# every run whose log exists). Console output goes to logs/<exp>-console.log for the monitor.
# Usage (Git Bash, from anywhere): bash infra/local/run_experiments.sh [experiment ...]   (default: pilot aa-test)
set -u
cd "$(dirname "$0")/../.." || exit 1
export PYTHONIOENCODING=utf-8
exps=("$@")
[ ${#exps[@]} -eq 0 ] && exps=(pilot aa-test)
for exp in "${exps[@]}"; do
  log="logs/${exp}-console.log"
  mkdir -p logs
  for pass in 1 2 3; do
    counts=$(.venv/Scripts/python.exe -m negmt.runner "configs/experiments/${exp}.yaml" --dry-run 2>/dev/null \
             | sed -n 's/.*: \([0-9]*\) runs planned, \([0-9]*\) already logged.*/\1 \2/p' | head -1)
    planned=${counts% *}; logged=${counts#* }
    if [ -n "$counts" ] && [ "$planned" = "$logged" ]; then
      echo "=== ${exp}: all ${planned} runs logged $(date '+%F %T')" | tee -a "$log"
      break
    fi
    echo "=== ${exp} pass ${pass}: ${logged:-?}/${planned:-?} logged, starting $(date '+%F %T')" | tee -a "$log"
    .venv/Scripts/python.exe -u -m negmt.runner "configs/experiments/${exp}.yaml" 2>&1 \
      | grep --line-buffered -v "Loading weights" | tee -a "$log"
    echo "=== ${exp} pass ${pass} ended $(date '+%F %T')" | tee -a "$log"
  done
done
echo "=== driver done $(date '+%F %T')"
