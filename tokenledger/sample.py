"""Synthetic sample data. Fictional workloads, fictional models, illustrative prices.

Everything generated here is invented to show the format. It describes no real company.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import random
from typing import Any, Dict

WORKLOADS = {
    # name: (base daily requests, avg input tokens, avg output tokens, share on large model, monthly growth)
    "client-support-assistant": (5200, 1400, 380, 0.92, 0.05),
    "document-analysis": (900, 9000, 1300, 0.95, 0.04),
    "fraud-triage": (2400, 2600, 220, 0.78, 0.06),
    "advisor-copilot": (700, 6500, 2100, 0.97, 0.16),
    "internal-code-assistant": (3100, 5200, 1500, 0.90, 0.12),
    "(untagged)": (1100, 3000, 700, 0.88, 0.09),
}
PRICES = {
    "_note": "ILLUSTRATIVE PRICES FOR SYNTHETIC SAMPLE DATA ONLY. Not a real price list. Supply your own.",
    "sample-large": {"input_per_million": 6.0, "output_per_million": 24.0},
    "sample-small": {"input_per_million": 0.4, "output_per_million": 1.6},
}
TEAMS = {"client-support-assistant": "Operations", "document-analysis": "Legal", "fraud-triage": "Risk", "advisor-copilot": "Wealth", "internal-code-assistant": "Engineering", "(untagged)": ""}
OUTCOMES = {"client-support-assistant": 328000, "document-analysis": 41600, "fraud-triage": 148000}


SCALE = 8  # sample volumes are scaled so the synthetic program looks enterprise-sized


def generate(out_dir: str, seed: int = 2027) -> Dict[str, Any]:
    rng = random.Random(seed)
    os.makedirs(out_dir, exist_ok=True)
    start, end = dt.date(2026, 6, 1), dt.date(2026, 11, 30)
    rows = []
    d = start
    while d <= end:
        months = (d.year - start.year) * 12 + d.month - start.month
        for wl, (req, tin, tout, big, g) in WORKLOADS.items():
            vol = req * SCALE * ((1 + g) ** months) * (0.35 if d.weekday() >= 5 else 1.0) * rng.uniform(0.9, 1.1)
            for model, share in (("sample-large", big), ("sample-small", 1 - big)):
                r = vol * share
                if r < 1:
                    continue
                rows.append(
                    {
                        "date": d.isoformat(),
                        "provider": "provider-a" if model == "sample-large" else "provider-b",
                        "model": model,
                        "workload": wl,
                        "team": TEAMS[wl],
                        "requests": round(r),
                        "input_tokens": round(r * tin * rng.uniform(0.95, 1.05)),
                        "output_tokens": round(r * tout * rng.uniform(0.95, 1.05)),
                    }
                )
        d += dt.timedelta(days=1)
    with open(os.path.join(out_dir, "usage.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out_dir, "prices.json"), "w", encoding="utf-8") as fh:
        json.dump(PRICES, fh, indent=2)
    with open(os.path.join(out_dir, "outcomes.csv"), "w", newline="", encoding="utf-8") as fh:
        fh.write("workload,outcomes\n")
        for k, v in OUTCOMES.items():
            fh.write(f"{k},{v}\n")
    with open(os.path.join(out_dir, "scenario.json"), "w", encoding="utf-8") as fh:
        json.dump(
            {
                "name": "Route simple work to the small model (assumption, untested)",
                "workloads": ["client-support-assistant", "fraud-triage", "(untagged)"],
                "share": 0.5,
                "input_per_million": 0.4,
                "output_per_million": 1.6,
                "note": "Share and prices are assumptions. Quality on these workloads is not established.",
            },
            fh,
            indent=2,
        )
    generate_provider_samples(out_dir, seed + 1)
    return {"rows": len(rows), "dir": out_dir}


CACHE_PRICES = {
    "_note": "ILLUSTRATIVE PRICES FOR SYNTHETIC SAMPLE DATA ONLY. Not a real price list. Supply your own.",
    "tier_multipliers": {"batch": 0.5},
    "sample-large": {"input_per_million": 6.0, "output_per_million": 24.0, "cached_input_per_million": 0.6,
                     "cache_write_per_million": 7.5, "cache_write_1h_per_million": 12.0},
    "sample-small": {"input_per_million": 0.4, "output_per_million": 1.6, "cached_input_per_million": 0.04,
                     "cache_write_per_million": 0.5, "cache_write_1h_per_million": 0.8},
}
WORKSPACES = {
    # id: (workload, team, daily requests, uncached in, cached in, cache write in, out, share on large, batch share)
    "ws_support": ("client-support-assistant", "Operations", 2600, 500, 2400, 90, 380, 0.9, 0.0),
    "ws_docs": ("document-analysis", "Legal", 500, 3000, 7000, 400, 1300, 0.95, 0.35),
    "ws_fraud": ("fraud-triage", "Risk", 1500, 900, 1400, 60, 220, 0.75, 0.0),
}


def generate_provider_samples(out_dir: str, seed: int = 2028) -> None:
    """Synthetic Anthropic and OpenAI shaped usage reports, a price file with cache and batch
    prices, and a labels file. All values are invented for illustration."""
    rng = random.Random(seed)
    start, end = dt.date(2026, 7, 1), dt.date(2026, 11, 30)
    a_buckets, o_buckets = [], []
    d = start
    while d <= end:
        day = d.isoformat()
        a_res, o_res = [], []
        for ws, (_wl, _team, req, tin, tcache, twrite, tout, big, batch) in WORKSPACES.items():
            vol = req * rng.uniform(0.9, 1.1) * (0.4 if d.weekday() >= 5 else 1.0) * (1 + 0.05 * ((d.year - 2026) * 12 + d.month - 7))
            for model, share in (("sample-large", big), ("sample-small", 1 - big)):
                for tier, tshare in (("standard", 1 - batch), ("batch", batch)):
                    r = vol * share * tshare
                    if r < 1:
                        continue
                    u, c, w, o = round(r * tin), round(r * tcache), round(r * twrite), round(r * tout)
                    a_res.append({
                        "workspace_id": ws, "model": model, "service_tier": tier,
                        "uncached_input_tokens": u, "cache_read_input_tokens": c,
                        "cache_creation": {"ephemeral_5m_input_tokens": w, "ephemeral_1h_input_tokens": round(w * 0.2)},
                        "output_tokens": o,
                    })
                    o_res.append({
                        "object": "organization.usage.completions.result", "project_id": ws, "model": model,
                        "batch": tier == "batch", "num_model_requests": round(r),
                        "input_tokens": u + c + w, "input_cached_tokens": c, "input_cache_write_tokens": w, "output_tokens": o,
                    })
        nxt = (d + dt.timedelta(days=1)).isoformat()
        a_buckets.append({"starting_at": f"{day}T00:00:00Z", "ending_at": f"{nxt}T00:00:00Z", "results": a_res})
        t0 = int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())
        o_buckets.append({"object": "bucket", "start_time": t0, "end_time": t0 + 86400, "results": o_res})
        d += dt.timedelta(days=1)
    with open(os.path.join(out_dir, "anthropic_usage.json"), "w", encoding="utf-8") as fh:
        json.dump({"data": a_buckets, "has_more": False, "next_page": None}, fh)
    with open(os.path.join(out_dir, "openai_usage.json"), "w", encoding="utf-8") as fh:
        json.dump({"object": "page", "data": o_buckets, "has_more": False, "next_page": None}, fh)
    with open(os.path.join(out_dir, "prices_cache.json"), "w", encoding="utf-8") as fh:
        json.dump(CACHE_PRICES, fh, indent=2)
    with open(os.path.join(out_dir, "labels.csv"), "w", newline="", encoding="utf-8") as fh:
        fh.write("id,workload,team\n")
        for ws, (wl, team, *_rest) in WORKSPACES.items():
            fh.write(f"{ws},{wl},{team}\n")
