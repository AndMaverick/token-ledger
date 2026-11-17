"""Command line: tokenledger analyze | sample"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from . import __version__
from .analyze import analyze
from .ingest import apply_prices, load_outcomes, load_prices, load_usage
from .report import render
from .sample import generate


def _map(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--map expects canonical=column, got '{it}'")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _safe(v):
    """Neutralise spreadsheet formula injection in text cells (OWASP CSV injection)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def write_showback(result: dict, path: str) -> None:
    import csv

    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["dimension", "name", "spend", "share", "input_tokens", "output_tokens", "cost_per_million_tokens", "outcomes", "cost_per_outcome"])
        for dim, key in (("team", "teams"), ("workload", "workloads"), ("model", "models")):
            for r in result[key]:
                w.writerow([dim, _safe(r["name"]), round(r["cost"], 2), round(r["share"], 4), round(r["input_tokens"]), round(r["output_tokens"]),
                            "" if r["cost_per_million_tokens"] is None else round(r["cost_per_million_tokens"], 4),
                            r.get("outcomes") or "", "" if not r.get("cost_per_outcome") else round(r["cost_per_outcome"], 4)])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="tokenledger", description="AI spend attribution and unit economics. Runs locally.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="analyse a usage export and write an HTML report")
    a.add_argument("--usage", required=True, help="CSV, JSON or JSONL usage export")
    a.add_argument("--prices", help="JSON price table (you supply it)")
    a.add_argument("--outcomes", help="CSV: workload,outcomes")
    a.add_argument("--budget", type=float, help="annual AI budget")
    a.add_argument("--fy-start", help="financial year start, YYYY-MM-DD")
    a.add_argument("--scenario", help="JSON routing scenario")
    a.add_argument("--map", action="append", help="canonical=column, repeatable")
    a.add_argument("--currency", default="USD")
    a.add_argument("--title", default="AI Spend Reckoning")
    a.add_argument("--sample", action="store_true", help="mark the report as synthetic sample data")
    a.add_argument("--out", default="report.html")
    a.add_argument("--json", dest="json_out", help="also write the analysis as JSON")
    a.add_argument("--showback-csv", help="also write spend by team and workload as CSV for finance")

    s = sub.add_parser("sample", help="write synthetic sample inputs")
    s.add_argument("--out", default="examples")

    args = ap.parse_args(argv)
    if args.cmd == "sample":
        info = generate(args.out)
        print(f"wrote {info['rows']} synthetic rows to {info['dir']}")
        return 0

    try:
        records, warnings = load_usage(args.usage, _map(args.map))
        unpriced = 0
        if args.prices:
            records, unpriced = apply_prices(records, load_prices(args.prices))
        else:
            unpriced = sum(1 for r in records if r.cost is None)
        outcomes = load_outcomes(args.outcomes) if args.outcomes else None
        scenario = None
        if args.scenario:
            with open(args.scenario, encoding="utf-8") as sf:
                scenario = json.load(sf)
        try:
            fy = dt.date.fromisoformat(args.fy_start) if args.fy_start else None
        except ValueError:
            raise ValueError(f"--fy-start must be YYYY-MM-DD, got '{args.fy_start}'")
        if args.budget is not None and args.budget <= 0:
            raise ValueError("--budget must be greater than zero")
        if bool(args.budget) != bool(fy):
            raise ValueError("--budget and --fy-start must be given together")
        result = analyze(records, outcomes, args.budget, fy, scenario, unpriced_rows=unpriced)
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
