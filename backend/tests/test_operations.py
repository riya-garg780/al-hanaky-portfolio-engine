"""Schedules, retention, presentations from templates, admin settings."""
import datetime as dt
import io

from pptx import Presentation

from app.models import AuditLog, ReportingPackage, ReportingSchedule, UploadedReport
from app.services.scheduling import next_run_after, period_bounds, purge_expired, run_due_schedules
from app.storage import get_storage


def test_period_bounds():
    assert period_bounds("quarterly", dt.date(2026, 10, 10)) == (dt.date(2026, 7, 1), dt.date(2026, 9, 30))
    assert period_bounds("monthly", dt.date(2026, 3, 5)) == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))
    assert period_bounds("annual", dt.date(2027, 1, 15)) == (dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    assert next_run_after("quarterly", dt.date(2026, 9, 30), 10) == dt.date(2027, 1, 10)


def test_schedule_creates_draft_package_once(db):
    from app.models import Client
    c = db.query(Client).filter_by(code="SYN-ALPHA").one()
    s = ReportingSchedule(client_id=c.id, name="SYNTHETIC quarterly", frequency="quarterly", day_offset=10, next_run_date=dt.date(2026, 10, 10))
    db.add(s)
    db.commit()
    out = run_due_schedules(db, today=dt.date(2026, 10, 11))
    assert len(out["packages_created"]) == 1
    pkg = db.get(ReportingPackage, out["packages_created"][0])
    assert pkg.status == "draft" and pkg.period.end_date == dt.date(2026, 9, 30)
    db.refresh(s)
    assert s.next_run_date == dt.date(2027, 1, 10)
    assert run_due_schedules(db, today=dt.date(2026, 10, 12))["packages_created"] == []


def test_retention_purges_documents_but_keeps_records(db):
    st = get_storage()
    key = st.put(b"SYNTHETIC old document", "reports/test", "old.csv")
    from app.models import Client
    c = db.query(Client).filter_by(code="SYN-ALPHA").one()
    r = UploadedReport(client_id=c.id, filename="SYNTHETIC_old.csv", file_type="csv", sha256="0" * 64, size_bytes=10, storage_key=key,
                       created_at=dt.datetime(2015, 1, 1, tzinfo=dt.timezone.utc))
    db.add(r)
    db.commit()
    out = purge_expired(db, today=dt.date(2026, 12, 15))
    assert out["documents_purged"] >= 1
    db.refresh(r)
    assert r.storage_key == "" and db.get(UploadedReport, r.id) is not None
    assert db.query(AuditLog).filter_by(action="retention.document_purged", entity_id=str(r.id)).count() == 1


def test_ai_settings_admin_only_and_validated(api, H):
    assert api.put("/api/admin/settings", headers=H["reviewer"], json={"ai.enabled": True}).status_code == 403
    r = api.put("/api/admin/settings", headers=H["admin"], json={"not.a.setting": 1})
    assert r.status_code in (400, 422)
    s = api.get("/api/admin/settings", headers=H["admin"]).json()
    assert s["settings"]["ai.enabled"] is False if "settings" in s else s.get("ai.enabled") in (False, None)


def test_monitoring_and_jobs(api, H):
    m = api.get("/api/admin/monitoring", headers=H["admin"])
    assert m.status_code == 200
    j = api.get("/api/admin/jobs", headers=H["admin"]).json()
    items = j["items"] if isinstance(j, dict) else j
    assert any(x["kind"] == "process_report" and x["status"] == "succeeded" for x in items)
