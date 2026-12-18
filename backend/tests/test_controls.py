"""Mapping, reconciliation and workflow controls, exercised with deliberately inconsistent SYNTHETIC data
for a separate synthetic client ("Synthetic Client Beta")."""
from __future__ import annotations

import pytest

from .conftest import PASSWORD

HOLDINGS = """
Instrument,ISIN,Asset Category,Region,Currency,Nominal,Price,Valuation
Synthetic Saudi Petrochem Co,SASYN0000218,Equities,Saudi Arabia,SAR,"10,000",100.00,"1,000,000.00"
Synthetic KSA Sukuk 4.8% 2030,SASYN0000259,Fixed Income,Saudi Arabia,SAR,"500,000",100.00,"500,000.00"
SAR Cash & Murabaha Deposits,XSSYNCASH029,Cash,Saudi Arabia,SAR,"100,000",1.0000,"100,000.00"
Total,,,,,,,"1,600,000.00"
"""


def statement(*, client="Synthetic Client Beta", account="BARC-90001", period="2026-07-01 to 2026-09-30", closing="1,600,000.00",
              extra_rows: str = "", tag: str = "") -> bytes:
    return (f"Barclays Wealth - Valuation Report\nSYNTHETIC TEST DATA - NOT A REAL STATEMENT {tag}\nAccount Holder:,{client}\n"
            f"Account No:,{account}\nPeriod:,{period}\nValuation Currency:,SAR\n\nSummary,Amount\nOpening Balance,\"1,500,000.00\"\n"
            f"Deposits,\"50,000.00\"\nWithdrawals,0.00\nDividend Income,\"20,000.00\"\nCapital Appreciation,\"35,000.00\"\n"
            f"Portfolio Management Fees,\"(5,000.00)\"\n{extra_rows}Closing Balance,\"{closing}\"\nNet Performance,3.31%\n" + HOLDINGS).encode()


S: dict = {}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code}: {r.text[:1500]}"
    return r.json()


@pytest.fixture(scope="module")
def beta(api, H):
    c = _ok(api.post("/api/clients", headers=H["admin"], json={"name": "Synthetic Client Beta", "code": "SYN-BETA", "base_currency": "SAR"}))
    users = _ok(api.get("/api/admin/users", headers=H["admin"]))
    for u in users:
        if u["email"] in ("analyst@synthetic.example", "reviewer@synthetic.example"):
            ids = sorted(set([a for a in u.get("client_ids", [])] + [c["id"]]))
            _ok(api.put(f"/api/admin/users/{u['id']}", headers=H["admin"], json={"email": u["email"], "full_name": u["full_name"],
                                                                                 "role": u["role"], "client_ids": ids, "is_active": True}))
    mgr = next(m for m in _ok(api.get("/api/managers", headers=H["admin"])) if m["code"] == "BARC")
    p = _ok(api.post("/api/portfolios", headers=H["analyst"], json={"client_id": c["id"], "name": "Beta GCC Income", "manager_id": mgr["id"],
                                                                     "account_number": "BARC-90001", "base_currency": "SAR"}))
    return {"client": c["id"], "portfolio": p["id"], "manager": mgr["id"]}


def new_package(api, H, beta, name):
    return _ok(api.post("/api/packages", headers=H["analyst"], json={"client_id": beta["client"], "name": name,
                                                                      "period_start": "2026-07-01", "period_end": "2026-09-30"}))["id"]


def upload(api, H, beta, pkg, data, name):
    return _ok(api.post("/api/reports/upload", headers=H["analyst"], data={"client_id": beta["client"], "package_id": pkg},
                        files=[("files", (name, data))]))[0]


def exceptions(api, H, **params):
    return _ok(api.get("/api/exceptions", headers=H["analyst"], params=params))


def values(api, H, rid):
    v = _ok(api.get(f"/api/reports/{rid}/values", headers=H["analyst"]))
    return v["values"] if isinstance(v, dict) else v


def approve_all(api, H, rid):
    for v in values(api, H, rid):
        if v["status"] == "pending":
            st = "approved" if (v["kind"] in ("holding", "transaction") or v.get("metric_code")) and \
                (v.get("std_value") is not None or v.get("override_value") is not None or v["kind"] == "holding") else "rejected"
            _ok(api.patch(f"/api/values/{v['id']}", headers=H["analyst"], json={"status": st}))


def accept_noncritical(api, H, pkg):
    for e in exceptions(api, H, package_id=pkg, status="open"):
        if e["severity"] != "critical":
            _ok(api.post(f"/api/exceptions/{e['id']}/resolve", headers=H["analyst"], json={"status": "accepted", "note": "Reviewed (SYNTHETIC test)"}))


# ------------------------------------------------------------------ extraction-level controls
def test_client_mismatch_is_critical(api, H, beta):
    pkg = new_package(api, H, beta, "mismatch")
    r = upload(api, H, beta, pkg, statement(client="Some Other Family Office", tag="m1"), "synthetic_other_client.csv")
    codes = {(e["check_code"], e["severity"]) for e in exceptions(api, H, report_id=r["id"])}
    assert ("client_mismatch", "critical") in codes


def test_inconsistent_period_is_critical(api, H, beta):
    pkg = new_package(api, H, beta, "period")
    r = upload(api, H, beta, pkg, statement(period="2026-04-01 to 2026-06-30", tag="p1"), "synthetic_q2.csv")
    codes = {(e["check_code"], e["severity"]) for e in exceptions(api, H, report_id=r["id"])}
    assert ("period_mismatch", "critical") in codes, codes


def test_unknown_account_requires_assignment(api, H, beta):
    pkg = new_package(api, H, beta, "acct")
    # manager has exactly one portfolio for this client, so it is inferred but labelled as inferred
    r = upload(api, H, beta, pkg, statement(account="BARC-00000", tag="a1"), "synthetic_unknown_acct.csv")
    rep = _ok(api.get(f"/api/reports/{r['id']}", headers=H["analyst"]))
    assert rep["portfolio_id"] == beta["portfolio"]
    assert "inferred" in rep["detected"]["portfolio_match"]


def test_conflicting_figures_flagged_and_not_resolved_silently(api, H, beta):
    pkg = new_package(api, H, beta, "conflict")
    r = upload(api, H, beta, pkg, statement(extra_rows='Closing Balance,"1,650,000.00"\n', tag="c1"), "synthetic_conflict.csv")
    codes = {e["check_code"] for e in exceptions(api, H, report_id=r["id"])}
    assert "conflicting_figures" in codes
    closings = [v for v in values(api, H, r["id"]) if v.get("metric_code") == "closing_value"]
    assert len(closings) == 2 and {float(v["std_value"]) for v in closings} == {1600000.0, 1650000.0}


def test_unmapped_field_then_reusable_mapping_with_history(api, H, beta):
    pkg = new_package(api, H, beta, "unmapped")
    r = upload(api, H, beta, pkg, statement(extra_rows='Synthetic Custody Levy,"1,234.00"\n', tag="u1"), "synthetic_unmapped.csv")
    codes = {e["check_code"] for e in exceptions(api, H, report_id=r["id"])}
    assert "unmapped_fields" in codes
    v = next(v for v in values(api, H, r["id"]) if v["raw_label"] == "Synthetic Custody Levy")
    assert v["metric_code"] in (None, "") or v.get("mapping_confidence", 0) < 1.0
    # reviewer cannot change mappings; analyst can and saves a manager-level rule
    assert api.patch(f"/api/values/{v['id']}", headers=H["reviewer"], json={"metric_code": "other_fees"}).status_code == 403
    _ok(api.patch(f"/api/values/{v['id']}", headers=H["analyst"], json={"metric_code": "other_fees", "save_mapping_scope": "manager"}))
    rules = _ok(api.get("/api/mappings", headers=H["analyst"], params={"q": "custody levy"}))
    rule = next(x for x in rules if x["metric_code"] == "other_fees" and x["scope"] == "manager")
    assert rule["status"] == "approved" and rule["manager_id"] == beta["manager"]
    hist = _ok(api.get(f"/api/mappings/{rule['id']}/history", headers=H["analyst"]))
    assert hist and hist[0]["action"] in ("created", "create")
    # the rule is reused automatically for the next document from the same manager
    r2 = upload(api, H, beta, new_package(api, H, beta, "unmapped2"),
                statement(extra_rows='Synthetic Custody Levy,"999.00"\n', tag="u2"), "synthetic_unmapped2.csv")
    v2 = next(v for v in values(api, H, r2["id"]) if v["raw_label"] == "Synthetic Custody Levy")
    assert v2["metric_code"] == "other_fees" and v2["mapping_rule_id"] == rule["id"]


def test_override_requires_reason_and_preserves_original(api, H, beta):
    pkg = new_package(api, H, beta, "override")
    r = upload(api, H, beta, pkg, statement(tag="o1"), "synthetic_override.csv")
    v = next(v for v in values(api, H, r["id"]) if v.get("metric_code") == "opening_value")
    assert api.patch(f"/api/values/{v['id']}", headers=H["analyst"], json={"override_value": "1500001"}).status_code == 400
    out = _ok(api.patch(f"/api/values/{v['id']}", headers=H["analyst"], json={"override_value": "1500001", "override_reason": "Typo in bank file"}))
    assert float(out["override_value"]) == 1500001 and float(out["std_value"]) == 1500000 and out["raw_value"] == "1,500,000.00"


# ------------------------------------------------------------------ reconciliation + workflow gates
def test_reconciliation_break_blocks_workflow_and_figures_are_not_altered(api, H, beta):
    pkg = new_package(api, H, beta, "recon-break")
    # closing stated as 1,700,000 while holdings sum to 1,600,000 and the roll-forward gives 1,600,000
    r = upload(api, H, beta, pkg, statement(closing="1,700,000.00", tag="r1"), "synthetic_recon_break.csv")
    approve_all(api, H, r["id"])
    accept_noncritical(api, H, pkg)
    st = _ok(api.get(f"/api/packages/{pkg}", headers=H["analyst"]))["status"]
    while st in ("draft", "data_extracted"):
        st = _ok(api.post(f"/api/packages/{pkg}/advance", headers=H["analyst"], json={}))["status"]
    assert st == "mappings_reviewed"
    resp = api.post(f"/api/packages/{pkg}/advance", headers=H["analyst"], json={})
    assert resp.status_code == 409, resp.text
    crit = exceptions(api, H, package_id=pkg, status="open", severity="critical")
    checks = {e["check_code"] for e in crit}
    assert "holdings_vs_closing" in checks and "roll_forward" in checks, checks
    hv = next(e for e in crit if e["check_code"] == "holdings_vs_closing")
    assert float(hv["expected"]) in (1700000.0, 1600000.0) and float(hv["actual"]) in (1700000.0, 1600000.0)
    # the figure itself was not touched
    cv = next(v for v in values(api, H, r["id"]) if v.get("metric_code") == "closing_value")
    assert float(cv["std_value"]) == 1700000.0
    # an analyst cannot wave a critical exception through; a reviewer can accept with a justification
    assert api.post(f"/api/exceptions/{hv['id']}/resolve", headers=H["analyst"], json={"status": "accepted", "note": "looks fine to me"}).status_code == 403
    assert api.post(f"/api/exceptions/{hv['id']}/resolve", headers=H["reviewer"], json={"status": "accepted", "note": "short"}).status_code == 400
    S["recon_pkg"], S["recon_crit"] = pkg, [e["id"] for e in crit]


def test_reject_returns_package_and_requires_comment(api, H, beta):
    pkg = S["recon_pkg"]
    assert api.post(f"/api/packages/{pkg}/reject", headers=H["reviewer"], json={"comment": "no", "to_status": "draft"}).status_code in (400, 409)
    out = _ok(api.post(f"/api/packages/{pkg}/reject", headers=H["reviewer"], json={"comment": "Closing balance disagrees with holdings — re-request statement",
                                                                                    "to_status": "data_extracted"}))
    assert out["status"] == "data_extracted"
    reps = _ok(api.get("/api/reports", headers=H["analyst"], params={"package_id": pkg}))
    reps = reps["items"] if isinstance(reps, dict) else reps
    assert all(r["status"] != "committed" for r in reps), "reverting before mappings_reviewed must un-commit reports"


def test_four_eyes_publication(api, H, beta, db):
    """A package approved by one person must be published by another; publication blocked by draft AI insights."""
    pkg = new_package(api, H, beta, "four-eyes")
    r = upload(api, H, beta, pkg, statement(tag="f1"), "synthetic_clean.csv")
    approve_all(api, H, r["id"])
    accept_noncritical(api, H, pkg)
    st = _ok(api.get(f"/api/packages/{pkg}", headers=H["analyst"]))["status"]
    while st != "analyst_approved":
        st = _ok(api.post(f"/api/packages/{pkg}/advance", headers=H["admin"], json={"comment": "admin as analyst"}))["status"]
    # the same admin who analyst-approved cannot also publish
    r = api.post(f"/api/packages/{pkg}/advance", headers=H["admin"], json={})
    assert r.status_code == 409 and "approved" in r.text.lower()
    # a draft AI insight attached to the package blocks publication until reviewed
    ins = _ok(api.post("/api/insights/ask", headers=H["analyst"], json={"client_id": beta["client"], "portfolio_ids": [beta["portfolio"]],
                                                                        "package_id": pkg, "question": "What are the key risks?"}))
    r = api.post(f"/api/packages/{pkg}/advance", headers=H["reviewer"], json={})
    assert r.status_code == 409 and "insight" in r.text.lower()
    _ok(api.post(f"/api/insights/{ins['id']}/review", headers=H["reviewer"], json={"status": "rejected", "comment": "not needed"}))
    out = _ok(api.post(f"/api/packages/{pkg}/advance", headers=H["reviewer"], json={"comment": "publish"}))
    assert out["status"] == "published"
    # published package cannot be changed
    assert api.post(f"/api/packages/{pkg}/advance", headers=H["reviewer"], json={}).status_code == 409


def test_mapping_resolver_precedence_and_fuzzy_not_auto_approved(db, beta):
    from app.services.mapping import MappingResolver, upsert_rule
    upsert_rule(db, None, source_label="Synthetic Ending Wealth", metric_code="closing_value", scope="global")
    upsert_rule(db, None, source_label="Synthetic Ending Wealth", metric_code="holdings_total", scope="client", client_id=beta["client"])
    db.flush()
    res = MappingResolver(db)
    assert res.resolve("Synthetic Ending Wealth", None, beta["client"]).metric_code == "holdings_total"
    assert res.resolve("Synthetic Ending Wealth", None, None).metric_code == "closing_value"
    fz = res.resolve("Closing Markt Valu", None, None)
    assert fz.method in ("fuzzy_suggestion", "unmapped") and not fz.approved
    db.rollback()


def test_methodology_sensitive_mapping_flagged():
    from app.services.mapping import methodology_issue
    iss = methodology_issue("period_return", "global_rule", {"return_methodology": "Modified Dietz, net of fees"})
    assert iss and iss["code"] == "methodology_confirm" and "Modified Dietz" in iss["message"]
    assert methodology_issue("period_return", "client_rule", None) is None  # explicitly approved client rule
