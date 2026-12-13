"""Summary formulas (SUM-01 to SUM-07), templates, live events."""

import asyncio
import json
import threading
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from app.rules.guardrail import RULES
from app.services.events import EventBroker
from app.services.templates import indian_money
from tests.conftest import BUYER
from tests.unit.test_decisions_api import S1, S2

NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


def portal_docs(docs: list[dict[str, Any]]) -> bytes:
    b2b = [{"ctin": S1, "trdnm": "Alpha", "inv": [d for d in docs if d.get("typ") != "C"]}]
    cdnr = [{"ctin": S1, "trdnm": "Alpha", "nt": [d for d in docs if d.get("typ") == "C"]}]
    data = {"gstin": BUYER, "rtnprd": "112026", "docdata": {"b2b": b2b, "cdnr": cdnr}}
    return json.dumps({"data": data}).encode()


def doc(number: str, taxable: float, **extra: Any) -> dict[str, Any]:
    key = "ntnum" if extra.get("typ") == "C" else "inum"
    half = round(taxable * 0.09, 2)
    return {
        key: number,
        "dt": "04-11-2026",
        "items": [{"txval": taxable, "cgst": half, "sgst": half}],
        **extra,
    }


def test_summary_formulas(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    """Hand-computed (draft D2 definitions):

    rows (tax):  INV-1 matched 180 | INV-2 books 360 vs portal 270 (big) | INV-3 books-only 90
                 CN-1 credit note matched -45 | INV-4 portal ITC not available 72
                 B-9 unregistered (grey) | INV-5 duplicate in books (extra copy 18)
    """
    run = new_run()
    header = "Supplier GSTIN,Invoice No,Invoice Date,Doc Type,Taxable Value,IGST,CGST,SGST\n"
    lines = [
        f"{S1},INV-1,04-11-2026,Invoice,1000,0,90,90",
        f"{S1},INV-2,04-11-2026,Invoice,2000,0,180,180",
        f"{S1},INV-3,04-11-2026,Invoice,500,0,45,45",
        f"{S1},CN-1,04-11-2026,Credit Note,250,0,22.5,22.5",
        f"{S1},INV-4,04-11-2026,Invoice,400,0,36,36",
        ",Tea Stall,04-11-2026,Invoice,100,0,0,0".replace(",Tea Stall", ",B-9"),
        f"{S1},INV-5,04-11-2026,Invoice,100,0,9,9",
        f"{S1},INV-5,04-11-2026,Invoice,100,0,9,9",
    ]
    upload(run["id"], "books.csv", (header + "\n".join(lines) + "\n").encode())
    upload(
        run["id"],
        "gstr2b.json",
        portal_docs(
            [
                doc("INV-1", 1000),
                doc("INV-2", 1500),
                doc("CN-1", 250, typ="C"),
                doc("INV-4", 400, itcavl="N", rsn="POS"),
                doc("INV-5", 100),
            ]
        ),
        kind="GSTR2B",
    )
    client.post(f"/api/runs/{run['id']}/match")
    url = f"/api/runs/{run['id']}/summary"
    s = client.get(url).json()
    # Total: 180 + 270 (portal value) + 90 - 45 + 72 + 18 = 585 (grey and duplicate excluded)
    assert s["total_itc"] == "585.00"
    assert s["safe_to_claim"] == "0.00"
    # At risk (undecided amber/red): 270 + 90 + 72 = 432 (duplicate copy not counted twice)
    assert s["at_risk"] == "432.00"
    assert s["needs_action"] == 4  # INV-2, INV-3, INV-4, duplicate
    assert s["not_applicable"] == 1
    assert s["green_to_accept"] == 3  # INV-1, CN-1, INV-5
    assert s["green_to_accept_tax"] == "153.00"  # 180 - 45 + 18

    client.post(f"/api/runs/{run['id']}/decisions/accept-all-green", json={})
    s = client.get(url).json()
    assert s["safe_to_claim"] == "153.00"  # credit note reduces ITC (SUM-02)

    rows = client.get(f"/api/runs/{run['id']}/rows?page_size=50").json()["items"]
    big = next(r for r in rows if r["type"] == "AMOUNT_DIFF_BIG")
    client.post(
        f"/api/runs/{run['id']}/decisions",
        json={"row_ids": [big["id"]], "action": "ACCEPT", "note": "claim portal value",
              "row_versions": {str(big["id"]): big["row_version"]}},
    )  # fmt: skip
    s = client.get(url).json()
    assert s["safe_to_claim"] == "423.00"  # lower of books 360 / portal 270 (SUM-01)
    assert s["at_risk"] == "162.00"  # 90 + 72
    assert s["needs_action"] == 3


def test_summary_of_unmatched_run_is_zero(client: TestClient, new_run: NewRun) -> None:  # SUM-04
    run = new_run()
    s = client.get(f"/api/runs/{run['id']}/summary").json()
    assert s["total_itc"] == "0.00" and s["rows"] == 0 and s["matched"] is False


def test_indian_money() -> None:
    assert indian_money(Decimal("108000")) == "Rs 1,08,000.00"
    assert indian_money(Decimal("123456789.5")) == "Rs 12,34,56,789.50"
    assert indian_money(Decimal("-900")) == "-Rs 900.00"
    assert indian_money(Decimal("999")) == "Rs 999.00"
    assert indian_money(None) == "Rs 0.00"


def test_every_row_type_in_golden_01_has_a_complete_template(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    from tests.conftest import GOLDEN

    folder = GOLDEN / "01-core-matching"
    run = new_run("2026-11", BUYER)
    upload(run["id"], "purchase_register.csv", (folder / "purchase_register.csv").read_bytes())
    upload(run["id"], "gstr2b.json", (folder / "gstr2b.json").read_bytes(), kind="GSTR2B")
    client.post(f"/api/runs/{run['id']}/match")
    rows = client.get(f"/api/runs/{run['id']}/rows?page_size=500").json()["items"]
    assert {r["type"] for r in rows} == set(RULES)  # golden 01 covers every type
    for row in rows:
        suggestion = row["suggestion"]
        assert suggestion and suggestion["explanation"] and suggestion["reason"], row["type"]
        text = (
            suggestion["explanation"]
            + suggestion["reason"]
            + (suggestion["supplier_action_needed"] or "")
        )
        assert "{" not in text and "None" not in text, (row["type"], text)
        assert suggestion["suggested_action"] == row["rule_action"]


def test_broker_delivers_from_other_threads() -> None:
    async def scenario() -> dict[str, Any]:
        broker = EventBroker()
        queue = broker.subscribe(7)
        thread = threading.Thread(
            target=broker.publish, args=(7, {"kind": "decision", "row_ids": [1]})
        )
        thread.start()
        thread.join()
        event = await asyncio.wait_for(queue.get(), timeout=2)
        broker.unsubscribe(7, queue)
        assert broker.subscriber_count(7) == 0
        return event

    assert asyncio.run(scenario()) == {"kind": "decision", "row_ids": [1]}


def test_events_stream_starts_with_ready(client: TestClient, new_run: NewRun) -> None:
    run = new_run()
    with client.stream("GET", f"/api/runs/{run['id']}/events?limit=1") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    assert body.startswith("event: ready")
    assert f'"run_id": {run["id"]}' in body


def test_unknown_supplier_uses_s2_constant() -> None:
    assert S2.startswith("27")
