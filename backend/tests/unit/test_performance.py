"""Performance targets (arch 11; implementation plan Phase 2).

- Import + match of 5,000 rows per side in under 10 seconds (through the API).
- 50,000 rows per side: the engine itself must leave room in the 2-minute background budget.
"""

import json
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from app.common.gstin import build_gstin
from app.matching.classifier import classify
from app.matching.engine import MatchConfig, match
from app.matching.normaliser import normalise_invoice_no
from app.matching.records import MatchRecord
from tests.conftest import BUYER

SUPPLIERS = [build_gstin("27", f"ZZZCA{n:04d}A") for n in range(1, 51)]


def _amount(i: int) -> int:
    return 1000 + (i % 97) * 10


def _row_specs(count: int) -> list[tuple[str, str, int]]:
    """(gstin, number, taxable); every 10th invoice is formatted differently on the portal."""
    return [(SUPPLIERS[i % 50], f"INV-{i:05d}", _amount(i)) for i in range(count)]


def test_5000_rows_import_and_match_under_10_seconds(
    client: TestClient, new_run: Callable[..., dict[str, Any]], upload: Callable[..., Any]
) -> None:
    specs = _row_specs(5_000)
    lines = ["Supplier GSTIN,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST"]
    lines += [f"{g},{n},04-11-2026,{t},0,{t * 0.09:.2f},{t * 0.09:.2f}" for g, n, t in specs]
    books = ("\n".join(lines) + "\n").encode()
    groups: dict[str, list[dict[str, Any]]] = {}
    for i, (g, n, t) in enumerate(specs):
        number = n.replace("INV-", "INV/") + "/26-27" if i % 10 == 0 else n
        groups.setdefault(g, []).append(
            {"inum": number, "dt": "04-11-2026",
             "items": [{"txval": t, "cgst": round(t * 0.09, 2), "sgst": round(t * 0.09, 2)}]}
        )  # fmt: skip
    b2b = [{"ctin": g, "inv": docs} for g, docs in groups.items()]
    portal = json.dumps({"data": {"gstin": BUYER, "rtnprd": "112026", "docdata": {"b2b": b2b}}})

    run = new_run()
    started = time.perf_counter()
    assert upload(run["id"], "books.csv", books).status_code == 201
    assert upload(run["id"], "gstr2b.json", portal.encode(), kind="GSTR2B").status_code == 201
    response = client.post(f"/api/runs/{run['id']}/match")
    elapsed = time.perf_counter() - started

    assert response.status_code == 200, response.text
    stats = response.json()["stats"]
    assert stats["by_type"] == {"INVOICE_NO_FORMAT": 500, "MATCHED": 4_500}
    assert elapsed < 10, f"import + match took {elapsed:.1f}s"


def test_engine_50000_rows_well_within_background_budget() -> None:
    def record(i: int, side: str, gstin: str, number: str, taxable: int) -> MatchRecord:
        half = Decimal(taxable) * Decimal("0.09")
        return MatchRecord(
            id=i, side=side, gstin=gstin, name=None, raw=number,
            norm=normalise_invoice_no(number), date=date(2026, 11, 4), doc="INVOICE",
            taxable=Decimal(taxable), igst=Decimal(0), cgst=half, sgst=half, cess=Decimal(0),
        )  # fmt: skip

    specs = _row_specs(50_000)
    books = [record(i, "BOOKS", g, n, t) for i, (g, n, t) in enumerate(specs)]
    portal = [record(100_000 + i, "PORTAL", g, n, t) for i, (g, n, t) in enumerate(specs[:49_000])]
    cfg = MatchConfig()

    started = time.perf_counter()
    outcome = match(books, portal, cfg)
    results = [classify(g, cfg) for g in outcome.groups]
    elapsed = time.perf_counter() - started

    assert len(results) == 50_000
    assert sum(1 for r in results if r.type == "MISSING_ON_PORTAL") == 1_000
    assert elapsed < 30, f"engine took {elapsed:.1f}s"
