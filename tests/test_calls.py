"""Saved API responses as input: DeepSeek, Moonshot (Kimi), Gemini, Anthropic and OpenAI.

Providers disagree about whether input tokens include cached tokens and where reasoning is counted.
Every expected value here is worked by hand from the documented response shapes.
"""
import datetime as dt
import json
import os
import tempfile
import unittest

from tokenledger.cli import main
from tokenledger.importers import detect_format, load_calls
from tokenledger.ingest import apply_prices

DAY = "2026-11-03"


def write(lines):
    fh = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
    fh.close()
    return fh.name


class CallsTests(unittest.TestCase):
    def load(self, lines):
        path = write(lines)
        self.addCleanup(os.unlink, path)
        return load_calls(path)

    def one(self, provider, response, **extra):
        recs, _ = self.load([{"provider": provider, "date": DAY, "model": "m", "response": response, **extra}])
        r = recs[0]
        return (r.input_tokens, r.cached_input_tokens, r.cache_write_tokens, r.output_tokens)

    def test_deepseek_splits_hits_and_misses(self):
        usage = {"prompt_tokens": 1000, "completion_tokens": 50, "prompt_cache_hit_tokens": 700, "prompt_cache_miss_tokens": 300}
        self.assertEqual(self.one("deepseek", {"usage": usage}), (300, 700, 0, 50))

    def test_moonshot_input_includes_cache_reads_and_writes(self):
        usage = {"prompt_tokens": 1000, "completion_tokens": 80,
                 "prompt_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 100}}
        self.assertEqual(self.one("moonshot", {"usage": usage}), (500, 400, 100, 80))
        self.assertEqual(self.one("kimi", {"usage": usage}), (500, 400, 100, 80))

    def test_gemini_cached_content_is_inside_the_prompt_and_thoughts_are_output(self):
        meta = {"promptTokenCount": 1000, "cachedContentTokenCount": 400, "toolUsePromptTokenCount": 50,
                "candidatesTokenCount": 80, "thoughtsTokenCount": 20}
        self.assertEqual(self.one("gemini", {"usageMetadata": meta}), (650, 400, 0, 100))

    def test_openai_prompt_tokens_include_cached(self):
        usage = {"prompt_tokens": 5000, "completion_tokens": 7, "prompt_tokens_details": {"cached_tokens": 4000}}
        self.assertEqual(self.one("openai", {"usage": usage}), (1000, 4000, 0, 7))

    def test_anthropic_input_excludes_cache(self):
        usage = {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 4000, "cache_creation_input_tokens": 100}
        self.assertEqual(self.one("anthropic", {"usage": usage}), (1000, 4000, 100, 500))

    def test_calls_aggregate_by_day_model_and_workload(self):
        u = {"usage": {"prompt_tokens": 100, "completion_tokens": 10}}
        recs, _ = self.load([
            {"provider": "deepseek", "date": DAY, "model": "m", "workload": "a", "team": "Ops", "response": u},
            {"provider": "deepseek", "date": DAY, "model": "m", "workload": "a", "team": "Ops", "response": u},
            {"provider": "deepseek", "date": DAY, "model": "m", "workload": "b", "response": u},
        ])
        self.assertEqual(len(recs), 2)
        a = next(r for r in recs if r.workload == "a")
        self.assertEqual((a.input_tokens, a.output_tokens, a.requests, a.team), (200, 20, 2, "Ops"))

    def test_date_falls_back_to_created_and_model_to_the_response(self):
        recs, _ = self.load([{"provider": "openai", "response": {"model": "gpt-x", "created": 1759622400,
                                                                  "usage": {"prompt_tokens": 1, "completion_tokens": 1}}}])
        self.assertEqual((recs[0].date, recs[0].model), (dt.date(2025, 10, 5), "gpt-x"))

    def test_a_bad_line_is_an_error_that_names_the_line(self):
        good = {"provider": "deepseek", "date": DAY, "model": "m", "response": {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}}
        cases = [
            ({"provider": "mystery", "date": DAY, "response": {}}, "unknown provider"),
            ({"provider": "deepseek", "date": DAY, "response": {}}, "no usage"),
            ({"provider": "gemini", "response": {"usageMetadata": {"promptTokenCount": 1}}}, "no date"),
            ({"provider": "deepseek", "date": DAY, "response": {"usage": {"prompt_tokens": 10, "prompt_cache_hit_tokens": 20}}}, "exceed"),
            ({"provider": "deepseek", "date": DAY, "response": {"usage": {"prompt_tokens": 100, "prompt_cache_hit_tokens": 60,
                                                                          "prompt_cache_miss_tokens": 10}}}, "disagrees"),
            ({"provider": "moonshot", "date": DAY, "response": {"usage": {"prompt_tokens": 10, "prompt_tokens_details": {
                "cached_tokens": 8, "cache_write_tokens": 8}}}}, "exceed"),
            ({"provider": "gemini", "date": DAY, "response": {"usageMetadata": {"promptTokenCount": 5, "cachedContentTokenCount": 9}}}, "exceed"),
        ]
        for bad, needle in cases:
            with self.assertRaises(ValueError) as ctx:
                self.load([good, bad])
            self.assertIn("line 2", str(ctx.exception))
            self.assertIn(needle, str(ctx.exception).lower().replace("a call has no date", "no date"))

    def test_missing_model_is_warned_not_priced(self):
        _, warns = self.load([{"provider": "deepseek", "date": DAY, "response": {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}}])
        self.assertIn("no model", warns[0])

    def test_priced_by_hand(self):
        # 1M prompt of which 600k hit, 100k completion. Uncached 400k at 2.00 = 0.80, cached 600k at 0.20 = 0.12, output 100k at 10.00 = 1.00
        recs, _ = self.load([{"provider": "deepseek", "date": DAY, "model": "m", "response": {"usage": {
            "prompt_tokens": 1_000_000, "completion_tokens": 100_000, "prompt_cache_hit_tokens": 600_000,
            "prompt_cache_miss_tokens": 400_000}}}])
        priced, why = apply_prices(recs, {"m": {"input_per_million": 2.0, "output_per_million": 10.0, "cached_input_per_million": 0.2}})
        self.assertEqual(why, {})
        self.assertAlmostEqual(priced[0].cost, 1.92, places=9)

    def test_detected_and_runs_end_to_end(self):
        path = write([{"provider": "deepseek", "date": DAY, "model": "m", "workload": "w", "response": {"usage": {
            "prompt_tokens": 1000, "completion_tokens": 100}}}])
        self.addCleanup(os.unlink, path)
        self.assertEqual(detect_format(path), "calls")
        d = tempfile.mkdtemp()
        prices = os.path.join(d, "p.json")
        with open(prices, "w", encoding="utf-8") as fh:
            json.dump({"m": {"input_per_million": 1.0, "output_per_million": 2.0}}, fh)
        rc = main(["analyze", "--usage", path, "--prices", prices, "--out", os.path.join(d, "r.html"), "--json", os.path.join(d, "r.json")])
        self.assertEqual(rc, 0)
        with open(os.path.join(d, "r.json"), encoding="utf-8") as fh:
            self.assertIn("m", fh.read())


if __name__ == "__main__":
    unittest.main()
