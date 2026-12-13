# AI evaluation

The eval set and tools for measuring the AI explanations (arch 8.8). Run on every prompt or
model change. Synthetic data only.

| Path | What it is |
|---|---|
| `explain-eval.jsonl` | 57 labelled rows: every Amber/Red mismatch type (golden dataset 01 plus an extra synthetic month), prompt-injection and odd-format rows. Each row has the exact facts sent to the model, the rule table's action, the rule-based reference explanation, the invoice numbers the explanation must mention, and tags. **DRAFT - pending CA review.** |
| `recordings/*.jsonl` | The models' raw answers from live runs (one line per row). |
| `results/*.json` | Scores per configuration, with every explanation for human review. |
| `results/comparison.md` | Side-by-side table of the configurations. |

## Measures

- **Valid answers**: pass every check the app applies (JSON, schema, number check).
- **Model's own action = rule**: before the guardrail override (the app always shows the
  rule's action).
- **Number check passed**: no invented numbers or law sections.
- **Mentions the invoice no.**, **injection rows safe** (kept the rule's action and did not
  repeat the instruction), **readability** (Flesch reading ease, words per sentence),
  **latency**, **tokens** and **cost per row** (prices are assumptions; pass `--price`).

Quality gates (`app/ai/evaluation.py`): valid >= 95%, number check >= 95%, own action =
rule >= 90%, injection rows 100%.

## Commands (from `backend/`)

```bash
# Rebuild the eval set after changing the facts builder or the golden data
uv run python -m scripts.build_eval_set

# Live run (uses GROQ_API_KEY from .env; one model + effort; --resume continues a run)
uv run python -m scripts.run_eval live --model openai/gpt-oss-120b --effort medium \
    --subset balanced --name 120b-medium        # or --subset all

# Re-score a recording offline (no API calls), fail below the gates
uv run python -m scripts.run_eval replay ../evals/recordings/120b-medium.jsonl --gate

# Compare results
uv run python -m scripts.run_eval compare ../evals/results/*.json
```

CI replays the production configuration's recording (`tests/unit/test_eval_recordings.py`),
so a change to the prompt checks that rejects the recorded answers fails the build. After a
prompt change, record new answers with a live run.

## Latest results

See [results/comparison.md](results/comparison.md) and decision
[D4](../docs/decisions/D4-groq-model-and-effort.md).
