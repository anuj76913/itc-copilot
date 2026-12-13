"""CI eval (arch 8.8): the production model's recorded answers still pass the quality gates
with the current checks. No API calls."""

from pathlib import Path

import pytest

from app.ai.evaluation import gate_failures
from app.settings import Settings
from scripts.run_eval import load_rows, score_recording
from tests.conftest import REPO_ROOT

RECORDINGS = REPO_ROOT / "evals" / "recordings"


def _production_recording() -> Path:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    name = settings.groq_primary_model.split("-")[-1]  # openai/gpt-oss-120b -> 120b
    return RECORDINGS / f"{name}-{settings.groq_reasoning_effort}.jsonl"


def test_production_configuration_passes_the_gates() -> None:
    summary = score_recording(_production_recording(), load_rows(), None)
    assert summary["answered"] >= 19
    assert gate_failures(summary) == []
    assert summary["raw_action_agreement"] == 1.0


@pytest.mark.parametrize("path", sorted(RECORDINGS.glob("*.jsonl")), ids=lambda p: p.stem)
def test_every_recording_still_scores(path: Path) -> None:
    summary = score_recording(path, load_rows(), None)
    assert summary["answered"] == summary["rows"] > 0
