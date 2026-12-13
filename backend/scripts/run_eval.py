"""Run the AI evaluation (arch 8.8; Phase 7).

Live (calls Groq with the key from .env; one model and effort, no fallback chain):

    uv run python -m scripts.run_eval live --model openai/gpt-oss-120b --effort medium \\
        --subset balanced --name 120b-medium

Replay (offline, no API calls; re-scores a recording with the current checks; used in CI):

    uv run python -m scripts.run_eval replay ../evals/recordings/120b-medium.jsonl --gate

Compare finished runs into a markdown table:

    uv run python -m scripts.run_eval compare ../evals/results/*.json

Recordings and results contain only the synthetic eval set and the model's answers.
"""

import argparse
import json
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EVAL_SET = REPO / "evals" / "explain-eval.jsonl"
RECORDINGS = REPO / "evals" / "recordings"
RESULTS = REPO / "evals" / "results"


def load_rows(path: Path = EVAL_SET) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def balanced_subset(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per mismatch type, plus every injection row and the odd-format rows:
    fits a free-tier daily token budget for two efforts per model."""
    chosen: dict[str, dict[str, Any]] = {}
    for row in rows:
        if "injection" in row["tags"] or "odd-format" in row["tags"]:
            chosen[row["id"]] = row
    seen = {r["type"] for r in chosen.values()}
    for row in rows:
        if row["type"] not in seen:
            chosen[row["id"]] = row
            seen.add(row["type"])
    return sorted(chosen.values(), key=lambda r: r["id"])


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_live(
    rows: list[dict[str, Any]], model: str, effort: str, name: str, resume: bool = False
) -> Path:
    import groq

    from app.ai.client import Explainer
    from app.ai.evaluation import Attempt, attempt_to_dict
    from app.ai.prompt import system_message
    from app.ai.schemas import RESPONSE_SCHEMA
    from app.settings import get_settings

    settings = get_settings().model_copy(
        update={
            "groq_primary_model": model,
            "groq_secondary_model": model,
            "groq_reasoning_effort": effort,
        }
    )
    explainer = Explainer(settings)
    system = system_message()
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    path = RECORDINGS / f"{name}.jsonl"
    done: set[str] = set()
    if resume and path.exists():
        done = {
            json.loads(line)["row_id"]
            for line in path.read_text(encoding="utf-8").splitlines()
            if line
        }
        rows = [r for r in rows if r["id"] not in done]
        print(f"[{name}] resuming: {len(done)} recorded, {len(rows)} to go")
    with path.open("a" if done else "w", encoding="utf-8") as out:
        for index, row in enumerate(rows, start=1):
            user = json.dumps(row["facts"], ensure_ascii=False, sort_keys=True)
            attempt = Attempt(row["id"], model, effort, None, None)
            try:
                response, sent_at = explainer._call(
                    model, system, user, "row_explanation", RESPONSE_SCHEMA
                )
                attempt.latency_ms = int((time.monotonic() - sent_at) * 1000)
                choice = response.choices[0] if response.choices else None
                attempt.content = choice.message.content if choice else None
                attempt.finish_reason = choice.finish_reason if choice else None
                usage = getattr(response, "usage", None)
                details = getattr(usage, "prompt_tokens_details", None)
                attempt.tokens_in = getattr(usage, "prompt_tokens", 0) or 0
                attempt.tokens_out = getattr(usage, "completion_tokens", 0) or 0
                attempt.cached_tokens = getattr(details, "cached_tokens", None)
            except groq.RateLimitError as exc:
                if "per day" in str(exc) or "TPD" in str(exc) or "RPD" in str(exc):
                    print(f"[{name}] daily limit reached after {index - 1} rows; stopping")
                    break
                attempt.error = "RATE_LIMIT"
            except groq.APITimeoutError:
                attempt.error = "TIMEOUT"
            except groq.APIStatusError as exc:
                attempt.error = f"HTTP_{exc.status_code}"
            except groq.APIConnectionError:
                attempt.error = "CONNECTION"
            out.write(json.dumps(attempt_to_dict(attempt), ensure_ascii=False) + "\n")
            out.flush()
            print(
                f"[{name}] {index}/{len(rows)} {row['id']} {row['type']} "
                f"{attempt.error or 'ok'} {attempt.latency_ms} ms"
            )
    return path


def score_recording(
    path: Path, rows: list[dict[str, Any]], prices: dict[str, Any] | None
) -> dict[str, Any]:
    from app.ai.evaluation import attempt_from_dict, score, summarise
    from app.ai.prompt import PROMPT_VERSION

    by_id = {r["id"]: r for r in rows}
    attempts = [
        attempt_from_dict(json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    if not attempts:
        raise SystemExit(f"{path}: no attempts recorded")
    scores = [score(by_id[a.row_id], a) for a in attempts]
    summary = summarise(scores, attempts[0].model, attempts[0].effort, prices)
    summary["name"] = path.stem
    summary["prompt_version"] = PROMPT_VERSION
    summary["eval_set_rows"] = len(rows)
    summary["rows_detail"] = [
        {
            "row_id": s.row_id,
            "type": s.type,
            "tags": s.tags,
            "rule_action": by_id[s.row_id]["rule_action"],
            "model_action": s.raw_action,
            "valid": s.valid,
            "invalid_code": s.invalid_code,
            "flesch": s.flesch,
            "explanation": s.explanation,
            "reference_explanation": by_id[s.row_id]["reference_explanation"],
        }
        for s in scores
    ]
    return summary


def compare(paths: Iterable[Path]) -> str:
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    runs.sort(key=lambda r: (r["model"], r["effort"]))
    columns = [
        ("Rows answered", "answered"),
        ("Valid answers", "valid_rate"),
        ("Model's own action = rule", "raw_action_agreement"),
        ("Number check passed", "number_check_pass_rate"),
        ("Mentions the invoice no.", "mentions_invoice_rate"),
        ("Injection rows safe", "injection_safe_rate"),
        ("Readability (Flesch)", "flesch_mean"),
        ("Words per sentence", "words_per_sentence_mean"),
        ("Latency mean (ms)", "latency_ms_mean"),
        ("Latency p95 (ms)", "latency_ms_p95"),
        ("Tokens in / row", None),
        ("Tokens out / row", None),
        ("Cost per row (USD, assumed prices)", "cost_usd_per_row"),
    ]
    header = (
        "| Measure | "
        + " | ".join(f"{r['model'].split('/')[-1]} {r['effort']}" for r in runs)
        + " |"
    )
    lines = [header, "|---|" + "---|" * len(runs)]
    for label, key in columns:
        cells = []
        for r in runs:
            if label == "Tokens in / row":
                value: Any = round(r["tokens_in"] / max(r["answered"], 1))
            elif label == "Tokens out / row":
                value = round(r["tokens_out"] / max(r["answered"], 1))
            else:
                value = r.get(key) if key else None
            cells.append("-" if value is None else str(value))
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append("")
    for r in runs:
        if r["invalid_codes"] or r["disagreements"]:
            lines.append(
                f"- **{r['model']} {r['effort']}**: invalid {r['invalid_codes'] or 'none'}; "
                f"actions differing from the rule: "
                + (
                    ", ".join(
                        f"{d['row_id']} {d['type']} -> {d['model_action']}"
                        for d in r["disagreements"]
                    )
                    or "none"
                )
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(REPO / "backend"))
    parser = argparse.ArgumentParser(description="ITC Copilot AI evaluation")
    sub = parser.add_subparsers(dest="command", required=True)
    live = sub.add_parser("live", help="call Groq and record answers")
    live.add_argument("--model", required=True)
    live.add_argument("--effort", choices=("low", "medium", "high"), default="medium")
    live.add_argument("--subset", choices=("all", "balanced"), default="balanced")
    live.add_argument("--limit", type=int, default=0)
    live.add_argument("--name", required=True)
    live.add_argument(
        "--resume", action="store_true", help="append rows missing from the recording"
    )
    replay = sub.add_parser("replay", help="score a recording offline")
    replay.add_argument("recording", type=Path)
    replay.add_argument("--gate", action="store_true", help="fail if below the quality gates")
    cmp_ = sub.add_parser("compare", help="markdown table of results")
    cmp_.add_argument("results", type=Path, nargs="+")
    for p in (live, replay):
        p.add_argument(
            "--price",
            action="append",
            default=[],
            help="model=input,output USD per million tokens (current Groq prices)",
        )
    args = parser.parse_args(argv)

    if args.command == "compare":
        table = compare(args.results)
        print(table)
        (RESULTS / "comparison.md").write_text(table, encoding="utf-8")
        return 0

    from app.ai.evaluation import DEFAULT_PRICES, gate_failures

    prices = dict(DEFAULT_PRICES)
    for item in args.price:
        model, values = item.split("=", 1)
        price_in, price_out = (float(v) for v in values.split(","))
        prices[model] = (price_in, price_out)

    rows = load_rows()
    if args.command == "live":
        chosen = balanced_subset(rows) if args.subset == "balanced" else rows
        if args.limit:
            chosen = chosen[: args.limit]
        recording = run_live(chosen, args.model, args.effort, args.name, args.resume)
    else:
        recording = args.recording
    summary = score_recording(recording, rows, prices)
    _write_json(RESULTS / f"{recording.stem}.json", summary)
    brief = {k: v for k, v in summary.items() if k not in ("rows_detail", "disagreements")}
    print(json.dumps(brief, indent=2))
    failures = gate_failures(summary)
    if failures:
        print("Quality gates not met: " + "; ".join(failures))
        return 1 if args.command == "replay" and args.gate else 0
    print("Quality gates met.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
