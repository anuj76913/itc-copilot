"""Automatic import (Phase 8; arch 15): files sent by the pickup agent with an import token.

The agent runs next to Tally / SAP (or watches an export folder) and posts each export. The
server puts it in the right month:
- GSTR-2B JSON carries its own buyer GSTIN and period; a Purchase Register needs both from the
  agent (it knows which month it exported).
- The month's latest version is used, or created. A locked month is refused (409).
- A month holds one Purchase Register and one GSTR-2B: the same file again -> UNCHANGED; a
  changed export replaces the current file of that kind, keeping decisions on unchanged
  invoices.
- A Purchase Register whose columns are not recognised waits for a person to map them once
  (NEEDS_MAPPING); saving the mapping as a template makes the next export automatic.
"""

import json
import secrets
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.common.gstin import clean_gstin, is_valid_gstin
from app.models import ImportToken, Organisation, ReconRun, SourceFile, User
from app.services import audit
from app.services.imports import ImportService
from app.settings import Settings

TOKEN_PREFIX = "itc_"  # noqa: S105 - a public marker, not a secret


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def find_token(session: Session, token: str) -> ImportToken | None:
    if not token.startswith(TOKEN_PREFIX) or len(token) > 200:
        return None
    found = session.scalars(
        select(ImportToken).where(ImportToken.token_hash == token_hash(token))
    ).first()
    return found if found is not None and found.revoked_at is None else None


def _gstr2b_header(data: bytes) -> tuple[str, str] | None:
    """(buyer GSTIN, YYYY-MM) from a GSTR-2B JSON, or None when it cannot be read."""
    try:
        root = json.loads(data.decode("utf-8-sig")).get("data", {})
        period = str(root.get("rtnprd", ""))
        gstin = clean_gstin(str(root.get("gstin", "")))
    except (ValueError, AttributeError, UnicodeDecodeError):
        return None
    if len(period) != 6 or not period.isdigit():
        return None
    return gstin, f"{period[2:]}-{period[:2]}"


class AutoImportService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        org: Organisation,
        user: User,
        token: ImportToken,
    ) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user
        self.token = token
        self.imports = ImportService(session, settings, org, user)

    def _run_for(self, buyer_gstin: str, period: str) -> tuple[ReconRun, bool]:
        latest = self.session.scalars(
            select(ReconRun)
            .where(
                ReconRun.org_id == self.org.id,
                ReconRun.buyer_gstin == buyer_gstin,
                ReconRun.return_period == period,
            )
            .order_by(ReconRun.version.desc())
        ).first()
        if latest is not None:
            if latest.status == "LOCKED":
                raise ApiError(
                    409,
                    "PERIOD_LOCKED",
                    f"{period} is locked. An admin must unlock it before new files are taken.",
                    {"run_id": latest.id},
                )
            return latest, False
        return self.imports.create_run(period, buyer_gstin), True

    def import_file(
        self,
        filename: str,
        data: bytes,
        kind: str | None,
        buyer_gstin: str | None,
        period: str | None,
    ) -> dict[str, Any]:
        is_json = Path(filename).suffix.lower() == ".json"
        kind = kind or ("GSTR2B" if is_json else "PURCHASE_REGISTER")
        if kind == "GSTR2B":
            header = _gstr2b_header(data)
            if header is None:
                raise ApiError(422, "PORTAL_INVALID", "The GSTR-2B file could not be read.")
            buyer_gstin = buyer_gstin or header[0]
            period = period or header[1]
        if not buyer_gstin or not period:
            raise ApiError(
                422,
                "MONTH_REQUIRED",
                "Say which GSTIN and month this Purchase Register is for (buyer_gstin, period).",
            )
        gstin = clean_gstin(buyer_gstin)
        if not is_valid_gstin(gstin):
            raise ApiError(422, "GSTIN_INVALID", "The buyer GSTIN is not valid.")
        run, created = self._run_for(gstin, period.strip())

        digest = sha256(data).hexdigest()
        existing = [
            f
            for f in self.session.scalars(
                select(SourceFile).where(
                    SourceFile.run_id == run.id,
                    SourceFile.kind == kind,
                    SourceFile.replaced_by_id.is_(None),
                )
            )
        ]
        same = next((f for f in existing if f.sha256 == digest), None)
        if same is not None:
            result, source_file = "UNCHANGED", same
        else:
            # One file of each kind per month: a new export replaces the current one.
            source_file = self.imports.upload(run, kind, filename, data)
            result = "REPLACED" if existing else "ADDED"

        self.token.last_used_at = datetime.now(UTC)
        audit.record(
            self.session,
            "AUTO_IMPORT",
            org_id=self.org.id,
            actor=self.user,
            run=run,
            token_id=self.token.id,
            token_name=self.token.name,
            kind=kind,
            result=result,
            file_id=source_file.id,
            run_created=created or None,
        )
        self.session.commit()
        return {
            "run_id": run.id,
            "buyer_gstin": run.buyer_gstin,
            "period": run.return_period,
            "version": run.version,
            "run_created": created,
            "kind": kind,
            "file_id": source_file.id,
            "result": result,
            "needs_mapping": source_file.status == "NEEDS_MAPPING",
            "invoices": (source_file.import_report or {}).get("counts", {}).get("invoices"),
            "invalid_rows": (source_file.import_report or {}).get("counts", {}).get("invalid"),
        }

    # --- Token management (admins) -----------------------------------------------------

    @staticmethod
    def create_token(
        session: Session, org: Organisation, user: User, name: str
    ) -> tuple[ImportToken, str]:
        secret = new_token()
        token = ImportToken(
            org_id=org.id,
            name=name.strip()[:100],
            prefix=secret[:12],
            token_hash=token_hash(secret),
            created_by=user.id,
        )
        session.add(token)
        session.flush()
        audit.record(
            session,
            "IMPORT_TOKEN_CREATED",
            org_id=org.id,
            actor=user,
            token_id=token.id,
            token_name=token.name,
        )
        session.commit()
        return token, secret
