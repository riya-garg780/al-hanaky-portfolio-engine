"""Main screens: clients with AUM, reports per client, automatic processing, Excel filling, comparison and benchmarks.
All files are SYNTHETIC fixtures."""
from __future__ import annotations

from tests.conftest import fixture_bytes

FILES = ["SYNTHETIC_JPM_Statement_Q3_2026.pdf", "SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx", "SYNTHETIC_Barclays_Valuation_Q3_2026.csv"]
state: dict = {}


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def test_01_create_client_with_aum(api, H):
    c = _ok(api.post("/api/clients", headers=H["admin"], json={"name": "Simple Flow Client (SYNTHETIC)", "client_type": "family_office",
                                                                "aum": "125000000", "base_currency": "USD"}))
    assert float(c["aum"]) == 125_000_000
    state["cid"] = c["id"]


def test_02_upload_reports_processed_automatically(api, H):
    cid = state["cid"]
    files = [("files", (n, fixture_bytes(n))) for n in FILES] + [("files", ("notes.docx", b"PK\x03\x04 not a report"))]
    out = _ok(api.post(f"/api/simple/clients/{cid}/reports", headers=H["admin"], files=files))
    assert [o["status"] for o in out] == ["uploaded", "uploaded", "uploaded", "rejected"]
    assert "not supported" in out[3]["error"]
    again = _ok(api.post(f"/api/simple/clients/{cid}/reports", headers=H["admin"], files=[("files", (FILES[0], fixture_bytes(FILES[0])))]))
    assert again[0]["status"] == "rejected" and "already uploaded" in again[0]["error"]
    reps = _ok(api.get(f"/api/simple/clients/{cid}/reports", headers=H["admin"]))
    assert len(reps) == 3 and all(r["status"] == "committed" for r in reps), [(r["filename"], r["status"], r["error"]) for r in reps]
    by = {r["filename"]: r for r in reps}
    jpm = by[FILES[0]]
    assert jpm["bank"] == "J.P. Morgan" and jpm["currency"] == "USD" and jpm["period_end"] == "2026-09-30"
    assert jpm["figures"]["closing_value"] > 0
    state["reports"] = {n: by[n]["id"] for n in FILES}


def test_03_report_detail_has_sources(api, H):
    d = _ok(api.get(f"/api/simple/reports/{state['reports'][FILES[0]]}", headers=H["admin"]))
    closing = [v for v in d["values"] if v["field"] and "Closing" in v["field"]]
    assert closing and closing[0]["page"] and closing[0]["accepted"]
    assert d["holdings"]


def test_04_correct_value_keeps_original(api, H):
    d = _ok(api.get(f"/api/simple/reports/{state['reports'][FILES[0]]}", headers=H["admin"]))
    v = next(v for v in d["values"] if v["field"] and "Closing" in v["field"])
    assert api.put(f"/api/simple/values/{v['id']}", headers=H["admin"], json={"value": "1", "reason": ""}).status_code == 400
    _ok(api.put(f"/api/simple/values/{v['id']}", headers=H["admin"], json={"value": str(v["value"] + 1), "reason": "test correction"}))
    d2 = _ok(api.get(f"/api/simple/reports/{state['reports'][FILES[0]]}", headers=H["admin"]))
    v2 = next(x for x in d2["values"] if x["id"] == v["id"])
    assert v2["value"] == v["value"] and v2["corrected"] == v["value"] + 1
    assert d2["figures"]["closing_value"] == v["value"] + 1
    _ok(api.put(f"/api/simple/values/{v['id']}", headers=H["admin"], json={"value": str(v["value"]), "reason": "undo test correction"}))


def test_05_excel_fill_from_selected_report(api, H):
    cid = state["cid"]
    t = _ok(api.post(f"/api/simple/clients/{cid}/excel", headers=H["admin"],
                     files={"file": ("SYNTHETIC_Alpha_Quarterly_Template.xlsx", fixture_bytes("SYNTHETIC_Alpha_Quarterly_Template.xlsx"))}))
    assert t["fields"]
    r = _ok(api.post(f"/api/simple/excel/{t['id']}/fill", headers=H["admin"], json={"report_ids": list(state["reports"].values())}))
    assert r["output"]["filename"].endswith(".xlsx") and r["filled"]
    assert all(f["source"] for f in r["filled"])
    lst = _ok(api.get(f"/api/simple/clients/{cid}/excel", headers=H["admin"]))
    assert lst[0]["fills"][0]["output"]["id"] == r["output"]["id"]
    dl = api.get(f"/api/outputs/{r['output']['id']}/download", headers=H["admin"])
    assert dl.status_code == 200 and dl.content[:2] == b"PK"


def test_06_compare_reports_and_benchmark(api, H):
    cid = state["cid"]
    ids = [state["reports"][FILES[0]], state["reports"][FILES[1]]]
    v = _ok(api.post(f"/api/simple/clients/{cid}/compare", headers=H["admin"], json={"report_ids": ids}))
    assert len(v["columns"]) == 2 and v["rows"] and v["benchmark"] == []
    total = next(r for r in v["rows"] if r["metric"] == "total_value")
    assert all(x and x > 0 for x in total["values"])
    bms = _ok(api.get(f"/api/simple/benchmarks?client_id={cid}", headers=H["admin"]))
    sp = next(b for b in bms if b["code"] == "SP500")
    assert api.post(f"/api/simple/benchmarks/{sp['id']}/data", headers=H["admin"], data={"source": ""},
                    files={"file": ("b.csv", b"date,return\n")}).status_code == 400
    up = _ok(api.post(f"/api/simple/benchmarks/{sp['id']}/data", headers=H["admin"], data={"source": "SYNTHETIC test file"},
                      files={"file": ("SYNTHETIC_benchmark_levels.csv", fixture_bytes("SYNTHETIC_benchmark_levels.csv"))}))
    assert up["has_data"] and up["rows"] == 25
    v = _ok(api.post(f"/api/simple/clients/{cid}/compare", headers=H["admin"], json={"report_ids": ids, "benchmark_id": sp["id"]}))
    assert len(v["benchmark"]) == 2 and v["benchmark"][0]["benchmark_return"] is not None
    b0 = v["benchmark"][0]
    assert abs(b0["difference"] - (b0["report_return"] - b0["benchmark_return"])) < 1e-9
    for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF")):
        e = _ok(api.post(f"/api/simple/clients/{cid}/compare/export", headers=H["admin"], json={"report_ids": ids, "benchmark_id": sp["id"], "format": fmt}))
        assert api.get(f"/api/outputs/{e['id']}/download", headers=H["admin"]).content[:len(magic)] == magic
    assert api.post(f"/api/simple/clients/{cid}/compare", headers=H["admin"], json={"report_ids": ids[:1]}).status_code == 400
    # SAR report vs USD report: the exchange rate must be supplied, never assumed
    mixed = [state["reports"][FILES[0]], state["reports"][FILES[2]]]
    need = _ok(api.post(f"/api/simple/clients/{cid}/compare", headers=H["admin"], json={"report_ids": mixed, "currency": "EUR"}))
    assert need["currency"] == "EUR" and {"from_currency": "SAR", "to_currency": "EUR", "date": "2026-09-30"} in need["needs_fx"]
    assert api.post(f"/api/simple/clients/{cid}/compare/export", headers=H["admin"], json={"report_ids": mixed, "currency": "EUR", "format": "xlsx"}).status_code == 409
    assert api.post("/api/simple/fx", headers=H["admin"], json={**need["needs_fx"][0], "rate": "0.2666", "source": ""}).status_code == 400
    for n in need["needs_fx"]:
        _ok(api.post("/api/simple/fx", headers=H["admin"], json={**n, "rate": "0.25" if n["from_currency"] == "SAR" else "0.93", "source": "SYNTHETIC test rate"}))
    v = _ok(api.post(f"/api/simple/clients/{cid}/compare", headers=H["admin"], json={"report_ids": mixed, "currency": "EUR"}))
    total = next(r for r in v["rows"] if r["metric"] == "total_value")["values"]
    assert "needs_fx" not in v and v["currency"] == "EUR" and total[0] > 0 and total[1] > 0
    in_sar = _ok(api.post(f"/api/simple/clients/{cid}/compare", headers=H["admin"], json={"report_ids": mixed, "currency": "SAR"}))
    assert in_sar["currency"] == "SAR"
    custom = _ok(api.post("/api/simple/benchmarks", headers=H["admin"], json={"name": "House Policy Mix", "client_id": cid}))
    assert not custom["has_data"]


def test_07_dashboard_counts(api, H):
    s = _ok(api.get("/api/simple/summary", headers=H["admin"]))
    row = next(c for c in s["clients"] if c["id"] == state["cid"])
    assert row["reports"] == 3 and row["aum"] == 125_000_000
    assert s["counts"]["excel_files"] >= 1 and s["counts"]["comparisons"] >= 2 and s["counts"]["clients"] >= 2


def test_08_isolation(api, H):
    assert api.get(f"/api/simple/clients/{state['cid']}/reports", headers=H["outsider"]).status_code in (403, 404)
    assert api.delete(f"/api/simple/clients/{state['cid']}", headers=H["analyst"]).status_code == 403


def test_09_delete_report_and_client(api, H, db):
    cid = state["cid"]
    rid = state["reports"][FILES[2]]
    _ok(api.delete(f"/api/simple/reports/{rid}", headers=H["admin"]))
    assert len(_ok(api.get(f"/api/simple/clients/{cid}/reports", headers=H["admin"]))) == 2
    _ok(api.delete(f"/api/simple/clients/{cid}", headers=H["admin"]))
    assert api.get(f"/api/clients/{cid}", headers=H["admin"]).status_code == 404
    from app.models import AuditLog
    from sqlalchemy import select
    assert db.execute(select(AuditLog).where(AuditLog.action == "client.deleted")).scalars().first()
