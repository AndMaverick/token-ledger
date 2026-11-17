# Importers

Token Ledger reads usage you have already exported. It never calls a provider's API and never needs a key.

Field names below follow each provider's documented usage report as of November 2026. Provider APIs change, so check the fields against the current documentation before an engagement, and reconcile the result to the invoice with `--reconcile`.

## How providers count cached input

This is the most common reason a computed bill disagrees with an invoice.

| Provider | `input` field means | Cached and cache write tokens |
| --- | --- | --- |
| Anthropic | Uncached input only (`uncached_input_tokens`) | Separate: `cache_read_input_tokens`, and `cache_creation` split into 5 minute and 1 hour writes |
| OpenAI | Total input, including cached and cache write (`input_tokens`) | A subset: `input_cached_tokens`, `input_cache_write_tokens` |

Token Ledger normalises both to uncached input, cached input and cache writes that never overlap. For OpenAI, uncached input is total input less cached less cache write.

## Anthropic

Saved response of `GET /v1/organizations/usage_report/messages`. Group by `model` and, for attribution, `workspace_id` or `api_key_id`. Group by `service_tier` so batch usage is priced at the batch multiplier. A single response, a JSON array of paged responses, or JSON lines of responses are all accepted.

| Report field | Becomes |
| --- | --- |
| `starting_at` | Date (UTC day) |
| `model` | Model |
| `workspace_id`, else `api_key_id` | Workload (map to names with `--labels`) |
| `uncached_input_tokens` | Input tokens |
| `cache_read_input_tokens` | Cached input tokens |
| `cache_creation.ephemeral_5m_input_tokens` | Cache write tokens |
| `cache_creation.ephemeral_1h_input_tokens` | Cache write 1h tokens |
| `output_tokens` | Output tokens |
| `service_tier` | Tier (`standard`, `batch`, `flex`, `priority` and so on) |

## OpenAI

Saved response of `GET /v1/organization/usage/completions`. Group by `model`, `project_id` and `batch`.

| Report field | Becomes |
| --- | --- |
| `start_time` (Unix seconds) | Date (UTC day) |
| `model` | Model |
| `project_id`, else `api_key_id` | Workload |
| `input_tokens` less cached less cache write | Input tokens |
| `input_cached_tokens` | Cached input tokens |
| `input_cache_write_tokens` | Cache write tokens |
| `output_tokens` | Output tokens |
| `num_model_requests` | Requests |
| `batch` | Tier `batch`, otherwise `service_tier` |

## Labels

Provider ids mean nothing to a finance team. Supply a CSV to name them:

```csv
id,workload,team
ws_support,client-support-assistant,Operations
ws_docs,document-analysis,Legal
```

## Prices for cache and tiers

```json
{
  "tier_multipliers": { "batch": 0.5 },
  "your-model-id": {
    "input_per_million": 0.0,
    "output_per_million": 0.0,
    "cached_input_per_million": 0.0,
    "cache_write_per_million": 0.0,
    "cache_write_1h_per_million": 0.0
  }
}
```

Use your contracted rates. A row that needs a price you did not supply is left unpriced and reported by reason.

## Other sources

Cloud billing exports (AWS, Azure, Google Cloud) and gateway logs carry cost directly. Use the generic format with a `cost` column, or map their columns with `--map`. Where a gateway reports total input including cache, add `--input-includes-cache`.

## Not covered

Audio and image token pricing, web search and other server tool charges, fine-tuning and storage charges, and any provider not listed. Those charges appear on the invoice but not in a token report, which `--reconcile` will surface as a gap.
