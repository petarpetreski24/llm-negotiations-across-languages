#!/bin/bash
# Phase 2 (after the main runs): back-translation, CometKiwi, the error judge, the second judge on the
# reviewer's sample, and the final analysis. NOT YET RUN: adjust partition, modules and paths on FINKI.
#
#   sbatch infra/slurm/analysis.sbatch logs/main
#
# GPU 0  TranslateGemma 27B (BF16, 54.9 GB) for back-translation; then CometKiwi
# GPU 1  NLLB-3.3B (back-translates what TranslateGemma itself translated, if it became MT2)
#        + Gemma 4 31B FP8 as error judge; then Qwen3.8-27B FP8 as second judge on the 150-message sample
# Every step is resumable: rerunning the job skips finished messages.
#SBATCH --job-name=negmt-analysis
#SBATCH --nodes=1
#SBATCH --gres=gpu:2
#SBATCH --cpus-per-task=16
#SBATCH --mem=120G
#SBATCH --time=16:00:00
#SBATCH --output=logs/slurm-analysis-%j.out

set -euo pipefail
[ $# -ge 1 ] || { echo "usage: sbatch analysis.sbatch <log dir> [more log dirs]"; exit 2; }

PROJECT=${PROJECT:-$HOME/llm-negotiations-across-languages}
VENV=${VENV:-$PROJECT/.venv}                   # pip install -e ".[finki]" (ARCHITECTURE.md §6)
IMAGE=${IMAGE:-$PROJECT/vllm.sif}
WEIGHTS=${WEIGHTS:-$PROJECT/models}
TG=${TG:-$WEIGHTS/google/translategemma-27b-it}
JUDGE=${JUDGE:-$WEIGHTS/RedHatAI/gemma-4-31B-it-FP8-dynamic}
JUDGE2=${JUDGE2:-$WEIGHTS/Qwen/Qwen3.8-27B-FP8}
NLLB=${NLLB:-$WEIGHTS/facebook/nllb-200-3.3B}
OUT=${OUT:-analysis/out/main}
SAMPLE_N=${SAMPLE_N:-150}

cd "$PROJECT"
source "$VENV/bin/activate"
mkdir -p logs "$OUT"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export TRANSLATEGEMMA_PATH=$TG BACKTRANSLATE_BASE_URL=http://localhost:8004/v1 NLLB_BASE_URL=http://localhost:8003
export NEGOTIATOR_BASE_URL=http://localhost:8000/v1 NEGOTIATOR2_BASE_URL=http://localhost:8001/v1
export COMETKIWI_PATH=${COMETKIWI_PATH:-$WEIGHTS/Unbabel/wmt22-cometkiwi-da/checkpoints/model.ckpt}
export COMETKIWI_ENCODER=${COMETKIWI_ENCODER:-$WEIGHTS/microsoft/infoxlm-large}   # offline: tokenizer + config only
export QE_PYTHON=${QE_PYTHON:-$PROJECT/.venv-qe/bin/python}   # unbabel-comet has its own venv (older numpy/pandas)
TEXT_ONLY=(--limit-mm-per-prompt '{"image": 0, "video": 0}')

LAST_PID=
serve() {  # serve <gpu> <port> <served name> <checkpoint> <memory share> [extra vLLM args...]; sets LAST_PID
  local gpu=$1 port=$2 name=$3 model=$4 share=$5; shift 5
  CUDA_VISIBLE_DEVICES=$gpu apptainer exec --nv --bind "$WEIGHTS" "$IMAGE" \
    vllm serve "$model" --served-model-name "$name" --host 127.0.0.1 --port "$port" \
    --max-model-len 8192 --enable-prefix-caching --gpu-memory-utilization "$share" "$@" \
    > "logs/vllm-$port.log" 2>&1 &
  LAST_PID=$!
}
wait_for() {
  for _ in $(seq 240); do curl -sf "$1" > /dev/null && return 0; sleep 5; done
  echo "server $1 did not come up; see logs/vllm-*.log"; exit 1
}
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

# 1. Tables from the logs (CPU)
python -m negmt.analysis "$@" --out "$OUT" --no-figures

# 2. Back-translation: TranslateGemma, or NLLB for messages TranslateGemma translated forward
serve 0 8004 translategemma-27b "$TG" 0.90 "${TEXT_ONLY[@]}"; TG_PID=$LAST_PID
CUDA_VISIBLE_DEVICES=1 python infra/mt_service.py --model "$NLLB" --device cuda --port 8003 > logs/nllb.log 2>&1 &
serve 1 8001 gemma-4-31b "$JUDGE" 0.75 "${TEXT_ONLY[@]}"; JUDGE_PID=$LAST_PID
wait_for http://localhost:8004/v1/models
wait_for http://localhost:8003/health
python -m negmt.backtranslate "$OUT/tables/messages.csv" --out "$OUT/backtranslation.csv" --concurrency 64

# 3. CometKiwi on GPU 0 once TranslateGemma is done (in its own environment)
kill "$TG_PID"; sleep 20
CUDA_VISIBLE_DEVICES=0 PYTHONPATH=$PROJECT/src "$QE_PYTHON" -m negmt.qe "$OUT/backtranslation.csv" \
  --out "$OUT/backtranslation-cometkiwi.csv" > "logs/cometkiwi-$SLURM_JOB_ID.log" 2>&1 &
QE_PID=$!

# 4. Error judge (Gemma 4 31B) on every back-translated message, then the reviewer's sample
wait_for http://localhost:8001/v1/models
python -m negmt.judge label "$OUT/backtranslation.csv" --model gemma-4-31b --out "$OUT/judge" --concurrency 48
python -m negmt.judge sample "$OUT/judge/messages_judged-gemma-4-31b.csv" --bt "$OUT/backtranslation.csv" \
  --n "$SAMPLE_N" --out "$OUT/reviewer-sheet.xlsx"
# optional: offers stated in every message (PLAN.md §9), uncomment if time allows (2-5 GPU-hours)
# python -m negmt.judge offers "$@" --model gemma-4-31b --out "$OUT/judge" --concurrency 48

# 5. Second judge (Qwen3.8-27B) on the same sample, then judge-judge agreement
kill "$JUDGE_PID"; sleep 20
serve 1 8000 qwen3.8-27b "$JUDGE2" 0.75 "${TEXT_ONLY[@]}"
wait_for http://localhost:8000/v1/models
python -m negmt.judge label "$OUT/backtranslation.csv" --model qwen3.8-27b --ids "$OUT/reviewer-sheet.ids.csv" \
  --out "$OUT/judge" --concurrency 48
python -m negmt.judge agree "$OUT/judge/messages_judged-gemma-4-31b.csv" "$OUT/judge/messages_judged-qwen3.8-27b.csv" \
  | tee "$OUT/judge/agreement-judges.txt"

# 6. Final report with the judge's labels linked to outcomes
wait "$QE_PID" || echo "CometKiwi failed: see logs/cometkiwi-$SLURM_JOB_ID.log (the rest is unaffected)"
python -m negmt.analysis "$@" --out "$OUT" --labels "$OUT/judge/labels-gemma-4-31b.csv"
echo "done: $OUT/report.md; send $OUT/reviewer-sheet.xlsx to the reviewer, then:"
echo "  python -m negmt.judge import returned.xlsx --out $OUT/judge/human.csv"
echo "  python -m negmt.judge agree $OUT/judge/messages_judged-gemma-4-31b.csv $OUT/judge/human.csv"
