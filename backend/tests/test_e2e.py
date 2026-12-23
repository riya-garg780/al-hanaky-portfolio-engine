"""End-to-end workflow on SYNTHETIC data:
upload 3 bank reports -> review -> mappings reviewed -> reconciliation -> Excel template -> comparison ->
benchmarks (import, approve, recommend, assign, analyse) -> insight -> presentation -> analyst approval -> publish -> bundle.
"""
from __future__ import annotations

import io
import zipfile

import openpyxl
import pytest
from pptx import Presentation

from .conftest import fixture_bytes

REPORTS = ["SYNTHETIC_JPM_Statement_Q3_2026.pdf", "SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx", "SYNTHETIC_Barclays_Valuation_Q3_2026.csv"]
S: dict = {}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code}: {r.text[:2000]}"
    return r.json()


@pytest.fixture(scope="module")
def client_id(api, H):
    cl = _ok(api.get("/api/clients", headers=H["analyst"]))
    return next(c["id"] for c in cl if c["name"] == "Synthetic Family Office Alpha")


def test_01_create_package_and_upload(api, H, client_id):
    pkg = _ok(api.post("/api/packages", headers=H["analyst"], json={"client_id": client_id, "name": "Q3 2026 (SYNTHETIC)",
                                                                     "period_start": "2026-07-01", "period_end": "2026-09-30"}))
    S["pkg"] = pkg["id"]
    files = [("files", (n, fixture_bytes(n))) for n in REPORTS]
    res = _ok(api.post("/api/reports/upload", headers=H["analyst"], data={"client_id": client_id, "package_id": pkg["id"]}, files=files))
    assert len(res) == 3
    for r in res:
        assert r["status"] == "extracted", r
        assert r["portfolio_id"], f"portfolio not matched for {r['filename']}"
        assert r["is_synthetic"] is True
    S["reports"] = {r["filename"]: r["id"] for r in res}
    S["portfolios"] = {r["filename"]: r["portfolio_id"] for r in res}
    assert _ok(api.get(f"/api/packages/{pkg['id']}", headers=H["analyst"]))["status"] in ("draft", "data_extracted")


def test_02_duplicate_upload_detected(api, H, client_id):
    res = _ok(api.post("/api/reports/upload", headers=H["analyst"], data={"client_id": client_id},
                       files=[("files", (REPORTS[0], fixture_bytes(REPORTS[0])))]))
    assert res[0]["status"] == "duplicate"
    assert res[0]["duplicate_of_id"] == S["reports"][REPORTS[0]]


def test_03_cannot_skip_review(api, H):
    r = api.post(f"/api/packages/{S['pkg']}/advance", headers=H["analyst"], json={})
    # draft -> data_extracted is allowed; data_extracted -> mappings_reviewed must fail while values are pending
    if r.status_code == 200 and r.json()["status"] == "data_extracted":
        r = api.post(f"/api/packages/{S['pkg']}/advance", headers=H["analyst"], json={})
    assert r.status_code == 409, r.text
    assert "pending" in r.text.lower() or "review" in r.text.lower()


def test_04_review_values(api, H):
    for name, rid in S["reports"].items():
        _ok(api.post("/api/values/bulk", headers=H["analyst"], json={"report_id": rid, "min_confidence": 0.5}))
        vals = _ok(api.get(f"/api/reports/{rid}/values", headers=H["analyst"]))
        values = vals["values"] if isinstance(vals, dict) else vals
        for v in values:
            if v["status"] != "pending":
                continue
            body = {"status": "approved"}
            if v["kind"] in ("metric", "allocation", "return_series") and not v.get("metric_code"):
                body = {"status": "rejected"}  # unmapped noise: analyst rejects explicitly
            r = api.patch(f"/api/values/{v['id']}", headers=H["analyst"], json=body)
            assert r.status_code == 200, (name, v, r.text)
        after = _ok(api.get(f"/api/reports/{rid}/values", headers=H["analyst"]))
        after = after["values"] if isinstance(after, dict) else after
        assert not [v for v in after if v["status"] == "pending"]
    # informational/warning extraction exceptions are reviewed and accepted with a note
    exc = _ok(api.get("/api/exceptions", headers=H["analyst"], params={"package_id": S["pkg"], "status": "open"}))
    for e in exc:
        assert e["severity"] != "critical", e
        _ok(api.post(f"/api/exceptions/{e['id']}/resolve", headers=H["analyst"],
                     json={"status": "accepted", "note": "Reviewed against SYNTHETIC source document"}))


def test_05_advance_to_reconciliation(api, H):
    pkg = _ok(api.get(f"/api/packages/{S['pkg']}", headers=H["analyst"]))
    while pkg["status"] != "reconciliation_completed":
        pkg = _ok(api.post(f"/api/packages/{S['pkg']}/advance", headers=H["analyst"], json={}))
    rec = _ok(api.get(f"/api/packages/{S['pkg']}/reconciliation", headers=H["analyst"]))
    summary = rec.get("summary") or rec
    assert summary, rec
    crit = _ok(api.get("/api/exceptions", headers=H["analyst"], params={"package_id": S["pkg"], "status": "open", "severity": "critical"}))
    assert crit == [], crit


def test_06_excel_template(api, H, client_id):
    t = _ok(api.post("/api/templates", headers=H["analyst"], data={"client_id": client_id, "name": "Alpha Quarterly (SYNTHETIC)"},
                     files={"file": ("SYNTHETIC_Alpha_Quarterly_Template.xlsx", fixture_bytes("SYNTHETIC_Alpha_Quarterly_Template.xlsx"))}))
    assert t["analysis"]["features"]["charts"] >= 1
    maps = t["mappings"]
    assert len(maps) >= 10, maps
    pending = [m for m in maps if m["status"] == "suggested"]
    _ok(api.post(f"/api/templates/{t['id']}/mappings/bulk", headers=H["analyst"],
                 json={"mapping_ids": [m["id"] for m in pending if m.get("portfolio_id") or m["mapping_type"] == "meta" or m.get("config", {}).get("meta")],
                       "status": "approved"}))
    _ok(api.post(f"/api/templates/{t['id']}/approve", headers=H["analyst"], json={}))
    run = _ok(api.post(f"/api/templates/{t['id']}/run", headers=H["analyst"], json={"package_id": S["pkg"]}))
    assert run["status"] in ("completed", "completed_with_exceptions"), run
    outs = _ok(api.get("/api/outputs", headers=H["analyst"], params={"package_id": S["pkg"]}))
    kinds = {o["kind"] for o in outs}
    assert {"excel_workbook", "change_log", "mapping_report", "reconciliation_report", "exception_report"} <= kinds, kinds
    wb_out = next(o for o in outs if o["kind"] == "excel_workbook")
    data = api.get(f"/api/outputs/{wb_out['id']}/download", headers=H["analyst"]).content
    z = zipfile.ZipFile(io.BytesIO(data))
    assert any(n.startswith("xl/charts/chart") for n in z.namelist()), "chart lost"
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb["Summary"]
    assert str(ws["B11"].value).startswith("="), "formula overwritten"
    assert "ReportDate" in wb.defined_names
    wbv = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    assert abs(float(wbv["Summary"]["B13"].value or 0)) < 1.0, "template check row not ~0"
    S["template_run"] = run


def test_07_compare(api, H):
    ids = list(S["portfolios"].values())
    # SAR portfolio cannot be converted without an approved FX rate: the engine must refuse, not guess
    r = api.post("/api/analytics/compare", headers=H["analyst"], json={"portfolio_ids": ids, "package_id": S["pkg"], "base_currency": "USD"})
    assert r.status_code == 409 and "FX" in r.text
    _ok(api.post("/api/fx/import", headers=H["analyst"], data={"source": "SYNTHETIC fx"},
                 files={"file": ("SYNTHETIC_fx_rates.csv", fixture_bytes("SYNTHETIC_fx_rates.csv"))}))
    res = _ok(api.post("/api/analytics/compare", headers=H["analyst"], json={"portfolio_ids": ids, "package_id": S["pkg"], "base_currency": "USD"}))
    assert len(res["snapshots"]) == 3
    table = res["table"]
    rows = [r for sec in table.values() for r in sec]
    assert len(rows) > 20 and all(r["explanation"] and "differences_vs_first" in r for r in rows)

    S["compare"] = res


def test_08_benchmarks(api, H):
    up = _ok(api.post("/api/benchmarks/import", headers=H["analyst"], data={"provider": "SYNTHETIC test vendor", "source_description": "SYNTHETIC levels — tests only"},
                      files={"file": ("SYNTHETIC_benchmark_levels.csv", fixture_bytes("SYNTHETIC_benchmark_levels.csv"))}))
    assert up and all(d["is_synthetic"] for d in up)
    # four-eyes: importer (analyst) cannot approve; reviewer can
    r = api.post(f"/api/benchmarks/datasets/{up[0]['id']}/decision", headers=H["analyst"], json={"status": "approved"})
    assert r.status_code == 403
    for d in up:
        _ok(api.post(f"/api/benchmarks/datasets/{d['id']}/decision", headers=H["reviewer"], json={"status": "approved"}))
    for name, pid in S["portfolios"].items():
        rec = _ok(api.post("/api/benchmarks/recommend", headers=H["analyst"], json={"portfolio_id": pid}))
        assert rec["recommendations"], rec
        ready = [x for x in rec["recommendations"] if x["data_ready"]]
        assert ready, rec["recommendations"]
        if not rec["recommendations"][0]["data_ready"]:  # best conceptual fit lacks approved data -> analysis must refuse
            assert rec["recommendations"][0].get("missing_data") or rec["recommendations"][0]["type"] == "single"
        top = ready[0]
        body = {"portfolio_id": pid, "status": "approved", "rationale": "Accepted recommendation after review (SYNTHETIC)",
                "justification": top.get("justification", {})}
        if top["type"] == "single":
            body["benchmark_code"] = top["benchmark_code"]
        else:
            body["composite"] = {"code": f"COMP-{pid}", "name": f"Composite {pid}", "components": top["components"],
                                 "rebalance": top.get("rebalance", "monthly"), "currency": top.get("currency", "USD")}
        _ok(api.post("/api/benchmarks/assignments", headers=H["analyst"], json=body))
        an = _ok(api.post("/api/benchmarks/analyze", headers=H["analyst"], json={"portfolio_id": pid}))
        assert "statistics" in an and an["data_sources"], an.keys()


def test_09_insight_review(api, H, client_id):
    ids = list(S["portfolios"].values())
    ins = _ok(api.post("/api/insights/ask", headers=H["analyst"], json={"client_id": client_id, "portfolio_ids": ids, "package_id": S["pkg"],
                                                                        "question": "Why did the portfolios perform differently?"}))
    assert ins["status"] == "draft" and ins["provider"] == "deterministic"
    resp = ins["response"]
    assert resp["sections"], resp
    # author can't approve own insight; analysts lack permission anyway
    assert api.post(f"/api/insights/{ins['id']}/review", headers=H["analyst"], json={"status": "approved"}).status_code == 403
    _ok(api.post(f"/api/insights/{ins['id']}/review", headers=H["reviewer"], json={"status": "approved", "comment": "ok"}))
    S["insight"] = ins["id"]


def test_10_presentation(api, H):
    ids = ",".join(str(i) for i in S["portfolios"].values())
    outs = _ok(api.post("/api/presentations/generate", headers=H["analyst"],
                        data={"package_id": S["pkg"], "portfolio_ids": ids, "insight_id": S["insight"]}))
    kinds = {o["kind"] for o in outs}
    assert kinds == {"presentation_pptx", "presentation_pdf", "analysis_workbook"}
    pptx = next(o for o in outs if o["kind"] == "presentation_pptx")
    prs = Presentation(io.BytesIO(api.get(f"/api/outputs/{pptx['id']}/download", headers=H["analyst"]).content))
    assert len(prs.slides) >= 7
    charts = sum(1 for s in prs.slides for sh in s.shapes if getattr(sh, "has_chart", False) and sh.has_chart)
    assert charts >= 2, "expected native, editable charts"
    text = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "SYNTHETIC" in text


def test_10b_presentation_custom_template_and_order(api, H):
    tpl = Presentation()
    buf = io.BytesIO()
    tpl.save(buf)
    ids = ",".join(str(i) for i in S["portfolios"].values())
    outs = _ok(api.post("/api/presentations/generate", headers=H["analyst"],
                        data={"package_id": S["pkg"], "portfolio_ids": ids, "sections": "risk,performance", "formats": "pptx"},
                        files={"template": ("brand.pptx", buf.getvalue())}))
    prs = Presentation(io.BytesIO(api.get(f"/api/outputs/{outs[0]['id']}/download", headers=H["analyst"]).content))
    assert len(prs.slides) == 3  # title + the two requested sections, in the requested order
    texts = [" ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in prs.slides]
    assert "Risk" in texts[1] and "Performance" in texts[2]
    # a non-presentation file used as a template is rejected cleanly
    r = api.post("/api/presentations/generate", headers=H["analyst"], data={"package_id": S["pkg"], "portfolio_ids": ids, "formats": "pptx"},
                 files={"template": ("brand.pptx", b"not a pptx")})
    assert r.status_code == 400


def test_11_readonly_cannot_download_drafts(api, H):
    outs = _ok(api.get("/api/outputs", headers=H["readonly"], params={"package_id": S["pkg"]}))
    assert outs
    assert api.get(f"/api/outputs/{outs[0]['id']}/download", headers=H["readonly"]).status_code == 403


def test_12_approve_and_publish(api, H):
    pkg = _ok(api.post(f"/api/packages/{S['pkg']}/advance", headers=H["analyst"], json={"comment": "Analyst sign-off"}))
    assert pkg["status"] == "analyst_approved"
    # analyst cannot publish; reviewer can
    assert api.post(f"/api/packages/{S['pkg']}/advance", headers=H["analyst"], json={}).status_code in (403, 409)
    pkg = _ok(api.post(f"/api/packages/{S['pkg']}/advance", headers=H["reviewer"], json={"comment": "Reviewed and published"}))
    assert pkg["status"] == "published"
    outs = _ok(api.get("/api/outputs", headers=H["readonly"], params={"package_id": S["pkg"]}))
    assert any(o["status"] == "published" for o in outs)
    pub = next(o for o in outs if o["status"] == "published")
    assert api.get(f"/api/outputs/{pub['id']}/download", headers=H["readonly"]).status_code == 200
    b = _ok(api.post(f"/api/packages/{S['pkg']}/bundle", headers=H["readonly"]))
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/outputs/{b['id']}/download", headers=H["readonly"]).content))
    assert "manifest.json" in z.namelist()


def test_13_published_package_is_frozen(api, H, client_id):
    r = api.post("/api/reports/upload", headers=H["analyst"], data={"client_id": client_id, "package_id": S["pkg"]},
                 files=[("files", ("x.csv", b"a,b\n1,2\n"))])
    assert r.status_code == 409


def test_14_audit_trail(api, H):
    logs = _ok(api.get("/api/admin/audit-logs", headers=H["admin"], params={"limit": 500}))
    items = logs["items"] if isinstance(logs, dict) else logs
    actions = {l["action"] for l in items}
    for a in ("report.uploaded", "package.advanced", "insight.approved", "presentation.generated", "benchmark.dataset_approved"):
        assert any(x.startswith(a.split(".")[0]) for x in actions), (a, sorted(actions))


def test_15_template_run_exceptions_are_explained(api, H):
    run = _ok(api.get(f"/api/templates/runs/{S['template_run']['id']}", headers=H["analyst"]))
    assert run["status"] == "completed_with_exceptions" and run["validation"]["cells_written"] > 100
    serious = [e for e in run["exceptions"] if e["severity"] != "info"]
    # only gross returns are missing (JPM and Barclays report net only): cells cleared, never estimated
    assert serious and all(e["check_code"] == "value_missing" and "Gross" in e["message"] and "not estimated" in e["message"] for e in serious)
    assert not run["validation"]["structure"]["issues"] and not run["validation"]["template_checks"]


def test_16_client_dashboard(api, H, client_id):
    d = _ok(api.get(f"/api/clients/{client_id}/dashboard", headers=H["analyst"]))
    assert d["base_currency"] == "USD"
    ports = {p["name"]: p for p in d["portfolios"]}
    with_data = [p for p in d["portfolios"] if p["status"] == "ok"]
    assert len(with_data) == 3, d["portfolios"]
    # SAR portfolio converted with the approved FX rate; the total is the sum of converted values, nothing estimated
    assert ports["Barclays GCC Income"]["value_currency"] == "USD" and ports["Barclays GCC Income"]["local_currency"] == "SAR"
    assert abs(d["totals"]["value"] - sum(p["value"] for p in with_data)) < 0.01
    assert d["totals"]["complete"] is True
    assert abs(sum(d["totals"]["allocation"].values()) - 1) < 0.02
    assert all(p["is_synthetic"] for p in with_data)
    assert d["packages"] and d["packages"][0]["status"] == "published"
    # read-only users see the figures because the package is published, but no raw uploads
    ro = _ok(api.get(f"/api/clients/{client_id}/dashboard", headers=H["readonly"]))
    assert len([p for p in ro["portfolios"] if p["status"] == "ok"]) == 3 and ro["recent_uploads"] == []
    # client isolation
    assert api.get(f"/api/clients/{client_id}/dashboard", headers=H["outsider"]).status_code in (403, 404)


def test_17_client_code_generated_and_kept(api, H):
    r = api.post("/api/clients", headers=H["admin"], json={"name": "Al Hanaky Test (SYNTHETIC)", "base_currency": "USD"})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["code"] == "AL-HANAKY-TEST-SYNTH"
    r2 = api.post("/api/clients", headers=H["admin"], json={"name": "Al Hanaky Test SYNTHETIC-extra name"})
    assert r2.json()["code"] == "AL-HANAKY-TEST-SY-2"  # same first 20 characters: made unique, never a clash
    api.put(f"/api/clients/{c['id']}", headers=H["admin"], json={"name": c["name"], "base_currency": "SAR", "aliases": ["Hanaky FO"]})
    u = api.put(f"/api/clients/{c['id']}", headers=H["admin"], json={"name": c["name"], "base_currency": "SAR", "risk_profile": "moderate"}).json()
    assert u["code"] == c["code"] and u["aliases"] == ["Hanaky FO"] and u["risk_profile"] == "moderate"
    assert api.post("/api/clients", headers=H["admin"], json={"name": c["name"]}).status_code == 409
