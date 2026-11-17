"""Synthetic sample data. Fictional workloads, fictional models, illustrative prices.

Everything generated here is invented to show the format. It describes no real company.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import random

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


def generate(out_dir: str, seed: int = 2027) -> dict:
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
    return {"rows": len(rows), "dir": out_dir}
