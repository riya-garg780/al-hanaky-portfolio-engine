"""Data standardization & mapping engine.

Resolution order for a source label: client-specific rule -> manager-specific rule -> global rule.
Only *approved* rules auto-map. Anything else becomes a suggestion (fuzzy / AI) that needs analyst approval.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import DEFAULT_SYNONYMS, METHODOLOGY_SENSITIVE, METRICS
from ..models import ExtractedValue, MappingHistory, MappingRule, UploadedReport
from .normalize import normalize_label


@dataclass
class MappingResult:
    metric_code: str | None
    confidence: float
    method: str  # client_rule | manager_rule | global_rule | fuzzy_suggestion | ai_suggestion | unmapped
    rule_id: int | None = None
    approved: bool = False
    methodology_note: str | None = None


def _tokens(s: str) -> set[str]:
    return {t for t in s.split() if t not in {"the", "of", "and", "for", "total", "net"}}


def _similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    jac = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    return max(SequenceMatcher(None, a, b).ratio(), jac)


class MappingResolver:
    """Loads approved rules once; resolves many labels efficiently."""

    def __init__(self, db: Session):
        rules = db.execute(select(MappingRule).where(MappingRule.is_active.is_(True))).scalars().all()
        self.approved = [r for r in rules if r.status == "approved"]
        self.rejected = {(r.normalized_label, r.metric_code, r.scope, r.manager_id, r.client_id)
                         for r in rules if r.status == "rejected"}

    def resolve(self, label: str, manager_id: int | None, client_id: int | None) -> MappingResult:
        norm = normalize_label(label)
        if not norm:
            return MappingResult(None, 0.0, "unmapped")
        for scope, attr, key in (("client", "client_id", client_id), ("manager", "manager_id", manager_id), ("global", None, None)):
            if scope != "global" and key is None:
                continue
            for r in self.approved:
                if r.scope == scope and r.normalized_label == norm and (attr is None or getattr(r, attr) == key):
                    return MappingResult(r.metric_code, 1.0, f"{scope}_rule", r.id, True, r.methodology_note)
        # fuzzy suggestion against approved labels and metric names (never auto-approved)
        best: tuple[float, str | None] = (0.0, None)
        candidates = [(r.normalized_label, r.metric_code) for r in self.approved]
        candidates += [(normalize_label(m["name"]), code) for code, m in METRICS.items()]
        for cand_label, code in candidates:
            if any(k[0] == norm and k[1] == code for k in self.rejected):
                continue
            score = _similarity(norm, cand_label)
            if score > best[0]:
                best = (score, code)
        if best[0] >= 0.72 and best[1]:
            return MappingResult(best[1], round(best[0], 3), "fuzzy_suggestion")
        return MappingResult(None, round(best[0], 3), "unmapped")


def methodology_issue(metric_code: str | None, method: str, manager_profile: dict | None) -> dict | None:
    """Similar labels do not imply identical methodology: flag return/gain metrics mapped by a generic rule."""
    if metric_code in METHODOLOGY_SENSITIVE and method in ("global_rule", "fuzzy_suggestion", "ai_suggestion"):
        meth = (manager_profile or {}).get("return_methodology", "unknown")
        return {"code": "methodology_confirm", "severity": "info",
                "message": f"'{METRICS[metric_code]['name']}' mapped by a generic rule. Manager methodology on file: {meth}. "
                           "Confirm accounting/return conventions before comparing with other managers."}
    return None


def _snapshot(r: MappingRule) -> dict:
    return {"scope": r.scope, "manager_id": r.manager_id, "client_id": r.client_id, "source_label": r.source_label,
            "metric_code": r.metric_code, "status": r.status, "methodology_note": r.methodology_note,
            "version": r.version, "is_active": r.is_active}


def upsert_rule(db: Session, user_id: int | None, *, source_label: str, metric_code: str, scope: str,
                manager_id: int | None = None, client_id: int | None = None, status: str = "approved",
                methodology_note: str | None = None, comment: str | None = None) -> MappingRule:
    if metric_code not in METRICS:
        raise ValueError(f"Unknown metric code '{metric_code}'")
    if scope not in ("global", "manager", "client"):
        raise ValueError("scope must be global, manager or client")
    if scope == "manager" and not manager_id:
        raise ValueError("manager scope requires manager_id")
    if scope == "client" and not client_id:
        raise ValueError("client scope requires client_id")
    norm = normalize_label(source_label)
    q = select(MappingRule).where(MappingRule.normalized_label == norm, MappingRule.scope == scope,
                                  MappingRule.is_active.is_(True))
    if scope == "manager":
        q = q.where(MappingRule.manager_id == manager_id)
    if scope == "client":
        q = q.where(MappingRule.client_id == client_id)
    existing = db.execute(q).scalars().first()
    now = dt.datetime.now(dt.timezone.utc)
    if existing:
        before = _snapshot(existing)
        existing.metric_code, existing.status = metric_code, status
        existing.methodology_note = methodology_note or existing.methodology_note
        existing.version += 1
        existing.updated_at = now
        if status == "approved":
            existing.approved_by = user_id
        db.add(MappingHistory(rule_id=existing.id, version=existing.version, action="update",
                              snapshot={"before": before, "after": _snapshot(existing)}, user_id=user_id, comment=comment))
        return existing
    rule = MappingRule(scope=scope, manager_id=manager_id if scope == "manager" else None,
                       client_id=client_id if scope == "client" else None, source_label=source_label,
                       normalized_label=norm, metric_code=metric_code, status=status, methodology_note=methodology_note,
                       created_by=user_id, approved_by=user_id if status == "approved" else None, updated_at=now)
    db.add(rule)
    db.flush()
    db.add(MappingHistory(rule_id=rule.id, version=1, action="create", snapshot={"after": _snapshot(rule)},
                          user_id=user_id, comment=comment))
    return rule


def deactivate_rule(db: Session, user_id: int, rule: MappingRule, comment: str | None = None) -> None:
    before = _snapshot(rule)
    rule.is_active = False
    rule.version += 1
    db.add(MappingHistory(rule_id=rule.id, version=rule.version, action="deactivate",
                          snapshot={"before": before, "after": _snapshot(rule)}, user_id=user_id, comment=comment))


def reapply_rules(db: Session, client_id: int | None = None, report_ids: list[int] | None = None) -> int:
    """Re-resolve mappings for *pending* metric values (approved/rejected decisions are never changed)."""
    resolver = MappingResolver(db)
    q = select(ExtractedValue, UploadedReport).join(UploadedReport).where(
        ExtractedValue.status == "pending", ExtractedValue.kind == "metric")
    if client_id:
        q = q.where(UploadedReport.client_id == client_id)
    if report_ids:
        q = q.where(UploadedReport.id.in_(report_ids))
    changed = 0
    for ev, rep in db.execute(q).all():
        res = resolver.resolve(ev.raw_label, rep.manager_id, rep.client_id)
        if res.metric_code != ev.metric_code or res.rule_id != ev.mapping_rule_id:
            ev.metric_code, ev.mapping_rule_id, ev.mapping_confidence = res.metric_code, res.rule_id, res.confidence
            ev.issues = [i for i in (ev.issues or []) if i.get("code") not in ("unmapped", "mapping_suggested")]
            if res.metric_code is None:
                ev.issues = ev.issues + [{"code": "unmapped", "severity": "warning", "message": "No approved mapping for this label"}]
            elif not res.approved:
                ev.issues = ev.issues + [{"code": "mapping_suggested", "severity": "info",
                                          "message": f"Suggested mapping ({res.method}, {res.confidence:.0%}) requires approval"}]
            changed += 1
    return changed


def seed_default_rules(db: Session) -> int:
    n = 0
    existing = {(r.normalized_label, r.scope) for r in db.execute(select(MappingRule)).scalars()}
    for code, labels in DEFAULT_SYNONYMS.items():
        for label in labels:
            if (normalize_label(label), "global") in existing:
                continue
            upsert_rule(db, None, source_label=label, metric_code=code, scope="global", comment="Default synonym seed")
            existing.add((normalize_label(label), "global"))
            n += 1
    return n
