"""Read AI usage exports into normalised records. Standard library only.

Nothing here touches the network. Usage data never leaves the machine it is read on.

Token semantics (the single most common source of wrong AI bills):

* ``input_tokens``         uncached input tokens only, billed at the input rate.
* ``cached_input_tokens``  input tokens read from a prompt cache, billed at the cached rate.
* ``cache_write_tokens``   input tokens written to a cache (default retention), billed at the cache write rate.
* ``cache_write_1h_tokens`` as above for the longer retention tier, where a provider has one.
* ``output_tokens``        all generated tokens, including reasoning tokens.
* ``reasoning_tokens``     informational subset of ``output_tokens``. Never billed separately.

The four input fields are additive and never overlap. Provider importers convert each provider's
own convention into this one. A generic CSV that reports total input including cached tokens can
be normalised with ``input_includes_cache=True``.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

UNTAGGED = "(untagged)"
UNASSIGNED = "(unassigned)"
STANDARD = "standard"

ALIASES: Dict[str, Tuple[str, ...]] = {
    "date": ("date", "timestamp", "time", "day", "start_time", "usage_date"),
    "provider": ("provider", "vendor", "service"),
    "model": ("model", "model_id", "model_name", "sku"),
    "workload": ("workload", "project", "tag", "agent", "application", "app", "use_case", "label"),
    "team": ("team", "cost_center", "department", "business_unit", "owner"),
    "input_tokens": ("input_tokens", "prompt_tokens", "tokens_in", "uncached_input_tokens"),
    "output_tokens": ("output_tokens", "completion_tokens", "tokens_out"),
    "cached_input_tokens": ("cached_input_tokens", "cache_read_input_tokens", "cache_read_tokens", "cached_tokens"),
    "cache_write_tokens": ("cache_write_tokens", "cache_creation_input_tokens", "cache_creation_tokens"),
    "cache_write_1h_tokens": ("cache_write_1h_tokens", "cache_creation_1h_tokens"),
    "reasoning_tokens": ("reasoning_tokens", "thinking_tokens"),
    "tier": ("tier", "service_tier"),
    "cost": ("cost", "cost_usd", "amount", "spend", "charge"),
    "requests": ("requests", "num_requests", "n_requests", "calls", "num_model_requests"),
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
    cached_input_tokens: float = 0.0
    cache_write_tokens: float = 0.0
    cache_write_1h_tokens: float = 0.0
    reasoning_tokens: float = 0.0
    tier: str = STANDARD

    @property
    def all_input_tokens(self) -> float:
        return self.input_tokens + self.cached_input_tokens + self.cache_write_tokens + self.cache_write_1h_tokens

    @property
    def all_tokens(self) -> float:
        return self.all_input_tokens + self.output_tokens


def _num(value: Any) -> float:
    if value is None:
        return 0.0
    s = str(value).strip().replace(",", "").replace("$", "")
    if s == "":
        return 0.0
    n = float(s)
    if not math.isfinite(n):
        raise ValueError(f"not a finite number: {value!r}")
    return n


def _date(value: Any) -> dt.date:
    s = str(value).strip()
    if not s:
        raise ValueError("empty date")
    return dt.date.fromisoformat(s[:10])


def _resolve(headers: Iterable[str], mapping: Optional[Dict[str, str]]) -> Dict[str, Optional[str]]:
    headers = list(headers)
    lower = {h.strip().lower(): h for h in headers}
    mapping = dict(mapping or {})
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


def read_rows(path: str) -> List[Dict[str, Any]]:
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


def load_usage(
    path: str,
    mapping: Optional[Dict[str, str]] = None,
    input_includes_cache: bool = False,
) -> Tuple[List[Record], List[str]]:
    """Return (records, warnings). Rows that cannot be read are skipped and counted.

    With ``input_includes_cache`` the input column is treated as total input and the cached and
    cache write columns are subtracted from it, for exports that follow that convention.
    """
    rows = read_rows(path)
    if not rows:
        raise ValueError("no rows found in usage file")
    cols = _resolve(rows[0].keys(), mapping)
    date_col, model_col = cols["date"], cols["model"]
    if date_col is None or model_col is None:  # unreachable: _resolve enforces required columns
        raise ValueError("date and model columns are required")
    records: List[Record] = []
    bad = 0

    def cell(row: Dict[str, Any], key: str) -> Any:
        col = cols.get(key)
        return row.get(col) if col else None

    for row in rows:
        try:
            raw_cost = cell(row, "cost")
            cost = None if raw_cost is None or str(raw_cost).strip() == "" else _num(raw_cost)
            wl_raw = cell(row, "workload")
            wl = str(wl_raw).strip() if wl_raw not in (None, "") else UNTAGGED
            prov = cell(row, "provider")
            team_raw = cell(row, "team")
            tier_raw = cell(row, "tier")
            inp = _num(cell(row, "input_tokens"))
            out = _num(cell(row, "output_tokens"))
            cached = _num(cell(row, "cached_input_tokens"))
            cw = _num(cell(row, "cache_write_tokens"))
            cw1 = _num(cell(row, "cache_write_1h_tokens"))
            reasoning = _num(cell(row, "reasoning_tokens"))
            if input_includes_cache:
                inp = inp - cached - cw - cw1
            if min(inp, out, cached, cw, cw1, reasoning) < 0:
                raise ValueError("negative token count")
            if reasoning > out:
                raise ValueError("reasoning tokens exceed output tokens")
            records.append(
                Record(
                    date=_date(row[date_col]),
                    provider=(str(prov).strip() if prov else "unknown"),
                    model=str(row[model_col]).strip(),
                    workload=wl or UNTAGGED,
                    input_tokens=inp,
                    output_tokens=out,
                    requests=_num(cell(row, "requests")),
                    cost=cost,
                    team=(str(team_raw).strip() if team_raw else UNASSIGNED),
                    cached_input_tokens=cached,
                    cache_write_tokens=cw,
                    cache_write_1h_tokens=cw1,
                    reasoning_tokens=reasoning,
                    tier=(str(tier_raw).strip().lower() if tier_raw else STANDARD),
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


# ---------------------------------------------------------------------------------------------
# Pricing. Prices are always supplied by the user because they change and differ by contract.
# ---------------------------------------------------------------------------------------------

PRICE_KEYS = (
    "input_per_million",
    "output_per_million",
    "cached_input_per_million",
    "cache_write_per_million",
    "cache_write_1h_per_million",
)


def load_prices(path: str) -> Tuple[Dict[str, Dict[str, float]], Dict[str, float]]:
    """Return (model prices, tier multipliers).

    File format::

        {
          "tier_multipliers": {"batch": 0.5},
          "your-model-id": {"input_per_million": 0.0, "output_per_million": 0.0,
                            "cached_input_per_million": 0.0, "cache_write_per_million": 0.0}
        }

    Only input and output prices are required. Cached, cache write and tier prices are needed
    only when the usage contains those token types. Rows that need a price that was not supplied
    are left unpriced and reported by reason, never silently priced at the standard rate.
    """
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    prices: Dict[str, Dict[str, float]] = {}
    tiers: Dict[str, float] = {}
    for model, p in data.items():
        if model.startswith("_"):
            continue
        if model == "tier_multipliers":
            try:
                tiers = {str(k).lower(): float(v) for k, v in p.items()}
            except (AttributeError, TypeError, ValueError):
                raise ValueError("tier_multipliers must map a tier name to a number, e.g. {\"batch\": 0.5}") from None
            if any(v < 0 for v in tiers.values()):
                raise ValueError("tier multipliers cannot be negative")
            continue
        try:
            entry = {"input_per_million": float(p["input_per_million"]), "output_per_million": float(p["output_per_million"])}
            for key in PRICE_KEYS[2:]:
                if key in p:
                    entry[key] = float(p[key])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"price entry for '{model}' needs input_per_million and output_per_million") from None
        if any(v < 0 or not math.isfinite(v) for v in entry.values()):
            raise ValueError(f"price entry for '{model}' contains a negative or non-finite price")
        prices[model] = entry
    return prices, tiers


def _d(x: float) -> Decimal:
    return Decimal(repr(x))


def price_record(r: Record, prices: Dict[str, Dict[str, float]], tiers: Dict[str, float]) -> Tuple[Optional[float], Optional[str]]:
    """Return (cost, None) or (None, reason). Arithmetic is exact decimal, converted once at the end."""
    p = prices.get(r.model)
    if p is None:
        return None, "model not in price file"
    mult = Decimal(1)
    if r.tier != STANDARD:
        if r.tier not in tiers:
            return None, f"tier '{r.tier}' used but no multiplier supplied"
        mult = _d(tiers[r.tier])
    total = _d(r.input_tokens) * _d(p["input_per_million"]) + _d(r.output_tokens) * _d(p["output_per_million"])
    if r.cached_input_tokens:
        if "cached_input_per_million" not in p:
            return None, "cached tokens used but no cached_input_per_million supplied"
        total += _d(r.cached_input_tokens) * _d(p["cached_input_per_million"])
    if r.cache_write_tokens:
        if "cache_write_per_million" not in p:
            return None, "cache writes used but no cache_write_per_million supplied"
        total += _d(r.cache_write_tokens) * _d(p["cache_write_per_million"])
    if r.cache_write_1h_tokens:
        if "cache_write_1h_per_million" not in p:
            return None, "1h cache writes used but no cache_write_1h_per_million supplied"
        total += _d(r.cache_write_1h_tokens) * _d(p["cache_write_1h_per_million"])
    return float(total * mult / Decimal(1_000_000)), None


def apply_prices(
    records: List[Record],
    prices: Dict[str, Dict[str, float]],
    tiers: Optional[Dict[str, float]] = None,
) -> Tuple[List[Record], Dict[str, int]]:
    """Fill missing costs from the price table. Returns (records, unpriced rows by reason).

    A cost already present in the export is never overwritten.
    """
    tiers = tiers or {}
    out: List[Record] = []
    reasons: Dict[str, int] = {}
    for r in records:
        if r.cost is None:
            cost, why = price_record(r, prices, tiers)
            if cost is not None:
                r = replace(r, cost=cost)
            else:
                reasons[why or "unknown"] = reasons.get(why or "unknown", 0) + 1
        out.append(r)
    return out, reasons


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


def load_labels(path: str) -> Dict[str, Tuple[str, str]]:
    """CSV with columns id,workload and optional team. Maps provider ids to names finance recognises."""
    labels: Dict[str, Tuple[str, str]] = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            key = (row.get("id") or "").strip()
            if not key:
                continue
            labels[key] = ((row.get("workload") or "").strip() or key, (row.get("team") or "").strip() or UNASSIGNED)
    return labels


def apply_labels(records: List[Record], labels: Dict[str, Tuple[str, str]]) -> List[Record]:
    out: List[Record] = []
    for r in records:
        if r.workload in labels:
            name, team = labels[r.workload]
            r = replace(r, workload=name, team=team if team != UNASSIGNED else r.team)
        out.append(r)
    return out
