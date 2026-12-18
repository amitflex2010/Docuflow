"""Celery worker: celery -A app.worker.celery_app worker -B"""
import uuid
from types import SimpleNamespace

from sqlalchemy import text

from app.core import queue
from app.core.config import settings
from app.core.db import SessionLocal, set_context
from app.core.logging import configure_logging
from app.core.queue import celery_app
from app.processing.extractor import OpenAIExtractor
from app.processing import explain, match_explain, quote_pipeline
from app.processing.pipeline import process_job
from app.services import matching, po_mail, rfq_mail, rfqs
from app.services.storage import get_storage

configure_logging()

celery_app.conf.update(
    # A job is acknowledged only when finished, so a dead worker's job is redelivered.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=540,
    task_time_limit=queue.TASK_TIME_LIMIT,
    beat_schedule={
        "sweep-stale-jobs": {"task": "sweep_stale_jobs", "schedule": 300.0},
        "sweep-stale-quote-extractions": {"task": "sweep_stale_quote_extractions", "schedule": 300.0},
        "send-rfq-reminders": {"task": "send_rfq_reminders", "schedule": 3600.0},
        "close-expired-rfqs": {"task": "close_expired_rfqs", "schedule": 300.0},
        "send-order-reminders": {"task": "send_order_reminders", "schedule": 3600.0},
        "send-delivery-alerts": {"task": "send_delivery_alerts", "schedule": 3600.0},
    },
)


@celery_app.task(name="match_order", ignore_result=True)
def match_order(tenant_id: str, order_id: str) -> None:
    """The supplier's side cannot match: its database role sees no invoices."""
    with SessionLocal() as db:
        set_context(db, tenant_id=uuid.UUID(tenant_id))
        matching.lock_and_rematch(SimpleNamespace(db=db, tenant_id=uuid.UUID(tenant_id)), uuid.UUID(order_id))
        db.commit()


@celery_app.task(name="explain_match", ignore_result=True)
def explain_match(tenant_id: str, explanation_id: str) -> None:
    match_explain.run(
        uuid.UUID(tenant_id),
        uuid.UUID(explanation_id),
        extractor=OpenAIExtractor(settings.openai_api_key, settings.openai_model),
        enqueue=queue.enqueue_match_explanation,
    )


@celery_app.task(name="process_document", ignore_result=True)
def process_document(tenant_id: str, job_id: str) -> None:
    process_job(
        uuid.UUID(tenant_id),
        uuid.UUID(job_id),
        storage=get_storage(),
        extractor=OpenAIExtractor(settings.openai_api_key, settings.openai_model),
        enqueue=queue.enqueue,
    )


@celery_app.task(name="explain_evaluation", ignore_result=True)
def explain_evaluation(tenant_id: str, explanation_id: str) -> None:
    explain.run(
        uuid.UUID(tenant_id),
        uuid.UUID(explanation_id),
        extractor=OpenAIExtractor(settings.openai_api_key, settings.openai_model),
        enqueue=queue.enqueue_explanation,
    )


@celery_app.task(name="extract_quote", ignore_result=True)
def extract_quote(tenant_id: str, extraction_id: str) -> None:
    quote_pipeline.run(
        uuid.UUID(tenant_id),
        uuid.UUID(extraction_id),
        storage=get_storage(),
        extractor=OpenAIExtractor(settings.openai_api_key, settings.openai_model),
        enqueue=queue.enqueue_quote_extraction,
    )


@celery_app.task(name="sweep_stale_quote_extractions", ignore_result=True)
def sweep_stale_quote_extractions() -> int:
    """Re-queue quote readings whose message was lost or whose worker died."""
    with SessionLocal() as db:
        stale = db.execute(text("select tenant_id, extraction_id from stale_quote_extractions()")).all()
    for tenant_id, extraction_id in stale:
        queue.enqueue_quote_extraction(tenant_id, extraction_id)
    return len(stale)


@celery_app.task(name="sweep_stale_jobs", ignore_result=True)
def sweep_stale_jobs() -> int:
    """Re-queue jobs whose message was lost or whose worker died."""
    with SessionLocal() as db:
        stale = db.execute(text("select tenant_id, job_id from stale_jobs()")).all()
    for tenant_id, job_id in stale:
        queue.enqueue(tenant_id, job_id)
    return len(stale)


@celery_app.task(name="send_rfq_reminders", ignore_result=True)
def send_rfq_reminders() -> int:
    return rfq_mail.send_reminders()


@celery_app.task(name="close_expired_rfqs", ignore_result=True)
def close_expired_rfqs() -> int:
    return rfqs.close_expired()


@celery_app.task(name="send_order_reminders", ignore_result=True)
def send_order_reminders() -> int:
    return po_mail.send_reminders()


@celery_app.task(name="send_delivery_alerts", ignore_result=True)
def send_delivery_alerts() -> int:
    return po_mail.send_delivery_alerts()
