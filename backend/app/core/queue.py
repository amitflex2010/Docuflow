import logging
import uuid

from celery import Celery

from app.core.config import settings

logger = logging.getLogger("docuflow.queue")

# A job is killed after this long; its lock outlives that by a minute, so a dead worker costs about 11 minutes.
TASK_TIME_LIMIT = 600

celery_app = Celery("docuflow", broker=settings.redis_url)
celery_app.conf.broker_transport_options = {"socket_connect_timeout": 2, "socket_timeout": 5}


def enqueue_quote_extraction(tenant_id: uuid.UUID, extraction_id: uuid.UUID, countdown: int = 0) -> None:
    """Never raises: a reading left in the database is picked up again by the sweeper."""
    try:
        celery_app.send_task(
            "extract_quote", args=[str(tenant_id), str(extraction_id)], countdown=countdown, retry=False, ignore_result=True
        )
    except Exception:
        logger.exception("could not queue quote reading", extra={"fields": {"extraction_id": str(extraction_id)}})


def enqueue(tenant_id: uuid.UUID, job_id: uuid.UUID, countdown: int = 0) -> None:
    """Never raises: a job left in the database is picked up again by the sweeper."""
    try:
        celery_app.send_task(
            "process_document", args=[str(tenant_id), str(job_id)], countdown=countdown, retry=False, ignore_result=True
        )
    except Exception:
        logger.exception("could not queue job", extra={"fields": {"job_id": str(job_id)}})


def enqueue_explanation(tenant_id: uuid.UUID, explanation_id: uuid.UUID, countdown: int = 0) -> None:
    """Never raises: asking again re-sends one that is still waiting."""
    try:
        celery_app.send_task(
            "explain_evaluation", args=[str(tenant_id), str(explanation_id)], countdown=countdown, retry=False, ignore_result=True
        )
    except Exception:
        logger.exception("could not queue explanation", extra={"fields": {"explanation_id": str(explanation_id)}})


def enqueue_match(tenant_id: uuid.UUID, order_id: uuid.UUID) -> None:
    """Never raises: "Match again" on an invoice does the same thing."""
    try:
        celery_app.send_task("match_order", args=[str(tenant_id), str(order_id)], retry=False, ignore_result=True)
    except Exception:
        logger.exception("could not queue matching", extra={"fields": {"order_id": str(order_id)}})


def enqueue_match_explanation(tenant_id: uuid.UUID, explanation_id: uuid.UUID, countdown: int = 0) -> None:
    """Never raises: asking again re-sends one that is still waiting."""
    try:
        celery_app.send_task(
            "explain_match", args=[str(tenant_id), str(explanation_id)], countdown=countdown, retry=False, ignore_result=True
        )
    except Exception:
        logger.exception("could not queue explanation", extra={"fields": {"explanation_id": str(explanation_id)}})
