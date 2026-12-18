"""Document processing pipeline: read -> identify -> extract -> map -> validate -> persist (with source trace)."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ...models import (
    Client,
    ExtractedValue,
    InvestmentManager,
    Portfolio,
    ReportingPackage,
    ReportingPeriod,
    UploadedReport,
)
from ...storage import get_storage
from ..exceptions import add_exception, clear_open_exceptions
from ..mapping import MappingResolver, methodology_issue
from ..normalize import normalize_label
from .parse import ParsedDocument, parse_document
from .readers import UnsupportedDocument, read_document

REQUIRED_METRICS = ("opening_value", "closing_value")


def _match_client_name(client: Client, name: str | None) -> bool | None:
    if not name:
        return None
    n = normalize_label(name)
    cands = [client.name, client.code] + list(client.aliases or [])
    return any(normalize_label(c) and (normalize_label(c) in n or n in normalize_label(c)) for c in cands)


def get_or_create_period(db: Session, client_id: int, start: dt.date, end: dt.date) -> ReportingPeriod:
    p = db.execute(select(ReportingPeriod).where(ReportingPeriod.client_id == client_id, ReportingPeriod.start_date == start,
                                                 ReportingPeriod.end_date == end)).scalars().first()
    if p:
        return p
    days = (end - start).days
    freq = "monthly" if days < 40 else "quarterly" if days < 100 else "semiannual" if days < 200 else "annual"
    label = f"{start:%d %b %Y} – {end:%d %b %Y}"
    p = ReportingPeriod(client_id=client_id, label=label, start_date=start, end_date=end, frequency=freq)
    db.add(p)
    db.flush()
    return p


def process_report(db: Session, report_id: int) -> UploadedReport:
    rep = db.get(UploadedReport, report_id)
    if rep is None:
        raise ValueError("report not found")
    rep.status = "processing"
    rep.error = None
    db.execute(delete(ExtractedValue).where(ExtractedValue.report_id == rep.id))
    clear_open_exceptions(db, category="extraction", report_id=rep.id)
    db.flush()
    try:
        data = get_storage().get(rep.storage_key)
        content = read_document(rep.filename, data)
    except UnsupportedDocument as exc:
        rep.status = "failed"
        rep.error = str(exc)
        add_exception(db, check_code="unsupported_format", severity="critical", message=str(exc), category="extraction",
                      report_id=rep.id, package_id=rep.package_id)
        return rep
    except Exception as exc:  # corrupted file, OCR engine missing ...
        rep.status = "failed"
        rep.error = f"Could not read document: {exc}"
        add_exception(db, check_code="unreadable_document", severity="critical", message=rep.error, category="extraction",
                      report_id=rep.id, package_id=rep.package_id)
        return rep
    parsed = parse_document(content, rep.filename)
    _apply_identification(db, rep, parsed, content.file_type, len(content.pages))
    _persist_items(db, rep, parsed)
    rep.processed_at = dt.datetime.now(dt.timezone.utc)
    return rep


def _apply_identification(db: Session, rep: UploadedReport, parsed: ParsedDocument, file_type: str, pages: int) -> None:
    ident = parsed.identification
    client = db.get(Client, rep.client_id)
    rep.file_type = file_type
    rep.page_count = pages
    rep.report_date = ident.report_date
    rep.period_start, rep.period_end = ident.period_start, ident.period_end
    rep.currency = ident.currency
    rep.report_type = ident.report_type
    rep.is_synthetic = ident.is_synthetic
    mgr = None
    if ident.manager_code:
        mgr = db.execute(select(InvestmentManager).where(InvestmentManager.code == ident.manager_code)).scalars().first()
    if rep.manager_id is None and mgr:
        rep.manager_id = mgr.id
    portfolio_match = "user_selected" if rep.portfolio_id else None
    if rep.portfolio_id is None:
        ports = db.execute(select(Portfolio).where(Portfolio.client_id == rep.client_id, Portfolio.is_active.is_(True))).scalars().all()
        if ident.account_number:
            acct = ident.account_number.replace("-", "").upper()
            hit = [p for p in ports if p.account_number and p.account_number.replace("-", "").upper() == acct]
            if hit:
                rep.portfolio_id, portfolio_match = hit[0].id, "account_number"
        if rep.portfolio_id is None and rep.manager_id:
            hit = [p for p in ports if p.manager_id == rep.manager_id]
            if len(hit) == 1:
                rep.portfolio_id, portfolio_match = hit[0].id, "single_portfolio_for_manager (inferred)"
    if rep.period_id is None and ident.period_start and ident.period_end:
        rep.period_id = get_or_create_period(db, rep.client_id, ident.period_start, ident.period_end).id
    client_match = _match_client_name(client, ident.client_name)
    rep.detected = {
        "manager_code": ident.manager_code, "manager_confidence": ident.manager_confidence,
        "client_name": ident.client_name, "client_matches_selected": client_match,
        "account_number": ident.account_number, "portfolio_match": portfolio_match,
        "report_date": ident.report_date.isoformat() if ident.report_date else None,
        "period_start": ident.period_start.isoformat() if ident.period_start else None,
        "period_end": ident.period_end.isoformat() if ident.period_end else None,
        "currency": ident.currency, "report_type": ident.report_type, "evidence": ident.evidence,
        "is_synthetic": ident.is_synthetic,
    }
    ex = dict(category="extraction", report_id=rep.id, package_id=rep.package_id, portfolio_id=rep.portfolio_id)
    if client_match is False:
        add_exception(db, check_code="client_mismatch", severity="critical",
                      message=f"Document names client '{ident.client_name}', which does not match selected client '{client.name}'", **ex)
    if not ident.manager_code:
        add_exception(db, check_code="manager_unidentified", severity="warning",
                      message="Bank / investment manager could not be identified; select it manually", **ex)
    if rep.portfolio_id is None:
        add_exception(db, check_code="portfolio_unidentified", severity="critical",
                      message=f"No portfolio matched (account '{ident.account_number}'); assign the report to a portfolio", **ex)
    if not ident.report_date:
        add_exception(db, check_code="report_date_missing", severity="critical", message="Report date not found in document", **ex)
    if rep.package_id:
        pkg = db.get(ReportingPackage, rep.package_id)
        per = db.get(ReportingPeriod, pkg.period_id) if pkg and pkg.period_id else None
        doc_end = ident.period_end or ident.report_date
        if per and doc_end and (doc_end != per.end_date or (ident.period_start and ident.period_start != per.start_date)):
            add_exception(db, check_code="period_mismatch", severity="critical",
                          message=f"Document period {ident.period_start or '?'} to {doc_end} does not match the package period "
                                  f"{per.start_date} to {per.end_date}. Figures from different periods must not be combined.",
                          details={"package_period": [per.start_date.isoformat(), per.end_date.isoformat()],
                                   "document_period": [ident.period_start.isoformat() if ident.period_start else None, doc_end.isoformat()]}, **ex)
    if rep.portfolio_id and ident.currency:
        port = db.get(Portfolio, rep.portfolio_id)
        if port.base_currency != ident.currency:
            add_exception(db, check_code="currency_mismatch", severity="warning",
                          message=f"Report currency {ident.currency} differs from portfolio base currency {port.base_currency}; "
                                  "FX conversion with an approved rate is required for consolidation", **ex)
    if ident.is_synthetic:
        add_exception(db, check_code="synthetic_document", severity="info",
                      message="Document is labelled SYNTHETIC — development/test data only", **ex)
    # duplicates: identical bytes handled at upload; here: same manager/portfolio/date
    if rep.portfolio_id and rep.report_date:
        dup = db.execute(select(UploadedReport).where(UploadedReport.id != rep.id, UploadedReport.portfolio_id == rep.portfolio_id,
                                                      UploadedReport.report_date == rep.report_date,
                                                      UploadedReport.status.notin_(["duplicate", "failed", "superseded"]))).scalars().first()
        if dup:
            add_exception(db, check_code="possible_duplicate", severity="warning",
                          message=f"Another report (#{dup.id} '{dup.filename}') exists for this portfolio and report date",
                          details={"other_report_id": dup.id}, **ex)
    for iss in parsed.document_issues:
        add_exception(db, check_code=iss["code"], severity=iss["severity"], message=iss["message"], **ex)


def _persist_items(db: Session, rep: UploadedReport, parsed: ParsedDocument) -> None:
    resolver = MappingResolver(db)
    mgr = db.get(InvestmentManager, rep.manager_id) if rep.manager_id else None
    values: list[ExtractedValue] = []
    for it in parsed.items:
        issues = list(it.issues)
        code, rule_id, mconf = it.metric_code, None, None
        if it.kind == "metric" and code is None:
            res = resolver.resolve(it.raw_label, rep.manager_id, rep.client_id)
            code, rule_id, mconf = res.metric_code, res.rule_id, res.confidence
            if code is None:
                issues.append({"code": "unmapped", "severity": "warning", "message": "No approved mapping for this label"})
            elif not res.approved:
                issues.append({"code": "mapping_suggested", "severity": "info",
                               "message": f"Suggested mapping ({res.method}, {res.confidence:.0%}) requires approval"})
            mi = methodology_issue(code, res.method, mgr.profile if mgr else None)
            if mi:
                issues.append(mi)
        elif code:
            mconf = 1.0
        ev = ExtractedValue(report_id=rep.id, kind=it.kind, page=it.page, source_ref=it.source_ref,
                            raw_label=it.raw_label[:500], raw_value=it.raw_value, normalized_label=normalize_label(it.raw_label)[:500],
                            metric_code=code, dimension=it.dimension, std_value=it.value, payload=it.payload,
                            as_of_date=it.as_of_date or rep.report_date, currency=(it.payload.get("currency") if it.kind == "holding" else None) or rep.currency,
                            unit=it.unit, confidence=round(float(it.confidence), 3), mapping_rule_id=rule_id,
                            mapping_confidence=mconf, issues=issues)
        db.add(ev)
        values.append(ev)
    db.flush()
    ex = dict(category="extraction", report_id=rep.id, package_id=rep.package_id, portfolio_id=rep.portfolio_id)
    # conflicting figures for the same metric
    groups: dict[tuple, list[ExtractedValue]] = defaultdict(list)
    for ev in values:
        if ev.kind in ("metric", "allocation") and ev.metric_code and ev.std_value is not None:
            groups[(ev.metric_code, ev.dimension, ev.as_of_date)].append(ev)
    for (code, dim, _), evs in groups.items():
        distinct = {Decimal(str(e.std_value)).quantize(Decimal("0.01")) for e in evs}
        if len(distinct) > 1:
            for e in evs:
                e.issues = (e.issues or []) + [{"code": "conflict", "severity": "warning",
                                                "message": f"Conflicting values found for {code}: {sorted(map(str, distinct))}"}]
            add_exception(db, check_code="conflicting_figures", severity="warning",
                          message=f"Conflicting values for '{code}{' / ' + dim if dim else ''}': {', '.join(sorted(map(str, distinct)))} "
                                  f"(refs: {', '.join(e.source_ref or '?' for e in evs)}). Approve one and reject the others.",
                          details={"extracted_value_ids": [e.id for e in evs]}, **ex)
    codes = {ev.metric_code for ev in values if ev.std_value is not None}
    for req in REQUIRED_METRICS:
        if req not in codes:
            add_exception(db, check_code="missing_field", severity="warning",
                          message=f"Required field '{req}' was not found in the document (it will not be estimated)", **ex)
    if not any(ev.kind == "holding" for ev in values):
        add_exception(db, check_code="no_holdings", severity="info", message="No holdings table detected in the document", **ex)
    unreadable = [ev for ev in values if any(i.get("code") in ("unreadable", "missing_value") for i in ev.issues or [])]
    if unreadable:
        add_exception(db, check_code="unreadable_values", severity="warning",
                      message=f"{len(unreadable)} value(s) could not be read reliably and need manual review",
                      details={"extracted_value_ids": [e.id for e in unreadable][:200]}, **ex)
    unmapped = [ev for ev in values if ev.kind == "metric" and ev.metric_code is None]
    if unmapped:
        add_exception(db, check_code="unmapped_fields", severity="info",
                      message=f"{len(unmapped)} label(s) have no approved mapping: " + ", ".join(sorted({e.raw_label for e in unmapped})[:15]),
                      details={"labels": sorted({e.raw_label for e in unmapped})}, **ex)
    useful = [ev for ev in values if ev.std_value is not None and (ev.metric_code or ev.kind != "metric")]
    if not useful:
        rep.status = "failed"
        rep.error = "Unsupported document structure: no financial data could be extracted"
        add_exception(db, check_code="unsupported_structure", severity="critical", message=rep.error, **ex)
        return
    rep.status = "extracted"
