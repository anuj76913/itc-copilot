"""Built-in sample data (synthetic) for trying the app: load a sample month in one click, or
download the files and upload them by hand.

Only the files listed here can be served (no paths from the request reach the file system).
Every file is synthetic (PANs start with ZZZ; SEC-07).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.models import ReconRun
from app.services.imports import ImportService
from app.settings import Settings


@dataclass(frozen=True)
class SampleFile:
    name: str  # download name, unique within the set
    kind: str  # PURCHASE_REGISTER | GSTR2B
    path: str  # relative to SAMPLES_DIR
    period: str


@dataclass(frozen=True)
class SampleSet:
    id: str
    title: str
    description: str
    files: tuple[SampleFile, ...]

    @property
    def periods(self) -> list[str]:
        return list(dict.fromkeys(f.period for f in self.files))


_CORE = "golden/01-core-matching"
_TWO = "golden/03-two-month-carry-forward"
SETS: dict[str, SampleSet] = {
    s.id: s
    for s in (
        SampleSet(
            "core",
            "One month, every kind of case",
            "Matched invoices, amount differences, invoices missing on either side, typos, "
            "duplicates, credit notes, reverse charge and more.",
            (
                SampleFile(
                    "purchase_register.csv", "PURCHASE_REGISTER", "purchase_register.csv", "2026-11"
                ),
                SampleFile("gstr2b.json", "GSTR2B", "gstr2b.json", "2026-11"),
            ),
        ),
        SampleSet(
            "tally",
            "Same month from a Tally XML export",
            "The same Purchase Register as Tally exports it (vouchers and ledgers): the app reads "
            "the purchase vouchers and skips the rest.",
            (
                SampleFile(
                    "purchase_register_tally.xml",
                    "PURCHASE_REGISTER",
                    f"{_CORE}/purchase_register_tally.xml",
                    "2026-11",
                ),
                SampleFile("gstr2b.json", "GSTR2B", f"{_CORE}/gstr2b.json", "2026-11"),
            ),
        ),
        SampleSet(
            "two-month",
            "Two months: carry-forward",
            "October and November. Decide and lock October, then open November: invoices the "
            "supplier filed late are found and marked carried forward.",
            (
                SampleFile(
                    "purchase_register_2026-10.csv",
                    "PURCHASE_REGISTER",
                    f"{_TWO}/purchase_register_2026-10.csv",
                    "2026-10",
                ),
                SampleFile(
                    "gstr2b_2026-10.json", "GSTR2B", f"{_TWO}/gstr2b_2026-10.json", "2026-10"
                ),
                SampleFile(
                    "purchase_register_2026-11.csv",
                    "PURCHASE_REGISTER",
                    f"{_TWO}/purchase_register_2026-11.csv",
                    "2026-11",
                ),
                SampleFile(
                    "gstr2b_2026-11.json", "GSTR2B", f"{_TWO}/gstr2b_2026-11.json", "2026-11"
                ),
            ),
        ),
    )
}


class SampleService:
    def __init__(self, settings: Settings) -> None:
        if not settings.samples_enabled:
            raise ApiError(404, "not_found", "Sample data is not available on this server.")
        self.root = Path(settings.samples_dir)

    def get_set(self, set_id: str) -> SampleSet:
        found = SETS.get(set_id)
        if found is None:
            raise ApiError(404, "not_found", "No such sample.")
        return found

    def path_of(self, set_id: str, name: str) -> Path:
        sample = next((f for f in self.get_set(set_id).files if f.name == name), None)
        if sample is None:
            raise ApiError(404, "not_found", "No such sample file.")
        path = self.root / sample.path
        if not path.is_file():
            raise ApiError(404, "not_found", "The sample files are missing on this server.")
        return path

    def buyer_gstin(self, sample: SampleSet) -> str:
        portal = next(f for f in sample.files if f.kind == "GSTR2B")
        data = json.loads(self.path_of(sample.id, portal.name).read_text(encoding="utf-8-sig"))
        return str(data["data"]["gstin"])

    def describe(self) -> list[dict[str, Any]]:
        out = []
        for sample in SETS.values():
            available = all((self.root / f.path).is_file() for f in sample.files)
            if not available:
                continue
            out.append(
                {
                    "id": sample.id,
                    "title": sample.title,
                    "description": sample.description,
                    "periods": sample.periods,
                    "buyer_gstin": self.buyer_gstin(sample),
                    "files": [
                        {
                            "name": f.name,
                            "kind": f.kind,
                            "period": f.period,
                            "size_bytes": (self.root / f.path).stat().st_size,
                            "url": f"/api/samples/{sample.id}/{f.name}",
                        }
                        for f in sample.files
                    ],
                }
            )
        return out

    def load(self, set_id: str, imports: ImportService, session: Session) -> list[ReconRun]:
        """Create each month of the sample (a new version if the month exists) and import its
        files. Returns the runs, earliest month first; the caller runs matching."""
        sample = self.get_set(set_id)
        gstin = self.buyer_gstin(sample)
        runs: list[ReconRun] = []
        for period in sample.periods:
            latest = session.scalars(
                select(ReconRun)
                .where(
                    ReconRun.org_id == imports.org.id,
                    ReconRun.buyer_gstin == gstin,
                    ReconRun.return_period == period,
                )
                .order_by(ReconRun.version.desc())
            ).first()
            if latest is not None and latest.status == "LOCKED":
                raise ApiError(
                    409,
                    "PERIOD_LOCKED",
                    f"You already locked {period} for this sample GSTIN. Unlock it (Admin) to "
                    "load the sample again.",
                )
            run = imports.create_run(period, gstin)
            for file in (f for f in sample.files if f.period == period):
                path = self.path_of(sample.id, file.name)
                imports.upload(run, file.kind, file.name, path.read_bytes())
            runs.append(run)
        return runs
