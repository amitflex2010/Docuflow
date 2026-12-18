import uuid

from sqlalchemy import text

from app.worker import celery_app, sweep_stale_jobs
from app.processing.pipeline import LOCK
from test_compose import SERVICES
from test_documents_schema import seed_document


def test_worker_survives_crashes_without_losing_jobs():
    conf = celery_app.conf
    assert conf.task_acks_late and conf.task_reject_on_worker_lost
    assert conf.worker_prefetch_multiplier == 1
    assert conf.task_time_limit < LOCK.total_seconds()
    # A dead worker's job is re-queued once its lock lapses: no longer than the hard time limit plus a minute.
    assert LOCK.total_seconds() == conf.task_time_limit + 60
    assert {"process_document", "extract_quote", "sweep_stale_jobs", "sweep_stale_quote_extractions", "send_rfq_reminders", "close_expired_rfqs", "send_order_reminders", "send_delivery_alerts"} <= set(celery_app.tasks)
    scheduled = {e["task"]: e["schedule"] for e in conf.beat_schedule.values()}
    assert scheduled == {
        "sweep_stale_jobs": 300.0, "sweep_stale_quote_extractions": 300.0, "send_rfq_reminders": 3600.0, "close_expired_rfqs": 300.0, "send_order_reminders": 3600.0, "send_delivery_alerts": 3600.0,
    }


def test_sweep_requeues_stuck_jobs_only(two_tenants, owner_engine, enqueued):
    tenant, user = two_tenants["a"]
    _, stuck = seed_document(tenant, user)
    seed_document(tenant, user)
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        c.execute(text("update processing_jobs set updated_at = now() - interval '1 hour' where id = :j"), {"j": stuck})
    assert sweep_stale_jobs() == 1
    assert enqueued == [(tenant, stuck)]


def test_secrets_go_only_where_needed():
    worker, api = SERVICES["worker"]["environment"], SERVICES["api"]["environment"]
    assert "OPENAI_API_KEY" in worker
    assert not [name for name in worker if "OWNER" in name]
    assert not [name for name in api if name.startswith("OPENAI")]
