#!/bin/bash
# Pilot gate G8 on 2 GPUs (PLAN.md §14): Hy-MT2 vs TranslateGemma (NLLB for reference) on pilot messages,
# both directions, with CometKiwi and the statement-formula probe. About 1 hour. NOT YET RUN.
# (On a 4-GPU node, MT_CANDIDATE=1 in serve_models.sbatch serves TranslateGemma next to the pilot instead.)
#
#   sbatch infra/slurm/g8.sbatch logs/pilot
#
# GPU 0  TranslateGemma 27B (BF16, 54.9 GB)
# GPU 1  Hy-MT2-7B (16.1 GB) + NLLB-3.3B + CometKiwi
#SBATCH --job-name=negmt-g8
#SBATCH --nodes=1
#SBATCH --gres=gpu:2
#SBATCH --cpus-per-task=16
#SBATCH --mem=100G
#SBATCH --time=03:00:00
#SBATCH --output=logs/slurm-g8-%j.out

set -euo pipefail
LOGS=${1:-logs/pilot}
PROJECT=${PROJECT:-$HOME/llm-negotiations-across-languages}
VENV=${VENV:-$PROJECT/.venv}
IMAGE=${IMAGE:-$PROJECT/vllm.sif}
WEIGHTS=${WEIGHTS:-$PROJECT/models}
TG=${TG:-$WEIGHTS/google/translategemma-27b-it}
MT2=${MT2:-$WEIGHTS/tencent/Hy-MT2-7B}
NLLB=${NLLB:-$WEIGHTS/facebook/nllb-200-3.3B}

cd "$PROJECT"
source "$VENV/bin/activate"
mkdir -p logs
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export TRANSLATEGEMMA_PATH=$TG BACKTRANSLATE_BASE_URL=http://localhost:8004/v1
export MT2_BASE_URL=http://localhost:8002/v1 NLLB_BASE_URL=http://localhost:8003
export COMETKIWI_PATH=${COMETKIWI_PATH:-$WEIGHTS/Unbabel/wmt22-cometkiwi-da/checkpoints/model.ckpt}
export COMETKIWI_ENCODER=${COMETKIWI_ENCODER:-$WEIGHTS/microsoft/infoxlm-large}
export QE_PYTHON=${QE_PYTHON:-$PROJECT/.venv-qe/bin/python}

serve() {  # serve <gpu> <port> <served name> <checkpoint> <memory share> [extra vLLM args...]
  local gpu=$1 port=$2 name=$3 model=$4 share=$5; shift 5
  CUDA_VISIBLE_DEVICES=$gpu apptainer exec --nv --bind "$WEIGHTS" "$IMAGE" \
    vllm serve "$model" --served-model-name "$name" --host 127.0.0.1 --port "$port" \
    --max-model-len 8192 --gpu-memory-utilization "$share" "$@" > "logs/vllm-$port.log" 2>&1 &
}
wait_for() {
  for _ in $(seq 240); do curl -sf "$1" > /dev/null && return 0; sleep 5; done
  echo "server $1 did not come up; see logs/vllm-*.log"; exit 1
}
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

serve 0 8004 translategemma-27b "$TG" 0.90 --limit-mm-per-prompt '{"image": 0, "video": 0}'
serve 1 8002 hy-mt2-7b "$MT2" 0.45
CUDA_VISIBLE_DEVICES=1 python infra/mt_service.py --model "$NLLB" --device cuda --port 8003 > logs/nllb.log 2>&1 &
wait_for http://localhost:8004/v1/models
wait_for http://localhost:8002/v1/models
wait_for http://localhost:8003/health

# CometKiwi runs on GPU 1 next to Hy-MT2 and NLLB (about 3 GB), through QE_PYTHON
CUDA_VISIBLE_DEVICES=1 python -m negmt.mtcompare "$LOGS" --systems hy-mt2-7b translategemma-27b nllb-200-3.3b \
  --n 200 --cometkiwi --concurrency 32 --out analysis/out/g8 | tee "logs/g8-$SLURM_JOB_ID.txt"
