# Other tricks call Claude Connector over local HTTP, without grants

Tricks such as TuGestion and Grill Me need a Claude reply in their own backend code, so Claude Connector's `messages` event is documented as a local HTTP call to `localhost:8443/tricks/com.turbo.claude-connector/_api/events/messages`, even though Pana does not officially support trick-to-trick calls. The call carries a `trick_id` that the caller declares itself and anyone can fake, so it is used only to log calls, never to decide access: any caller may use any stored key and model, and only guests of a shared copy are refused. The model list comes from Anthropic's `GET /v1/models` and is cached, so new models appear and retired ones drop out without a code change.

## Considered Options

- **Per-trick grants (the Access tab)**: we had them and removed them in PR #2. They were keyed on the self-declared trick id, so they protected nothing.
- **Agent only**: the one route Pana supports, but a trick's backend cannot get a reply through it.
- **Running the connector's handler script directly**: what TuGestion and Grill Me did. It skips the server's manifest checks and breaks whenever a handler is renamed.
- **Async jobs**: needed only for calls over the fixed 30 s handler limit. Deferred at first; added as `message_started` and `message_result` when TuGestion's ticket Evaluate needed minutes at high effort. `messages` stays for short calls.
