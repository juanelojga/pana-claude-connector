---
name: com.turbo.claude-connector
description: "The user's own Anthropic API keys. Use when any trick needs to call Claude models on the user's credits, or to manage keys, per-trick model permissions and token usage."
---

# Claude Connector

Keys are stored with mode 600 in the trick's data folder (never in .env) and are never returned raw: replies only carry a masked form. Each key has grants: grant id (a trick id, or `<trick id>#<use>` for a use the trick declares in `claude_uses`) -> the model ids it may call, plus an optional default effort.

## Calling Claude from another trick

`POST localhost:8443/tricks/com.turbo.claude-connector/_api/events/messages`

```json
{"trick_id":"com.you.x","model":"claude-...","messages":[{"role":"user","content":"hi"}],"max_tokens":1024,"system":"optional","effort":"optional low|medium|high|max","use":"optional use id"}
```

Returns `{"ok":true,"text":"...","effort":"high"|null,"response":{raw Anthropic response}}` or `{"ok":false,"error":"..."}`. Refused unless the user granted that trick (or `trick#use`) a key and allowed that model. Every call is logged per grant and model. Guests of a shared copy can't add, test, delete or grant keys, or use the `playground` grant. `messages` may be a JSON array or a JSON string of one; a plain string becomes one user message. Large fields can come in the JSON file named by `CC_PAYLOAD_FILE`.

Effort is sent to Anthropic as `output_config: {effort}`. If the caller omits it, the grant's default effort (set by the user in Access) applies; an explicit effort overrides it. It is silently left out for models that don't support it (Haiku, Sonnet before 4.6, Opus before 4.5) and for `max` on Opus 4.5. The reply's `effort` is what was applied. No extended thinking.

## Handlers

- Query `overview`: `{ ok, keys, calls }`, the number of keys and of logged calls. A cheap health check.
- Event `key_added` `{ label: string, key: string }`: save a new API key; `label` may be empty. Returns `{ ok, key }` (masked). Only when the user pastes a key in the screen; never ask for a key in chat.
- Event `key_deleted` `{ key_id: string }`: delete a key; tricks granted it lose access. Ask the user first, naming the key's label.
- Event `key_tested` `{ key_id: string }`: check a key against Anthropic (`GET /v1/models`) and store the models it can call. Returns `{ ok, models: [{ id, name }] }` or the reason it was rejected. Use when the user asks whether a key works or which models it has.
- Event `assignment_set` `{ key_id: string, trick_id: string }`, plus `models: string[]` (required for a new grant), `effort` (`low|medium|high|max`, or `default` to clear) or `remove: true`: grant, change or revoke a trick's access to a key. Returns `{ ok, assignments, efforts }`. Confirm the trick and models with the user before granting.
- Event `messages` `{ trick_id: string, model: string }`, plus `messages` and the optional fields above: call Claude for a trick, with the key the user granted it.
- Query `list_keys`: `{ ok, keys: [{ id, label, masked, models: [{ id, name, effort[] }], last_test, assignments, efforts, created_at }] }`. Use to find a key id, or before answering "which tricks can use Claude?".
- Query `list_tricks`: `{ ok, tricks: [{ id, name, system }] }`, every installed trick (or trick use) that can be granted a key.
- Query `usage`: `{ ok, rows: [{ trick_id, model, key, calls, input_tokens, output_tokens, errors }] }`, most recent first. Use for "how many tokens has X used?".
<!-- pana:handlers (npm run trick:add inserts new handlers above this line) -->

The screen has four tabs: Keys (add, test and delete keys), Access (which tricks may use a key, which models and default effort), Playground (try a key and model) and Usage (calls and tokens per trick and model).
