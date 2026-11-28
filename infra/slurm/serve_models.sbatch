#!/bin/bash
# Negotiation phase on one FINKI node: model servers + runner(s) in one job. NOT YET RUN: adjust the
# partition, module setup and paths once we have access (docs/requests/finki-gpu-request.md).
#
#   sbatch infra/slurm/serve_models.sbatch configs/experiments/smoke-finki.yaml
#   sbatch infra/slurm/serve_models.sbatch configs/experiments/pilot.yaml configs/experiments/aa-test.yaml
#
# Several experiments run side by side, each with its own runner; one experiment can hold both negotiators.
#
# GPU layout (proposed; sizes from Hugging Face, memory per conversation from the model configs):
#   GPU 0  Qwen3.8-27B-FP8 (30.9 GB)       ~37 GB left for conversations: ~45 at full 10k-token length
#   GPU 1  Gemma 4 31B FP8 (33.3 GB)       ~35 GB left: ~20 at full length (BF16 would leave room for ~3)
#   GPU 2  Hy-MT2-7B (16.1 GB) + NLLB-3.3B (fp16, ~7 GB) + the runners' BGE-M3 (2.3 GB)
#   GPU 3  spare: TranslateGemma 27B for the pilot's translator comparison (MT_CANDIDATE=1), or reruns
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
IMAGE=${IMAGE:-$PROJECT/vllm.sif}              # apptainer pull vllm.sif docker://vllm/vllm-openai:<version that loads both>
WEIGHTS=${WEIGHTS:-$PROJECT/models}            # bash infra/fetch_models.sh infra/models-finki.txt $WEIGHTS (login node)
NEG1=${NEG1:-$WEIGHTS/Qwen/Qwen3.8-27B-FP8}             # proposed, not confirmed
NEG2=${NEG2:-$WEIGHTS/RedHatAI/gemma-4-31B-it-FP8-dynamic}
MT2=${MT2:-$WEIGHTS/tencent/Hy-MT2-7B}
NLLB=${NLLB:-$WEIGHTS/facebook/nllb-200-3.3B}
CANDIDATE=${CANDIDATE:-$WEIGHTS/google/translategemma-27b-it}
MAX_LEN=${MAX_LEN:-16384}                      # longest measured context ~10.6k tokens (Russian agent, extra turn)

cd "$PROJECT"
mkdir -p logs
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # GPU nodes may have no internet: everything loads from $WEIGHTS
export BGE_M3_PATH=$WEIGHTS/BAAI/bge-m3
export NEGOTIATOR_BASE_URL=http://localhost:8000/v1 NEGOTIATOR2_BASE_URL=http://localhost:8001/v1
export MT2_BASE_URL=http://localhost:8002/v1 NLLB_BASE_URL=http://localhost:8003

serve() {  # serve <gpus> <port> <served name> <checkpoint> [extra vLLM args...]
  local gpus=$1 port=$2 name=$3 model=$4; shift 4
  CUDA_VISIBLE_DEVICES=$gpus apptainer exec --nv --bind "$WEIGHTS" "$IMAGE" \
    vllm serve "$model" --served-model-name "$name" --host 127.0.0.1 --port "$port" \
    --max-model-len "$MAX_LEN" --enable-prefix-caching "$@" > "logs/vllm-$port.log" 2>&1 &
}

# Both negotiator checkpoints are multimodal; images are never sent, so skip the vision encoders.
# (Check the exact flag spelling for the pinned vLLM version in the setup test.)
TEXT_ONLY=(--limit-mm-per-prompt '{"image": 0, "video": 0}')
serve 0 8000 qwen3.8-27b "$NEG1" --gpu-memory-utilization 0.90 "${TEXT_ONLY[@]}"
serve 1 8001 gemma-4-31b "$NEG2" --gpu-memory-utilization 0.90 "${TEXT_ONLY[@]}"
serve 2 8002 hy-mt2-7b "$MT2" --gpu-memory-utilization 0.50
CUDA_VISIBLE_DEVICES=2 python infra/mt_service.py --model "$NLLB" --device cuda --port 8003 > logs/nllb.log 2>&1 &
if [ "${MT_CANDIDATE:-0}" = 1 ]; then
  serve 3 8004 translategemma-27b "$CANDIDATE" --gpu-memory-utilization 0.90
fi
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_for() {  # wait until a server answers, up to 20 minutes (loading ~30 GB from disk takes a while)
  for _ in $(seq 240); do curl -sf "$1" > /dev/null && return 0; sleep 5; done
  echo "server $1 did not come up; see logs/vllm-*.log"; exit 1
}
wait_for http://localhost:8000/v1/models
wait_for http://localhost:8001/v1/models
wait_for http://localhost:8002/v1/models
wait_for http://localhost:8003/health
[ "${MT_CANDIDATE:-0}" = 1 ] && wait_for http://localhost:8004/v1/models

{ echo "job $SLURM_JOB_ID on $(hostname) at $(date -Is)"; nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
  apptainer exec "$IMAGE" python -c "import vllm; print('vllm', vllm.__version__)"; } >> logs/serving-$SLURM_JOB_ID.txt

# The runners use GPU 2 for BGE-M3 so they never touch the negotiators' memory.
pids=()
for exp in "$@"; do
  CUDA_VISIBLE_DEVICES=2 python -m negmt.runner "$exp" --check
  CUDA_VISIBLE_DEVICES=2 python -m negmt.runner "$exp" > "logs/runner-$(basename "$exp" .yaml)-$SLURM_JOB_ID.log" 2>&1 &
  pids+=($!)
done
status=0
for pid in "${pids[@]}"; do wait "$pid" || status=1; done
exit $status
