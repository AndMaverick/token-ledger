# Changelog

## 0.5.0

* `tokenledger decide <kind> spec.json`: the decision instruments that sit on top of attributed spend. `unit-economics` (margin per user with cache pricing, breakeven users, price for a target margin, the heavy-user tail where one user's margin turns negative), `roi` (Monte Carlo distribution, seeded, with a tornado showing which assumption drives the result), `build-buy` (NPV, IRR, payback, discounted payback and cost crossover), `vendors` (weighted matrix with the exact weight change that would flip the winner, and the share of jittered trials each vendor wins), `readiness` (six weighted dimensions, gaps ordered by impact). Standard library only. Every example in the tests is worked by hand.
* `tokenledger.decide` is importable as a library.

## 0.4.0

* Saved API responses as input (`--format calls`, detected automatically): one JSON line per call for DeepSeek, Moonshot (Kimi), Google Gemini, Anthropic and OpenAI. Each provider's cache and reasoning counting is normalised to the ledger's convention, contradictory counts are refused with the line number, and calls are summed per day, model, workload, team and tier.

## 0.3.1

* `tokenledger anonymise` writes a shareable copy of a usage export with workload and team names replaced by pseudonyms and an optional private scale factor. Shares, ratios, cache hit rates and growth are unchanged. A private key file maps pseudonyms back.
* docs/FIRST-RUN.md: the procedure for a first real run, reconciliation and a safe case study.

## 0.3.0

* Prices cached input, cache writes (default and long retention) and non-standard service tiers. A row that needs a price you did not supply is reported by reason, never priced at the standard rate.
* Importers for Anthropic and OpenAI usage reports, with automatic detection and a labels file to name provider ids.
* Invoice reconciliation with `--reconcile` and a tolerance.
* Cache hit rate by workload, team, model and overall.
* Exact decimal arithmetic per row and exactly rounded sums.
* Budget exhaustion walks calendar days from the latest complete month, replacing the earlier 30.4 day approximation. Run-rate is now the latest complete month, with the trailing average shown beside it.
* Scorecard cut-offs and finding thresholds are configurable with `--thresholds`. Every threshold is documented in docs/METHOD.md.
* A finding warns when fewer than four complete months are supplied.
* Strict typing (mypy), linting (ruff), package build and install checks in CI on Python 3.10 to 3.13.

## 0.2.0

* Team showback, five dimension scorecard, sensitivity grid and questions for the owner on each finding.
* Hardening: spreadsheet formula injection in the showback CSV, non-finite numbers, negative costs, financial year validation and clearer errors.

## 0.1.0

* First release: spend by workload and model, cost per outcome, budget exhaustion, routing what-if and a single file HTML report.
