#!/bin/bash
# Negotiation phase on one FINKI node: model servers + runner(s) in one job. NOT YET RUN: adjust the
# partition, module setup and paths once we have access (docs/requests/finki-gpu-request.md).
#
#   sbatch infra/slurm/serve_models.sbatch configs/experiments/smoke-finki.yaml
#   sbatch infra/slurm/serve_models.sbatch configs/experiments/pilot.yaml configs/experiments/aa-test.yaml
#   sbatch --gres=gpu:2 --export=ALL,LAYOUT=2 infra/slurm/serve_models.sbatch configs/experiments/main.yaml
#   MT_CANDIDATE=1 adds TranslateGemma as a third translator (4-GPU layout); on 2 GPUs, gate G8 runs as its
#   own job after the pilot: sbatch infra/slurm/g8.sbatch logs/pilot
#
# Several experiments run side by side, each with its own runner; one experiment can hold both negotiators.
# Sizes from Hugging Face; conversations per GPU from the models' config.json (planning/compute_model.py).
#
# LAYOUT=4 (default)                                    LAYOUT=2 (same wall-clock, fewer conversations at once)
#   GPU 0  Qwen3.8-27B-FP8 30.9 GB: ~43 conversations    GPU 0  Qwen FP8 + Hy-MT2-7B (16.1 GB): ~25 conversations
#   GPU 1  Gemma 4 31B FP8 33.3 GB: ~20 conversations    GPU 1  Gemma FP8 + NLLB-3.3B (~7 GB) + BGE-M3: ~16
#   GPU 2  Hy-MT2-7B + NLLB-3.3B + the runners' BGE-M3
#   GPU 3  spare (TranslateGemma with MT_CANDIDATE=1)
# Gemma in BF16 (62.6 GB) leaves room for only ~3 conversations on one A100, hence FP8.
# Every server listens on localhost only; the runners on the same node reach them over HTTP.
#SBATCH --job-name=negmt
#SBATCH --nodes=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=24:00:00
#SBATCH --output=logs/slurm-%j.out

set -euo pipefail
[ $# -ge 1 ] || { echo "usage: sbatch serve_models.sbatch <experiment.yaml> [more.yaml ...]"; exit 2; }

PROJECT=${PROJECT:-$HOME/llm-negotiations-across-languages}
VENV=${VENV:-$PROJECT/.venv}                   # pip install -e ".[finki]" (ARCHITECTURE.md §6)
IMAGE=${IMAGE:-$PROJECT/vllm.sif}              # apptainer pull vllm.sif docker://vllm/vllm-openai:<version that loads both>
WEIGHTS=${WEIGHTS:-$PROJECT/models}            # bash infra/fetch_models.sh infra/models-finki.txt $WEIGHTS (login node)
NEG1=${NEG1:-$WEIGHTS/Qwen/Qwen3.8-27B-FP8}    # proposed, not confirmed
NEG2=${NEG2:-$WEIGHTS/RedHatAI/gemma-4-31B-it-FP8-dynamic}
MT2=${MT2:-$WEIGHTS/tencent/Hy-MT2-7B}
NLLB=${NLLB:-$WEIGHTS/facebook/nllb-200-3.3B}
CANDIDATE=${CANDIDATE:-$WEIGHTS/google/translategemma-27b-it}
MAX_LEN=${MAX_LEN:-16384}                      # longest measured context ~11k tokens (Russian agent, extra turn)
LAYOUT=${LAYOUT:-4}

cd "$PROJECT"
source "$VENV/bin/activate"
mkdir -p logs
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # GPU nodes may have no internet: everything loads from $WEIGHTS
export BGE_M3_PATH=$WEIGHTS/BAAI/bge-m3 TRANSLATEGEMMA_PATH=$CANDIDATE BACKTRANSLATE_BASE_URL=http://localhost:8004/v1
export NEGOTIATOR_BASE_URL=http://localhost:8000/v1 NEGOTIATOR2_BASE_URL=http://localhost:8001/v1
export MT2_BASE_URL=http://localhost:8002/v1 NLLB_BASE_URL=http://localhost:8003

serve() {  # serve <gpus> <port> <served name> <checkpoint> <memory share> [extra vLLM args...]
  local gpus=$1 port=$2 name=$3 model=$4 share=$5; shift 5
  CUDA_VISIBLE_DEVICES=$gpus apptainer exec --nv --bind "$WEIGHTS" "$IMAGE" \
    vllm serve "$model" --served-model-name "$name" --host 127.0.0.1 --port "$port" \
    --max-model-len "$MAX_LEN" --enable-prefix-caching --gpu-memory-utilization "$share" "$@" \
    > "logs/vllm-$port.log" 2>&1 &
}

# Both negotiator checkpoints are multimodal; images are never sent, so skip the vision encoders.
# (Check the exact flag spelling for the pinned vLLM version in the setup test.)
TEXT_ONLY=(--limit-mm-per-prompt '{"image": 0, "video": 0}')
if [ "$LAYOUT" = 2 ]; then
  serve 0 8000 qwen3.8-27b "$NEG1" 0.62 "${TEXT_ONLY[@]}"
  serve 0 8002 hy-mt2-7b "$MT2" 0.28
  serve 1 8001 gemma-4-31b "$NEG2" 0.80 "${TEXT_ONLY[@]}"
  MT_GPU=1                                      # NLLB and the runners' BGE-M3 next to Gemma
else
  serve 0 8000 qwen3.8-27b "$NEG1" 0.90 "${TEXT_ONLY[@]}"
  serve 1 8001 gemma-4-31b "$NEG2" 0.90 "${TEXT_ONLY[@]}"
  serve 2 8002 hy-mt2-7b "$MT2" 0.50
  MT_GPU=2
  if [ "${MT_CANDIDATE:-0}" = 1 ]; then serve 3 8004 translategemma-27b "$CANDIDATE" 0.90 "${TEXT_ONLY[@]}"; fi
fi
CUDA_VISIBLE_DEVICES=$MT_GPU python infra/mt_service.py --model "$NLLB" --device cuda --port 8003 > logs/nllb.log 2>&1 &
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_for() {  # wait until a server answers, up to 20 minutes (loading ~30 GB from disk takes a while)
  for _ in $(seq 240); do curl -sf "$1" > /dev/null && return 0; sleep 5; done
  echo "server $1 did not come up; see logs/vllm-*.log"; exit 1
}
wait_for http://localhost:8000/v1/models
wait_for http://localhost:8001/v1/models
wait_for http://localhost:8002/v1/models
wait_for http://localhost:8003/health
if [ "$LAYOUT" != 2 ] && [ "${MT_CANDIDATE:-0}" = 1 ]; then wait_for http://localhost:8004/v1/models; fi

{ echo "job $SLURM_JOB_ID on $(hostname) at $(date -Is), layout $LAYOUT"
  nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
  apptainer exec "$IMAGE" python -c "import vllm; print('vllm', vllm.__version__)"; } >> "logs/serving-$SLURM_JOB_ID.txt"

# The runners put BGE-M3 on the translators' GPU, never on a negotiator's own memory share.
pids=()
for exp in "$@"; do
  CUDA_VISIBLE_DEVICES=$MT_GPU python -m negmt.runner "$exp" --check
  CUDA_VISIBLE_DEVICES=$MT_GPU python -m negmt.runner "$exp" > "logs/runner-$(basename "$exp" .yaml)-$SLURM_JOB_ID.log" 2>&1 &
  pids+=($!)
done
status=0
for pid in "${pids[@]}"; do wait "$pid" || status=1; done
exit $status
