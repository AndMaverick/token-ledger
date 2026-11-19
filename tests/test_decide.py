"""Decision tools. Every expected value is worked by hand in the comment beside it."""
import json
import os
import tempfile
import unittest

from tokenledger import decide as d
from tokenledger.cli import main


def ue(**kw):
    base = dict(price_per_user=20, requests_per_user=200, input_tokens=2000, output_tokens=500, input_price_per_1m=3, output_price_per_1m=15)
    base.update(kw)
    return d.UnitEconomics(**base)


class UnitEconomics(unittest.TestCase):
    def test_margin_by_hand(self):
        # per request (2000*3 + 500*15) / 1e6 = 0.0135; 200 requests = 2.70; profit 17.30; margin 0.865
        e = ue()
        self.assertAlmostEqual(e.cost_per_request(), 0.0135)
        self.assertAlmostEqual(e.inference_cost(), 2.70)
        self.assertAlmostEqual(e.gross_margin(), 0.865)
        self.assertEqual(e.breakeven_users(1730), 100)
        self.assertEqual(e.max_requests_for_margin(0.9), 148)  # 2.00 / 0.0135 = 148.1
        self.assertAlmostEqual(e.price_for_margin(0.9), 27.0)  # 2.70 / 0.1

    def test_caching_lowers_cost(self):
        # half the input cached at 0.30: input 2000 * (0.5*3 + 0.5*0.3) = 3300 ; plus 7500 ; = 0.0108
        e = ue(cached_share=0.5, cached_input_price_per_1m=0.3)
        self.assertAlmostEqual(e.cost_per_request(), 0.0108)
        self.assertAlmostEqual(e.inference_cost(), 2.16)

    def test_the_heavy_user_tail(self):
        e = ue()
        self.assertAlmostEqual(e.loss_threshold_requests(), 20 / 0.0135)  # 1481.5 requests
        self.assertAlmostEqual(e.tail_margin(10), (20 - 27) / 20)  # 2000 requests cost 27: margin -0.35
        self.assertAlmostEqual(e.tail_margin(1), e.gross_margin())

    def test_a_losing_user_has_no_breakeven(self):
        self.assertIsNone(ue(requests_per_user=2000).breakeven_users(1000))

    def test_bad_inputs_are_refused(self):
        for kw in ({"price_per_user": 0}, {"requests_per_user": -1}, {"cached_share": 1.5}, {"input_tokens": float("nan")}):
            with self.assertRaises(ValueError):
                ue(**kw)
        with self.assertRaises(ValueError):
            ue().max_requests_for_margin(1)
        with self.assertRaises(ValueError):
            ue().price_for_margin(1)

    def test_sweep(self):
        self.assertEqual([round(m, 3) for _, m in d.sweep(ue(), "requests_per_user", [100, 200])], [0.932, 0.865])


def case(**kw):
    base = dict(name="c", users=100, hours_saved_per_user_month=(1, 2, 3), hourly_cost=50, adoption=(0.4, 0.5, 0.6),
                monthly_run_cost=500, build_cost=10000)
    base.update(kw)
    return d.UseCase(**base)


class Roi(unittest.TestCase):
    def test_point_estimate_by_hand(self):
        # value 100 * 0.5 * 2 * 50 = 5000 ; (5000 - 500) * 12 - 10000 = 44000 ; roi 4.4
        self.assertEqual(d.point_estimate(case()), {"net": 44000.0, "roi": 4.4})

    def test_tornado_by_hand(self):
        rows = d.tornado(case())
        # hours 1..3 -> 14000..74000 (swing 60000) ; adoption 0.4..0.6 -> 32000..56000 (swing 24000)
        self.assertEqual([r["input"] for r in rows], ["hours", "adoption"])
        self.assertEqual((rows[0]["net_at_low"], rows[0]["net_at_high"], rows[0]["swing"]), (14000.0, 74000.0, 60000.0))
        self.assertEqual((rows[1]["net_at_low"], rows[1]["net_at_high"]), (32000.0, 56000.0))

    def test_no_uncertainty_collapses_the_distribution(self):
        c = case(hours_saved_per_user_month=2, adoption=0.5)
        r = d.simulate(c, trials=200)
        self.assertEqual((r["p10"], r["p50"], r["p90"], r["prob_positive"]), (44000.0, 44000.0, 44000.0, 1.0))

    def test_simulation_is_reproducible_and_ordered(self):
        a, b = d.simulate(case(), trials=1000), d.simulate(case(), trials=1000)
        self.assertEqual(a, b)
        self.assertLess(a["p10"], a["p50"])
        self.assertLess(a["p50"], a["p90"])

    def test_a_hopeless_case_shows_it(self):
        r = d.simulate(case(build_cost=(900000, 1000000, 1100000)), trials=500)
        self.assertEqual(r["prob_positive"], 0.0)

    def test_ranking_and_validation(self):
        good, bad = case(name="good"), case(name="bad", hourly_cost=1)
        self.assertEqual([r["name"] for r in d.rank_cases([bad, good], trials=200)], ["good", "bad"])
        for kw in ({"adoption": (0.5, 0.4, 0.6)}, {"adoption": (0.5, 0.9, 1.4)}, {"users": 0}, {"build_cost": -5}):
            with self.assertRaises(ValueError):
                case(**kw)


class BuildBuy(unittest.TestCase):
    build = d.Option("build", upfront=100000, annual=20000, annual_benefit=80000, delay_years=1)
    buy = d.Option("buy", upfront=0, annual=50000, annual_benefit=80000)

    def test_ranking_and_payback_by_hand(self):
        # build flows: -120000, 60000, 60000 (sums to 0) ; buy flows: 30000 each year, 90000
        r = d.compare([self.build, self.buy], years=3, rate=0.0)
        self.assertEqual([x["name"] for x in r], ["buy", "build"])
        self.assertEqual((r[0]["npv"], r[1]["npv"]), (90000.0, 0.0))
        self.assertEqual((r[1]["payback_year"], r[0]["payback_year"]), (2, 0))
        self.assertEqual(r[1]["total_cost"], 160000.0)

    def test_irr_by_hand(self):
        # 100 x^2 = 60 x + 60 -> x = (60 + sqrt(27600)) / 200 = 1.13066 ; irr 0.13066
        self.assertAlmostEqual(d.irr([-100, 60, 60]), 0.13066, places=4)
        self.assertIsNone(d.irr([100, 50]))  # never negative: no rate zeroes it

    def test_discounting_delays_payback(self):
        flows = [-100, 60, 60]
        self.assertEqual(d.payback(flows), 2)
        self.assertEqual(d.payback(flows, 0.5), None)  # -100 + 40 + 26.7 stays negative

    def test_crossover_by_hand(self):
        # a: 0 upfront, 100/yr. b: 250 upfront, 20/yr. cumulative a 100,200,300,400 ; b 270,290,310,330. flips in year 3
        a, b = d.Option("a", 0, 100), d.Option("b", 250, 20)
        self.assertEqual(d.crossover_year(a, b), 3)
        self.assertIsNone(d.crossover_year(a, d.Option("c", 0, 200)))

    def test_bad_inputs_are_refused(self):
        with self.assertRaises(ValueError):
            d.compare([], 3)
        with self.assertRaises(ValueError):
            d.compare([self.buy], 0)
        with self.assertRaises(ValueError):
            d.Option("x", -1, 1)
        with self.assertRaises(ValueError):
            d.npv([1, 2], -1)


W = {"price": 3, "quality": 1}
S = {"A": {"price": 8, "quality": 5}, "B": {"price": 5, "quality": 8}}


class Vendors(unittest.TestCase):
    def test_rank_and_margin_by_hand(self):
        # A: 0.75*8 + 0.25*5 = 7.25 ; B: 0.75*5 + 0.25*8 = 5.75
        self.assertEqual(d.rank(W, S), [("A", 7.25), ("B", 5.75)])
        self.assertEqual(d.margin(W, S), 1.5)

    def test_ties_break_alphabetically(self):
        self.assertEqual(d.rank({"price": 1, "quality": 1}, S)[0][0], "A")

    def test_flip_points_by_hand(self):
        # quality weight q flips at 24 + 5q = 15 + 8q -> q = 3 (+200%). price weight p flips at 8p + 5 = 5p + 8 -> p = 1 (-66.7%)
        fp = d.flip_points(W, S)
        self.assertEqual((fp[0]["criterion"], fp[0]["direction"], fp[0]["new_leader"]), ("price", "down", "B"))
        self.assertAlmostEqual(fp[0]["pct_change"], -2 / 3, places=3)
        self.assertEqual((fp[1]["criterion"], fp[1]["direction"]), ("quality", "up"))
        self.assertAlmostEqual(fp[1]["pct_change"], 2.0, places=3)

    def test_a_dominant_vendor_has_no_flip_points_and_wins_every_trial(self):
        dom = {"A": {"price": 9, "quality": 9}, "B": {"price": 2, "quality": 2}}
        self.assertEqual(d.flip_points(W, dom), [])
        self.assertEqual(d.win_share(W, dom, trials=200), {"A": 1.0, "B": 0.0})

    def test_win_share_splits_when_the_matrix_is_close(self):
        share = d.win_share({"price": 1, "quality": 1}, S, noise=0.5, trials=2000)
        self.assertAlmostEqual(share["A"] + share["B"], 1.0)
        self.assertTrue(0.3 < share["A"] < 0.7)

    def test_validation(self):
        with self.assertRaises(ValueError):
            d.rank(W, {"A": {"price": 8}})
        with self.assertRaises(ValueError):
            d.rank(W, {"A": {"price": 11, "quality": 5}})
        with self.assertRaises(ValueError):
            d.normalize({"a": 0})
        with self.assertRaises(ValueError):
            d.rank(W, {})


class Readiness(unittest.TestCase):
    answers = {k: [3, 3, 3] for k in d.DIMENSIONS}

    def test_score_gaps_and_roadmap_by_hand(self):
        r = d.score(self.answers)  # (3 - 1) / 4 * 100 = 50 in every dimension
        self.assertEqual((r["overall"], r["level"]), (50.0, "Developing"))
        self.assertEqual(len(d.gaps(r)), 6)
        self.assertEqual(d.gaps(r)[0], ("data", 10.0))
        # impact: data and governance 10 * 0.20 = 2.0, the rest 10 * 0.15 = 1.5
        self.assertEqual([x[0] for x in d.roadmap(r)], ["data", "governance", "operations", "strategy", "talent", "technology"])

    def test_levels(self):
        self.assertEqual([d.level(x) for x in (100, 80, 79.9, 60, 40, 39.9, 0)], ["Leading", "Leading", "Scaling", "Scaling", "Developing", "Emerging", "Emerging"])

    def test_bad_answers_are_refused(self):
        with self.assertRaises(ValueError):
            d.score({**self.answers, "data": [6]})
        with self.assertRaises(ValueError):
            d.score({k: v for k, v in self.answers.items() if k != "data"})
        with self.assertRaises(ValueError):
            d.score(self.answers, {"data": 0.5})


class Command(unittest.TestCase):
    def run_kind(self, kind, spec):
        with tempfile.TemporaryDirectory() as t:
            src, out = os.path.join(t, "s.json"), os.path.join(t, "o.json")
            with open(src, "w") as fh:
                json.dump(spec, fh)
            code = main(["decide", kind, src, "--out", out])
            return code, (json.load(open(out)) if code == 0 else None)

    def test_each_kind_runs_from_json(self):
        code, out = self.run_kind("unit-economics", {"economics": dict(price_per_user=20, requests_per_user=200, input_tokens=2000, output_tokens=500,
                                                                     input_price_per_1m=3, output_price_per_1m=15), "fixed_monthly_cost": 1730, "target_margin": 0.9})
        self.assertEqual((code, out["breakeven_users"], out["max_requests_for_margin"]), (0, 100, 148))
        code, out = self.run_kind("roi", {"cases": [dict(name="c", users=100, hours_saved_per_user_month=[1, 2, 3], hourly_cost=50, adoption=[0.4, 0.5, 0.6],
                                                         monthly_run_cost=500, build_cost=10000)], "trials": 100})
        self.assertEqual((code, out["point"]["c"]["net"]), (0, 44000.0))
        code, out = self.run_kind("build-buy", {"options": [dict(name="a", upfront=0, annual=100), dict(name="b", upfront=250, annual=20)], "rate": 0})
        self.assertEqual((code, out["crossover_year"]), (0, 3))
        code, out = self.run_kind("vendors", {"weights": W, "scores": S})
        self.assertEqual((code, out["ranking"][0][0]), (0, "A"))
        code, out = self.run_kind("readiness", {"answers": {k: [3] for k in d.DIMENSIONS}})
        self.assertEqual((code, out["overall"]), (0, 50.0))

    def test_a_malformed_spec_exits_cleanly(self):
        self.assertEqual(self.run_kind("vendors", {"weights": W})[0], 2)
        self.assertEqual(self.run_kind("roi", {"cases": [{"name": "x"}]})[0], 2)


if __name__ == "__main__":
    unittest.main()
