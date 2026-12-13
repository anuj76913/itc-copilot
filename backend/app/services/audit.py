"""Audit log (arch 6.10; Phase 6). Append-only: this module only ever inserts.

Payloads carry IDs, counts, codes, versions and decision actions; never raw invoice rows,
supplier names, notes' surroundings or AI prompts (SEC-05). A decision's note is the user's
own text and is kept, because the audit must show why a suggestion was overridden.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, ReconRun, User

EVENT_TYPES = frozenset(
    {
        "RUN_CREATED",
        "RUN_VERSION_CREATED",
        "FILE_UPLOADED",
        "FILE_REPLACED",
        "MAPPING_CHANGED",
        "RUN_MATCHED",
        "WARNING_SHOWN",
        "WARNING_ACKNOWLEDGED",
        "HINT_CONFIRMED",
        "HINT_DISMISSED",
        "MANUAL_PAIR",
        "UNPAIR",
        "AI_SUGGESTION",
        "GUARDRAIL_OVERRIDE",
        "DECISION",
        "DECISIONS_REUSED",
        "UNDO",
        "FACTS_CHANGED",
        "MESSAGE_DRAFTED",
        "MESSAGE_UPDATED",
        "MESSAGE_CLOSED",
        "RUN_LOCKED",
        "RUN_UNLOCKED",
        "SUPPLIER_UPDATED",
        "ORGANISATION_UPDATED",
        "AUTO_IMPORT",
        "IMPORT_TOKEN_CREATED",
        "IMPORT_TOKEN_REVOKED",
        "EXPORTED",
        "SIGNED_IN",
        "SIGN_IN_FAILED",
        "SIGNED_OUT",
    }
)


def record(
    session: Session,
    event_type: str,
    *,
    org_id: int,
    actor: User | None,
    run: ReconRun | None = None,
    run_id: int | None = None,
    identity_key: str | None = None,
    **payload: Any,
) -> AuditEvent:
    """Add one audit event to the session; the caller's commit stores it with the change it
    describes, so the change and its audit entry succeed or fail together."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown audit event {event_type}")
    event = AuditEvent(
        org_id=org_id,
        run_id=run.id if run else run_id,
        actor_id=actor.id if actor else None,
        event_type=event_type,
        identity_key=identity_key or None,
        payload={k: v for k, v in payload.items() if v is not None},
    )
    session.add(event)
    return event


def events(
    session: Session,
    org_id: int,
    run_id: int | None = None,
    identity_key: str | None = None,
    event_type: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[tuple[AuditEvent, str | None]]:
    """Newest first, with the actor's name."""
    query = (
        select(AuditEvent, User.name)
        .outerjoin(User, User.id == AuditEvent.actor_id)
        .where(AuditEvent.org_id == org_id)
    )
    if run_id is not None:
        query = query.where(AuditEvent.run_id == run_id)
    if identity_key:
        query = query.where(AuditEvent.identity_key == identity_key)
    if event_type:
        query = query.where(AuditEvent.event_type == event_type)
    rows = session.execute(query.order_by(AuditEvent.id.desc()).limit(limit).offset(offset)).all()
    return [(event, name) for event, name in rows]
