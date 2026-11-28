"""Compute, memory, storage and fallback-cost estimate for the FINKI plan (open models on A100 80 GB).

v2, 28 Nov 2026: token counts are MEASURED, not assumed. The 12 laptop smoke negotiations (84 replies)
were re-tokenized with the real tokenizers of Qwen3.8-27B (Gemma 4 31B is within 5%); memory per
conversation comes from the models' config.json files; sizes from the Hugging Face API.
Still unmeasured: A100 decode/prefill throughput (ranges below) and the big models' reply length.
Run: python planning/compute_model.py
"""

# ---------------- measured token components (Qwen3.8-27B tokenizer) ----------------
SYSTEM = {"en": 1454, "ru": 1770}      # system prompt: brief + persona + score table + rules
TURN_MSG = {"en": 341, "ru": 478}      # per turn: instruction + up to 3 briefing excerpts + incoming message
REPLY = {"en": 296, "ru": 357}         # full JSON reply (message ~111 / ~155 tokens + offer fields + plan)
RU_SHARE = 10 / 24                     # agent slots with Russian instructions across the 12 cell variants
TURNS_PER_SIDE = 10                    # every negotiation assumed to run to the limit (conservative)
REPLY_MARGIN = 1.3                     # the 27-31B models may write longer replies than the 4B stand-in

# ---------------- workloads ----------------
RUNS = {"smoke": 24, "pilot": 360, "aa-test": 40, "main": 1920}   # configs/experiments/*.yaml (both models)
RERUNS = 0.10                                                      # crashed or repeated runs
B_SHARE = 4 / 12           # cell variants whose messages go through MT1/MT2 (B2, B2-swap, B3, B3-swap)
C_SHARE = 2 / 12           # round-trip variants (C1, C2): two translation steps per message
JUDGED = int(RUNS["main"] * B_SHARE * 2 * TURNS_PER_SIDE)        # every translated message in the main B cells

# ---------------- hardware assumptions (to be measured in the pilot) ----------------
DECODE = (250, 700)        # aggregate output tokens/s on one A100 for a 27-31B model: pessimistic, optimistic
PREFILL = (5000, 10000)    # prompt tokens/s
GPU_GB, UTIL, OVERHEAD_GB = 80, 0.90, 4.0

# memory per conversation, from config.json (BF16 KV cache)
KV = {  # bytes per token of context, fixed bytes per conversation
    "Qwen3.8-27B": (16 * 2 * 4 * 256 * 2, 48 * 48 * 128 * 128 * 4),   # 16 full-attention layers; 48 linear-attention states
    "Gemma 4 31B": (10 * 2 * 4 * 512 * 2, 50 * 2 * 16 * 256 * 2 * 1024),  # 10 global layers; 50 layers x 1024-token window
}
WEIGHTS_GB = {"Qwen3.8-27B": {"FP8": 30.9, "BF16": 55.6}, "Gemma 4 31B": {"FP8": 33.3, "BF16": 62.6}}


def context(lang: str, k: int) -> int:
    """Prompt tokens at an agent's k-th call."""
    return SYSTEM[lang] + k * TURN_MSG[lang] + (k - 1) * REPLY[lang]


def per_negotiation() -> dict[str, float]:
    tin = tnew = tout = 0.0
    for lang, share in (("en", 1 - RU_SHARE), ("ru", RU_SHARE)):
        for k in range(1, TURNS_PER_SIDE + 1):
            calls = 2 * share  # two agent slots per negotiation
            tin += calls * context(lang, k)
            tnew += calls * (TURN_MSG[lang] + (REPLY[lang] if k > 1 else 0))  # with prefix caching
            tout += calls * REPLY[lang] * REPLY_MARGIN
    return {"in": tin, "uncached": tnew, "out": tout}


def gpu_hours(out_tok: float, prefill_tok: float, i: int) -> float:
    return (out_tok / DECODE[i] + prefill_tok / PREFILL[i]) / 3600


def report() -> None:
    neg = per_negotiation()
    longest = max(context("en", TURNS_PER_SIDE + 1), context("ru", TURNS_PER_SIDE + 1)) + REPLY["ru"]
    print("Per negotiation (20 calls, both agents):")
    print(f"  prompt tokens {neg['in']:,.0f}; new per call with prefix caching {neg['uncached']:,.0f} "
          f"({neg['uncached'] / neg['in']:.0%}); output {neg['out']:,.0f}")
    print(f"  longest context: {longest:,} tokens (Russian agent, extra confirmation turn) -> --max-model-len 16384\n")

    print("Conversations that fit at once on one A100 (at full length / at the average length):")
    avg_ctx = neg["in"] / (2 * TURNS_PER_SIDE)
    for model, (per_tok, fixed) in KV.items():
        for prec, w in WEIGHTS_GB[model].items():
            free = GPU_GB * UTIL - w - OVERHEAD_GB
            full = free * 1e9 / (per_tok * longest + fixed)
            avg = free * 1e9 / (per_tok * avg_ctx + fixed)
            print(f"  {model:12s} {prec:4s} weights {w:5.1f} GB, free {free:5.1f} GB: {full:5.0f} / {avg:5.0f}")
    print()

    print(f"{'phase':58s} {'GPU-hours: pessimistic / optimistic':>36s}")
    total = [0.0, 0.0]
    for phase, runs in RUNS.items():
        n = runs * (1 + RERUNS)
        rows = [("with prefix caching", neg["uncached"]), ("no prefix caching", neg["in"])]
        for label, prefill in rows:
            h = [gpu_hours(n * neg["out"], n * prefill, i) for i in (0, 1)]
            print(f"  {phase} ({runs} runs, both models), {label:22s}  {h[0]:8.1f} / {h[1]:5.1f}")
        h = [gpu_hours(n * neg["out"], n * neg["uncached"], i) for i in (0, 1)]
        total = [total[i] + h[i] for i in (0, 1)]
    judge = [gpu_hours(JUDGED * 800, JUDGED * 3000, i) for i in (0, 1)]
    bt = [gpu_hours(JUDGED * 200, JUDGED * 300, i) for i in (0, 1)]
    msgs = RUNS["main"] * 2 * TURNS_PER_SIDE
    extract = [gpu_hours(msgs * 60, msgs * 900, i) for i in (0, 1)]
    print(f"  error judge, {JUDGED:,} messages (Gemma 4 31B)                     {judge[0]:8.1f} / {judge[1]:5.1f}")
    print(f"  back-translation, {JUDGED:,} messages (TranslateGemma 27B)         {bt[0]:8.1f} / {bt[1]:5.1f}")
    print(f"  offer extraction from all {msgs:,} messages (judge, optional)     {extract[0]:8.1f} / {extract[1]:5.1f}")
    # negotiations: the two models run on two GPUs at once, so wall-clock is about half the GPU-hours
    wall = [total[i] / 2 + max(judge[i], bt[i]) + extract[i] / 2 for i in (0, 1)]
    print(f"\nWall-clock on one 4-GPU node: about {wall[0]:.0f} h pessimistic / {wall[1]:.0f} h optimistic "
          f"(negotiations on 2 GPUs in parallel, then judge and back-translation in parallel)")
    lat = [TURNS_PER_SIDE * 2 * (REPLY["ru"] * REPLY_MARGIN / s + 2) for s in (15, 30)]  # per-conversation tok/s
    waves = RUNS["main"] / 2 / 30
    print(f"Cross-check from latency: one negotiation takes ~{lat[1] / 60:.0f}-{lat[0] / 60:.0f} min "
          f"(15-30 tok/s per conversation); {RUNS['main'] // 2} runs per model at 30 at once = {waves:.0f} waves "
          f"= {waves * lat[1] / 3600:.1f}-{waves * lat[0] / 3600:.1f} h per model\n")

    mt = RUNS["main"] * (B_SHARE + 2 * C_SHARE) * 2 * TURNS_PER_SIDE
    print(f"Translations in the main grid: {mt:,.0f} calls (NLLB and Hy-MT2 on GPU 2; not the bottleneck)\n")

    disk = {"Qwen3.8-27B-FP8": 30.9, "gemma-4-31B-it-FP8-dynamic": 33.3, "Hy-MT2-7B": 16.1, "nllb-200-3.3B": 17.6,
            "bge-m3": 2.3, "translategemma-27b-it": 54.9, "wmt22-cometkiwi-da": 2.3,
            "BF16 fallback (Qwen + Gemma)": 118.2, "vLLM container": 12, "Python env": 8, "logs, cache, analysis": 3}
    for k, v in disk.items():
        print(f"  disk  {k:32s} {v:6.1f} GB")
    print(f"  disk  {'TOTAL':32s} {sum(disk.values()):6.1f} GB (request 300 GB; the BF16 copies only if FP8 fails)")
    proposed = sum(v for k, v in disk.items() if k not in ("BF16 fallback (Qwen + Gemma)", "vLLM container",
                                                             "Python env", "logs, cache, analysis"))
    for label, gb in (("proposed weights", proposed), ("with the BF16 fallback", proposed + 118.2)):
        print(f"  download {label}: {gb:.0f} GB = {gb * 1e3 / 2 / 3600:.0f} h at 2 MB/s (the laptop's link), "
              f"{gb * 1e3 / 50 / 60:.0f} min at 50 MB/s")
    print()

    vol_in = (RUNS["pilot"] + RUNS["main"]) * (1 + RERUNS) * neg["in"] / 1e6
    vol_out = (RUNS["pilot"] + RUNS["main"]) * (1 + RERUNS) * neg["out"] / 1e6
    print(f"Hosted-provider fallback (same open models, pilot + main): {vol_in:,.0f}M prompt tokens "
          f"(~{neg['uncached'] / neg['in']:.0%} new if the provider caches prefixes), {vol_out:,.0f}M output tokens")
    for name, pin, pout in (("low", 0.10, 0.40), ("mid", 0.30, 1.20), ("high", 0.60, 2.40)):
        print(f"  at ${pin:.2f} / ${pout:.2f} per million (in/out; {name} price level, not a quote): "
              f"${vol_in * pin + vol_out * pout:,.0f}")


if __name__ == "__main__":
    report()
