"""Command line: tokenledger analyze | sample"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
from typing import Any, Dict, List, Optional

from . import __version__
from .analyze import DEFAULT_THRESHOLDS, analyze
from .anonymise import anonymise
from .decide import KINDS, run_spec
from .importers import FORMATS, detect_format, load_provider
from .ingest import apply_labels, apply_prices, load_labels, load_outcomes, load_prices, load_usage
from .report import render
from .sample import generate


def _map(items: Optional[List[str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for it in items or []:
        if "=" not in it:
            raise ValueError(f"--map expects canonical=column, got '{it}'")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _safe(v: Any) -> Any:
    """Neutralise spreadsheet formula injection in text cells (OWASP CSV injection)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def write_showback(result: Dict[str, Any], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["dimension", "name", "spend", "share", "input_tokens", "cached_input_tokens", "output_tokens",
                    "cache_hit_rate", "cost_per_million_tokens", "outcomes", "cost_per_outcome"])
        for dim, key in (("team", "teams"), ("workload", "workloads"), ("model", "models")):
            for r in result[key]:
                w.writerow([
                    dim, _safe(r["name"]), round(r["cost"], 2), round(r["share"], 4),
                    round(r["input_tokens"]), round(r["cached_input_tokens"]), round(r["output_tokens"]),
                    "" if r["cache_hit_rate"] is None else round(r["cache_hit_rate"], 4),
                    "" if r["cost_per_million_tokens"] is None else round(r["cost_per_million_tokens"], 4),
                    r.get("outcomes") or "", "" if not r.get("cost_per_outcome") else round(r["cost_per_outcome"], 4),
                ])


def write_usage_csv(records: List[Any], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "provider", "model", "workload", "team", "input_tokens", "cached_input_tokens",
                    "cache_write_tokens", "cache_write_1h_tokens", "output_tokens", "reasoning_tokens",
                    "requests", "tier", "cost"])
        for r in records:
            w.writerow([r.date.isoformat(), _safe(r.provider), _safe(r.model), _safe(r.workload), _safe(r.team),
                        round(r.input_tokens), round(r.cached_input_tokens), round(r.cache_write_tokens),
                        round(r.cache_write_1h_tokens), round(r.output_tokens), round(r.reasoning_tokens),
                        round(r.requests), _safe(r.tier), r.cost])


def _thresholds(path: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("thresholds file must be a JSON object")
    unknown = sorted(set(data) - set(DEFAULT_THRESHOLDS))
    if unknown:
        raise ValueError(f"unknown threshold(s): {', '.join(unknown)}. Known: {', '.join(sorted(DEFAULT_THRESHOLDS))}")
    return {k: (tuple(v) if isinstance(v, list) else v) for k, v in data.items()}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tokenledger", description="AI spend attribution and unit economics. Runs locally.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="analyse a usage export and write an HTML report")
    a.add_argument("--usage", required=True, help="CSV, JSON or JSONL usage export, or a saved provider usage report")
    a.add_argument("--format", choices=("auto",) + FORMATS, default="auto",
                   help="export format. auto detects Anthropic and OpenAI usage reports and saved API call logs, otherwise generic")
    a.add_argument("--prices", help="JSON price table (you supply it)")
    a.add_argument("--outcomes", help="CSV: workload,outcomes")
    a.add_argument("--labels", help="CSV: id,workload,team. Maps provider ids to names finance recognises")
    a.add_argument("--budget", type=float, help="annual AI budget")
    a.add_argument("--fy-start", help="financial year start, YYYY-MM-DD")
    a.add_argument("--reconcile", type=float, help="invoice total for the same period, to test computed spend against")
    a.add_argument("--thresholds", help="JSON file overriding finding thresholds and scorecard cut-offs")
    a.add_argument("--scenario", help="JSON routing scenario")
    a.add_argument("--map", action="append", help="canonical=column, repeatable (generic format only)")
    a.add_argument("--input-includes-cache", action="store_true",
                   help="generic format: input_tokens already includes cached and cache write tokens")
    a.add_argument("--currency", default="USD")
    a.add_argument("--title", default="AI Spend Reckoning")
    a.add_argument("--sample", action="store_true", help="mark the report as synthetic sample data")
    a.add_argument("--out", default="report.html")
    a.add_argument("--json", dest="json_out", help="also write the analysis as JSON")
    a.add_argument("--showback-csv", help="also write spend by team and workload as CSV for finance")

    n = sub.add_parser("anonymise", help="write an anonymised copy of a usage export, safe to share as a case study")
    n.add_argument("--usage", required=True, help="CSV, JSON or JSONL usage export, or a saved provider usage report")
    n.add_argument("--format", choices=("auto",) + FORMATS, default="auto")
    n.add_argument("--prices", help="JSON price table (you supply it)")
    n.add_argument("--labels", help="CSV: id,workload,team. Maps provider ids to names before they are replaced")
    n.add_argument("--map", action="append", help="canonical=column, repeatable (generic format only)")
    n.add_argument("--input-includes-cache", action="store_true")
    n.add_argument("--scale", type=float, default=1.0,
                   help="multiply every token count, request count and cost by this factor to hide absolute size")
    n.add_argument("--out", default="usage_anonymised.csv")
    n.add_argument("--key-out", default="anonymise_key.json",
                   help="where to write the private key mapping pseudonyms back to real names. Never share it")

    d = sub.add_parser("decide", help="run a decision instrument from a JSON spec: unit economics, ROI, build against buy, vendors, readiness")
    d.add_argument("kind", choices=KINDS)
    d.add_argument("spec", help="JSON spec file")
    d.add_argument("--out", help="write the result here instead of stdout")

    s = sub.add_parser("sample", help="write synthetic sample inputs")
    s.add_argument("--out", default="examples")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "decide":
        try:
            with open(args.spec, encoding="utf-8") as sf:
                text = json.dumps(run_spec(args.kind, json.load(sf)), indent=2)
        except (ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        else:
            print(text)
        return 0
    if args.cmd == "sample":
        info = generate(args.out)
        print(f"wrote {info['rows']} synthetic rows and provider samples to {info['dir']}")
        return 0

    try:
        fmt = detect_format(args.usage) if args.format == "auto" else args.format
        mapping = _map(args.map)
        if fmt == "generic":
            records, warnings = load_usage(args.usage, mapping, args.input_includes_cache)
        else:
            if mapping or args.input_includes_cache:
                raise ValueError("--map and --input-includes-cache apply to the generic format only")
            records, warnings = load_provider(args.usage, fmt)
        if args.labels:
            records = apply_labels(records, load_labels(args.labels))
        if args.prices:
            prices, tiers = load_prices(args.prices)
            records, reasons = apply_prices(records, prices, tiers)
        else:
            missing = sum(1 for r in records if r.cost is None)
            reasons = {"no cost column and no price file supplied": missing} if missing else {}
        if args.cmd == "anonymise":
            if os.path.abspath(args.out) == os.path.abspath(args.key_out):
                raise ValueError("--out and --key-out must be different files")
            anon, key = anonymise(records, args.scale)
            write_usage_csv(anon, args.out)
            with open(args.key_out, "w", encoding="utf-8") as kf:
                json.dump(key, kf, indent=2)
            for w in warnings:
                print("warning:", w, file=sys.stderr)
            if key["rows_dropped_without_cost"]:
                print(f"warning: {key['rows_dropped_without_cost']} row(s) had no cost and were dropped", file=sys.stderr)
            print(f"{args.out}: {len(anon)} anonymised rows. Keep {args.key_out} private: it maps the pseudonyms back to real names.")
            return 0
        outcomes = load_outcomes(args.outcomes) if args.outcomes else None
        scenario = None
        if args.scenario:
            with open(args.scenario, encoding="utf-8") as sf:
                scenario = json.load(sf)
        try:
            fy = dt.date.fromisoformat(args.fy_start) if args.fy_start else None
        except ValueError:
            raise ValueError(f"--fy-start must be YYYY-MM-DD, got '{args.fy_start}'") from None
        if args.budget is not None and args.budget <= 0:
            raise ValueError("--budget must be greater than zero")
        if bool(args.budget) != bool(fy):
            raise ValueError("--budget and --fy-start must be given together")
        result = analyze(records, outcomes, args.budget, fy, scenario, _thresholds(args.thresholds),
                         unpriced_rows=reasons, reconcile=args.reconcile)
        result["source"] = {"format": fmt}
    except (ValueError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(render(result, title=args.title, sample=args.sample, currency=args.currency))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2, default=str)
    if args.showback_csv:
        write_showback(result, args.showback_csv)
    t = result["totals"]
    print(f"{args.out}: {t['cost']:,.0f} {args.currency} priced spend, {len(result['findings'])} finding(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
