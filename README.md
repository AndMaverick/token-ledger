# Token Ledger

**Know what your AI spend buys.** Token Ledger turns a raw AI usage export into attributed, board-ready unit economics: cost by workload and model, output to input ratios, cost per outcome, budget exhaustion dates and a routing what-if. It runs on your machine. Your usage data never leaves it.

```bash
python -m tokenledger sample --out examples
python -m tokenledger analyze \
  --usage examples/usage.csv --prices examples/prices.json \
  --outcomes examples/outcomes.csv --budget 1200000 --fy-start 2026-07-01 \
  --scenario examples/scenario.json --sample --out report.html
```

Open `report.html`. It is one file with no scripts and no external requests. The bundled sample is synthetic: fictional workloads, fictional models, illustrative prices.

## Why this exists

Token prices fell, and enterprise AI bills grew anyway, because usage grew faster and agent workflows multiply calls. Finance teams are now asking engineering for a cost per workload and a cost per result, and most programs cannot answer. See [docs/THESIS.md](docs/THESIS.md) for the dated evidence.

## What it computes

| Output | How |
| --- | --- |
| Spend by workload, model, provider, month | Sum of supplied costs, or tokens times the price file you provide |
| Output to input token ratio | Per workload and overall |
| Cost per 1M tokens | Per workload, model and blended |
| Cost per outcome | Workload spend divided by the outcome count you supply for the same period |
| Attribution gap | Share of spend with no workload tag |
| Model concentration | Share and Herfindahl index |
| Budget exhaustion | Two extrapolations of trailing complete months: flat, and compounding recent growth |
| Routing what-if | Arithmetic on prices and a volume share you assume |
| Showback by team | Spend by team, cost centre or department, plus a CSV for finance (`--showback-csv`) |
| Spend control scorecard | Five dimensions scored 0 to 4 from fixed thresholds: attribution, ownership, outcome measurement, supplier concentration, budget visibility. Not a peer benchmark |
| Budget sensitivity | Financial year spend under assumed monthly volume growth and price change, flagged against budget |
| Findings | Threshold rules, each citing the numbers behind it and carrying a question for the owner |

## Input

CSV, JSON or JSONL. Required columns (common aliases are recognised): `date`, `model`, `input_tokens`, `output_tokens`. Optional: `cost`, `provider`, `workload` (also `project`, `agent`, `use_case`), `team` (also `cost_center`, `department`, `business_unit`), `requests`. Point at different column names with `--map input_tokens=prompt_tok`.

Prices are never bundled, because they change. Supply your own file:

```json
{ "your-model-id": { "input_per_million": 0.0, "output_per_million": 0.0 } }
```

If your export already has a cost column, you do not need a price file.

## What it does not do

- It does not forecast. Projections are arithmetic on trailing months and say so.
- It does not tell you which model to use. The routing scenario shows what the numbers would be under your assumptions. Quality must be tested on your own evaluation sets.
- It does not estimate savings. No figure in the report comes from outside the data you supplied.

## Principles

1. Local only. No network calls, no telemetry, standard library only.
2. Every finding names the evidence it rests on.
3. Unknowns are shown as unknown (`not tracked`, `n/a`), never filled in.

## Develop

```bash
python -m unittest discover -s tests -v
```

Python 3.10 or newer. MIT licence.

## Working with AndMaverick

Token Ledger is the open instrument behind a private AI spend and architecture diagnostic led personally by Andrew Quillen. If you want your own program examined, begin with a Private Architecture Review through [andmaverick.com](https://www.andmaverick.com).
