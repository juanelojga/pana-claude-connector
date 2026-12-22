# pana-claude-connector

**Claude Connector** is a Pana trick that holds your own Anthropic API keys and lets Pana, and other tricks, call Claude on your credits. It also estimates what those calls cost, per month and per trick.

This repo is built on the `pana-system-design` scaffold. It also carries that scaffold's trick template, commands, CI and docs, and the **Pana Design System** that every trick GUI uses.

## Claude Connector

The trick lives in [`com.turbo.claude-connector/`](com.turbo.claude-connector/). Its screen has two tabs:

- **Keys**: add, test and delete Anthropic API keys. Testing a key stores the models it can call.
- **Usage**: see the estimated cost this month and last, and the calls, tokens and cost of each calling trick over 30 days. It covers only calls made through the connector and needs no Admin API key. Prices come from the `PRICES` table in `backend/app.py`, which is updated by hand.

Keys are stored with mode 600 in the trick's data folder and are never returned raw. Guests of a shared copy can't use them.

### Calling Claude from another trick

Another trick's backend calls the `messages` event over the local trick API:

```bash
curl -s -X POST localhost:8443/tricks/com.turbo.claude-connector/_api/events/messages \
  -H 'content-type: application/json' \
  -d '{"trick_id":"com.you.app","model":"claude-sonnet-4-6","messages":"Summarize: ...","max_tokens":512}'
```

Pana does not officially support trick-to-trick calls, so this route may change. `trick_id` is self-declared and is used only to count calls. The call must finish within the 30 s handler limit; `message_started` runs a longer one in the background, up to 5 minutes, and `message_result` returns its outcome. [ADR 0001](docs/adr/0001-claude-connector-local-http-no-grants.md) records why the connector works this way. The handlers, their arguments and their replies are documented in the trick's [`SKILL.md`](com.turbo.claude-connector/SKILL.md).

### Develop it

```bash
npm run trick:dev -- com.turbo.claude-connector       # GUI on the mock SDK, hot reload
npm run trick:preview -- com.turbo.claude-connector   # built gui/ with the real handlers
npm run trick:test -- com.turbo.claude-connector
npm run trick:verify -- com.turbo.claude-connector    # before every commit
```

## Setup

```bash
git clone --recurse-submodules git@github.com:juanelojga/pana-claude-connector.git
cd pana-claude-connector
npm install
npx playwright install chromium   # only for npm run shots
```

You need Node 22 or later (see `.nvmrc`), Python 3.12 and [uv](https://docs.astral.sh/uv/), which runs Ruff and mypy. If you cloned without `--recurse-submodules`, run `git submodule update --init`.

## Building another trick

```bash
npm run new-trick -- com.you.todo "Todo" --description "Keeps the user's todo list and shows it."
npm run trick:add -- com.you.todo event todo_added --field text:string
npm run trick:add -- com.you.todo query list_todos
npm run trick:add -- com.you.todo component checkbox list
npm run trick:check -- com.you.todo     # what is left to fill in, and any drift
npm run trick:test -- com.you.todo
npm run trick:verify -- com.you.todo
```

[Build a trick, start to finish](docs/build-a-trick.md) covers the whole workflow: design, spec, implementation, PR and release.

## What's here

| Path | What it is |
| --- | --- |
| [`com.turbo.claude-connector/`](com.turbo.claude-connector/) | The Claude Connector trick: Svelte GUI in `ui/`, built into `gui/`, and a Python backend in `backend/`. |
| [`com.juanelojga.design-showcase/`](com.juanelojga.design-showcase/) | A GUI-only trick that renders every design-system component live next to its markup. |
| [`templates/svelte-trick/`](templates/svelte-trick/) | The template `npm run new-trick` scaffolds from ([guide](docs/svelte.md)). |
| [`examples/`](examples/) | Two tested example tricks: plain JS ([`com.example.notes`](examples/com.example.notes)) and Svelte ([`com.example.svelte-notes`](examples/com.example.svelte-notes)). |
| [`docs/`](docs/README.md) | Platform guides ([getting started](docs/getting-started.md), [GUIs](docs/frontend.md), [backends](docs/backend.md), [testing](docs/testing.md)) and one generated page per design-system component, with [tokens](docs/tokens.md) and templates. |
| [`docs/adr/`](docs/adr/) and [`GLOSSARY.md`](GLOSSARY.md) | Decisions and the domain vocabulary. |
| [`vendor/pana-design-system`](https://github.com/ultr4nerd/pana-design-system) | The design system, pinned as a submodule at **v0.1.0**. |
| [`scripts/`](scripts/) | The `npm run` commands: scaffolding, `trick:*`, docs generation. |

## Branches and releases

- `release/next` is the development branch. Open every pull request against it. GitHub's default branch is `main`, so pick the base explicitly (`gh pr create --base release/next`).
- `main` is production. It changes only through a release pull request from `release/next`.
- Backstage installs `main` on Production, `release/next` on Development and any other branch on Preview.
- Never edit a trick's `version` in a PR: [`bump.yml`](.github/workflows/bump.yml) bumps it on merge.

## Checks

```bash
npm run format   # Prettier, Ruff format and fix
npm run check    # what CI runs for style
```

CI ([`check.yml`](.github/workflows/check.yml)) also scaffolds the template end to end, runs `trick:verify` and `trick:test` on every Svelte trick, and fails when the generated docs or the showcase are out of date.

## Working with coding assistants

[AGENTS.md](AGENTS.md) holds the repository rules. [CLAUDE.md](CLAUDE.md) imports it for Claude Code. The shared skills live in [`.agents/skills/`](.agents/skills/), and Claude Code discovers them through symlinks in `.claude/skills/`. To add a skill, put its files in `.agents/skills/<name>/` and link it:

```bash
ln -s ../../.agents/skills/<name> .claude/skills/<name>
```

## The design system

The component docs, tokens, screenshots and the showcase are generated from the pinned submodule. Regenerate them with:

```bash
npm run all   # = npm run shots && npm run docs && npm run trick
```

| Script | What it does |
| --- | --- |
| `npm run shots` | Renders every gallery page in light and dark with Playwright, writing `docs/screenshots/` and `data/catalog.json`. Pass ids to redo only some: `npm run shots -- button dialog`. |
| `npm run docs` | Writes `docs/components/`, `docs/templates/`, `docs/tokens.md` and `docs/README.md`. Every other `docs/*.md` is written by hand. |
| `npm run trick` | Copies the design system into the showcase's `gui/design/` (Backstage does not follow submodules) and writes `gui/catalog.json`. |

To move to a new design-system version:

```bash
git -C vendor/pana-design-system fetch --tags
git -C vendor/pana-design-system checkout vX.Y.Z
npm run all
```

To preview the showcase locally, run `python3 -m http.server 8765 --directory com.juanelojga.design-showcase/gui` and open http://localhost:8765/?theme=dark.
