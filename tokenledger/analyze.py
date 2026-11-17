"""Unit economics and findings. Pure functions, standard library only.

Every figure is computed from the records supplied. Nothing is estimated from outside data.
Projections are plain extrapolations of trailing months and are labelled as such. Sums use
``math.fsum`` so totals do not drift with row order.
"""
from __future__ import annotations

import calendar
import datetime as dt
import math
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from .ingest import UNASSIGNED, UNTAGGED, Record

DEFAULT_THRESHOLDS: Dict[str, Any] = {
    "model_concentration": 0.70,     # one model's share of priced spend
    "workload_concentration": 0.50,  # one workload's share of priced spend
    "untagged_share": 0.20,          # spend that cannot be attributed to a workload
    "monthly_growth": 0.10,          # trailing month-on-month growth
    "outcome_coverage_target": 0.80,  # share of spend that should have an outcome measure
    "reconcile_tolerance": 0.02,     # allowed gap between computed spend and the invoice
    "min_history_months": 4,         # complete months needed before projections are treated as steady
    # Scorecard cut-offs: the value needed to reach tier 1, 2, 3 and 4 of each dimension.
    "attribution_cuts": (0.5, 0.7, 0.85, 0.95),   # share of spend carrying a workload tag
    "ownership_cuts": (0.5, 0.7, 0.85, 0.95),     # share of spend with a named team
    "outcome_cuts": (0.2, 0.4, 0.6, 0.8),         # share of spend with a cost per outcome
    "concentration_cuts": (0.5, 0.6, 0.7, 0.85),  # top model share below each earns tiers 4, 3, 2, 1
}
CUT_KEYS = ("attribution_cuts", "ownership_cuts", "outcome_cuts", "concentration_cuts")


def _month(d: dt.date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _safe_div(a: float, b: float) -> Optional[float]:
    return a / b if b else None


def _group(records: List[Record], keyfn: Callable[[Record], str]) -> Dict[str, Dict[str, float]]:
    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for r in records:
        b = buckets[keyfn(r)]
        b["cost"].append(r.cost or 0.0)
        b["input"].append(r.input_tokens)
        b["cached"].append(r.cached_input_tokens)
        b["cache_write"].append(r.cache_write_tokens + r.cache_write_1h_tokens)
        b["output"].append(r.output_tokens)
        b["reasoning"].append(r.reasoning_tokens)
        b["requests"].append(r.requests)
    return {k: {f: math.fsum(v) for f, v in b.items()} for k, b in buckets.items()}


def _complete_months(records: List[Record]) -> List[str]:
    months = sorted({_month(r.date) for r in records})
    last = max(r.date for r in records)
    last_day = calendar.monthrange(last.year, last.month)[1]
    if len(months) >= 2 and last.day != last_day:
        months = months[:-1]  # drop a partial final month when there is a complete one to use
    return months


def _add_months(d: dt.date, n: int) -> dt.date:
    idx = d.year * 12 + (d.month - 1) + n
    y, m = divmod(idx, 12)
    return dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def _exhaust_date(remaining: float, base_rate: float, growth: float, base_month: str, last: dt.date) -> Optional[dt.date]:
    """Day the remaining budget is used up, walking calendar months from the day after ``last``.

    Spend in each month is ``base_rate`` compounded by ``growth`` for every month after
    ``base_month`` (the latest complete month), spread evenly across that month's days.
    """
    if remaining <= 0:
        return last
    if base_rate <= 0:
        return None
    by, bm = int(base_month[:4]), int(base_month[5:])
    cursor = last + dt.timedelta(days=1)
    for _ in range(240):
        dim = calendar.monthrange(cursor.year, cursor.month)[1]
        idx = (cursor.year * 12 + cursor.month) - (by * 12 + bm)
        rate = base_rate * (1 + growth) ** max(idx, 0)
        days_left = dim - cursor.day + 1
        part = rate * days_left / dim
        if remaining <= part:
            return cursor + dt.timedelta(days=int(remaining / (rate / dim)))
        remaining -= part
        cursor = dt.date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
    return None


def _validate_thresholds(th: Dict[str, Any]) -> None:
    for key in CUT_KEYS:
        cuts = th[key]
        if len(cuts) != 4 or any(not isinstance(c, (int, float)) for c in cuts) or list(cuts) != sorted(cuts):
            raise ValueError(f"threshold '{key}' must be four ascending numbers")


Unpriced = Union[int, Dict[str, int]]


def analyze(
    records: List[Record],
    outcomes: Optional[Dict[str, float]] = None,
    budget: Optional[float] = None,
    fy_start: Optional[dt.date] = None,
    scenario: Optional[Dict[str, Any]] = None,
    thresholds: Optional[Dict[str, Any]] = None,
    unpriced_rows: Unpriced = 0,
    reconcile: Optional[float] = None,
) -> Dict[str, Any]:
    th = dict(DEFAULT_THRESHOLDS)
    th.update(thresholds or {})
    _validate_thresholds(th)
    reasons: Dict[str, int] = dict(unpriced_rows) if isinstance(unpriced_rows, dict) else ({} if not unpriced_rows else {"no cost and no price": int(unpriced_rows)})
    unpriced_count = sum(reasons.values())
    priced = [r for r in records if r.cost is not None]
    if not priced:
        raise ValueError("no priced records: supply a cost column or a prices file")
    if any((r.cost or 0.0) < 0 for r in priced):
        raise ValueError(
            "negative costs found (credits or refunds). Net them against the charges they relate to "
            "before analysis, because shares and unit costs are meaningless otherwise"
        )
    total_cost = math.fsum(r.cost or 0.0 for r in priced)
    total_in = math.fsum(r.input_tokens for r in priced)
    total_cached = math.fsum(r.cached_input_tokens for r in priced)
    total_cw = math.fsum(r.cache_write_tokens + r.cache_write_1h_tokens for r in priced)
    total_out = math.fsum(r.output_tokens for r in priced)
    total_reason = math.fsum(r.reasoning_tokens for r in priced)
    total_all_in = total_in + total_cached + total_cw
    first, last = min(r.date for r in priced), max(r.date for r in priced)

    by_model = _group(priced, lambda r: r.model)
    by_workload = _group(priced, lambda r: r.workload)
    by_provider = _group(priced, lambda r: r.provider)
    by_team = _group(priced, lambda r: r.team)
    by_month = _group(priced, lambda r: _month(r.date))

    def rows(g: Dict[str, Dict[str, float]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for key, v in g.items():
            all_in = v["input"] + v["cached"] + v["cache_write"]
            tokens = all_in + v["output"]
            out.append(
                {
                    "name": key,
                    "cost": v["cost"],
                    "share": _safe_div(v["cost"], total_cost) or 0.0,
                    "input_tokens": v["input"],
                    "cached_input_tokens": v["cached"],
                    "cache_write_tokens": v["cache_write"],
                    "output_tokens": v["output"],
                    "reasoning_tokens": v["reasoning"],
                    "output_to_input": _safe_div(v["output"], all_in),
                    "cache_hit_rate": _safe_div(v["cached"], all_in),
                    "cost_per_million_tokens": _safe_div(v["cost"], tokens / 1e6) if tokens else None,
                    "requests": v["requests"],
                }
            )
        return sorted(out, key=lambda x: (-x["cost"], x["name"]))

    models, workloads, providers = rows(by_model), rows(by_workload), rows(by_provider)
    teams = rows(by_team)
    unassigned = next((t for t in teams if t["name"] == UNASSIGNED), None)
    unassigned_share = unassigned["share"] if unassigned else 0.0
    monthly = [{"month": m, "cost": by_month[m]["cost"]} for m in sorted(by_month)]

    # Cost per outcome, only where an outcome count was supplied.
    outcomes = outcomes or {}
    for w in workloads:
        count = outcomes.get(w["name"])
        w["outcomes"] = count
        w["cost_per_outcome"] = _safe_div(w["cost"], count) if count else None

    # Run-rate and growth, from complete months only.
    cm = _complete_months(priced)
    trail = cm[-3:]
    trail_costs = [by_month[m]["cost"] for m in trail]
    base_month = cm[-1]
    run_rate = by_month[base_month]["cost"]
    note_scaled = False
    if len(cm) == 1 and last.day != calendar.monthrange(last.year, last.month)[1]:
        # A single partial month: scale the observed days up to a full month and say so.
        observed = (last - first).days + 1
        run_rate = run_rate / observed * calendar.monthrange(last.year, last.month)[1]
        note_scaled = True
    trailing_average = math.fsum(trail_costs) / len(trail_costs) if trail_costs else 0.0
    growth = None
    if len(trail_costs) >= 2 and trail_costs[0] > 0 and trail_costs[-1] > 0:
        growth = (trail_costs[-1] / trail_costs[0]) ** (1.0 / (len(trail_costs) - 1)) - 1.0
    history_months = len(cm)

    # Budget exhaustion, two simple extrapolations: the latest complete month held flat, and
    # the same month compounding at the trailing growth rate. Walked day by calendar month.
    budget_view: Optional[Dict[str, Any]] = None
    if budget and fy_start:
        fy_end = _add_months(fy_start, 12) - dt.timedelta(days=1)
        if fy_start > last:
            raise ValueError(f"--fy-start {fy_start} is after the last usage date {last}")
        if last > fy_end:
            raise ValueError(
                f"usage runs to {last}, past the financial year end {fy_end}. "
                "Set --fy-start to the start of the year being budgeted"
            )
        spent = math.fsum(r.cost or 0.0 for r in priced if r.date >= fy_start)
        remaining = budget - spent
        flat_date = _exhaust_date(remaining, run_rate, 0.0, base_month, last)
        growth_date = None
        if growth is not None and growth > 0:
            growth_date = _exhaust_date(remaining, run_rate, growth, base_month, last)
        budget_view = {
            "budget": budget,
            "fy_start": fy_start.isoformat(),
            "fy_end": fy_end.isoformat(),
            "spent_to_date": spent,
            "remaining": remaining,
            "share_used": spent / budget if budget else None,
            "flat_exhaustion": flat_date.isoformat() if flat_date else None,
            "growth_exhaustion": growth_date.isoformat() if growth_date else None,
            "flat_before_year_end": bool(flat_date and flat_date <= fy_end),
            "growth_before_year_end": bool(growth_date and growth_date <= fy_end),
            "base_month": base_month,
            "base_rate": run_rate,
            "basis": f"Extrapolation of {base_month}, the latest complete month, held flat or compounded at trailing growth. Not a forecast.",
        }

    # Concentration.
    top_model = models[0] if models else None
    hhi = round(sum((m["share"] * 100) ** 2 for m in models))
    untagged = next((w for w in workloads if w["name"] == UNTAGGED), None)
    untagged_share = untagged["share"] if untagged else 0.0

    # Outcome coverage: share of spend sitting in workloads that have an outcome measure.
    covered = math.fsum(w["cost"] for w in workloads if w["cost_per_outcome"] is not None)
    coverage = covered / total_cost if total_cost else 0.0

    # Routing scenario, entirely on the caller's assumptions.
    scenario_view = None
    if scenario:
        names = scenario.get("workloads", "all")
        share = float(scenario.get("share", 1.0))
        for key in ("input_per_million", "output_per_million"):
            if key not in scenario:
                raise ValueError(f"scenario file needs '{key}'")
        pin, pout = float(scenario["input_per_million"]), float(scenario["output_per_million"])
        if not 0 <= share <= 1:
            raise ValueError("scenario share must be between 0 and 1")
        elig = [r for r in priced if names == "all" or r.workload in names]
        cur = math.fsum(r.cost or 0.0 for r in elig) * share
        alt = math.fsum(r.all_input_tokens * pin / 1e6 + r.output_tokens * pout / 1e6 for r in elig) * share
        scenario_view = {
            "name": scenario.get("name", "Routing scenario"),
            "workloads": names,
            "share_of_volume": share,
            "alt_input_per_million": pin,
            "alt_output_per_million": pout,
            "current_cost_of_slice": cur,
            "alt_cost_of_slice": alt,
            "difference": cur - alt,
            "difference_pct_of_total": _safe_div(cur - alt, total_cost),
            "basis": "Arithmetic on the supplied prices and share, with all input tokens at the assumed input price. Quality must be tested on your own evaluation sets before any decision.",
            "note": scenario.get("note", ""),
        }

    reconciliation = None
    if reconcile is not None:
        if reconcile <= 0:
            raise ValueError("--reconcile must be the invoice total, greater than zero")
        diff = total_cost - reconcile
        reconciliation = {
            "invoice": reconcile,
            "computed": total_cost,
            "difference": diff,
            "difference_pct": diff / reconcile,
            "within_tolerance": abs(diff / reconcile) <= th["reconcile_tolerance"],
            "tolerance": th["reconcile_tolerance"],
        }

    sensitivity = _sensitivity(budget_view, run_rate, last)
    scorecard = _scorecard(th, untagged_share, unassigned_share, coverage, top_model["share"] if top_model else 0.0, budget_view)
    quality = {
        "rows": len(records),
        "unpriced_rows": unpriced_count,
        "unpriced_by_reason": reasons,
        "untagged_share": untagged_share,
        "unassigned_team_share": unassigned_share,
        "outcome_coverage": coverage,
        "history_months": history_months,
        "run_rate_scaled_from_partial_month": note_scaled,
    }

    findings = _findings(
        th, top_model, workloads, untagged_share, coverage, growth, budget_view, reasons, hhi, history_months, reconciliation
    )
    for f in findings:
        f["question"] = next((q for k, q in QUESTIONS if k in f["title"]), "")

    return {
        "period": {"first": first.isoformat(), "last": last.isoformat(), "days": (last - first).days + 1},
        "totals": {
            "cost": total_cost,
            "input_tokens": total_in,
            "cached_input_tokens": total_cached,
            "cache_write_tokens": total_cw,
            "output_tokens": total_out,
            "reasoning_tokens": total_reason,
            "output_to_input": _safe_div(total_out, total_all_in),
            "cache_hit_rate": _safe_div(total_cached, total_all_in),
            "cost_per_million_tokens": _safe_div(total_cost, (total_all_in + total_out) / 1e6),
            "records": len(records),
            "unpriced_rows": unpriced_count,
        },
        "monthly": monthly,
        "trailing": {"months": trail, "run_rate": run_rate, "run_rate_month": base_month,
                     "trailing_average": trailing_average, "monthly_growth": growth},
        "models": models,
        "workloads": workloads,
        "providers": providers,
        "teams": teams,
        "concentration": {"top_model": top_model["name"] if top_model else None,
                          "top_model_share": top_model["share"] if top_model else 0.0, "hhi": hhi},
        "untagged_share": untagged_share,
        "outcome_coverage": coverage,
        "budget": budget_view,
        "scenario": scenario_view,
        "reconciliation": reconciliation,
        "sensitivity": sensitivity,
        "scorecard": scorecard,
        "data_quality": quality,
        "findings": findings,
        "thresholds": {k: (list(v) if isinstance(v, tuple) else v) for k, v in th.items()},
    }


def _findings(
    th: Dict[str, Any],
    top_model: Optional[Dict[str, Any]],
    workloads: List[Dict[str, Any]],
    untagged_share: float,
    coverage: float,
    growth: Optional[float],
    budget_view: Optional[Dict[str, Any]],
    reasons: Dict[str, int],
    hhi: int,
    history_months: int,
    recon: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def add(sev: str, title: str, detail: str, evidence: List[str]) -> None:
        out.append({"id": f"F{len(out) + 1}", "severity": sev, "title": title, "detail": detail, "evidence": evidence})

    if recon and not recon["within_tolerance"]:
        direction = "above" if recon["difference"] > 0 else "below"
        add(
            "high",
            "Computed spend does not reconcile to the invoice",
            f"Computed spend is {abs(recon['difference_pct']) * 100:.1f}% {direction} the invoice total.",
            [f"computed {recon['computed']:,.2f} against invoice {recon['invoice']:,.2f}",
             f"tolerance {recon['tolerance'] * 100:.0f}%"],
        )
    if budget_view and budget_view["flat_before_year_end"]:
        add(
            "high",
            "Budget is exhausted before the financial year ends at the current run-rate",
            f"At the latest complete month's run-rate the budget runs out around {budget_view['flat_exhaustion']}, "
            f"before the year ends on {budget_view['fy_end']}.",
            [f"spent to date {budget_view['spent_to_date']:,.0f} of {budget_view['budget']:,.0f}",
             f"basis: {budget_view['base_month']} held flat"],
        )
    elif budget_view and budget_view["growth_before_year_end"]:
        add(
            "high",
            "Budget is exhausted before year end if recent growth continues",
            f"At the current run-rate the budget lasts. If trailing growth continues it runs out around "
            f"{budget_view['growth_exhaustion']}, before {budget_view['fy_end']}.",
            [f"trailing monthly growth {growth * 100:.1f}%" if growth is not None else "growth n/a",
             f"spent to date {budget_view['spent_to_date']:,.0f} of {budget_view['budget']:,.0f}"],
        )
    if growth is not None and growth > th["monthly_growth"]:
        add("medium", "Spend is growing quickly month on month",
            f"Trailing complete months show {growth * 100:.1f}% compound monthly growth.",
            [f"threshold {th['monthly_growth'] * 100:.0f}%"])
    if top_model and top_model["share"] >= th["model_concentration"]:
        add("high", "One model carries most of the spend",
            f"{top_model['name']} accounts for {top_model['share'] * 100:.0f}% of priced spend.",
            [f"HHI {hhi}", f"threshold {th['model_concentration'] * 100:.0f}%"])
    if workloads and workloads[0]["share"] >= th["workload_concentration"] and workloads[0]["name"] != UNTAGGED:
        w = workloads[0]
        add("medium", "One workload dominates the bill",
            f"{w['name']} accounts for {w['share'] * 100:.0f}% of priced spend.",
            [f"threshold {th['workload_concentration'] * 100:.0f}%"])
    if untagged_share >= th["untagged_share"]:
        add("high", "Spend cannot be attributed to a workload",
            f"{untagged_share * 100:.0f}% of priced spend carries no workload tag, so it cannot be tied to any outcome.",
            [f"threshold {th['untagged_share'] * 100:.0f}%"])
    if coverage < th["outcome_coverage_target"]:
        missing = [w["name"] for w in workloads if w["cost_per_outcome"] is None][:6]
        add("medium", "Most spend has no outcome measure",
            f"Only {coverage * 100:.0f}% of priced spend sits in workloads with a cost per outcome. "
            "Investment cases for the rest cannot be tested against results.",
            ["no outcome count for: " + ", ".join(missing)] if missing else [])
    if history_months < th["min_history_months"]:
        add("info", "Projections rest on a short history",
            f"Only {history_months} complete month(s) of usage were supplied. Run-rate, growth and budget dates are fragile "
            "until a longer export is analysed.",
            [f"minimum for steady reading {th['min_history_months']} complete months"])
    if reasons:
        total = sum(reasons.values())
        add("info", "Some rows could not be priced",
            f"{total} row(s) could not be priced and are excluded from every figure.",
            [f"{n} row(s): {why}" for why, n in sorted(reasons.items())])
    return out


GROWTH_GRID = (0.0, 0.03, 0.06, 0.10)
PRICE_GRID = (-0.30, 0.0, 0.20)


def _sensitivity(budget_view: Optional[Dict[str, Any]], run_rate: float, last: dt.date) -> Optional[Dict[str, Any]]:
    """Projected financial-year spend under assumed monthly volume growth and price change.

    Plain arithmetic on the latest complete month. The grid values are assumptions, not predictions.
    """
    if not budget_view or run_rate <= 0:
        return None
    fy_end = dt.date.fromisoformat(budget_view["fy_end"])
    months_left = (fy_end.year * 12 + fy_end.month) - (last.year * 12 + last.month)
    days_in = calendar.monthrange(last.year, last.month)[1]
    partial = (days_in - last.day) / days_in
    spent = budget_view["spent_to_date"]
    grid: List[Dict[str, Any]] = []
    for g in GROWTH_GRID:
        cells: List[Dict[str, Any]] = []
        row: Dict[str, Any] = {"growth": g, "cells": cells}
        for pc in PRICE_GRID:
            parts = [spent, run_rate * partial * (1 + pc)]
            for k in range(1, months_left + 1):
                parts.append(run_rate * (1 + g) ** k * (1 + pc))
            total = math.fsum(parts)
            cells.append({"price_change": pc, "fy_total": total, "over_budget": total > budget_view["budget"]})
        grid.append(row)
    return {"budget": budget_view["budget"], "months_left": months_left, "grid": grid,
            "basis": "Latest complete month extended to financial year end under assumed monthly volume growth and price change. Assumptions, not predictions."}


TIERS = ("Absent", "Ad hoc", "Partial", "Managed", "Controlled")


def _tier(value: float, cuts: Tuple[float, ...]) -> int:
    """cuts: ascending thresholds for tiers 1..4."""
    return sum(1 for c in cuts if value >= c)


def _scorecard(
    th: Dict[str, Any],
    untagged_share: float,
    unassigned_share: float,
    coverage: float,
    top_share: float,
    budget_view: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    dims: List[Dict[str, Any]] = []

    def add(name: str, score: Optional[int], basis: str, question: str) -> None:
        dims.append({"name": name, "score": score, "tier": TIERS[score] if score is not None else "Not assessed",
                     "basis": basis, "question": question})

    add("Attribution", _tier(1 - untagged_share, th["attribution_cuts"]),
        f"{(1 - untagged_share) * 100:.0f}% of spend carries a workload tag",
        "Which workload does every dollar of the bill belong to?")
    add("Ownership", _tier(1 - unassigned_share, th["ownership_cuts"]),
        f"{(1 - unassigned_share) * 100:.0f}% of spend has a named team",
        "Who answers for each workload's spend?")
    add("Outcome measurement", _tier(coverage, th["outcome_cuts"]),
        f"{coverage * 100:.0f}% of spend sits in workloads with a cost per outcome",
        "What does each workload return for what it costs?")
    conc = sum(1 for c in th["concentration_cuts"] if top_share < c)
    add("Supplier concentration", conc, f"top model carries {top_share * 100:.0f}% of spend",
        "What happens to the program if the largest supplier changes terms?")
    if budget_view:
        if budget_view["flat_before_year_end"]:
            b = 0
        elif budget_view["growth_before_year_end"]:
            b = 2
        else:
            b = 4
        add("Budget visibility", b, "budget position extrapolated from the latest complete month",
            "Will the budget last the year, and who decides if it will not?")
    else:
        add("Budget visibility", None, "no budget supplied", "Will the budget last the year, and who decides if it will not?")
    scored = [d["score"] for d in dims if d["score"] is not None]
    return {"dimensions": dims, "total": sum(scored), "max": 4 * len(scored),
            "note": "A reading of the supplied data against fixed, published thresholds (docs/METHOD.md). It is not a peer benchmark."}


QUESTIONS: Tuple[Tuple[str, str], ...] = (
    ("does not reconcile", "Which invoice lines have no usage rows (tax, support plans, committed spend, credits, unmapped models)?"),
    ("Budget is exhausted", "Which workloads can be re-scoped, throttled or deferred, and who has authority to decide?"),
    ("One model carries", "What is the tested fallback if this supplier changes terms or is unavailable?"),
    ("One workload dominates", "Is this workload's return proportionate to its share of the bill?"),
    ("cannot be attributed", "Who will tag this spend, and by what date?"),
    ("no outcome measure", "What single result would each of these workloads be judged on?"),
    ("growing quickly", "What is driving the volume, and is it intended?"),
    ("short history", "Can a longer export, ideally a full financial year, be supplied?"),
    ("could not be priced", "Which rate card applies to these rows?"),
)
