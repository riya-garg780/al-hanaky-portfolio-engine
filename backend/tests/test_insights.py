"""AI insight grounding and provider gating. The Anthropic API is never contacted: calls are mocked."""
import json
from types import SimpleNamespace

import pytest

from app.models import PlatformSetting
from app.services import insights, llm

EVIDENCE = {"E1": {"values": [0.0246], "label": "JPM TWR"}, "E2": {"values": [26727125.0], "label": "JPM total value"}}


def test_grounded_numbers_accepted_and_fabricated_rejected():
    ok, rej = llm.validate_statements([
        {"text": "The JPM portfolio returned 2.46% in the quarter.", "evidence": ["E1"]},
        {"text": "Total value was 26.7m.", "evidence": ["E2"]},
        {"text": "The portfolio returned 4.10% in the quarter.", "evidence": ["E1"]},
        {"text": "Value was 26,727,125.", "evidence": ["E9"]},
        {"text": "Returns were strong in 2026.", "evidence": ["E1"]},
    ], EVIDENCE)
    assert [s["text"][:20] for s in ok] == ["The JPM portfolio re", "Total value was 26.7", "Returns were strong "]
    reasons = [r["rejection"] for r in rej]
    assert any("figures not found" in r for r in reasons) and any("no valid evidence" in r for r in reasons)


def test_dates_are_not_treated_as_figures():
    ok, rej = llm.validate_statements([{"text": "Closing value on 2026-09-30 (Q3 2026, 30 Sep 2026) was 26.7m.", "evidence": ["E2"]}], EVIDENCE)
    assert ok and not rej


def _set(db, **kv):
    for k, v in kv.items():
        row = db.get(PlatformSetting, k)
        if row:
            row.value = v
        else:
            db.add(PlatformSetting(key=k, value=v))
    db.flush()


def test_llm_disabled_by_default(db):
    with pytest.raises(llm.LLMUnavailable):
        llm.structured_call(db, "s", "u", {"type": "object"}, purpose="insight")


def test_client_data_permission_required(db, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-real")
    _set(db, **{"ai.enabled": True, "ai.provider": "anthropic", "ai.allow_client_data": False})
    with pytest.raises(llm.LLMUnavailable, match="not permitted"):
        llm.structured_call(db, "s", "u", {"type": "object"}, purpose="insight")
    db.rollback()


class FakeMessages:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def create(self, **kw):
        self.calls.append(kw)
        return self.resp


def _fake_client(resp):
    m = FakeMessages(resp)
    return SimpleNamespace(beta=SimpleNamespace(messages=m)), m


@pytest.mark.parametrize("stop,expect_error", [("refusal", True), ("max_tokens", True), ("end_turn", False)])
def test_structured_call_handles_stop_reasons(db, monkeypatch, stop, expect_error):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-real")
    _set(db, **{"ai.enabled": True, "ai.provider": "anthropic", "ai.allow_client_data": True})
    resp = SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=json.dumps({"a": 1}))])
    client, msgs = _fake_client(resp)
    monkeypatch.setattr(llm, "_client", lambda: client)
    if expect_error:
        with pytest.raises(llm.LLMUnavailable):
            llm.structured_call(db, "s", "u", {"type": "object"}, purpose="insight")
    else:
        assert llm.structured_call(db, "s", "u", {"type": "object"}, purpose="insight") == {"a": 1}
        kw = msgs.calls[0]
        assert kw["output_config"]["format"]["type"] == "json_schema" and "thinking" not in kw
    db.rollback()


def test_llm_output_is_validated_before_use(db, monkeypatch, api, H):
    """Even if the model invents a number, it never reaches the response."""
    alpha = next(c for c in api.get("/api/clients", headers=H["analyst"]).json() if c["name"] == "Synthetic Family Office Alpha")
    ports = [p["id"] for p in api.get("/api/portfolios", headers=H["analyst"], params={"client_id": alpha["id"]}).json()][:2]
    try:
        ctx = insights.build_context(db, alpha["id"], ports, None, "USD", "reported")
    except Exception as exc:  # no committed data when run in isolation
        pytest.skip(f"requires committed data from the e2e flow: {exc}")
    base = insights.compose(db, "Why did they differ?", ctx)
    eid = next(iter(base["evidence"]))
    fake = {k: [] for k in ("source_facts", "calculated_results", "interpretations", "assumptions", "limitations", "recommendations")}
    fake["interpretations"] = [{"text": "Returns differed by 37.5% because of luck.", "evidence": [eid]},
                               {"text": "Methodologies differ between managers.", "evidence": [eid]}]
    fake["recommendations"] = [{"text": "Buy 1,000,000 of X.", "evidence": []}]
    monkeypatch.setattr(insights, "structured_call", lambda *a, **k: fake)
    out, provider = insights.answer(db, "Why did they differ?", ctx)
    texts = [s["text"] for sec in out["sections"].values() for s in sec]
    assert provider == "anthropic"
    assert "Methodologies differ between managers." in texts
    assert not any("37.5%" in t or "1,000,000" in t for t in texts)
    assert len(out["llm"]["rejected_statements"]) == 2


def test_deterministic_answer_sections_and_citations(db, api, H):
    alpha = next(c for c in api.get("/api/clients", headers=H["analyst"]).json() if c["name"] == "Synthetic Family Office Alpha")
    ports = [p["id"] for p in api.get("/api/portfolios", headers=H["analyst"], params={"client_id": alpha["id"]}).json()]
    try:
        ctx = insights.build_context(db, alpha["id"], ports, None, "USD", "reported")
    except Exception as exc:
        pytest.skip(f"requires committed data from the e2e flow: {exc}")
    for q in ("Which portfolio performed better?", "Which portfolio has higher risk?", "Explain the fee impact",
              "Summarize this for the Investment Committee"):
        out, provider = insights.answer(db, q, ctx)
        assert provider == "deterministic" and out["review_required"]
        assert set(out["sections"]) == {"source_facts", "calculated_results", "interpretations", "assumptions", "limitations", "recommendations"}
        cited = [s for sec in ("source_facts", "calculated_results") for s in out["sections"][sec]]
        assert cited and all(s["evidence"] for s in cited)
        assert not out.get("validation_warnings"), out.get("validation_warnings")
        for e in out["evidence"].values():
            assert e.get("source"), "every evidence item must carry its source"
