#!/bin/bash
# Download model files with resumable curl, restarting whenever the transfer stalls.
# Written after the Hugging Face client kept stalling on the laptop's connection (28 Nov).
#
#   bash infra/fetch_models.sh infra/models-finki.txt  /path/to/hf-cache-or-folder   # FINKI login node
#   bash infra/fetch_models.sh infra/models-laptop.txt models                       # laptop stand-ins
#
# The manifest lists "<repo> <revision> <file> [<file> ...]" per line; files land in <dest>/<repo>/.
# Point vLLM / transformers at <dest>/<repo> (a plain folder works as a model path).
# Gated repos (TranslateGemma, CometKiwi) need HF_TOKEN in the environment and approved access.
set -uo pipefail
manifest=${1:?manifest file}; dest=${2:?destination folder}
auth=(); [ -n "${HF_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $HF_TOKEN")

fetch() {  # fetch <url> <out>: -f fails on HTTP errors instead of saving the error page as the file
  local url=$1 out=$2
  for i in $(seq 1 60); do
    if curl -fsSL -C - --speed-limit 20000 --speed-time 30 --connect-timeout 20 "${auth[@]}" -o "$out.part" "$url"; then
      mv "$out.part" "$out"; echo "done $out ($(stat -c %s "$out") bytes)"; return 0
    fi
    code=$(curl -s -o /dev/null -w "%{http_code}" -I -L "${auth[@]}" "$url")
    case $code in 401|403|404) echo "FAILED $out: HTTP $code (gated, wrong name or no token?)"; return 1;; esac
    echo "retry $i $out at $(stat -c %s "$out.part" 2>/dev/null || echo 0) bytes"; sleep 5
  done
  echo "FAILED $out after 60 attempts"; return 1
}

failed=0
while read -r repo rev files; do
  [[ -z "$repo" || "$repo" == \#* ]] && continue
  for f in $files; do
    out="$dest/$repo/$f"
    [ -f "$out" ] && continue
    mkdir -p "$(dirname "$out")"
    fetch "https://huggingface.co/$repo/resolve/$rev/$f" "$out" || failed=1
  done
done < "$manifest"
[ $failed = 0 ] && echo "ALL DONE" || { echo "SOME FILES FAILED"; exit 1; }
