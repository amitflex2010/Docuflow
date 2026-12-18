"""Ask for, and read, the AI explanation of the current evaluation."""
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.api.deps import TenantContext
from app.core import queue
from app.models.tables import EvaluationExplanation
from app.processing import explain
from app.services import comparison, evaluations, rfqs

PER_EVALUATION = 5
# A message can be lost; asking again after this sends it again.
RESEND_AFTER = timedelta(minutes=2)


def _current(context: TenantContext, rfq_id: uuid.UUID) -> tuple[dict, dict, str]:
    fields, aliases = explain.payload(comparison.view(context, rfq_id))
    digest = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    return fields, aliases, digest


def _rows(context: TenantContext, evaluation_id: uuid.UUID) -> list[EvaluationExplanation]:
    query = select(EvaluationExplanation).where(
        EvaluationExplanation.tenant_id == context.tenant_id, EvaluationExplanation.evaluation_id == evaluation_id
    )
    return list(context.db.scalars(query.order_by(EvaluationExplanation.created_at.desc())))


def _lost(row: EvaluationExplanation) -> bool:
    """A message that never arrived, or a worker that died holding the row."""
    now = datetime.now(timezone.utc)
    if row.status == "queued":
        return row.updated_at < now - RESEND_AFTER
    return row.status == "processing" and row.locked_until is not None and row.locked_until < now


def request(context: TenantContext, rfq_id: uuid.UUID) -> None:
    """Queue one, unless the same comparison has already been explained or is waiting."""
    rfqs.find(context, rfq_id, lock=True)  # two clicks at once make one paid call
    evaluation = evaluations.active(context, rfq_id)
    if evaluation is None:
        raise rfqs.WrongState
    fields, aliases, digest = _current(context, rfq_id)
    rows = _rows(context, evaluation.id)
    found = next((r for r in rows if r.payload_hash == digest and r.status != "failed"), None)
    if found is None:
        if len(rows) >= PER_EVALUATION:
            raise rfqs.Invalid(f"An evaluation can be explained {PER_EVALUATION} times. Reopen it to start again.")
        found = EvaluationExplanation(
            id=uuid.uuid4(), tenant_id=context.tenant_id, evaluation_id=evaluation.id, payload=fields, aliases=aliases,
            payload_hash=digest, created_by=context.user_id,
        )
        context.db.add(found)
        rfqs._audit(context, "rfq.explanation_requested", rfqs.find(context, rfq_id))
    elif not _lost(found):
        context.db.commit()
        return
    row_id = found.id
    context.db.commit()
    queue.enqueue_explanation(context.tenant_id, row_id)


def read(context: TenantContext, rfq_id: uuid.UUID) -> dict | None:
    rfqs.find(context, rfq_id)
    evaluation = evaluations.active(context, rfq_id)
    rows = _rows(context, evaluation.id) if evaluation else []
    if not rows:
        return None
    row = rows[0]
    compared = comparison.view(context, rfq_id)
    names = {str(q["supplier_id"]): q["supplier_name"] for q in compared["quotes"]}
    named = {alias: names.get(supplier, alias) for alias, supplier in row.aliases.items()}

    def plain(text: str) -> str:
        return explain.ALIAS.sub(lambda m: named.get(m.group(0), m.group(0)), text)

    def label(key: str) -> str:
        who, _, rest = key.partition(".")
        rest = re.sub(r"line(\d+)", r"line \1", rest if who in named else key).replace(".", " ").replace("_", " ")
        return f"{named[who]}: {rest}" if who in named else rest

    return {
        "status": row.status,
        "error": row.error,
        "dropped": row.dropped,
        "created_at": row.created_at,
        "stale": _current(context, rfq_id)[2] != row.payload_hash,
        "statements": [
            {"text": plain(s["text"]), "cites": [{"field": label(k), "value": row.payload[k]} for k in s["cites"]]}
            for s in row.statements
        ],
    }
