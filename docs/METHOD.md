# Method

Everything Token Ledger reports is arithmetic on the records you supply. This page states each calculation and every threshold, so a finance or engineering reviewer can check the work and challenge the settings.

## Records and token types

Each usage row carries uncached input, cached input (cache reads), cache writes at the default retention, cache writes at the long retention, and output tokens. These input types are additive and never overlap. Reasoning tokens are an informational subset of output tokens and are never billed separately. Importers convert each provider's convention into this one ([IMPORTERS.md](IMPORTERS.md)).

## Cost

```
cost = ( uncached_in x P_in + cached x P_cached + cache_write x P_cw + cache_write_1h x P_cw1h + out x P_out )
       x tier_multiplier / 1,000,000
```

* Every price comes from your price file. None is bundled.
* Arithmetic is exact decimal per row and converted to a float once. Totals use `math.fsum`, so they are exactly rounded and do not depend on row order.
* A cost already present in the export is used as given and never overwritten.
* A row that needs a price you did not supply (unknown model, cached tokens without a cached price, cache writes without a write price, a non-standard tier without a multiplier) is left unpriced, excluded from every figure, and reported by reason. It is never silently priced at the standard rate.
* Negative costs (credits, refunds) are refused with a message, because shares and unit costs are meaningless until credits are netted against the charges they relate to.

## Derived measures

| Measure | Definition |
| --- | --- |
| Share | Cost of the group divided by total priced cost |
| Output to input ratio | Output tokens divided by all input tokens (uncached, cached and cache write) |
| Cache hit rate | Cached input tokens divided by all input tokens. Shown only when the data carries cached tokens |
| Cost per 1M tokens | Cost divided by all tokens in millions |
| Cost per outcome | Workload cost divided by the outcome count supplied for the same period. Absent when no count is supplied |
| Outcome coverage | Share of spend in workloads that have a cost per outcome |
| Herfindahl index | Sum of squared percentage shares by model. 10,000 means one model carries everything |

## Reconciliation

`--reconcile INVOICE_TOTAL` compares computed spend to an invoice total for the same period and currency. The gap is `computed - invoice` as a share of the invoice. Beyond the tolerance (default 2 percent) a high severity finding is raised. Usage reports omit tax, support plans, committed spend and credits, so a gap is a question about the invoice, not proof of an error.

## Run-rate, growth and budget dates

* A month is complete if the data reaches its last day. A partial final month is dropped when another complete month exists. If the only month is partial it is scaled to a full month and flagged.
* **Run-rate** is the cost of the latest complete month. The trailing three month average is shown beside it.
* **Growth** is the compound monthly rate between the first and last of the trailing three complete months.
* **Budget exhaustion** starts from the day after the last usage date. Each future month's spend is the run-rate compounded by growth for every month after the base month (flat uses zero growth), spread evenly across that month's days. The date is the day the remaining budget is used up.
* **Sensitivity** extends the run-rate to the financial year end under assumed monthly volume growth of 0, 3, 6 and 10 percent and price changes of minus 30, 0 and plus 20 percent. These are assumptions, not predictions.
* Projections assume no seasonality, step changes or contract changes. A finding warns when fewer than four complete months are supplied.

## Findings and thresholds

These are conventions, not empirical benchmarks. They are set where a finance reviewer would typically ask a question, and every one can be overridden with `--thresholds file.json`. Agree them with the client before presenting a scorecard.

| Setting | Default | Reasoning |
| --- | --- | --- |
| `model_concentration` | 0.70 | Above this share, one supplier change moves most of the bill |
| `workload_concentration` | 0.50 | One workload carrying half the bill deserves its own business case |
| `untagged_share` | 0.20 | More than one dollar in five that cannot be attributed to a workload |
| `monthly_growth` | 0.10 | Ten percent compounding monthly is roughly a tripling in a year |
| `outcome_coverage_target` | 0.80 | At least four dollars in five should sit in a workload with an outcome measure |
| `reconcile_tolerance` | 0.02 | Rounding and timing differences should stay inside two percent |
| `min_history_months` | 4 | Fewer complete months make growth and run-rate fragile |

## Scorecard

Five dimensions scored 0 to 4. The cut-offs are the value needed to reach tiers 1, 2, 3 and 4. They are evenly spaced judgments, not statistical results, and are configurable (`attribution_cuts`, `ownership_cuts`, `outcome_cuts`, `concentration_cuts`).

| Dimension | Measured on | Default cut-offs |
| --- | --- | --- |
| Attribution | Share of spend with a workload tag | 0.50, 0.70, 0.85, 0.95 |
| Ownership | Share of spend with a named team | 0.50, 0.70, 0.85, 0.95 |
| Outcome measurement | Outcome coverage | 0.20, 0.40, 0.60, 0.80 |
| Supplier concentration | Top model share, lower is better | tiers 4, 3, 2, 1 below 0.50, 0.60, 0.70, 0.85 |
| Budget visibility | Budget position | 0 if the flat run-rate exhausts the budget before year end, 2 if only growth does, 4 otherwise. Not assessed without a budget |

Tiers are named Absent, Ad hoc, Partial, Managed and Controlled. The score is a reading of the supplied data against fixed thresholds, so the same program can be re-scored later and the movement means something. It is not a comparison with other firms.

## What is deliberately not here

Savings estimates, model quality claims, market sizing and forecasts. The routing scenario is arithmetic on prices and a share you choose. Quality on your workloads must be tested on your own evaluation sets.

## Verification

The test suite checks hand-worked prices for every token type, exact decimal results, order-independent totals, calendar date walks, each importer against fixture reports, the reconciliation rule, and that every dimension of the sample sums to the same total. The sample's headline figures were also recomputed independently with code that shares nothing with the tool.
