# Importers

Token Ledger reads usage you have already exported. It never calls a provider's API and never needs a key.

Field names below follow each provider's documented usage report as of November 2026. Provider APIs change, so check the fields against the current documentation before an engagement, and reconcile the result to the invoice with `--reconcile`.

## How providers count cached input

This is the most common reason a computed bill disagrees with an invoice.

| Provider | `input` field means | Cached and cache write tokens |
| --- | --- | --- |
| Anthropic | Uncached input only (`uncached_input_tokens`) | Separate: `cache_read_input_tokens`, and `cache_creation` split into 5 minute and 1 hour writes |
| OpenAI | Total input, including cached and cache write (`input_tokens`) | A subset: `input_cached_tokens`, `input_cache_write_tokens` |
| DeepSeek | Split into `prompt_cache_hit_tokens` and `prompt_cache_miss_tokens` | Hits are cached, misses are uncached (saved responses only) |
| Moonshot (Kimi) | Total input, including cache reads and writes (`prompt_tokens`) | A subset: `cached_tokens`, `cache_write_tokens` (saved responses only) |
| Google Gemini | Total input, including cached content (`promptTokenCount`) | A subset: `cachedContentTokenCount`. Thoughts are billed as output (saved responses only) |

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

## Saved API responses (DeepSeek, Moonshot, Gemini, Anthropic, OpenAI)

Where there is no organisation usage report, or you route calls through your own gateway, save each response and let the ledger read the usage block. One JSON object per line, detected automatically:

```json
{"provider": "deepseek", "date": "2026-11-03", "model": "deepseek-chat", "workload": "disputes", "team": "Ops", "response": {"usage": {"prompt_tokens": 1000, "completion_tokens": 50, "prompt_cache_hit_tokens": 700, "prompt_cache_miss_tokens": 300}}}
```

`provider` is `anthropic`, `openai`, `deepseek`, `moonshot` (or `kimi`) or `gemini` (or `google`). `date` is ISO, or `ts` is a unix time. If neither is present the response's own `created` is used, which OpenAI compatible responses carry and Gemini responses do not. `model` falls back to the response's `model` or `modelVersion`. `workload`, `team` and `tier` are optional. Calls are summed per day, model, workload, team and tier.

What each provider's usage block means, and what the importer does with it:

| Provider | Input field | Handling |
|---|---|---|
| DeepSeek | `prompt_cache_hit_tokens` and `prompt_cache_miss_tokens` | Misses are uncached input, hits are cached. A miss count that disagrees with the prompt total is refused. |
| Moonshot (Kimi) | `prompt_tokens` includes cache reads and writes | Cache reads (`cached_tokens`) and writes (`cache_write_tokens`) are subtracted from the prompt total. |
| Google Gemini | `promptTokenCount` includes `cachedContentTokenCount` | Cached content is subtracted. `toolUsePromptTokenCount` is counted as uncached input. Thoughts are added to output. |
| OpenAI | `prompt_tokens` includes cached tokens | Cached tokens are subtracted. |
| Anthropic | `input_tokens` excludes cache | Used as is. |

Counts that contradict each other are an error naming the line, never a guess. These shapes are read from each provider's documented response fields as of November 2026 and are tested against hand-worked examples, not live calls, so check the field names against your SDK version. Prices are still yours to supply.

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
