"""Anonymisation must hide names and size while leaving every ratio exactly as measured."""
import csv
import json
import os
import tempfile
import unittest

from tokenledger.analyze import analyze
from tokenledger.anonymise import anonymise
from tokenledger.cli import main
from tokenledger.ingest import load_usage

ROWS = (
    "date,provider,model,workload,team,input_tokens,cached_input_tokens,output_tokens,cost\n"
    "2026-09-01,acme,m1,billing-bot,Finance Ops,1000,3000,500,40.0\n"
    "2026-09-02,acme,m1,billing-bot,Finance Ops,2000,1000,700,60.0\n"
    "2026-09-03,acme,m2,legal-search,Counsel,500,0,100,25.0\n"
    "2026-09-04,acme,m2,,,300,0,50,10.0\n"
)


class AnonymiseTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.src = os.path.join(self.dir, "u.csv")
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write(ROWS)

    def run_cli(self, *extra):
        out, key = os.path.join(self.dir, "a.csv"), os.path.join(self.dir, "k.json")
        rc = main(["anonymise", "--usage", self.src, "--out", out, "--key-out", key, *extra])
        self.assertEqual(rc, 0)
        return out, key

    def test_names_are_replaced_and_key_maps_back(self):
        out, key = self.run_cli()
        text = open(out, encoding="utf-8").read()
        for real in ("billing-bot", "legal-search", "Finance Ops", "Counsel"):
            self.assertNotIn(real, text)
        k = json.load(open(key, encoding="utf-8"))
        self.assertEqual(k["workloads"], {"workload-A": "billing-bot", "workload-B": "legal-search"})
        self.assertEqual(k["teams"], {"team-A": "Finance Ops", "team-B": "Counsel"})

    def test_untagged_and_unassigned_survive_as_gaps(self):
        out, _ = self.run_cli()
        recs, _ = load_usage(out)
        self.assertIn("(untagged)", {r.workload for r in recs})
        self.assertIn("(unassigned)", {r.team for r in recs})

    def test_ratios_and_shares_are_unchanged_by_scale(self):
        base, _ = load_usage(self.src)
        a0 = analyze(base)
        out, _ = self.run_cli("--scale", "7.5")
        scaled, _ = load_usage(out)
        a1 = analyze(scaled)
        self.assertAlmostEqual(a1["totals"]["cost"], a0["totals"]["cost"] * 7.5, places=4)
        self.assertAlmostEqual(a1["totals"]["cache_hit_rate"], a0["totals"]["cache_hit_rate"], places=3)
        self.assertEqual([round(w["share"], 6) for w in a1["workloads"]], [round(w["share"], 6) for w in a0["workloads"]])
        self.assertEqual(a1["untagged_share"], a0["untagged_share"])

    def test_pseudonyms_rank_by_spend(self):
        recs, _ = load_usage(self.src)
        anon, key = anonymise(recs)
        self.assertEqual(key["workloads"]["workload-A"], "billing-bot")  # 100.0 against 25.0

    def test_bad_scale_rejected(self):
        recs, _ = load_usage(self.src)
        for bad in (0.0, -1.0, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                anonymise(recs, bad)

    def test_key_and_output_must_differ(self):
        p = os.path.join(self.dir, "same")
        self.assertEqual(main(["anonymise", "--usage", self.src, "--out", p, "--key-out", p]), 2)

    def test_unpriced_rows_are_dropped_and_counted(self):
        with open(self.src, "a", encoding="utf-8") as fh:
            fh.write("2026-09-05,acme,m3,x,y,1,0,1,\n")
        _, key = self.run_cli()
        self.assertEqual(json.load(open(key, encoding="utf-8"))["rows_dropped_without_cost"], 1)

    def test_output_columns_roundtrip(self):
        out, _ = self.run_cli()
        with open(out, encoding="utf-8", newline="") as fh:
            header = next(csv.reader(fh))
        self.assertIn("cached_input_tokens", header)
        self.assertEqual(header[-1], "cost")


if __name__ == "__main__":
    unittest.main()
