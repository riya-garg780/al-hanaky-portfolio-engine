"""Performance attribution (Brinson-Fachler) and difference decomposition.

Effects are only produced from supplied data. Where a component cannot be measured it is reported as
part of an explicitly labelled residual — no causal claims are made.
"""
from __future__ import annotations


def brinson_fachler(wp: dict[str, float], rp: dict[str, float | None], wb: dict[str, float], rb: dict[str, float]) -> dict:
    """Segment-level allocation, selection and interaction effects.

    If portfolio segment returns (rp) are missing for a segment, its selection/interaction effects
    cannot be measured and are folded into `residual`.
    """
    Rb = sum(wb.get(k, 0.0) * rb.get(k, 0.0) for k in wb)
    segments = sorted(set(wp) | set(wb))
    rows, alloc_t, sel_t, inter_t = [], 0.0, 0.0, 0.0
    unmeasured = []
    for k in segments:
        w_p, w_b, r_b = wp.get(k, 0.0), wb.get(k, 0.0), rb.get(k)
        if r_b is None:
            unmeasured.append(k)
            continue
        alloc = (w_p - w_b) * (r_b - Rb)
        r_p = rp.get(k)
        sel = w_b * (r_p - r_b) if r_p is not None else None
        inter = (w_p - w_b) * (r_p - r_b) if r_p is not None else None
        alloc_t += alloc
        sel_t += sel or 0.0
        inter_t += inter or 0.0
        if r_p is None:
            unmeasured.append(k)
        rows.append({"segment": k, "portfolio_weight": w_p, "benchmark_weight": w_b, "portfolio_return": r_p,
                     "benchmark_return": r_b, "allocation": alloc, "selection": sel, "interaction": inter})
    return {"benchmark_return": Rb, "segments": rows, "allocation": alloc_t, "selection": sel_t, "interaction": inter_t,
            "unmeasured_segments": unmeasured}


def decompose_difference(total_diff: float, measured: dict[str, float | None]) -> dict:
    """Split a return difference into measured components and an explicit residual."""
    comps = {k: v for k, v in measured.items() if v is not None}
    residual = total_diff - sum(comps.values())
    return {"total_difference": total_diff, "components": comps,
            "residual": residual, "residual_label": "Security selection & other unexplained effects (residual)"}
