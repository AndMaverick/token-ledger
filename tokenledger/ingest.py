"""Read AI usage exports into normalised records. Standard library only.

Nothing here touches the network. Usage data never leaves the machine it is read on.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional, Tuple

UNTAGGED = "(untagged)"
UNASSIGNED = "(unassigned)"

ALIASES: Dict[str, Tuple[str, ...]] = {
    "date": ("date", "timestamp", "time", "day", "start_time", "usage_date"),
    "provider": ("provider", "vendor", "service"),
    "model": ("model", "model_id", "model_name", "sku"),
    "workload": ("workload", "project", "tag", "agent", "application", "app", "use_case", "label"),
    "team": ("team", "cost_center", "department", "business_unit", "owner"),
    "input_tokens": ("input_tokens", "prompt_tokens", "tokens_in"),
    "output_tokens": ("output_tokens", "completion_tokens", "tokens_out"),
    "cost": ("cost", "cost_usd", "amount", "spend", "charge"),
    "requests": ("requests", "num_requests", "n_requests", "calls"),
}
REQUIRED = ("date", "model", "input_tokens", "output_tokens")


@dataclass(frozen=True)
class Record:
    date: dt.date
    provider: str
    model: str
    workload: str
    input_tokens: float
    output_tokens: float
    requests: float
    cost: Optional[float]
    team: str = UNASSIGNED


def _num(value) -> float:
    if value is None:
        return 0.0
    s = str(value).strip().replace(",", "").replace("$", "")
    if s == "":
        return 0.0
    n = float(s)
    if n != n or n in (float("inf"), float("-inf")):
        raise ValueError(f"not a finite number: {value!r}")
    return n


def _date(value) -> dt.date:
    s = str(value).strip()
    if not s:
        raise ValueError("empty date")
    return dt.date.fromisoformat(s[:10])


def _resolve(headers: Iterable[str], mapping: Optional[Dict[str, str]]) -> Dict[str, Optional[str]]:
    lower = {h.strip().lower(): h for h in headers}
    mapping = {k: v for k, v in (mapping or {}).items()}
    out: Dict[str, Optional[str]] = {}
    for canon, names in ALIASES.items():
        if canon in mapping:
            col = mapping[canon]
            if col not in headers:
                raise ValueError(f"mapped column '{col}' for {canon} not found; columns are: {sorted(headers)}")
            out[canon] = col
            continue
        out[canon] = next((lower[n] for n in names if n in lower), None)
    missing = [c for c in REQUIRED if out.get(c) is None]
    if missing:
        raise ValueError(
            f"missing required column(s): {', '.join(missing)}. Columns found: {sorted(headers)}. "
            "Use --map canonical=column to point at the right ones."
        )
    return out


def _rows(path: str) -> List[dict]:
    if path.lower().endswith((".jsonl", ".ndjson")):
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data = data.get("data") or data.get("rows") or data.get("records") or []
        return list(data)
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_usage(path: str, mapping: Optional[Dict[str, str]] = None) -> Tuple[List[Record], List[str]]:
    """Return (records, warnings). Rows that cannot be read are skipped and counted."""
    rows = _rows(path)
    if not rows:
        raise ValueError("no rows found in usage file")
    cols = _resolve(rows[0].keys(), mapping)
    records: List[Record] = []
    bad = 0
    for row in rows:
        try:
            cost_col = cols["cost"]
            raw_cost = row.get(cost_col) if cost_col else None
            cost = None if raw_cost is None or str(raw_cost).strip() == "" else _num(raw_cost)
            wl_col = cols["workload"]
            wl = (str(row.get(wl_col)).strip() if wl_col and row.get(wl_col) not in (None, "") else UNTAGGED)
            prov_col = cols["provider"]
            req_col = cols["requests"]
            team_col = cols["team"]
            if _num(row[cols["input_tokens"]]) < 0 or _num(row[cols["output_tokens"]]) < 0:
                raise ValueError("negative token count")
            records.append(
                Record(
                    date=_date(row[cols["date"]]),
                    provider=(str(row.get(prov_col)).strip() if prov_col and row.get(prov_col) else "unknown"),
                    model=str(row[cols["model"]]).strip(),
                    workload=wl or UNTAGGED,
                    input_tokens=_num(row[cols["input_tokens"]]),
                    output_tokens=_num(row[cols["output_tokens"]]),
                    requests=_num(row.get(req_col)) if req_col else 0.0,
                    cost=cost,
                    team=(str(row.get(team_col)).strip() if team_col and row.get(team_col) else UNASSIGNED),
                )
            )
        except (ValueError, KeyError, TypeError):
            bad += 1
    warnings: List[str] = []
    if bad:
        warnings.append(f"{bad} row(s) could not be read and were skipped.")
    if not records:
        raise ValueError("no readable rows in usage file")
    return records, warnings


def load_prices(path: str) -> Dict[str, Dict[str, float]]:
    """Prices are always supplied by the user. None are bundled, because prices change."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    prices: Dict[str, Dict[str, float]] = {}
    for model, p in data.items():
        if model.startswith("_"):
            continue
        try:
            prices[model] = {
                "input_per_million": float(p["input_per_million"]),
                "output_per_million": float(p["output_per_million"]),
            }
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"price entry for '{model}' needs input_per_million and output_per_million")
    return prices


def apply_prices(records: List[Record], prices: Dict[str, Dict[str, float]]) -> Tuple[List[Record], int]:
    """Fill missing costs from the price table. Returns (records, number still unpriced)."""
    out: List[Record] = []
    unpriced = 0
    for r in records:
        if r.cost is None and r.model in prices:
            p = prices[r.model]
            r = replace(
                r,
                cost=r.input_tokens * p["input_per_million"] / 1e6 + r.output_tokens * p["output_per_million"] / 1e6,
            )
        if r.cost is None:
            unpriced += 1
        out.append(r)
    return out, unpriced


def load_outcomes(path: str) -> Dict[str, float]:
    """CSV with columns workload,outcomes. Outcomes are whatever the business counts as a result."""
    totals: Dict[str, float] = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            wl = (row.get("workload") or "").strip()
            if not wl:
                continue
            totals[wl] = totals.get(wl, 0.0) + _num(row.get("outcomes"))
    return totals
