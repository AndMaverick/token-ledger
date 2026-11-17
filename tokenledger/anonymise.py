"""Anonymise a usage export so it can be shared as a case study. Local only, standard library only.

What changes: workload and team names become neutral pseudonyms ranked by spend, and an optional
scale factor multiplies every token count, request count and cost. What survives: shares, ratios,
cache hit rates, growth, trends, model names and dates. A scale factor hides absolute size but
leaves every percentage and every relative comparison exactly as measured.

The mapping from pseudonyms back to the real names is returned so you can keep it, and never
needs to be shared. Rows with no cost are dropped and counted, because they carry no spend.
"""
from __future__ import annotations

import math
from dataclasses import replace
from typing import Any, Dict, List, Tuple

from .ingest import UNASSIGNED, UNTAGGED, Record


def _letters(i: int) -> str:
    s, n = "", i + 1
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _names(records: List[Record], attr: str, prefix: str, keep: str) -> Dict[str, str]:
    spend: Dict[str, float] = {}
    for r in records:
        key = getattr(r, attr)
        spend[key] = spend.get(key, 0.0) + (r.cost or 0.0)
    ordered = sorted((k for k in spend if k != keep), key=lambda k: (-spend[k], k))
    return {k: f"{prefix}-{_letters(i)}" for i, k in enumerate(ordered)}


def anonymise(records: List[Record], scale: float = 1.0) -> Tuple[List[Record], Dict[str, Any]]:
    """Return (anonymised records, key). The key maps each pseudonym back to the original."""
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("--scale must be a number greater than zero")
    priced = [r for r in records if r.cost is not None]
    if not priced:
        raise ValueError("no priced records to anonymise: supply a cost column or a prices file")
    workloads = _names(priced, "workload", "workload", UNTAGGED)
    teams = _names(priced, "team", "team", UNASSIGNED)
    out: List[Record] = []
    for r in priced:
        n_out = float(round(r.output_tokens * scale))
        out.append(
            replace(
                r,
                workload=workloads.get(r.workload, r.workload),
                team=teams.get(r.team, r.team),
                input_tokens=float(round(r.input_tokens * scale)),
                cached_input_tokens=float(round(r.cached_input_tokens * scale)),
                cache_write_tokens=float(round(r.cache_write_tokens * scale)),
                cache_write_1h_tokens=float(round(r.cache_write_1h_tokens * scale)),
                output_tokens=n_out,
                reasoning_tokens=min(float(round(r.reasoning_tokens * scale)), n_out),
                requests=float(round(r.requests * scale)),
                cost=round((r.cost or 0.0) * scale, 6),
            )
        )
    key: Dict[str, Any] = {
        "scale": scale,
        "workloads": {v: k for k, v in workloads.items()},
        "teams": {v: k for k, v in teams.items()},
        "rows_dropped_without_cost": len(records) - len(priced),
    }
    return out, key
