"""Tests for pricing of cached, cache write and tiered tokens, provider importers, reconciliation,
calendar-accurate projections and configurable thresholds. Expected values are worked by hand."""
import datetime as dt
import json
import math
import os
import random
import tempfile
import unittest

from tokenledger.analyze import _exhaust_date, analyze
from tokenledger.cli import main
from tokenledger.importers import detect_format, load_anthropic, load_openai
from tokenledger.ingest import Record, apply_labels, apply_prices, load_labels, load_prices, load_usage

PRICES = {
    "m": {"input_per_million": 2.0, "output_per_million": 10.0, "cached_input_per_million": 0.2,
          "cache_write_per_million": 2.5, "cache_write_1h_per_million": 4.0},
    "plain": {"input_per_million": 1.0, "output_per_million": 5.0},
}
TIERS = {"batch": 0.5}


def rec(d="2026-01-05", model="m", wl="a", inp=0, out=0, cost=None, cached=0, cw=0, cw1=0, tier="standard", team="(unassigned)"):
    return Record(dt.date.fromisoformat(d), "p", model, wl, inp, out, 0, cost, team, cached, cw, cw1, 0.0, tier)


def tmp_json(obj):
    fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(obj, fh)
    fh.close()
    return fh.name


class PricingTests(unittest.TestCase):
    def cost_of(self, r, prices=PRICES, tiers=TIERS):
        out, reasons = apply_prices([r], prices, tiers)
        return out[0].cost, reasons

    def test_all_token_types_priced_by_hand(self):
        # 1M uncached in (2.00) + 4M cached (0.80) + 1M cache write (2.50) + 0.5M 1h write (2.00) + 1M out (10.00)
        c, why = self.cost_of(rec(inp=1_000_000, cached=4_000_000, cw=1_000_000, cw1=500_000, out=1_000_000))
        self.assertEqual(why, {})
        self.assertAlmostEqual(c, 17.30, places=9)

    def test_batch_multiplier_applies_to_whole_row(self):
        c, _ = self.cost_of(rec(inp=1_000_000, out=1_000_000, tier="batch"))
        self.assertAlmostEqual(c, 6.0)

    def test_missing_cached_price_is_unpriced_not_silently_standard(self):
        c, why = self.cost_of(rec(model="plain", inp=1_000_000, cached=1_000_000))
        self.assertIsNone(c)
        self.assertEqual(why, {"cached tokens used but no cached_input_per_million supplied": 1})

    def test_missing_tier_multiplier_is_unpriced(self):
        c, why = self.cost_of(rec(inp=1000, tier="flex"))
        self.assertIsNone(c)
        self.assertIn("tier 'flex' used but no multiplier supplied", why)

    def test_unknown_model_reason(self):
        c, why = self.cost_of(rec(model="ghost", inp=1))
        self.assertIsNone(c)
        self.assertEqual(why, {"model not in price file": 1})

    def test_existing_cost_never_overwritten(self):
        out, why = apply_prices([rec(inp=1_000_000, cost=99.0)], PRICES, TIERS)
        self.assertEqual(out[0].cost, 99.0)
        self.assertEqual(why, {})

    def test_decimal_arithmetic_has_no_float_drift(self):
        c, _ = self.cost_of(rec(model="plain", inp=3_000_000), {"plain": {"input_per_million": 0.1, "output_per_million": 0.0}})
        self.assertEqual(c, 0.3)  # naive float arithmetic gives 0.30000000000000004

    def test_cost_is_the_exact_decimal_result(self):
        # 861,425,549 tokens at 22.92 per million is exactly 19743.87358308. Dividing in binary floating
        # point gives 19743.873583080003.
        c, _ = self.cost_of(rec(model="plain", inp=861_425_549), {"plain": {"input_per_million": 22.92, "output_per_million": 0.0}})
        self.assertEqual(c, 19743.87358308)

    def test_total_is_exactly_rounded_not_accumulated(self):
        # A plain running sum loses each 1.0 against 1e16. The exact total is 10000000000000002.
        rows = [rec(cost=1e16), rec(cost=1.0), rec(cost=1.0)]
        self.assertEqual(analyze(rows)["totals"]["cost"], 10000000000000002.0)

    def test_totals_do_not_depend_on_row_order(self):
        rng = random.Random(7)
        rows = [rec(d=f"2026-01-{1 + i % 28:02d}", wl=f"w{i % 5}", cost=rng.uniform(0.001, 5000)) for i in range(400)]
        base = analyze(rows)["totals"]["cost"]
        for seed in range(5):
            shuffled = rows[:]
            random.Random(seed).shuffle(shuffled)
            self.assertEqual(analyze(shuffled)["totals"]["cost"], base)

    def test_price_file_loading(self):
        p = tmp_json({"_note": "x", "tier_multipliers": {"Batch": 0.5}, "m": PRICES["m"]})
        self.addCleanup(os.unlink, p)
        prices, tiers = load_prices(p)
        self.assertEqual(tiers, {"batch": 0.5})
        self.assertEqual(prices["m"]["cache_write_1h_per_million"], 4.0)

    def test_negative_price_rejected(self):
        p = tmp_json({"m": {"input_per_million": -1, "output_per_million": 1}})
        self.addCleanup(os.unlink, p)
        with self.assertRaises(ValueError):
            load_prices(p)


ANTHROPIC = {
    "data": [
        {"starting_at": "2026-10-05T00:00:00Z", "ending_at": "2026-10-06T00:00:00Z", "results": [
            {"workspace_id": "ws1", "model": "m", "service_tier": "standard", "uncached_input_tokens": 1000,
             "cache_read_input_tokens": 4000, "cache_creation": {"ephemeral_5m_input_tokens": 100, "ephemeral_1h_input_tokens": 50},
             "output_tokens": 500},
            {"workspace_id": "ws2", "model": "m", "service_tier": "batch", "uncached_input_tokens": 2000,
             "cache_read_input_tokens": 0, "cache_creation": {}, "output_tokens": 200},
            {"workspace_id": "ws2", "model": "m", "uncached_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0},
        ]},
        {"starting_at": "2026-10-06T00:00:00Z", "ending_at": "2026-10-07T00:00:00Z", "results": []},
    ],
    "has_more": False,
}
OPENAI = {
    "object": "page",
    "data": [
        {"object": "bucket", "start_time": 1759622400, "end_time": 1759708800, "results": [  # 2025-10-05 00:00 UTC
            {"project_id": "p1", "model": "m", "batch": False, "num_model_requests": 7, "input_tokens": 5000,
             "input_cached_tokens": 4000, "input_cache_write_tokens": 100, "output_tokens": 500},
            {"project_id": "p2", "model": "m", "batch": True, "num_model_requests": 3, "input_tokens": 2000,
             "input_cached_tokens": 0, "output_tokens": 200},
        ]},
    ],
    "has_more": False,
}


class ImporterTests(unittest.TestCase):
    def path(self, obj):
        p = tmp_json(obj)
        self.addCleanup(os.unlink, p)
        return p

    def test_anthropic_fields_and_empty_results_skipped(self):
        recs, warns = load_anthropic(self.path(ANTHROPIC))
        self.assertEqual(len(recs), 2)
        a, b = recs
        self.assertEqual((a.input_tokens, a.cached_input_tokens, a.cache_write_tokens, a.cache_write_1h_tokens, a.output_tokens),
                         (1000, 4000, 100, 50, 500))
        self.assertEqual(a.workload, "ws1")
        self.assertEqual(a.date, dt.date(2026, 10, 5))
        self.assertEqual(b.tier, "batch")
        self.assertEqual(warns, [])

    def test_openai_input_is_total_including_cache(self):
        recs, _ = load_openai(self.path(OPENAI))
        a, b = recs
        self.assertEqual(a.input_tokens, 900)  # 5000 total less 4000 cached less 100 cache write
        self.assertEqual(a.cached_input_tokens, 4000)
        self.assertEqual(a.cache_write_tokens, 100)
        self.assertEqual(a.requests, 7)
        self.assertEqual(a.date, dt.date(2025, 10, 5))
        self.assertEqual(b.tier, "batch")

    def test_openai_inconsistent_cache_counts_rejected(self):
        bad = {"data": [{"start_time": 1759622400, "results": [
            {"model": "m", "input_tokens": 100, "input_cached_tokens": 200, "output_tokens": 1}]}]}
        with self.assertRaises(ValueError):
            load_openai(self.path(bad))

    def test_missing_model_warned(self):
        obj = {"data": [{"starting_at": "2026-10-05T00:00:00Z", "results": [
            {"uncached_input_tokens": 10, "output_tokens": 5}]}]}
        _, warns = load_anthropic(self.path(obj))
        self.assertIn("no model", warns[0])

    def test_detect_format(self):
        self.assertEqual(detect_format(self.path(ANTHROPIC)), "anthropic")
        self.assertEqual(detect_format(self.path(OPENAI)), "openai")
        self.assertEqual(detect_format(self.path([{"date": "2026-01-01"}])), "generic")

    def test_generic_input_includes_cache_normalised(self):
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        fh.write("date,model,input_tokens,output_tokens,cached_input_tokens\n2026-01-01,m,1000,10,400\n")
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        recs, _ = load_usage(fh.name, input_includes_cache=True)
        self.assertEqual((recs[0].input_tokens, recs[0].cached_input_tokens), (600, 400))
        recs, _ = load_usage(fh.name)
        self.assertEqual((recs[0].input_tokens, recs[0].cached_input_tokens), (1000, 400))

    def test_reasoning_tokens_cannot_exceed_output(self):
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        fh.write("date,model,input_tokens,output_tokens,reasoning_tokens\n2026-01-01,m,1,10,11\n2026-01-02,m,1,10,4\n")
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        recs, warns = load_usage(fh.name)
        self.assertEqual(len(recs), 1)
        self.assertIn("1 row", warns[0])

    def test_labels_map_ids_to_workload_and_team(self):
        recs, _ = load_anthropic(self.path(ANTHROPIC))
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        fh.write("id,workload,team\nws1,support-bot,Operations\n")
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        out = apply_labels(recs, load_labels(fh.name))
        self.assertEqual((out[0].workload, out[0].team), ("support-bot", "Operations"))
        self.assertEqual(out[1].workload, "ws2")  # unlabelled ids pass through


class ProjectionTests(unittest.TestCase):
    def test_exhaustion_walks_calendar_days(self):
        # Base month 2026-11 costs 3000 (100 a day over 30 days). December has 31 days so 3100/31 = 100 a day.
        # 150 remaining is used up one and a half days into December: 2026-12-02.
        d = _exhaust_date(150.0, 3000.0, 0.0, "2026-11", dt.date(2026, 11, 30))
        self.assertEqual(d, dt.date(2026, 12, 2))

    def test_exhaustion_spans_months_exactly(self):
        # Flat 3100 a month in a 31 day month is 100 a day. 3250 remaining from 1 Dec: all December (3100) then 1.5 days of January.
        d = _exhaust_date(3250.0, 3100.0, 0.0, "2026-11", dt.date(2026, 11, 30))
        self.assertEqual(d.month, 1)
        self.assertEqual(d.year, 2027)
        self.assertLessEqual(d.day, 3)

    def test_growth_brings_date_forward(self):
        flat = _exhaust_date(50000.0, 10000.0, 0.0, "2026-11", dt.date(2026, 11, 30))
        grow = _exhaust_date(50000.0, 10000.0, 0.10, "2026-11", dt.date(2026, 11, 30))
        self.assertLess(grow, flat)

    def test_already_exhausted_returns_last_date(self):
        self.assertEqual(_exhaust_date(-1.0, 100.0, 0.0, "2026-11", dt.date(2026, 11, 30)), dt.date(2026, 11, 30))

    def test_partial_month_start_uses_remaining_days_only(self):
        # Last usage 2026-11-20. Remaining days of November: 10 of 30 at 3000 a month = 1000.
        d = _exhaust_date(500.0, 3000.0, 0.0, "2026-10", dt.date(2026, 11, 20))
        self.assertEqual(d.month, 11)

    def test_single_partial_month_is_scaled_and_flagged(self):
        a = analyze([rec("2026-11-01", cost=100.0), rec("2026-11-10", cost=100.0)])
        self.assertTrue(a["data_quality"]["run_rate_scaled_from_partial_month"])
        self.assertAlmostEqual(a["trailing"]["run_rate"], 200.0 / 10 * 30)

    def test_short_history_finding(self):
        a = analyze([rec("2026-10-01", cost=10.0), rec("2026-10-31", cost=0.0)])
        self.assertTrue(any("short history" in f["title"] for f in a["findings"]))

    def test_run_rate_is_latest_complete_month(self):
        rows = []
        for m, c in ((8, 100.0), (9, 200.0), (10, 400.0)):
            rows += [rec(f"2026-{m:02d}-01", cost=c), rec(f"2026-{m:02d}-28" if m == 9 else f"2026-{m:02d}-31", cost=0.0)]
        a = analyze(rows)
        self.assertEqual(a["trailing"]["run_rate"], 400.0)
        self.assertAlmostEqual(a["trailing"]["trailing_average"], 700 / 3)


class ReconciliationTests(unittest.TestCase):
    def rows(self):
        return [rec("2026-10-01", cost=600.0), rec("2026-10-31", cost=400.0)]

    def test_within_tolerance_no_finding(self):
        a = analyze(self.rows(), reconcile=1010.0)
        self.assertTrue(a["reconciliation"]["within_tolerance"])
        self.assertFalse(any("reconcile" in f["title"] for f in a["findings"]))

    def test_outside_tolerance_raises_finding_with_question(self):
        a = analyze(self.rows(), reconcile=1500.0)
        self.assertFalse(a["reconciliation"]["within_tolerance"])
        self.assertAlmostEqual(a["reconciliation"]["difference_pct"], -1 / 3)
        f = next(f for f in a["findings"] if "reconcile" in f["title"])
        self.assertTrue(f["question"])

    def test_invoice_must_be_positive(self):
        with self.assertRaises(ValueError):
            analyze(self.rows(), reconcile=0.0)


class ThresholdTests(unittest.TestCase):
    def test_scorecard_cuts_are_configurable(self):
        rows = [rec(wl="a", cost=80.0), rec(wl="(untagged)", cost=20.0)]
        default = analyze(rows)["scorecard"]["dimensions"][0]["score"]
        strict = analyze(rows, thresholds={"attribution_cuts": (0.9, 0.95, 0.98, 0.99)})["scorecard"]["dimensions"][0]["score"]
        self.assertEqual(default, 2)
        self.assertEqual(strict, 0)

    def test_invalid_cuts_rejected(self):
        with self.assertRaises(ValueError):
            analyze([rec(cost=1.0)], thresholds={"outcome_cuts": (0.5, 0.2, 0.9, 0.95)})
        with self.assertRaises(ValueError):
            analyze([rec(cost=1.0)], thresholds={"outcome_cuts": (0.1, 0.2)})

    def test_unknown_threshold_key_is_a_cli_error(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "u.csv"), "w", encoding="utf-8") as fh:
            fh.write("date,model,input_tokens,output_tokens,cost\n2026-01-01,m,1,1,5\n")
        with open(os.path.join(d, "t.json"), "w", encoding="utf-8") as fh:
            json.dump({"nonsense": 1}, fh)
        rc = main(["analyze", "--usage", os.path.join(d, "u.csv"), "--thresholds", os.path.join(d, "t.json"),
                   "--out", os.path.join(d, "r.html")])
        self.assertEqual(rc, 2)


class InvariantTests(unittest.TestCase):
    def test_every_dimension_sums_to_the_total(self):
        d = tempfile.mkdtemp()
        self.assertEqual(main(["sample", "--out", d]), 0)
        out = os.path.join(d, "a.json")
        self.assertEqual(main(["analyze", "--usage", f"{d}/usage.csv", "--prices", f"{d}/prices.json",
                               "--out", os.path.join(d, "r.html"), "--json", out]), 0)
        with open(out, encoding="utf-8") as fh:
            a = json.load(fh)
        total = a["totals"]["cost"]
        for key in ("workloads", "teams", "models", "providers"):
            self.assertAlmostEqual(math.fsum(r["cost"] for r in a[key]), total, places=6, msg=key)
            self.assertAlmostEqual(math.fsum(r["share"] for r in a[key]), 1.0, places=9, msg=key)
        self.assertAlmostEqual(math.fsum(m["cost"] for m in a["monthly"]), total, places=6)

    def test_sample_golden_values(self):
        """Values verified against an independent recomputation that shares no code with the tool."""
        d = tempfile.mkdtemp()
        main(["sample", "--out", d])
        out = os.path.join(d, "a.json")
        main(["analyze", "--usage", f"{d}/usage.csv", "--prices", f"{d}/prices.json", "--outcomes", f"{d}/outcomes.csv",
              "--budget", "1200000", "--fy-start", "2026-07-01", "--out", os.path.join(d, "r.html"), "--json", out])
        with open(out, encoding="utf-8") as fh:
            a = json.load(fh)
        self.assertAlmostEqual(a["totals"]["cost"], 727767.94, places=2)
        self.assertEqual(a["budget"]["flat_exhaustion"], "2027-03-27")
        self.assertEqual(a["budget"]["growth_exhaustion"], "2027-03-08")
        self.assertEqual(a["scorecard"]["total"], 7)
        cpo = {w["name"]: w["cost_per_outcome"] for w in a["workloads"] if w["cost_per_outcome"]}
        self.assertAlmostEqual(cpo["client-support-assistant"], 0.3456, places=4)
        self.assertAlmostEqual(cpo["document-analysis"], 2.3146, places=4)
        self.assertAlmostEqual(cpo["fraud-triage"], 0.3737, places=4)


class ProviderEndToEnd(unittest.TestCase):
    def test_both_provider_formats_price_reconcile_and_label(self):
        d = tempfile.mkdtemp()
        main(["sample", "--out", d])
        for fmt in ("anthropic", "openai"):
            out = os.path.join(d, f"{fmt}.json")
            rc = main(["analyze", "--usage", f"{d}/{fmt}_usage.json", "--prices", f"{d}/prices_cache.json",
                       "--labels", f"{d}/labels.csv", "--reconcile", "10000", "--sample",
                       "--out", os.path.join(d, f"{fmt}.html"), "--json", out,
                       "--showback-csv", os.path.join(d, f"{fmt}.csv")])
            self.assertEqual(rc, 0, fmt)
            with open(out, encoding="utf-8") as fh:
                a = json.load(fh)
            self.assertEqual(a["source"]["format"], fmt)
            names = {w["name"] for w in a["workloads"]}
            self.assertEqual(names, {"client-support-assistant", "document-analysis", "fraud-triage"})
            self.assertGreater(a["totals"]["cache_hit_rate"], 0.5)
            self.assertEqual(a["data_quality"]["unpriced_rows"], 0)
            with open(os.path.join(d, f"{fmt}.html"), encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn("Cache hit", html)
            self.assertIn("Computed spend against the invoice", html)
            self.assertNotIn("<script", html)

    def test_provider_report_without_prices_fails_clearly(self):
        d = tempfile.mkdtemp()
        main(["sample", "--out", d])
        rc = main(["analyze", "--usage", f"{d}/anthropic_usage.json", "--out", os.path.join(d, "x.html")])
        self.assertEqual(rc, 2)

    def test_batch_without_multiplier_is_reported_not_priced(self):
        d = tempfile.mkdtemp()
        main(["sample", "--out", d])
        with open(f"{d}/prices_cache.json", encoding="utf-8") as fh:
            prices = json.load(fh)
        del prices["tier_multipliers"]
        with open(f"{d}/nobatch.json", "w", encoding="utf-8") as fh:
            json.dump(prices, fh)
        out = os.path.join(d, "a.json")
        rc = main(["analyze", "--usage", f"{d}/anthropic_usage.json", "--prices", f"{d}/nobatch.json",
                   "--out", os.path.join(d, "r.html"), "--json", out])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as fh:
            a = json.load(fh)
        self.assertGreater(a["data_quality"]["unpriced_rows"], 0)
        self.assertTrue(any("no multiplier supplied" in k for k in a["data_quality"]["unpriced_by_reason"]))


if __name__ == "__main__":
    unittest.main()
