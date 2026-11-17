# First real run

Token Ledger has only been run on synthetic data. This page is the procedure for the first run on a real export, and for turning it into a case study that is safe to publish. Nothing here sends data anywhere. Token Ledger never takes an API key.

## 1. Get the data

Use usage you are entitled to analyse: your own organisation's, or a client's with their written agreement.

Provider usage reports need an admin level key held by the account owner. The owner exports the report and gives you the saved JSON. You never need the key.

```bash
# Anthropic (verify the parameters against current documentation)
curl -s "https://api.anthropic.com/v1/organizations/usage_report/messages?starting_at=2026-07-01T00:00:00Z&bucket_width=1d&group_by[]=model&group_by[]=workspace_id&group_by[]=service_tier&limit=31" \
  -H "x-api-key: $ADMIN_KEY" -H "anthropic-version: 2023-06-01" > anthropic_usage.json

# OpenAI (verify the parameters against current documentation)
curl -s "https://api.openai.com/v1/organization/usage/completions?start_time=1782864000&bucket_width=1d&group_by=model&group_by=project_id&group_by=batch" \
  -H "Authorization: Bearer $ADMIN_KEY" > openai_usage.json
```

Reports are paged. Follow `next_page` and save every page, as one file per page in a JSON array or as JSON lines. Export at least four complete months, ideally a full financial year, so run-rate and growth mean something.

## 2. Prepare the three small files

* **Prices.** The contracted rates for each model in the export, including cached input, cache writes and any batch multiplier. See [IMPORTERS.md](IMPORTERS.md). A row that needs a price you did not supply is reported, never guessed.
* **Labels.** A CSV that maps workspace or project ids to the workload and team names the business uses.
* **Outcomes (optional).** A CSV of workload and the count of results it produced in the same period. This is what gives cost per outcome. Use a number the client already tracks.

## 3. Run and reconcile

```bash
python -m tokenledger analyze --usage anthropic_usage.json --prices prices.json \
  --labels labels.csv --outcomes outcomes.csv --reconcile INVOICE_TOTAL \
  --budget ANNUAL_BUDGET --fy-start YYYY-MM-DD --out report.html
```

Reconcile first. If computed spend is more than two percent from the invoice, find out why before showing anyone a number. Usage reports omit tax, support plans, committed spend and credits, so a gap is usually a question about the invoice. Record the gap and its explanation. A reconciled run is the strongest thing a case study can say.

## 4. Anonymise

```bash
python -m tokenledger anonymise --usage anthropic_usage.json --prices prices.json \
  --labels labels.csv --scale 0.37 --out usage_anonymised.csv --key-out KEEP_PRIVATE.json
```

Workload and team names become `workload-A`, `team-B` and so on, ranked by spend. `--scale` multiplies every token count, request count and cost by one factor you choose and keep secret, so absolute size is hidden while every share, ratio, cache hit rate and growth rate stays exactly as measured. Model names and dates are kept. The key file maps pseudonyms back to real names. Never share it.

Then run the analysis again on the anonymised file and publish only that output:

```bash
python -m tokenledger analyze --usage usage_anonymised.csv --out case_study.html --title "Case study"
```

Scale the invoice total by the same factor if you want to show a reconciliation.

## 5. Before anything is published

* Written permission from the data owner for the specific use, naming what will be shown.
* Read the output for anything that identifies the organisation: model mixes that are unusual, dates tied to a known launch, a team name left in a workload label.
* Say plainly what it is: one organisation, anonymised, scaled, from a stated period. Do not describe it as typical.
* Report what was found, not a saving. If the client acts on a finding and measures a result, report the result as theirs, with their consent.
* Do not publish prices, contract terms, the key file, or the raw export.
