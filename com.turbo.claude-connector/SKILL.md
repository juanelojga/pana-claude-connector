---
name: com.turbo.claude-connector
description: "The user's own Anthropic API keys and their organization's Claude usage. Use to add, test or delete keys, to sync usage from Anthropic, or to answer how many tokens or dollars they used today, this week, this month or last month."
---

# Claude Connector

Keys are stored with mode 600 in the trick's data folder (never in .env) and are never returned raw: replies only carry a masked form. Guests of a shared copy can't add, test or delete keys. Other tricks can't call Claude through this trick.

## Handlers

- Query `overview`: `{ ok, keys, admin_key, usage_hours }`: the number of keys, whether an admin key is saved and how many hours of usage are synced. A cheap health check.
- Event `key_added` `{ label: string, key: string }`: save a new API key; `label` may be empty. Returns `{ ok, key }` (masked). Only when the user pastes a key in the screen; never ask for a key in chat.
- Event `key_deleted` `{ key_id: string }`: delete a key. Ask the user first, naming the key's label.
- Event `key_tested` `{ key_id: string }`: check a key against Anthropic (`GET /v1/models`) and store the models it can call. Returns `{ ok, models: [{ id, name }] }` or the reason it was rejected. Use when the user asks whether a key works or which models it has.
- Query `list_keys`: `{ ok, keys: [{ id, label, masked, models: [{ id, name }], last_test, created_at }] }`. Use to find a key id.
- Event `admin_key_saved` `{ key: string }`: check an Anthropic Admin API key (`sk-ant-admin…`) against the usage report and keep it, replacing any earlier one. Returns `{ ok, admin_key: { masked } }` or why Anthropic refused it. Only when the user pastes the key on the Usage tab; never ask for a key in chat.
- Event `admin_key_deleted`: forget the admin key and all synced usage and cost. Ask the user first.
- Event `usage_synced`: copy the organization's hourly token usage and daily cost from Anthropic into the trick (31 days back on the first run, then the last 48 hours again). Returns `{ ok, hours, days, complete }`; `complete: false` means the next sync carries on. Run it before answering a usage question if the last sync is over an hour old. When the user asks to keep usage current, create a routine that runs this event every hour (at most every 10 minutes).
- Query `usage_stats` `{ tz_offset: string }`: `{ ok, admin_key, last_sync, usage_through, today, yesterday, last_7_days, last_30_days, days, cost: { month_to_date, last_month, through } }`. Token counts are `{ input, output, cache_read, cache_write, total }`; cost is in USD. `tz_offset` is the user's offset from UTC in minutes (UTC-5 is `-300`), so "today" is their day. Use for "how many tokens did I use today?" or "what did Claude cost this month?". Usage arrives about 30 minutes late and cost a day late: say so when it matters.
<!-- pana:handlers (npm run trick:add inserts new handlers above this line) -->

The screen has two tabs: Keys (add, test and delete keys) and Usage (the admin key, Sync now, and tokens today, over 7 and 30 days, a 7-day table and the cost this month and last).
