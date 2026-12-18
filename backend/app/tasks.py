"""Background processing. With TASKS_EAGER=true jobs run inline (local dev/tests); otherwise via Celery + Redis."""
from __future__ import annotations

import datetime as dt
import traceback

from celery import Celery
from sqlalchemy import select

from .config import get_settings
from .db import SessionLocal
from .models import ProcessingJob

celery_app = Celery("hanaky", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, timezone="UTC",
                       beat_schedule={"reporting-schedules": {"task": "hanaky.run_schedules", "schedule": 3600.0},
                                      "retention": {"task": "hanaky.retention", "schedule": 86400.0}})


def _now():
    return dt.datetime.now(dt.timezone.utc)


def execute_job(job_id: int) -> None:
    from .services.extraction.engine import process_report

    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        job.status, job.started_at = "running", _now()
        db.commit()
        try:
            if job.kind == "process_report":
                rep = process_report(db, job.payload["report_id"])
                job.result = {"report_status": rep.status, "error": rep.error}
            elif job.kind == "run_schedules":
                from .services.scheduling import run_due_schedules
                job.result = run_due_schedules(db)
            elif job.kind == "retention":
                from .services.scheduling import purge_expired
                job.result = purge_expired(db)
            else:
                raise ValueError(f"Unknown job kind {job.kind}")
            job.status = "succeeded"
        except Exception as exc:  # recorded for operational monitoring
            db.rollback()
            job = db.get(ProcessingJob, job_id)
            job.status, job.error = "failed", f"{exc}\n{traceback.format_exc()[-2000:]}"
            if job.kind == "process_report":
                from .models import UploadedReport
                rep = db.get(UploadedReport, job.payload["report_id"])
                if rep:
                    rep.status, rep.error = "failed", str(exc)
        job.finished_at = _now()
        db.commit()
    finally:
        db.close()


@celery_app.task(name="hanaky.execute_job")
def execute_job_task(job_id: int) -> None:
    execute_job(job_id)


@celery_app.task(name="hanaky.run_schedules")
def run_schedules_task() -> None:
    enqueue(None, "run_schedules", {}, None)


@celery_app.task(name="hanaky.retention")
def retention_task() -> None:
    enqueue(None, "retention", {}, None)


def enqueue(db, kind: str, payload: dict, user_id: int | None, client_id: int | None = None) -> int:
    own = db is None
    db = db or SessionLocal()
    try:
        job = ProcessingJob(kind=kind, payload=payload, created_by=user_id, client_id=client_id)
        db.add(job)
        db.commit()
        jid = job.id
    finally:
        if own:
            db.close()
    if get_settings().tasks_eager:
        execute_job(jid)
    else:
        execute_job_task.delay(jid)
    return jid
