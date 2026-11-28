#!/bin/bash
# One FINKI job = model servers + runner on one 4-GPU node. NOT YET RUN: adjust to the cluster's
# partition names, module setup and paths once we have access (see docs/requests/finki-gpu-request.md).
#
#   sbatch infra/slurm/serve_models.sbatch configs/experiments/pilot.yaml
#
# GPU 0: negotiator 1 (vLLM)   GPU 1: negotiator 2 (vLLM)   GPU 2: Hy-MT2 (vLLM) + NLLB service   GPU 3: spare
# Every server listens on localhost only; the runner on the same node reaches them over HTTP.
#SBATCH --job-name=negmt
#SBATCH --nodes=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=24:00:00
#SBATCH --output=logs/slurm-%j.out

set -euo pipefail
EXPERIMENT=${1:?usage: sbatch serve_models.sbatch <experiment.yaml>}

PROJECT=${PROJECT:-$HOME/llm-negotiations-across-languages}
IMAGE=${IMAGE:-$PROJECT/vllm.sif}              # apptainer pull vllm.sif docker://vllm/vllm-openai:<pinned version>
WEIGHTS=${WEIGHTS:-$PROJECT/models}            # Hugging Face cache with the downloaded weights
NEG1=${NEG1:-Qwen/Qwen3.8-27B}                 # proposed, not confirmed
NEG2=${NEG2:-google/gemma-4-31B-it}            # proposed, not confirmed
MT2=${MT2:-tencent/Hy-MT2-7B}                  # proposed, not confirmed
NLLB=${NLLB:-facebook/nllb-200-3.3B}

cd "$PROJECT"
export HF_HOME=$WEIGHTS HF_HUB_OFFLINE=1        # nodes may have no internet: weights are downloaded beforehand
export NEGOTIATOR_BASE_URL=http://localhost:8000/v1 NEGOTIATOR2_BASE_URL=http://localhost:8001/v1
export MT2_BASE_URL=http://localhost:8002/v1 NLLB_BASE_URL=http://localhost:8003

serve() {  # serve <gpu> <port> <model> [extra vLLM args...]
  local gpu=$1 port=$2 model=$3; shift 3
  CUDA_VISIBLE_DEVICES=$gpu apptainer exec --nv --bind "$WEIGHTS" "$IMAGE" \
    vllm serve "$model" --host 127.0.0.1 --port "$port" --max-model-len 16384 \
    --gpu-memory-utilization 0.90 --enable-prefix-caching "$@" > "logs/vllm-$port.log" 2>&1 &
}

serve 0 8000 "$NEG1"
serve 1 8001 "$NEG2"
serve 2 8002 "$MT2" --gpu-memory-utilization 0.55
CUDA_VISIBLE_DEVICES=2 python infra/mt_service.py --model "$NLLB" --device cuda --port 8003 > logs/nllb.log 2>&1 &
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_for() {  # wait until a server answers, up to 20 minutes (loading 60 GB of weights takes a while)
  for _ in $(seq 240); do curl -sf "$1" > /dev/null && return 0; sleep 5; done
  echo "server $1 did not come up"; exit 1
}
wait_for http://localhost:8000/v1/models
wait_for http://localhost:8001/v1/models
wait_for http://localhost:8002/v1/models
wait_for http://localhost:8003/health

python -m negmt.runner "$EXPERIMENT" --check
python -m negmt.runner "$EXPERIMENT"
