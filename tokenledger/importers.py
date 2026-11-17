"""Importers for provider usage report responses. Standard library only, read from files you saved.

Field names follow each provider's documented usage report response as of November 2026. They are
the aggregated token reports, not invoices, so a price file is still required and the result
should be reconciled to the invoice with ``--reconcile``. Group the report by the dimensions you
want attributed (model, workspace or project, service tier) when you export it.

Supported:

* ``anthropic``  GET /v1/organizations/usage_report/messages
* ``openai``     GET /v1/organization/usage/completions
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict, Iterable, List, Tuple

from .ingest import STANDARD, UNASSIGNED, UNTAGGED, Record

FORMATS = ("generic", "anthropic", "openai")


def _pages(path: str) -> List[Dict[str, Any]]:
    """Accept one response object, a JSON array of responses, or JSON lines of responses."""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    stripped = text.lstrip()
    if not stripped:
        raise ValueError("usage file is empty")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(p, dict) for p in data):
        raise ValueError("expected a usage report response object, a list of them, or JSON lines of them")
    return data


def detect_format(path: str) -> str:
    """Return 'anthropic', 'openai' or 'generic' from the shape of the file."""
    if not path.lower().endswith((".json", ".jsonl", ".ndjson")):
        return "generic"
    try:
        pages = _pages(path)
    except (ValueError, OSError):
        return "generic"
    for page in pages:
        for bucket in page.get("data") or []:
            if not isinstance(bucket, dict):
                continue
            if "starting_at" in bucket:
                return "anthropic"
            if "start_time" in bucket and "results" in bucket:
                return "openai"
    return "generic"


def _day_from_unix(value: Any) -> dt.date:
    return dt.datetime.fromtimestamp(float(value), tz=dt.timezone.utc).date()


def _day_from_iso(value: str) -> dt.date:
    return dt.date.fromisoformat(str(value)[:10])


def _int(x: Any) -> float:
    return float(x or 0)


def load_anthropic(path: str) -> Tuple[List[Record], List[str]]:
    records: List[Record] = []
    no_model = skipped = 0
    for page in _pages(path):
        for bucket in page.get("data") or []:
            day = _day_from_iso(bucket["starting_at"])
            for res in bucket.get("results") or []:
                cc = res.get("cache_creation") or {}
                cw5 = _int(cc.get("ephemeral_5m_input_tokens"))
                cw1 = _int(cc.get("ephemeral_1h_input_tokens"))
                inp = _int(res.get("uncached_input_tokens"))
                cached = _int(res.get("cache_read_input_tokens"))
                out = _int(res.get("output_tokens"))
                if inp + cached + cw5 + cw1 + out <= 0:
                    skipped += 1
                    continue
                model = res.get("model")
                if not model:
                    no_model += 1
                workload = res.get("workspace_id") or res.get("api_key_id") or UNTAGGED
                records.append(
                    Record(
                        date=day,
                        provider="anthropic",
                        model=model or "unknown",
                        workload=workload,
                        input_tokens=inp,
                        output_tokens=out,
                        requests=0.0,
                        cost=None,
                        team=UNASSIGNED,
                        cached_input_tokens=cached,
                        cache_write_tokens=cw5,
                        cache_write_1h_tokens=cw1,
                        tier=str(res.get("service_tier") or STANDARD).lower(),
                    )
                )
    return records, _warnings("anthropic", records, no_model)


def load_openai(path: str) -> Tuple[List[Record], List[str]]:
    records: List[Record] = []
    no_model = 0
    for page in _pages(path):
        for bucket in page.get("data") or []:
            day = _day_from_unix(bucket["start_time"])
            for res in bucket.get("results") or []:
                total_in = _int(res.get("input_tokens"))
                cached = _int(res.get("input_cached_tokens"))
                cw = _int(res.get("input_cache_write_tokens"))
                inp = total_in - cached - cw  # OpenAI reports total input including cached and cache write
                out = _int(res.get("output_tokens"))
                if inp < 0:
                    raise ValueError("cached plus cache write tokens exceed input tokens in the OpenAI report")
                if total_in + out <= 0:
                    continue
                model = res.get("model")
                if not model:
                    no_model += 1
                tier = "batch" if res.get("batch") else str(res.get("service_tier") or STANDARD).lower()
                if tier in ("auto", "default"):
                    tier = STANDARD
                records.append(
                    Record(
                        date=day,
                        provider="openai",
                        model=model or "unknown",
                        workload=res.get("project_id") or res.get("api_key_id") or UNTAGGED,
                        input_tokens=inp,
                        output_tokens=out,
                        requests=_int(res.get("num_model_requests")),
                        cost=None,
                        team=UNASSIGNED,
                        cached_input_tokens=cached,
                        cache_write_tokens=cw,
                        tier=tier,
                    )
                )
    return records, _warnings("openai", records, no_model)


def _warnings(name: str, records: Iterable[Record], no_model: int) -> List[str]:
    recs = list(records)
    if not recs:
        raise ValueError(f"no usage found in the {name} report")
    out: List[str] = []
    if no_model:
        out.append(
            f"{no_model} result(s) carried no model, so they cannot be priced. "
            "Export the report grouped by model."
        )
    return out


def load_provider(path: str, fmt: str) -> Tuple[List[Record], List[str]]:
    if fmt == "anthropic":
        return load_anthropic(path)
    if fmt == "openai":
        return load_openai(path)
    raise ValueError(f"unknown format '{fmt}'. Choose one of: {', '.join(FORMATS)}")


def describe(fmt: str) -> str:
    return {"anthropic": "Anthropic Messages usage report", "openai": "OpenAI completions usage report", "generic": "CSV, JSON or JSONL"}[fmt]
