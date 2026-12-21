---
name: com.turbo.claude-connector
description: "The user's own Anthropic API keys. Use to add, test or delete keys, or to report token usage logged per trick and model."
---

# Claude Connector

Keys are stored with mode 600 in the trick's data folder (never in .env) and are never returned raw: replies only carry a masked form. Guests of a shared copy can't add, test or delete keys. Other tricks can't call Claude through this trick.

## Handlers

- Query `overview`: `{ ok, keys, calls }`, the number of keys and of logged calls. A cheap health check.
- Event `key_added` `{ label: string, key: string }`: save a new API key; `label` may be empty. Returns `{ ok, key }` (masked). Only when the user pastes a key in the screen; never ask for a key in chat.
- Event `key_deleted` `{ key_id: string }`: delete a key. Ask the user first, naming the key's label.
- Event `key_tested` `{ key_id: string }`: check a key against Anthropic (`GET /v1/models`) and store the models it can call. Returns `{ ok, models: [{ id, name }] }` or the reason it was rejected. Use when the user asks whether a key works or which models it has.
- Query `list_keys`: `{ ok, keys: [{ id, label, masked, models: [{ id, name }], last_test, created_at }] }`. Use to find a key id.
- Query `usage`: `{ ok, rows: [{ trick_id, model, key, calls, input_tokens, output_tokens, errors }] }`, most recent first: calls logged before this trick stopped serving other tricks. Use for "how many tokens has X used?".
<!-- pana:handlers (npm run trick:add inserts new handlers above this line) -->

The screen has two tabs: Keys (add, test and delete keys) and Usage (calls and tokens per trick and model).
