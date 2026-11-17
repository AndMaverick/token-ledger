import datetime as dt
import json
import os
import tempfile
import unittest

from tokenledger.analyze import analyze
from tokenledger.cli import main
from tokenledger.ingest import UNASSIGNED, UNTAGGED, Record, apply_prices, load_usage


def rec(d, model="m", wl="a", i=1_000_000, o=1_000_000, cost=None, prov="p"):
    return Record(dt.date.fromisoformat(d), prov, model, wl, i, o, 0, cost)


class IngestTests(unittest.TestCase):
    def write(self, text, suffix=".csv"):
        fh = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8")
        fh.write(text)
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        return fh.name

    def test_aliases_and_untagged(self):
        p = self.write("timestamp,model_name,prompt_tokens,completion_tokens,cost_usd\n2026-11-01T10:00:00Z,x,10,5,$1.50\n")
        recs, warns = load_usage(p)
        self.assertEqual(recs[0].workload, UNTAGGED)
        self.assertEqual(recs[0].cost, 1.5)
        self.assertEqual(warns, [])

    def test_missing_column_message(self):
        p = self.write("date,model\n2026-01-01,x\n")
        with self.assertRaises(ValueError) as cm:
            load_usage(p)
        self.assertIn("input_tokens", str(cm.exception))

    def test_bad_rows_counted(self):
        p = self.write("date,model,input_tokens,output_tokens\n2026-01-01,x,1,1\nnot-a-date,x,1,1\n")
        recs, warns = load_usage(p)
        self.assertEqual(len(recs), 1)
        self.assertIn("1 row", warns[0])

    def test_jsonl(self):
        p = self.write('{"date":"2026-01-02","model":"x","input_tokens":3,"output_tokens":4,"cost":2}\n', ".jsonl")
        recs, _ = load_usage(p)
        self.assertEqual(recs[0].cost, 2.0)

    def test_pricing_fills_and_counts_unpriced(self):
        recs = [rec("2026-01-01", "a"), rec("2026-01-01", "zzz")]
        out, un = apply_prices(recs, {"a": {"input_per_million": 2.0, "output_per_million": 8.0}})
        self.assertAlmostEqual(out[0].cost, 10.0)
        self.assertEqual(un, {"model not in price file": 1})


class AnalyzeTests(unittest.TestCase):
    def test_totals_and_shares(self):
        recs = [rec("2026-01-05", "big", cost=90.0), rec("2026-01-06", "small", cost=10.0)]
        a = analyze(recs)
        self.assertAlmostEqual(a["totals"]["cost"], 100.0)
        self.assertAlmostEqual(a["models"][0]["share"], 0.9)
        self.assertTrue(any("One model" in f["title"] for f in a["findings"]))

    def test_cost_per_outcome(self):
        recs = [rec("2026-01-05", wl="a", cost=100.0), rec("2026-01-05", wl="b", cost=50.0)]
        a = analyze(recs, outcomes={"a": 10})
        wa = next(w for w in a["workloads"] if w["name"] == "a")
        self.assertAlmostEqual(wa["cost_per_outcome"], 10.0)
        wb = next(w for w in a["workloads"] if w["name"] == "b")
        self.assertIsNone(wb["cost_per_outcome"])

    def test_budget_flat_exhaustion_before_year_end(self):
        recs = []
        for m in (7, 8, 9, 10):
            recs.append(rec(f"2026-{m:02d}-01", cost=100.0))
            recs.append(rec(f"2026-{m:02d}-28" if m != 10 else "2026-10-31", cost=0.0))
        a = analyze(recs, budget=1000.0, fy_start=dt.date(2026, 7, 1))
        b = a["budget"]
        self.assertAlmostEqual(b["spent_to_date"], 400.0)
        self.assertTrue(b["flat_before_year_end"])

    def test_partial_final_month_excluded_from_run_rate(self):
        recs = [rec("2026-08-01", cost=100.0), rec("2026-08-31", cost=0.0),
                rec("2026-09-01", cost=100.0), rec("2026-09-30", cost=0.0),
                rec("2026-10-01", cost=100.0), rec("2026-10-31", cost=0.0),
                rec("2026-11-02", cost=5.0)]
        a = analyze(recs)
        self.assertNotIn("2026-11", a["trailing"]["months"])
        self.assertAlmostEqual(a["trailing"]["run_rate"], 100.0)

    def test_scenario_is_plain_arithmetic(self):
        recs = [rec("2026-01-05", wl="a", i=1_000_000, o=1_000_000, cost=30.0)]
        s = {"workloads": ["a"], "share": 0.5, "input_per_million": 1.0, "output_per_million": 2.0}
        a = analyze(recs, scenario=s)
        self.assertAlmostEqual(a["scenario"]["current_cost_of_slice"], 15.0)
        self.assertAlmostEqual(a["scenario"]["alt_cost_of_slice"], 1.5)
        self.assertAlmostEqual(a["scenario"]["difference"], 13.5)

    def test_no_priced_records_raises(self):
        with self.assertRaises(ValueError):
            analyze([rec("2026-01-01")])


class V2Tests(unittest.TestCase):
    def test_team_column_separate_from_workload(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "u.csv")
        open(p, "w").write("date,model,input_tokens,output_tokens,cost,team,workload\n2026-01-01,m,1,1,5,Risk,fraud\n2026-01-01,m,1,1,5,,fraud\n")
        recs, _ = load_usage(p)
        self.assertEqual(recs[0].team, "Risk")
        self.assertEqual(recs[1].team, UNASSIGNED)
        self.assertEqual(recs[0].workload, "fraud")

    def test_scorecard_tiers(self):
        recs = [rec("2026-01-05", wl="a", cost=95.0), rec("2026-01-05", wl=UNTAGGED, cost=5.0)]
        a = analyze(recs, outcomes={"a": 10})
        dims = {d["name"]: d for d in a["scorecard"]["dimensions"]}
        self.assertEqual(dims["Attribution"]["score"], 4)  # 95% tagged
        self.assertEqual(dims["Outcome measurement"]["score"], 4)  # 95% covered
        self.assertIsNone(dims["Budget visibility"]["score"])
        self.assertEqual(a["scorecard"]["max"], 16)

    def test_sensitivity_is_arithmetic(self):
        recs = []
        for m in (8, 9, 10):
            recs.append(rec(f"2026-{m:02d}-01", cost=100.0))
            recs.append(rec(f"2026-{m:02d}-28" if m == 9 else f"2026-{m:02d}-31", cost=0.0))
        a = analyze(recs, budget=1200.0, fy_start=dt.date(2026, 8, 1))
        sn = a["sensitivity"]
        # 3 months spent (300); last is 31 Oct so no partial month; 9 months left at 100 flat = 900 => 1200
        zero = next(r for r in sn["grid"] if r["growth"] == 0.0)
        flat = next(c for c in zero["cells"] if c["price_change"] == 0.0)
        self.assertEqual(sn["months_left"], 9)
        self.assertAlmostEqual(flat["fy_total"], 1200.0)
        cut = next(c for c in zero["cells"] if c["price_change"] == -0.30)
        self.assertAlmostEqual(cut["fy_total"], 300.0 + 900.0 * 0.7)

    def test_findings_carry_questions(self):
        a = analyze([rec("2026-01-05", wl=UNTAGGED, cost=100.0)])
        self.assertTrue(all(f["question"] for f in a["findings"] if "priced" not in f["title"]))


class EndToEnd(unittest.TestCase):
    def test_sample_pipeline(self):
        d = tempfile.mkdtemp()
        self.assertEqual(main(["sample", "--out", d]), 0)
        out = os.path.join(d, "r.html")
        rc = main(["analyze", "--usage", f"{d}/usage.csv", "--prices", f"{d}/prices.json", "--outcomes", f"{d}/outcomes.csv",
                   "--budget", "1200000", "--fy-start", "2026-07-01", "--scenario", f"{d}/scenario.json",
                   "--sample", "--out", out, "--json", f"{d}/a.json", "--showback-csv", f"{d}/sb.csv"])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as fh:
            html = fh.read()
        with open(f"{d}/sb.csv") as fh:
            self.assertIn("team,Risk", fh.read())
        self.assertIn("ILLUSTRATIVE EXAMPLE", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("\u2014", html)
        with open(f"{d}/a.json") as fh:
            json.load(fh)
        self.assertIn("Spend control at a glance", html)
        self.assertIn("Spend by team", html)
        self.assertIn("Financial year spend under stated assumptions", html)

    def test_error_exit_code(self):
        self.assertEqual(main(["analyze", "--usage", "/nonexistent.csv", "--out", "/tmp/x.html"]), 2)


class HardeningTests(unittest.TestCase):
    def _csv(self, body):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "u.csv")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("date,model,input_tokens,output_tokens,cost,workload,team\n" + body)
        return d, p

    def test_non_finite_numbers_are_skipped_and_counted(self):
        _, p = self._csv("2026-01-01,m,1,1,nan,a,t\n2026-01-02,m,1,1,inf,a,t\n2026-01-03,m,1,1,5,a,t\n")
        recs, warns = load_usage(p)
        self.assertEqual(len(recs), 1)
        self.assertIn("2 row", warns[0])

    def test_negative_tokens_rejected(self):
        _, p = self._csv("2026-01-01,m,-1,1,5,a,t\n2026-01-02,m,1,1,5,a,t\n")
        recs, warns = load_usage(p)
        self.assertEqual(len(recs), 1)

    def test_negative_cost_refused_with_clear_message(self):
        with self.assertRaises(ValueError) as cm:
            analyze([rec("2026-01-01", cost=10.0), rec("2026-01-02", cost=-4.0)])
        self.assertIn("negative costs", str(cm.exception))

    def test_usage_past_fy_end_refused(self):
        with self.assertRaises(ValueError):
            analyze([rec("2026-01-01", cost=1.0), rec("2027-02-01", cost=1.0)], budget=100.0, fy_start=dt.date(2026, 1, 1))

    def test_fy_start_after_data_refused(self):
        with self.assertRaises(ValueError):
            analyze([rec("2026-01-01", cost=1.0)], budget=100.0, fy_start=dt.date(2027, 1, 1))

    def test_showback_csv_neutralises_formulas(self):
        d, p = self._csv("2026-01-01,m,1,1,5,a,=cmd|x\n")
        out = os.path.join(d, "sb.csv")
        rc = main(["analyze", "--usage", p, "--out", os.path.join(d, "r.html"), "--showback-csv", out])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("'=cmd|x", text)
        self.assertNotIn(",=cmd", text)

    def test_html_escapes_hostile_names(self):
        d, p = self._csv('2026-01-01,m,1,1,5,"<script>alert(1)</script>",t\n')
        out = os.path.join(d, "r.html")
        main(["analyze", "--usage", p, "--out", out])
        with open(out, encoding="utf-8") as fh:
            self.assertNotIn("<script", fh.read())

    def test_budget_requires_fy_start(self):
        d, p = self._csv("2026-01-01,m,1,1,5,a,t\n")
        self.assertEqual(main(["analyze", "--usage", p, "--out", os.path.join(d, "r.html"), "--budget", "100"]), 2)


if __name__ == "__main__":
    unittest.main()
