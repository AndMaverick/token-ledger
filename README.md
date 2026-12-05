# Token Ledger

[![ci](https://github.com/AndMaverick/token-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/AndMaverick/token-ledger/actions/workflows/ci.yml)

**Know what your AI spend buys.** Token Ledger turns an AI usage export into attributed, finance grade unit economics: cost by workload, team and model, cache hit rates, cost per outcome, budget exhaustion dates, a reconciliation to the invoice and a routing what if. It runs on your machine. Your usage data never leaves it.

```bash
python -m tokenledger sample --out examples
python -m tokenledger analyze \
  --usage examples/usage.csv --prices examples/prices.json \
  --outcomes examples/outcomes.csv --budget 1200000 --fy-start 2026-07-01 \
  --scenario examples/scenario.json --sample --out report.html
```

Open `report.html`. It is one file with no scripts and no external requests. The bundled sample is synthetic: fictional workloads, fictional models, illustrative prices.

Provider usage reports work directly, with cache, cache write and batch pricing:

```bash
python -m tokenledger analyze --usage examples/anthropic_usage.json \
  --prices examples/prices_cache.json --labels examples/labels.csv \
  --reconcile 9800 --sample --out report.html
```

## Why this exists

Token prices fell, and enterprise AI bills grew anyway, because usage grew faster and agent workflows multiply calls. Finance teams are now asking engineering for a cost per workload and a cost per result, and most programs cannot answer. See [docs/THESIS.md](docs/THESIS.md) for the dated evidence.

## What it computes

| Output | How |
| --- | --- |
| Spend by workload, model, provider, team, month | Cost column if supplied, otherwise tokens priced from the price file you provide. Exact decimal per row, exactly rounded sums |
| Cached, cache write and batch tokens | Priced at the rates you supply. A row that needs a price you did not supply is left unpriced and reported by reason, never priced at the standard rate |
| Cache hit rate, output to input ratio | Per workload, team, model and overall |
| Cost per 1M tokens | Over all token types, per workload, model and blended |
| Cost per outcome | Workload spend divided by the outcome count you supply for the same period |
| Invoice reconciliation | Computed spend against the invoice total you give with `--reconcile`, with a tolerance and a question for the gap |
| Attribution gap | Share of spend with no workload tag |
| Model concentration | Share and Herfindahl index |
| Budget exhaustion | The latest complete month held flat, and compounded at trailing growth, walked day by calendar day |
| Sensitivity grid | Financial year spend under assumed volume growth and price change, flagged against budget |
| Routing what if | Arithmetic on prices and a volume share you assume |
| Spend control scorecard | Five dimensions scored 0 to 4 against published thresholds you can override. Not a peer benchmark |
| Showback | By team, workload and model, plus a CSV for finance (`--showback-csv`) |
| Anonymised copy | `tokenledger anonymise` replaces names with pseudonyms and optionally scales size, keeping every ratio, so a real run can be shared |
| Findings | Threshold rules, each citing the numbers behind it and carrying a question for the owner |

## Decisions

`tokenledger decide` answers the questions finance asks after the spend is attributed. Each takes a small JSON spec and prints JSON.

| Kind | Question |
|---|---|
| `unit-economics` | What is the margin per user, how many users cover fixed cost, what price hits a target margin, and at what usage does one user lose money? |
| `roi` | What is the return as a range, and which assumption moves it most? |
| `build-buy` | Which option has the better NPV over the horizon, and when does the cheaper at the start option stop being cheaper? |
| `vendors` | Who wins a weighted comparison, and how much would a weight have to move to change that? |
| `readiness` | Where does the organisation stand, and which gap is worth closing first? |

No prices or benchmarks are built in. Every figure is an input you supply.

## Input

* **Generic CSV, JSON or JSONL.** Required: `date`, `model`, `input_tokens`, `output_tokens`. Optional: `cost`, `provider`, `workload`, `team`, `requests`, `cached_input_tokens`, `cache_write_tokens`, `cache_write_1h_tokens`, `reasoning_tokens`, `tier`. Aliases are recognised and `--map input_tokens=prompt_tok` points at other names.
* **Saved API responses,** one per line, for DeepSeek, Moonshot (Kimi), Gemini, Anthropic and OpenAI, from your own gateway or application logs. Detected automatically. See [docs/IMPORTERS.md](docs/IMPORTERS.md).
* **Anthropic and OpenAI usage reports,** saved as the JSON the API returns. Detected automatically. See [docs/IMPORTERS.md](docs/IMPORTERS.md) for exact fields and how each provider counts cached tokens.

Prices are never bundled, because they change and differ by contract. Supply your own:

```json
{
  "tier_multipliers": { "batch": 0.5 },
  "your-model-id": {
    "input_per_million": 0.0, "output_per_million": 0.0,
    "cached_input_per_million": 0.0, "cache_write_per_million": 0.0
  }
}
```

Only input and output prices are required. If your export already has a cost column you do not need a price file.

## What it does not do

* It does not forecast. Projections are arithmetic on the latest complete month and say so.
* It does not tell you which model to use. The routing scenario shows what the numbers would be under your assumptions. Quality must be tested on your own evaluation sets.
* It does not estimate savings. No figure in the report comes from outside the data you supplied.
* It is not an invoice. Usage reports omit tax, support plans, committed spend and credits, which is why `--reconcile` exists.

## Principles

1. Local only. No network calls, no telemetry, standard library only.
2. Every finding names the evidence it rests on.
3. Unknowns are shown as unknown (`not tracked`, `n/a`), never filled in.
4. A price you did not supply is never assumed.

## Documentation

* [docs/METHOD.md](docs/METHOD.md): every formula, every threshold and why it is set where it is.
* [docs/IMPORTERS.md](docs/IMPORTERS.md): provider formats and token semantics.
* [docs/FIRST-RUN.md](docs/FIRST-RUN.md): running on a real export, reconciling, and anonymising it for a case study.
* [docs/THESIS.md](docs/THESIS.md): the dated evidence for why finance teams need this now.
* [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md).

## Develop

```bash
python -m unittest discover -s tests -v
ruff check . && mypy
```

Python 3.10 or newer. MIT licence.

## Working with AndMaverick

Token Ledger is the open instrument behind a private AI spend and architecture diagnostic led personally by Andrew Quillen. If you want your own program examined, begin with a Private Architecture Review through [andmaverick.com](https://www.andmaverick.com).

<!-- connected-work:start -->
## Connected work

Part of **Money** in the AndMaverick body of work. Where AI spend goes, whether it pays back, and which model earns its cost.

**Read:**

- [The Meter Is Running. Nobody Built the Architecture to Stop It.](https://blog.andmaverick.com/the-meter-is-running-nobody-built-the-architecture-to-stop-it)

**Next to this:**

- [model.ledger](https://github.com/AndMaverick/model.ledger). Two views of the same invoice: per-call accounting, and attributed unit economics from a usage export.
- [route.sense](https://github.com/AndMaverick/route.sense). token-ledger shows a routing what-if on past spend. route.sense learns the routing as traffic arrives.

**The problem area behind it:** money movement and ledgers. Built independently, with no employer or client material.

[The whole map](https://github.com/AndMaverick/AndMaverick#how-it-connects)
<!-- connected-work:end -->
