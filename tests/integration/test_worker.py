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
    assert {"process_document", "sweep_stale_jobs"} <= set(celery_app.tasks)
    assert [e["task"] for e in conf.beat_schedule.values()] == ["sweep_stale_jobs"]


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
