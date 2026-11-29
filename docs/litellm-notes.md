# LiteLLM notes

Things about LiteLLM's spend data that are useful to know when you read the numbers. None of this is specific to litellm-lens.

## Background health checks

When background health checks are on, LiteLLM sends a small request to each model deployment and logs it with the literal API key `litellm-internal-health-check`.

- Every proxy instance checks every deployment every `general_settings.health_check_interval` seconds (300 by default). With several instances and many deployments, health checks can be most of your request count.
- litellm-lens leaves them out of every number by default, through `LITELLM_LENS_EXCLUDE_API_KEYS`. See [configuration](configuration.md#what-the-numbers-include).

To reduce them in LiteLLM itself:

- Set a longer `health_check_interval`:

  ```yaml
  general_settings:
    background_health_checks: true
    health_check_interval: 1800   # seconds
  ```

- Turn checks off for deployments that do not need them:

  ```yaml
  model_list:
    - model_name: claude-sonnet
      litellm_params:
        model: anthropic/claude-sonnet-5-5
      model_info:
        disable_background_health_check: true
  ```

- Remove deployments nobody uses.

The interval is read when the proxy starts. Restart the proxy after you change it. If you store settings in the database (`STORE_MODEL_IN_DB`), `general_settings` can live there too, so check both places.

## Prompt caching and OpenAI-compatible clients

Claude bills cache reads at a fraction of the normal input price, so prompt caching can cut input cost a lot.

- **Claude Code and clients that use the native Anthropic API** send `cache_control` markers, so long prompts are cached.
- **Clients that call Claude through an OpenAI-compatible `/chat/completions` endpoint**, such as some IDE assistants (GitHub Copilot is a common one), may not send them. Their input is billed at the full price every time.

The dashboard flags anyone with less than 50% of their premium-model input from cache, on at least $20 of premium spend. See [the low-cache rule](dashboard.md#the-low-cache-rule). The fix is usually to switch that person's tool to one that caches, or to configure caching in the tool if it supports it.

## Models that log $0

If a model used tokens but its spend is $0, LiteLLM usually has no price for it. That happens with new model names, custom deployments or providers LiteLLM does not price. Its cost is then missing from every total.

Set a price on the deployment in LiteLLM, for example `input_cost_per_token` and `output_cost_per_token` in its `litellm_params`. New requests are then priced; past rows keep their $0.

The `zero_cost_models` tool and the dashboard's "Every model has a price" check find these models.

## How the daily tables count

- **`prompt_tokens` already includes cache read and cache write tokens.** Fresh input is `prompt_tokens - cache_read_input_tokens - cache_creation_input_tokens`. Do not add the cache columns to `prompt_tokens`.
- **The `date` column is text**, `YYYY-MM-DD`, for a UTC day. Compare it as a string.
- **User IDs are often UUIDs.** Names come from `LiteLLM_UserTable.user_email`. A user with no email shows as the ID.
- **Display names are not unique.** Two users can share an email, and two teams or keys can share an alias. litellm-lens groups by the ID as well as the name, and when two different IDs share a name it adds the first 8 characters of each ID, for example `Platform (a1b2c3d4)`.
- **Failed requests** appear as rows with requests but no tokens and no cost, for example a request with an unknown model name. The dashboard folds them into a `(no tokens or cost)` row.
- **Spend under a key with no team has no team row.** LiteLLM writes such requests to `LiteLLM_DailyUserSpend` but not to `LiteLLM_DailyTeamSpend`, so team totals from the tables are lower than user and model totals. The dashboard export adds the difference as a `(no team)` row, so its team view adds up. The `spend_summary` tool does not.
- **Spend is LiteLLM's calculation** from its price table, not your provider's invoice. Discounts, credits and price changes are not reflected.
- **The daily tables survive log retention.** `maximum_spend_logs_retention_period` purges `LiteLLM_SpendLogs`, not the daily aggregates.
