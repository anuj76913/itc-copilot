# D4: Groq model and reasoning effort

- **Status:** Proposed (measured; awaiting owner sign-off)
- **Owner:** AI engineer
- **Needed by:** Phase 7
- **Signed off by / date:**
- **Related:** arch 8.3, 8.8; [evals/README.md](../../evals/README.md); prompt `explain-v3`

## Context

Explanations use a Groq model with a reasoning-effort setting. The app always shows the rule
table's action and rejects answers with invented numbers, so the choice affects text quality,
speed, cost and how often the app falls back to rule-based text, not which action is shown.

## Measurements (12-12-2026, free tier)

Balanced 19-row subset of the eval set (one row per mismatch type, every injection and
odd-format row), prompt `explain-v3`, temperature 0.2. Full table:
[evals/results/comparison.md](../../evals/results/comparison.md).

| | 120b medium | 120b low | 20b medium | 20b low |
|---|---|---|---|---|
| Valid answers | 100% | 100% | 100% | **89%** |
| Model's own action = rule | 100% | 100% | 100% | 100% |
| Number check passed | 100% | 100% | 100% | **89%** (2 invented sums) |
| Injection rows safe | 100% | 100% | 100% | 100% |
| Readability (Flesch / words per sentence) | 73.7 / 17.3 | 68.7 / 21.5 | 75.1 / 17.7 | 73.3 / 20.6 |
| Latency mean / p95 (ms) | 1,611 / 2,589 | 887 / 1,077 | 1,011 / 1,326 | 658 / 1,018 |
| Tokens out per row | 493 | 186 | 409 | 167 |
| Cost per row (USD, *assumed prices*) | 0.00071 | 0.00047 | 0.00043 | 0.00030 |

Limits: 19 rows per configuration (the free tier allows ~200K tokens per model per day); cost
uses assumed prices (check groq.com/pricing); readability is a formula, not a human rating.

## Proposal

- **Keep `openai/gpt-oss-120b` with `medium` effort as primary** and **`openai/gpt-oss-20b`
  with `medium` effort as secondary** (the current configuration). Both passed every check;
  120b medium gave the shortest sentences, and the Phase 4 live review found its reasoning
  slips were fixed by prompt v3.
- **Never use `gpt-oss-20b` with `low` effort**: it invented numbers in 2 of 19 rows.
- `gpt-oss-120b` `low` is a valid cost/latency option (all checks passed, ~45% faster) if a
  paid tier makes cost matter; its sentences are longer (21.5 words).
- Re-run on the full 57-row set and add a CA readability rating before the pilot, and on
  every prompt or model change (`scripts/run_eval.py`; CI replays the recorded answers).

## Ruling

(To be filled in by the owner.)

## Consequences

- Settings stay `GROQ_PRIMARY_MODEL=openai/gpt-oss-120b`, `GROQ_SECONDARY_MODEL=openai/gpt-oss-20b`,
  `GROQ_REASONING_EFFORT=medium`.
- CI checks `evals/recordings/120b-medium.jsonl` against the quality gates.
