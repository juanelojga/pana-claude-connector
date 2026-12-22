---
name: com.turbo.claude-connector
description: "The user's own Anthropic API keys and what calls made with them cost. Use to add, test or delete keys, to list the Claude models the keys can call, for other tricks that call Claude on the user's credits, or to answer what Claude calls through this connector cost this month or last, or which tricks used Claude."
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

For a longer call, or to set the effort, start it in the background with `message_started` and ask `message_result` every few seconds until `status` is no longer `running`:

```bash
curl -s -X POST localhost:8443/tricks/com.turbo.claude-connector/_api/events/message_started \
  -H 'content-type: application/json' \
  -d '{"trick_id":"com.you.app","model":"claude-opus-5-6","effort":"high","messages":"Review: ..."}'
curl -s 'localhost:8443/tricks/com.turbo.claude-connector/_api/queries/message_result?job_id=...'
```

Keep each text field under about 100,000 bytes once JSON-encoded (Linux caps one field at 128 KB) and the whole request under 2 MB.

## Handlers

- Query `overview`: `{ ok, keys, calls }`: the number of keys and of logged `messages` calls (kept 90 days). A cheap health check.
- Event `key_added` `{ label: string, key: string }`: save a new API key; `label` may be empty. Returns `{ ok, key }` (masked). Only when the user pastes a key in the screen; never ask for a key in chat.
- Event `key_deleted` `{ key_id: string }`: delete a key. Ask the user first, naming the key's label.
- Event `key_tested` `{ key_id: string }`: check a key against Anthropic (`GET /v1/models`) and store the models it can call. Returns `{ ok, models: [{ id, name }] }` or the reason it was rejected. Use when the user asks whether a key works or which models it has.
- Query `list_keys`: `{ ok, keys: [{ id, label, masked, models: [{ id, name }], last_test, created_at }] }`. Use to find a key id.
- Query `usage_stats` `{ tz_offset: string }`: `{ ok, cost: { currency, month_to_date, last_month, unpriced_models }, calls: [{ trick_id, calls, input, output, errors, cost, unpriced }] }`. `cost` is an estimate in USD for the calendar month so far and the one before; `calls` covers each trick's `messages` calls over the last 30 days, busiest first (`input` includes cached tokens). `tz_offset` is the user's offset from UTC in minutes (UTC-5 is `-300`), so months start at their midnight. Use for "what did Claude cost this month?" or "which tricks used Claude?". Always say it is an estimate that covers only calls made through this connector: the real bill is in the Claude Console (platform.claude.com/spending/billing). `unpriced_models` lists models with no known price, and `unpriced` counts a trick's calls to them: their cost is left out, so say so.
- Event `messages` `{ trick_id: string, model: string }`, plus `messages` (a Messages API list, or a plain string for one user message), optional `max_tokens` (default 1024), `system` and `key_id`: call Claude for another trick. Uses `key_id`, else the first key that lists the model, else the first key. Returns `{ ok, text, model, stop_reason, usage: { input, output } }` or `{ ok: false, error }`. A model Anthropic no longer knows, or a model list over a week old, fetches the key's list again. Every call is counted per `trick_id`. The manifest declares only `trick_id` and `model`: `messages` can be a list or a string, which no schema type covers. A call that times out is counted with 0 tokens, though Anthropic may still bill it. It is for other tricks' backends; in chat, only use it when a trick's own instructions say to.
- Query `list_models`: `{ ok, models: [{ id, name, key_ids }], fetched_at }`: every model the tested keys can call, newest first, from the stored lists (it never calls Anthropic). `fetched_at` is when the oldest list was fetched. Use for "which Claude models can I use?" or before choosing a model for `messages`; if the list looks out of date, run `key_tested`.
- Event `message_started` `{ trick_id: string, model: string }`: start a call that needs more than 24 seconds. Takes the same fields as `messages` (`max_tokens` defaults to 16000 here), plus optional `effort` (`low`, `medium`, `high`, `xhigh` or `max`). Text too long for one field continues in `messages_2`, `messages_3` and so on, and `system_2` the same way. Returns `{ ok, job_id }` at once, or `{ ok: false, error }` for bad input. The call may take 5 minutes. For other tricks' backends, like `messages`.
- Query `message_result` `{ job_id: string }`: `{ ok, status }`, with `status` `running`, `done` (plus `text`, `model`, `stop_reason` and `usage`, as `messages` returns them) or `error` (plus `error`). `ok` is false only for a job it doesn't know. Results are kept for a day; the prompt is erased when the call ends.
<!-- pana:handlers (npm run trick:add inserts new handlers above this line) -->

The screen has two tabs: Keys (add, test and delete keys) and Usage (the estimated cost this month and last, a link to the real bill, and calls, tokens and cost per trick over 30 days).
