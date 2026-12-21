---
name: com.turbo.claude-connector
description: "The user's own Anthropic API keys and their organization's Claude usage. Use to add, test or delete keys, to list the Claude models the keys can call, for other tricks that call Claude on the user's credits, to sync usage from Anthropic, or to answer how many tokens or dollars they used, overall or per trick."
---

# Claude Connector

Keys are stored with mode 600 in the trick's data folder (never in .env) and are never returned raw: replies only carry a masked form. Guests of a shared copy can't add, test, delete or call Claude with the keys.

## Calling Claude from another trick

A trick's backend calls the `messages` event over the local trick API:

```bash
curl -s -X POST localhost:8443/tricks/com.turbo.claude-connector/_api/events/messages \
  -H 'content-type: application/json' \
  -d '{"trick_id":"com.you.app","model":"claude-sonnet-4-6","messages":"Summarize: ...","max_tokens":512}'
```

This route works but Pana does not officially support trick-to-trick calls: it may change. `trick_id` is whatever the caller says; it is only used to count calls per trick. Any caller may use any stored key and any model id, including one too new for the stored model list. The call must finish inside the 30 s handler limit, so keep `max_tokens` modest; a reply that takes longer fails.

## Handlers

- Query `overview`: `{ ok, keys, admin_key, usage_hours }`: the number of keys, whether an admin key is saved and how many hours of usage are synced. A cheap health check.
- Event `key_added` `{ label: string, key: string }`: save a new API key; `label` may be empty. Returns `{ ok, key }` (masked). Only when the user pastes a key in the screen; never ask for a key in chat.
- Event `key_deleted` `{ key_id: string }`: delete a key. Ask the user first, naming the key's label.
- Event `key_tested` `{ key_id: string }`: check a key against Anthropic (`GET /v1/models`) and store the models it can call. Returns `{ ok, models: [{ id, name }] }` or the reason it was rejected. Use when the user asks whether a key works or which models it has.
- Query `list_keys`: `{ ok, keys: [{ id, label, masked, models: [{ id, name }], last_test, created_at }] }`. Use to find a key id.
- Event `admin_key_saved` `{ key: string }`: check an Anthropic Admin API key (`sk-ant-admin…`) against the usage report and keep it, replacing any earlier one. Returns `{ ok, admin_key: { masked } }` or why Anthropic refused it. Only when the user pastes the key on the Usage tab; never ask for a key in chat.
- Event `admin_key_deleted`: forget the admin key and all synced usage and cost. Ask the user first.
- Event `usage_synced`: copy the organization's hourly token usage and daily cost from Anthropic into the trick (31 days back on the first run, then the last 48 hours again). Returns `{ ok, hours, days, complete }`; `complete: false` means the next sync carries on. Run it before answering a usage question if the last sync is over an hour old. When the user asks to keep usage current, create a routine that runs this event every hour (at most every 10 minutes).
- Query `usage_stats` `{ tz_offset: string }`: `{ ok, admin_key, last_sync, usage_through, today, yesterday, last_7_days, last_30_days, days, cost: { month_to_date, last_month, through }, calls: [{ trick_id, calls, input, output, errors }] }`. `calls` counts `messages` calls per trick over the last 30 days, busiest first. Token counts are `{ input, output, cache_read, cache_write, total }`; cost is in USD. `tz_offset` is the user's offset from UTC in minutes (UTC-5 is `-300`), so "today" is their day. Use for "how many tokens did I use today?", "what did Claude cost this month?" or "which tricks used Claude?". Usage arrives about 30 minutes late and cost a day late: say so when it matters.
- Event `messages` `{ trick_id: string, model: string }`, plus `messages` (a Messages API list, or a plain string for one user message), optional `max_tokens` (default 1024), `system` and `key_id`: call Claude for another trick. Uses `key_id`, else the first key that lists the model, else the first key. Returns `{ ok, text, model, stop_reason, usage: { input, output } }` or `{ ok: false, error }`. A model Anthropic no longer knows, or a model list over a week old, fetches the key's list again. Every call is counted per `trick_id`. The manifest declares only `trick_id` and `model`: `messages` can be a list or a string, which no schema type covers. A call that times out is counted with 0 tokens, though Anthropic may still bill it. It is for other tricks' backends; in chat, only use it when a trick's own instructions say to.
- Query `list_models`: `{ ok, models: [{ id, name, key_ids }], fetched_at }`: every model the tested keys can call, newest first, from the stored lists (it never calls Anthropic). `fetched_at` is when the oldest list was fetched. Use for "which Claude models can I use?" or before choosing a model for `messages`; if the list looks out of date, run `key_tested`.
<!-- pana:handlers (npm run trick:add inserts new handlers above this line) -->

The screen has two tabs: Keys (add, test and delete keys) and Usage (the admin key, Sync now, and tokens today, over 7 and 30 days, a 7-day table, the cost this month and last, and calls per trick over 30 days).
