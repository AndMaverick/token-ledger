"""Importers for provider usage report responses. Standard library only, read from files you saved.

Field names follow each provider's documented usage report response as of November 2026. They are
the aggregated token reports, not invoices, so a price file is still required and the result
should be reconciled to the invoice with ``--reconcile``. Group the report by the dimensions you
want attributed (model, workspace or project, service tier) when you export it.

Supported:

* ``anthropic``  GET /v1/organizations/usage_report/messages
* ``openai``     GET /v1/organization/usage/completions
* ``calls``      JSON lines of saved API responses, one call per line, for Anthropic, OpenAI, DeepSeek,
                 Moonshot (Kimi) and Google Gemini. See ``load_calls``.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict, Iterable, List, Tuple

from .ingest import STANDARD, UNASSIGNED, UNTAGGED, Record

FORMATS = ("generic", "anthropic", "openai", "calls")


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
    """Return 'anthropic', 'openai', 'calls' or 'generic' from the shape of the file."""
    if not path.lower().endswith((".json", ".jsonl", ".ndjson")):
        return "generic"
    try:
        pages = _pages(path)
    except (ValueError, OSError):
        return "generic"
    for page in pages:
        if "provider" in page and ("response" in page or "usage" in page or "usageMetadata" in page):
            return "calls"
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


def _split_usage(provider: str, response: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """Return (uncached input, cached input, cache write, output) for one saved response.

    Providers disagree about whether input includes cached tokens, so each is normalised here to the
    ledger's convention: input is uncached only, cache reads and writes are separate, output includes
    reasoning. Contradictory counts raise ``ValueError`` rather than being guessed around.
    """
    if provider == "gemini":
        meta = response.get("usageMetadata")
        if not isinstance(meta, dict):
            raise ValueError("no usageMetadata in the response")
        prompt = _int(meta.get("promptTokenCount"))
        cached = _int(meta.get("cachedContentTokenCount"))
        tool = _int(meta.get("toolUsePromptTokenCount"))
        if cached > prompt:
            raise ValueError("cached content tokens exceed prompt tokens")
        out = _int(meta.get("candidatesTokenCount")) + _int(meta.get("thoughtsTokenCount"))
        return prompt - cached + tool, cached, 0.0, out
    u = response.get("usage")
    if not isinstance(u, dict):
        raise ValueError("no usage block in the response")
    if provider == "anthropic":
        return (_int(u.get("input_tokens")), _int(u.get("cache_read_input_tokens")),
                _int(u.get("cache_creation_input_tokens")), _int(u.get("output_tokens")))
    out = _int(u.get("completion_tokens", u.get("output_tokens")))
    if provider == "deepseek":
        hit = _int(u.get("prompt_cache_hit_tokens"))
        total_in = u.get("prompt_tokens")
        if total_in is None:
            return _int(u.get("prompt_cache_miss_tokens")), hit, 0.0, out
        uncached = _int(total_in) - hit
        if uncached < 0:
            raise ValueError("cache hit tokens exceed prompt tokens")
        miss = u.get("prompt_cache_miss_tokens")
        if miss is not None and _int(miss) != uncached:
            raise ValueError("prompt_cache_miss_tokens disagrees with prompt_tokens minus cache hits")
        return uncached, hit, 0.0, out
    details = u.get("prompt_tokens_details") or u.get("input_tokens_details") or {}
    total_in = _int(u.get("prompt_tokens", u.get("input_tokens")))
    cached = _int(details.get("cached_tokens"))
    writes = 0.0
    if provider == "moonshot":
        cached = cached or _int(u.get("cached_tokens"))
        writes = _int(details.get("cache_write_tokens"))
    if cached + writes > total_in:
        raise ValueError("cache tokens exceed prompt tokens")
    return total_in - cached - writes, cached, writes, out


_CALL_PROVIDERS = {"anthropic": "anthropic", "openai": "openai", "deepseek": "deepseek",
                   "moonshot": "moonshot", "kimi": "moonshot", "gemini": "gemini", "google": "gemini"}


def _call_day(line: Dict[str, Any], response: Dict[str, Any]) -> dt.date:
    for key in ("date", "timestamp", "ts"):
        value = line.get(key)
        if value is None:
            continue
        if isinstance(value, (int, float)):
            return _day_from_unix(value)
        return _day_from_iso(str(value))
    if response.get("created") is not None:  # OpenAI-compatible responses (OpenAI, DeepSeek, Moonshot)
        return _day_from_unix(response["created"])
    raise ValueError("a call has no date. Add a date, timestamp or ts field to each line")


def load_calls(path: str) -> Tuple[List[Record], List[str]]:
    """Read saved API responses, one JSON object per line, and aggregate them per day, model and workload.

    Each line names its provider and carries the raw response::

        {"provider": "deepseek", "date": "2026-11-03", "workload": "disputes", "team": "Ops",
         "model": "deepseek-chat", "response": {"usage": {...}}}

    ``provider`` is anthropic, openai, deepseek, moonshot (or kimi) or gemini (or google). ``date``
    (ISO) or ``ts`` (unix) is required unless the response has OpenAI style ``created``. ``model``
    falls back to the response's own model field. ``workload``, ``team`` and ``tier`` are optional.
    A line without usable usage is an error that names the line, never a silent zero.
    """
    agg: Dict[Tuple[Any, ...], List[float]] = {}
    no_model = 0
    for index, line in enumerate(_pages(path), start=1):
        try:
            provider = _CALL_PROVIDERS.get(str(line.get("provider", "")).lower())
            if provider is None:
                raise ValueError(f"unknown provider '{line.get('provider')}'. Use: {', '.join(sorted(_CALL_PROVIDERS))}")
            response = line.get("response", line)
            if not isinstance(response, dict):
                raise ValueError("response must be an object")
            inp, cached, writes, out = _split_usage(provider, response)
            day = _call_day(line, response)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"line {index}: {exc}") from None
        model = line.get("model") or response.get("model") or response.get("modelVersion")
        if not model:
            no_model += 1
        tier = str(line.get("tier") or STANDARD).lower()
        key = (day, provider, model or "unknown", str(line.get("workload") or UNTAGGED),
               str(line.get("team") or UNASSIGNED), tier)
        row = agg.setdefault(key, [0.0, 0.0, 0.0, 0.0, 0.0])
        for slot, value in enumerate((inp, cached, writes, out, 1.0)):
            row[slot] += value
    records = [
        Record(date=k[0], provider=k[1], model=k[2], workload=k[3], input_tokens=v[0], output_tokens=v[3],
               requests=v[4], cost=None, team=k[4], cached_input_tokens=v[1], cache_write_tokens=v[2], tier=k[5])
        for k, v in sorted(agg.items(), key=lambda kv: tuple(str(x) for x in kv[0]))
    ]
    return records, _warnings("calls", records, no_model)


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
    if fmt == "calls":
        return load_calls(path)
    raise ValueError(f"unknown format '{fmt}'. Choose one of: {', '.join(FORMATS)}")


def describe(fmt: str) -> str:
    return {"anthropic": "Anthropic Messages usage report", "openai": "OpenAI completions usage report", "calls": "saved API responses (JSON lines)", "generic": "CSV, JSON or JSONL"}[fmt]
