"""Configurable LLM integration (Anthropic Claude). Disabled unless an administrator enables it.

The LLM is never used for calculations. It may (a) phrase commentary from a pre-computed evidence pack and
(b) suggest metric mappings for unmapped labels. All outputs pass a validation layer and analyst review.
"""
from __future__ import annotations

import json
import os
import re

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import PlatformSetting

DEFAULT_SETTINGS = {
    "ai.enabled": False,
    "ai.provider": "none",
    "ai.allow_client_data": False,
    "ai.allow_mapping_suggestions": False,
    "ai.effort": "high",
}


def setting(db: Session, key: str):
    row = db.get(PlatformSetting, key)
    return row.value if row else DEFAULT_SETTINGS.get(key)


class LLMUnavailable(Exception):
    pass


def provider_status(db: Session) -> dict:
    enabled, prov = setting(db, "ai.enabled"), setting(db, "ai.provider")
    key = bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))
    return {"enabled": bool(enabled), "provider": prov, "credentials_present": key,
            "allow_client_data": bool(setting(db, "ai.allow_client_data")),
            "allow_mapping_suggestions": bool(setting(db, "ai.allow_mapping_suggestions")),
            "model": get_settings().ai_model, "usable": bool(enabled) and prov == "anthropic" and key}


def _client():
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover
        raise LLMUnavailable("anthropic package not installed") from exc
    return anthropic.Anthropic()


def structured_call(db: Session, system: str, user: str, schema: dict, purpose: str) -> dict:
    st = provider_status(db)
    if not st["usable"]:
        raise LLMUnavailable("AI provider is not enabled/configured by an administrator")
    if purpose == "insight" and not st["allow_client_data"]:
        raise LLMUnavailable("Sending client data to the AI provider is not permitted by platform settings")
    if purpose == "mapping" and not st["allow_mapping_suggestions"]:
        raise LLMUnavailable("AI mapping suggestions are disabled in platform settings")
    import anthropic

    client = _client()
    try:
        resp = client.beta.messages.create(
            model=get_settings().ai_model, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": setting(db, "ai.effort") or "high", "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
    except anthropic.RateLimitError as exc:
        raise LLMUnavailable(f"AI provider rate limited: {exc}") from exc
    except anthropic.APIStatusError as exc:
        raise LLMUnavailable(f"AI provider error {exc.status_code}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMUnavailable("AI provider unreachable") from exc
    if resp.stop_reason == "refusal":
        raise LLMUnavailable("AI provider declined the request")
    if resp.stop_reason == "max_tokens":
        raise LLMUnavailable("AI response truncated")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if not text:
        raise LLMUnavailable("Empty AI response")
    return json.loads(text)


# ------------------------------------------------------------------ grounding validation
NUM_RE = re.compile(r"(?<![\w.])[-+]?\(?\d[\d,]*(?:\.\d+)?\)?\s?(?:%|pp|bps|m|mn|bn|k)?(?![\w])", re.I)


DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b|"
                     r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}\b|"
                     r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}\b|\bQ[1-4]\s?\d{4}\b", re.I)


def _numbers(text: str) -> list[tuple[float, str, int, str]]:
    """Figures in a statement as (value, unit, decimals, token). Dates and quarter labels are not figures."""
    out = []
    text = DATE_RE.sub(" ", text or "")
    for m in NUM_RE.finditer(text):
        tok = m.group(0).strip()
        neg = tok.startswith("(") and tok.endswith(")") or tok.startswith("-")
        raw = tok.strip("()+-").replace(",", "")
        unit = re.search(r"(%|pp|bps|mn|bn|m|k)$", raw, re.I)
        num = raw[: unit.start()].strip() if unit else raw
        num = num.rstrip(")")
        try:
            v = float(num)
        except ValueError:
            continue
        dec = len(num.split(".")[1]) if "." in num else 0
        out.append((-v if neg else v, unit.group(1).lower() if unit else "", dec, tok.strip("()")))
    return out


_SCALE = {"%": 100.0, "pp": 100.0, "bps": 10000.0, "m": 1e-6, "mn": 1e-6, "bn": 1e-9, "k": 1e-3}


def number_is_grounded(value: float, unit: str, evidence_values: list[float], decimals: int | None = None) -> bool:
    """A figure is grounded if some evidence value, expressed in the figure's unit and rounded to the figure's
    displayed precision, equals it (sign-insensitive, because prose says 'lower by 1.2%' for a -1.2% difference)."""
    scales = [_SCALE[unit]] if unit in _SCALE else [1.0, 100.0]
    for e in evidence_values:
        if e is None:
            continue
        for sc in scales:
            ev = abs(e * sc)
            if decimals is not None:
                tol = 0.5 * 10 ** (-decimals) + 1e-9
                if decimals == 0 and ev >= 1000:
                    tol = max(tol, ev * 0.0005)  # whole-number amounts may be rounded in prose
            else:
                tol = max(ev * 0.006, 1e-4)
            if abs(abs(value) - ev) <= tol:
                return True
    return False


def validate_statements(statements: list[dict], evidence: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """Keep statements whose cited evidence exists and whose numbers all appear in that evidence."""
    ok, rejected = [], []
    for s in statements:
        refs = [r for r in s.get("evidence", []) if r in evidence]
        if not refs:
            rejected.append({**s, "rejection": "no valid evidence reference"})
            continue
        ev_vals = [v for r in refs for v in evidence[r].get("values", [])]
        # figures that are part of names in the cited evidence (e.g. 'S&P 500', 'Treasury 4.25% 2030') are not claims
        ev_text = " ".join(str(evidence[r].get(k) or "") for r in refs for k in ("label", "display", "portfolio"))
        bad = [tok for v, u, dec, tok in _numbers(s.get("text", ""))
               if not (u == "" and v.is_integer() and 1900 <= v <= 2100)
               and not number_is_grounded(v, u, ev_vals, dec)
               and not re.search(r"(?<![\d.])" + re.escape(tok) + r"(?![\d])", ev_text)]
        if bad:
            rejected.append({**s, "rejection": f"figures not found in cited evidence: {bad}"})
            continue
        ok.append({**s, "evidence": refs})
    return ok, rejected
