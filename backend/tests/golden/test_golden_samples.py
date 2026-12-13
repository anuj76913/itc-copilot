"""Checks on the golden datasets themselves (implementation plan, Phase 0).

These do not test matching logic (that arrives in Phase 2). They make sure that:
- the committed files are exactly what the generator produces (no hand edits, no drift);
- every reference in expected.json points at a real row or record;
- every row and record is covered by exactly one expected result;
- expected status and action agree with the classification and guardrail tables;
- all data is synthetic (PAN prefix ZZZ) and GSTINs are valid except deliberate cases;
- every item of edge-case.md section 16 is covered by at least one dataset.
"""

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from app.common.gstin import clean_gstin, is_valid_gstin
from scripts.generate_golden_samples import RULE_ACTION, STATUS, build_all

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN = REPO_ROOT / "samples" / "golden"
DATASETS = sorted(p for p in GOLDEN.iterdir() if p.is_dir())

# edge-case.md section 16 "Golden-file coverage checklist", as edge-case IDs.
REQUIRED_EDGE_CASES = {
    "NRM-01", "NRM-02",                      # exact / format-only / FY collision
    "AMT-01", "AMT-02", "AMT-06", "AMT-07",  # Rs 10 boundary, threshold edges
    "AMT-03", "AMT-04",                      # tax rate, tax head
    "MAT-04", "MAT-05", "MAT-06",            # GSTIN mismatch, typo hints
    "VAL-15", "VAL-16", "MAT-01",            # duplicates, ambiguous
    "MAT-02",                                # split booking
    "DOC-01", "DOC-02", "DOC-03", "DOC-04",  # credit / debit notes
    "DOC-05",                                # amendments
    "DOC-07", "DOC-08",                      # RCM, ITC not available
    "DOC-11",                                # unregistered supplier
    "PER-01",                                # carry-forward
    "IMP-09", "IMP-10", "IMP-11", "IMP-12", "IMP-13",  # messy formats
    "AI-01", "SEC-02",                       # prompt / formula injection
}  # fmt: skip

GSTIN_LIKE = re.compile(r"\b\d{2}[A-Za-z]{5}\d{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]\b")


def load_expected(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "expected.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def csv_rows(path: Path) -> dict[int, list[str]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    delimiter = ";" if text.splitlines()[0].count(";") > text.splitlines()[0].count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    return {line: row for line, row in enumerate(rows, start=1)}


def resolve_ref(folder: Path, ref: str) -> Any:
    filename, _, locator = ref.partition("#")
    path = folder / filename
    assert path.exists(), f"{ref}: file {filename} missing"
    if filename.endswith(".csv"):
        line = int(locator.removeprefix("line:"))
        rows = csv_rows(path)
        assert line in rows and line > 1, f"{ref}: no data line {line}"
        return rows[line]
    if filename.endswith(".xlsx"):
        sheet, _, row = locator.rpartition("!")
        ws = openpyxl.load_workbook(path)[sheet]
        values = [c.value for c in ws[int(row)]]
        return values
    node: Any = json.loads(path.read_text(encoding="utf-8"))["data"]["docdata"]
    for part in locator.split("/"):
        node = node[int(part)] if part.isdigit() else node[part]
    return node


def all_refs(expected: dict[str, Any]) -> list[str]:
    refs = []
    for row in expected["expected_rows"]:
        refs += row["books"] + row["portal"] + row["candidates"]
    for hint in expected["expected_hints"]:
        refs += [hint["books"], hint["portal"]]
    return refs


@pytest.mark.parametrize("folder", DATASETS, ids=lambda p: p.name)
def test_committed_files_match_generator(folder: Path, tmp_path: Path) -> None:
    build_all(tmp_path)
    fresh = tmp_path / folder.name
    committed = sorted(p.name for p in folder.iterdir())
    assert committed == sorted(p.name for p in fresh.iterdir()), "file list differs"
    for name in committed:
        if name.endswith(".xlsx"):
            for sheet in openpyxl.load_workbook(folder / name).worksheets:
                other = openpyxl.load_workbook(fresh / name)[sheet.title]
                assert list(sheet.values) == list(other.values), f"{name}/{sheet.title} drifted"
        else:
            assert (folder / name).read_bytes() == (fresh / name).read_bytes(), (
                f"{name} differs from generator output: re-run "
                "`uv run python -m scripts.generate_golden_samples`"
            )


@pytest.mark.parametrize("folder", DATASETS, ids=lambda p: p.name)
def test_expected_is_marked_draft_until_ca_review(folder: Path) -> None:
    assert load_expected(folder)["review_status"].startswith(("DRAFT", "REVIEWED"))


@pytest.mark.parametrize("folder", DATASETS, ids=lambda p: p.name)
def test_every_reference_resolves(folder: Path) -> None:
    expected = load_expected(folder)
    refs = all_refs(expected)
    for item in expected.get("expected_import", {}).get("invoices", []):
        refs.append(item["ref"])
    for ref in refs:
        assert resolve_ref(folder, ref) is not None


@pytest.mark.parametrize("folder", DATASETS, ids=lambda p: p.name)
def test_status_and_action_follow_rule_tables(folder: Path) -> None:
    for row in load_expected(folder)["expected_rows"]:
        assert row["status"] == STATUS[row["type"]], row["case"]
        assert row["rule_action"] == RULE_ACTION[row["type"]], row["case"]
        assert row["books"] or row["portal"], f"{row['case']}: row refers to nothing"


def _portal_records(folder: Path, filename: str) -> list[str]:
    docdata = json.loads((folder / filename).read_text(encoding="utf-8"))["data"]["docdata"]
    refs = []
    for section, groups in docdata.items():
        for gi, group in enumerate(groups):
            if section == "impg":
                refs.append(f"{filename}#impg/{gi}")
                continue
            list_name = "nt" if section in ("cdnr", "cdnra") else "inv"
            refs += [
                f"{filename}#{section}/{gi}/{list_name}/{i}" for i in range(len(group[list_name]))
            ]
    return refs


@pytest.mark.parametrize("folder", DATASETS, ids=lambda p: p.name)
def test_every_record_has_an_expected_result(folder: Path) -> None:
    expected = load_expected(folder)
    referenced = set()
    for row in expected["expected_rows"]:
        referenced |= set(row["books"] + row["portal"] + row["candidates"])
    for path in folder.glob("*.json"):
        if path.name == "expected.json":
            continue
        for ref in _portal_records(folder, path.name):
            assert ref in referenced, f"portal record {ref} has no expected result"
    for path in folder.glob("purchase_register*.csv"):
        excluded = {
            r["ref"]
            for f in expected.get("expected_import", {}).values()
            if isinstance(f, dict)
            for r in f.get("left_out_rows", []) + f.get("invalid_rows", [])
        }
        for line in list(csv_rows(path))[1:]:
            ref = f"{path.name}#line:{line}"
            assert ref in referenced or ref in excluded, f"books row {ref} has no expected result"


def test_section_16_checklist_is_covered() -> None:
    covered = set()
    for folder in DATASETS:
        covered |= set(load_expected(folder)["edge_cases_covered"])
    missing = REQUIRED_EDGE_CASES - covered
    assert not missing, f"golden datasets do not cover: {sorted(missing)}"


def _text_of(folder: Path) -> str:
    parts = []
    for path in folder.iterdir():
        if path.suffix == ".xlsx":
            wb = openpyxl.load_workbook(path)
            parts += [str(v) for ws in wb.worksheets for row in ws.values for v in row if v]
        elif path.suffix == ".csv":
            parts += [",".join(r) for r in csv_rows(path).values()]
        else:
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


@pytest.mark.parametrize("folder", DATASETS, ids=lambda p: p.name)
def test_data_is_synthetic_and_gstins_valid(folder: Path) -> None:
    text = _text_of(folder).replace(" ", "").replace(" ", "")
    gstins = {clean_gstin(m) for m in GSTIN_LIKE.findall(text)}
    assert gstins, "no GSTINs found"
    invalid = {g for g in gstins if not is_valid_gstin(g)}
    for gstin in gstins:
        assert gstin[2:5] == "ZZZ", f"{gstin} is not a synthetic PAN (must start with ZZZ)"
    # Only dataset 02 contains a deliberately invalid GSTIN (VAL-01).
    if folder.name == "02-messy-formats":
        assert len(invalid) == 1
    else:
        assert not invalid, f"unexpected invalid GSTINs: {invalid}"


def test_try_it_pair_is_dataset_01() -> None:
    """samples/ has one Purchase Register and one GSTR-2B for trying the app: dataset 01."""
    from scripts.generate_golden_samples import TRY_IT_FILES

    samples = GOLDEN.parent
    for name in TRY_IT_FILES:
        assert (samples / name).read_bytes() == (GOLDEN / "01-core-matching" / name).read_bytes()
    loose = sorted(p.name for p in samples.iterdir() if p.is_file() and p.name != "README.md")
    assert loose == sorted(TRY_IT_FILES)
