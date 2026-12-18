"""Approval workflow for reporting packages.

draft -> data_extracted -> mappings_reviewed -> reconciliation_completed -> analyst_approved -> published
Reviewers may reject from any non-draft state (back to draft). Publishing requires a different user from
the analyst approver (four-eyes) and no open critical exceptions.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    AIInsight,
    AnalysisRun,
    Approval,
    ExtractedValue,
    GeneratedReport,
    ReconciliationException,
    ReportingPackage,
    UploadedReport,
    User,
)
from ..security import has_permission
from .commit import materialize_report
from .reconciliation import run_package_reconciliation

STATES = ["draft", "data_extracted", "mappings_reviewed", "reconciliation_completed", "analyst_approved", "published"]
TRANSITION_PERMISSION = {"data_extracted": "extract", "mappings_reviewed": "review_data", "reconciliation_completed": "review_data",
                         "analyst_approved": "analyst_approve", "published": "publish"}


class WorkflowError(Exception):
    pass


def open_critical(db: Session, package_id: int) -> list[ReconciliationException]:
    report_ids = list(db.execute(select(UploadedReport.id).where(UploadedReport.package_id == package_id)).scalars())
    q = select(ReconciliationException).where(ReconciliationException.status == "open",
                                              ReconciliationException.severity == "critical",
                                              (ReconciliationException.package_id == package_id) |
                                              ReconciliationException.report_id.in_(report_ids or [-1]))
    return db.execute(q).scalars().all()


def package_reports(db: Session, pkg: ReportingPackage) -> list[UploadedReport]:
    return db.execute(select(UploadedReport).where(UploadedReport.package_id == pkg.id,
                                                   UploadedReport.status.notin_(["duplicate", "superseded"]))).scalars().all()


def gate(db: Session, pkg: ReportingPackage, target: str, user: User) -> list[str]:
    """Return a list of blocking reasons for moving to `target` (empty = allowed)."""
    reasons = []
    reps = package_reports(db, pkg)
    if target == "data_extracted":
        if not reps:
            reasons.append("No reports uploaded to this package")
        elif any(r.status in ("uploaded", "processing") for r in reps):
            reasons.append("Some reports are still processing")
        elif not any(r.status in ("extracted", "committed") for r in reps):
            reasons.append("No report was extracted successfully")
    elif target == "mappings_reviewed":
        ids = [r.id for r in reps if r.status in ("extracted", "committed")]
        pending = db.execute(select(func.count()).select_from(ExtractedValue).where(ExtractedValue.report_id.in_(ids or [-1]),
                                                                                  ExtractedValue.status == "pending")).scalar()
        if pending:
            reasons.append(f"{pending} extracted value(s) still pending review")
        approved_unmapped = db.execute(select(func.count()).select_from(ExtractedValue).where(
            ExtractedValue.report_id.in_(ids or [-1]), ExtractedValue.status == "approved", ExtractedValue.kind == "metric",
            ExtractedValue.metric_code.is_(None))).scalar()
        if approved_unmapped:
            reasons.append(f"{approved_unmapped} approved metric value(s) have no mapping")
        for r in reps:
            if r.status in ("extracted", "committed") and not r.portfolio_id:
                reasons.append(f"Report '{r.filename}' is not assigned to a portfolio")
    elif target == "reconciliation_completed":
        crit = open_critical(db, pkg.id)
        if crit:
            reasons.append(f"{len(crit)} open critical exception(s) must be resolved: " + "; ".join(c.message[:90] for c in crit[:3]))
    elif target == "analyst_approved":
        crit = open_critical(db, pkg.id)
        if crit:
            reasons.append(f"{len(crit)} open critical exception(s)")
    elif target == "published":
        crit = open_critical(db, pkg.id)
        if crit:
            reasons.append(f"{len(crit)} open critical exception(s) — outputs cannot be published")
        if pkg.analyst_approved_by == user.id:
            reasons.append("Four-eyes control: publisher must differ from the analyst who approved the package")
        drafts = db.execute(select(func.count()).select_from(AIInsight).where(AIInsight.package_id == pkg.id,
                                                                            AIInsight.status == "draft")).scalar()
        if drafts:
            reasons.append(f"{drafts} AI insight(s) linked to this package await reviewer approval")
    return reasons


def advance(db: Session, pkg: ReportingPackage, user: User, comment: str | None = None) -> ReportingPackage:
    idx = STATES.index(pkg.status)
    if idx == len(STATES) - 1:
        raise WorkflowError("Package is already published")
    target = STATES[idx + 1]
    if not has_permission(user, TRANSITION_PERMISSION[target]):
        raise WorkflowError(f"Role '{user.role}' cannot move a package to '{target}'")
    if target == "reconciliation_completed":
        run_package_reconciliation(db, pkg)
        db.flush()
    reasons = gate(db, pkg, target, user)
    if reasons:
        raise WorkflowError("; ".join(reasons))
    if target == "mappings_reviewed":
        for r in package_reports(db, pkg):
            if r.status in ("extracted", "committed"):
                materialize_report(db, r)
                r.status = "committed"
    if target == "analyst_approved":
        pkg.analyst_approved_by = user.id
        for a in db.execute(select(AnalysisRun).where(AnalysisRun.package_id == pkg.id, AnalysisRun.status == "draft")).scalars():
            a.status, a.approved_by = "approved", user.id
        for g in db.execute(select(GeneratedReport).where(GeneratedReport.package_id == pkg.id, GeneratedReport.status == "draft")).scalars():
            g.status = "approved"
    if target == "published":
        pkg.published_by, pkg.published_at = user.id, dt.datetime.now(dt.timezone.utc)
        for g in db.execute(select(GeneratedReport).where(GeneratedReport.package_id == pkg.id,
                                                          GeneratedReport.status.in_(["draft", "approved"]))).scalars():
            g.status = "published"
    db.add(Approval(package_id=pkg.id, from_status=pkg.status, to_status=target, action="publish" if target == "published" else "advance",
                    user_id=user.id, comment=comment))
    pkg.status = target
    return pkg


def reject(db: Session, pkg: ReportingPackage, user: User, comment: str, to_status: str = "draft") -> ReportingPackage:
    if not has_permission(user, "reject"):
        raise WorkflowError(f"Role '{user.role}' cannot reject packages")
    if not comment or len(comment.strip()) < 5:
        raise WorkflowError("A rejection comment is required")
    if pkg.status == "published":
        raise WorkflowError("Published packages cannot be rejected; create a revision package instead")
    if to_status not in STATES[:STATES.index(pkg.status)] and to_status != "draft":
        raise WorkflowError("Can only send a package back to an earlier state")
    db.add(Approval(package_id=pkg.id, from_status=pkg.status, to_status=to_status, action="reject", user_id=user.id, comment=comment))
    pkg.status = to_status
    pkg.analyst_approved_by = None
    if STATES.index(to_status) < STATES.index("mappings_reviewed"):
        for r in package_reports(db, pkg):
            if r.status == "committed":
                r.status = "extracted"
    return pkg
