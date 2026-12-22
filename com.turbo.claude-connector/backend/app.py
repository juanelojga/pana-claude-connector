"""Handlers for com.turbo.claude-connector. See docs/backend.md for the contract.

The user's own Anthropic API keys live in $TRICK_APP_SUPPORT/keys.json (mode 600) and are never
returned raw. Every messages call is logged in data.db with its token counts; usage_stats prices
them with PRICES. It is an estimate of this connector's calls only: an individual Anthropic
account can't create the Admin key that reading the real bill needs.

pana_trick.py is shared by every trick; do not edit it here.

Try it: TRICK_APP_SUPPORT=/tmp/cc TRICK_PAYLOAD_LABEL='"Me"' TRICK_PAYLOAD_KEY='"sk-ant-..."' \
    python3 backend/app.py key_added
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any, Final, NamedTuple

from pana_trick import Fail, Result, Trick

# The database schema, one step per entry. Only ever append: never edit a step that shipped.
MIGRATIONS = [
    "CREATE TABLE IF NOT EXISTS usage(ts INTEGER, key_id TEXT, trick_id TEXT, model TEXT,"
    " input_tokens INTEGER, output_tokens INTEGER, ok INTEGER)",
    # The org's usage, as Anthropic reports it: tokens per UTC hour, cost in cents per UTC day.
    "DROP TABLE IF EXISTS usage;"
    " CREATE TABLE usage_hours(hour INTEGER PRIMARY KEY, input INTEGER NOT NULL,"
    " output INTEGER NOT NULL, cache_read INTEGER NOT NULL, cache_write INTEGER NOT NULL);"
    " CREATE TABLE cost_days(day TEXT PRIMARY KEY, cents REAL NOT NULL);",
    # One row per messages call. trick_id is whatever the caller says it is: for logging only.
    "CREATE TABLE calls(ts INTEGER NOT NULL, trick_id TEXT NOT NULL, model TEXT NOT NULL,"
    " key_id TEXT NOT NULL, input INTEGER NOT NULL, output INTEGER NOT NULL, ok INTEGER NOT NULL);"
    " CREATE INDEX calls_ts ON calls(ts);",
    # Cost is estimated from calls, so Anthropic's reports go. input is uncached input; the cache
    # columns count what callers cached with cache_control, for 5 minutes or an hour.
    "DROP TABLE usage_hours; DROP TABLE cost_days;"
    " ALTER TABLE calls ADD COLUMN cache_read INTEGER NOT NULL DEFAULT 0;"
    " ALTER TABLE calls ADD COLUMN cache_write_5m INTEGER NOT NULL DEFAULT 0;"
    " ALTER TABLE calls ADD COLUMN cache_write_1h INTEGER NOT NULL DEFAULT 0;",
    # Background calls, kept for a day. request holds the prompt only until the call ends.
    "CREATE TABLE jobs(id TEXT PRIMARY KEY, started_at INTEGER NOT NULL, status TEXT NOT NULL,"
    " request TEXT NOT NULL, result TEXT NOT NULL DEFAULT '{}');",
]

trick = Trick(MIGRATIONS)

TRICK_ID: Final = "com.turbo.claude-connector"
DEFAULT_API: Final = "https://api.anthropic.com/v1"
MASK_MIN_LENGTH: Final = 12  # shorter keys show only "…"
DAY: Final = 86400
MAX_TZ_OFFSET: Final = 14 * 60  # minutes; UTC+14 is the furthest zone
MODELS_MAX_AGE: Final = 7 * DAY  # a key's model list older than this is fetched again
REFRESH_TIMEOUT: Final = 4  # seconds a model-list refresh may take inside messages
MESSAGES_BUDGET: Final = 24  # seconds messages may spend on Anthropic in all; handlers die at 30 s
DEFAULT_MAX_TOKENS: Final = 1024
CALLS_KEPT_DAYS: Final = 90
JOB_BUDGET: Final = 300  # seconds a background call may take
JOB_GRACE: Final = 30  # seconds more before a job without an outcome counts as interrupted
JOB_MAX_TOKENS: Final = 16_000  # thinking counts, and background calls are the long ones
EFFORTS: Final = ("low", "medium", "high", "xhigh", "max")
WORKER_FLAG: Final = "--job"

type JSON = Any  # a decoded JSON value: callers check its shape
type Key = dict[str, Any]
type Store = dict[str, Any]  # {"keys": [Key, ...]}


# Input ------------------------------------------------------------------------


def field(name: str, default: object = None) -> JSON:
    """An event field, schema or not. A value that is not JSON is taken as the raw string."""
    raw = trick.env.get(f"TRICK_PAYLOAD_{name.upper()}")
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def text(name: str) -> str:
    value = field(name)
    return value.strip() if isinstance(value, str) else ""


def joined(name: str, default: object = None) -> JSON:
    """A field whose text may continue in name_2, name_3 and so on: each field arrives as one
    environment variable, and Linux caps those at 128 KB."""
    value = field(name, default)
    if not isinstance(value, str):
        return value
    parts = [value]
    while (part := field(f"{name}_{len(parts) + 1}")) is not None:
        if not isinstance(part, str):
            raise Fail(f"{name}_{len(parts) + 1} must be a string")
        parts.append(part)
    return "".join(parts)


# Keys -------------------------------------------------------------------------


def keys_file() -> Path:
    return trick.data_dir / "keys.json"


def load() -> Store:
    try:
        data = json.loads(keys_file().read_text())
    except (OSError, ValueError):
        return {"keys": []}
    if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
        return {"keys": []}
    return data


def save(data: Store) -> None:
    """Write keys.json atomically, never readable by anyone but the instance user."""
    trick.data_dir.chmod(0o700)
    path = keys_file()
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    tmp.chmod(0o600)
    tmp.replace(path)


@contextmanager
def store() -> Iterator[Store]:
    """keys.json under an exclusive lock: load it, let the block change it, save it. Two handlers
    at once would otherwise each save their own snapshot, and the later one would undo the other.
    Nothing is saved if the block raises."""
    trick.data_dir.chmod(0o700)
    fd = os.open(trick.data_dir / "keys.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = load()
        yield data
        save(data)
    finally:
        os.close(fd)  # also releases the lock


def owner_only() -> None:
    """Keys are the owner's: a guest of a shared copy may not change them."""
    if trick.env.get("TRICK_CALLER_ROLE") == "guest":
        raise Fail("Only the owner can manage Anthropic keys.")


def find(data: Store, key_id: object) -> Key | None:
    return next((k for k in data["keys"] if k["id"] == key_id), None)


def mask(secret: str) -> str:
    return secret[:7] + "…" + secret[-4:] if len(secret) > MASK_MIN_LENGTH else "…"


def public(k: Key) -> Key:
    """A key as the GUI sees it: masked, never the secret."""
    return {
        "id": k["id"],
        "label": k["label"],
        "masked": mask(k["key"]),
        "models": k.get("models", []),
        "last_test": k.get("last_test"),
        "created_at": k.get("created_at"),
    }


# Anthropic --------------------------------------------------------------------


def api(
    method: str, path: str, key: str, body: object = None, timeout: float = 120
) -> tuple[int, JSON]:
    """One Anthropic API call: (HTTP status, decoded body). Status 0 is a network error."""
    base = trick.env.get("CC_API_BASE") or DEFAULT_API
    if not base.startswith(("https://", "http://")):
        raise Fail("CC_API_BASE must be an http(s) URL.")
    req = urllib.request.Request(  # noqa: S310  (the scheme is checked above)
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            reply = json.loads(e.read())
        except ValueError:
            reply = {}
        return e.code, reply
    except (OSError, ValueError) as e:
        return 0, {"error": {"type": "network_error", "message": str(e)}}


def error_message(status: int, reply: JSON) -> str:
    err = reply.get("error") if isinstance(reply, dict) else None
    message = (err.get("message") if isinstance(err, dict) else None) or "Request failed"
    if status == HTTPStatus.UNAUTHORIZED:
        return "Anthropic rejected this key (invalid x-api-key)."
    if status == HTTPStatus.FORBIDDEN:
        return "This key isn't permitted: " + message
    return f"{message} (HTTP {status})" if status else message


# Cost -------------------------------------------------------------------------


class Price(NamedTuple):
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float


# https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-21. Update it when
# Anthropic changes a price or adds a model: a model missing here shows as "price unknown".
PRICES: Final = {
    "claude-fable-5-2": Price(8, 40, 0.20),
    "claude-mythos-5-2": Price(8, 40, 0.20),
    "claude-fable-5-1": Price(10, 50, 0.25),
    "claude-mythos-5-1": Price(10, 50, 0.25),
    "claude-fable-5": Price(10, 50, 1),
    "claude-mythos-5": Price(10, 50, 1),
    "claude-opus-5-6": Price(4, 20, 0.20),
    "claude-opus-5-5": Price(4, 20, 0.20),
    "claude-opus-5": Price(5, 25, 0.50),
    "claude-opus-4-8": Price(5, 25, 0.50),
    "claude-opus-4-7": Price(5, 25, 0.50),
    "claude-opus-4-6": Price(5, 25, 0.50),
    "claude-opus-4-5": Price(5, 25, 0.50),
    "claude-sonnet-5-6": Price(2, 10, 0.10),
    "claude-sonnet-5-5": Price(2, 10, 0.10),
    "claude-sonnet-5": Price(2, 10, 0.20),
    "claude-sonnet-4-6": Price(3, 15, 0.30),
    "claude-sonnet-4-5": Price(3, 15, 0.30),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01),
    "claude-haiku-4-5": Price(1, 5, 0.10),
}
# Models that cost more when the whole prompt, cached tokens included, is over LONG_PROMPT.
LONG_PROMPT: Final = 100_000
LONG_PRICES: Final = {"claude-haiku-5-5": Price(0.50, 2.50, 0.05)}
CACHE_WRITE_5M: Final = 1.25  # times the input price
CACHE_WRITE_1H: Final = 2


class Tokens(NamedTuple):
    """One call's tokens, as Anthropic bills them. input is uncached input."""

    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write_5m: int = 0
    cache_write_1h: int = 0

    @property
    def prompt(self) -> int:
        return self.input + self.cache_read + self.cache_write_5m + self.cache_write_1h


def read_tokens(usage: JSON) -> Tokens:
    """The Messages API's `usage`. Without the split by duration, cache writes are 5-minute ones."""
    if not isinstance(usage, dict):
        return Tokens()
    split = usage.get("cache_creation") or {}
    written = usage.get("cache_creation_input_tokens") or 0
    hour = split.get("ephemeral_1h_input_tokens") or 0
    return Tokens(
        input=usage.get("input_tokens") or 0,
        output=usage.get("output_tokens") or 0,
        cache_read=usage.get("cache_read_input_tokens") or 0,
        cache_write_5m=max(written - hour, 0),
        cache_write_1h=hour,
    )


def cost_of(model: str, t: Tokens) -> float | None:
    """What one call cost in USD, or None when the model's price is unknown."""
    name = re.sub(r"-\d{8}$", "", model)  # a dated snapshot costs what its model costs
    price = PRICES.get(name)
    if price is None:
        return None
    if t.prompt > LONG_PROMPT:
        price = LONG_PRICES.get(name, price)
    writes = t.cache_write_5m * CACHE_WRITE_5M + t.cache_write_1h * CACHE_WRITE_1H
    dollars = (
        (t.input + writes) * price.input + t.cache_read * price.cache_read + t.output * price.output
    )
    return dollars / 1_000_000


def month_start(ts: int, months_back: int = 0) -> int:
    """The first second of the UTC month `months_back` before the one holding ts."""
    d = datetime.fromtimestamp(ts, UTC)
    index = d.year * 12 + d.month - 1 - months_back
    return int(datetime(index // 12, index % 12 + 1, 1, tzinfo=UTC).timestamp())


def forget_admin_key() -> None:
    """Versions up to 0.3 could keep an Admin API key. Nothing uses it now, so install.sh runs
    this to erase it."""
    if "admin" in load():
        with store() as data:
            data.pop("admin", None)


# Handlers ---------------------------------------------------------------------


# A cheap read-only query that touches the data: a smoke test after each install
# (`curl .../_api/queries/overview`). A convention, not a platform requirement (docs/testing.md §8).
@trick.handler("overview")
def overview() -> Result:
    with trick.db() as conn:
        calls = conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
    return {"keys": len(load()["keys"]), "calls": calls}


@trick.handler("key_added")
def key_added() -> Result:
    owner_only()
    label, key = text("label"), text("key")
    if not key:
        raise Fail("Key is required")
    with store() as data:
        k: Key = {
            "id": uuid.uuid4().hex[:10],
            "label": label or f"Key {len(data['keys']) + 1}",
            "key": key,
            "models": [],
            "created_at": int(time.time()),
        }
        data["keys"].append(k)
    return {"key": public(k)}


@trick.handler("key_deleted")
def key_deleted() -> Result:
    owner_only()
    key_id = field("key_id")
    with store() as data:
        data["keys"] = [k for k in data["keys"] if k["id"] != key_id]
    return None


def refresh_models(key_id: object, seconds: float = 25) -> str | None:
    """GET /v1/models with the key, and store the models it can call, so new models appear and
    retired ones drop out. Gives up after `seconds`, keeping the old list. Returns the error, or
    None. The calls run without the lock; the result goes into the store as it is by then, so
    changes made meanwhile survive."""
    k = find(load(), key_id)
    if not k:
        raise Fail("Unknown key")
    deadline = time.monotonic() + seconds
    models: list[dict[str, str]] = []
    after: str | None = None
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            status, reply = 0, {"error": {"message": "Timed out reading the model list"}}
            break
        query = "/models?limit=1000" + (f"&after_id={after}" if after else "")
        status, reply = api("GET", query, k["key"], timeout=left)
        if status != HTTPStatus.OK:
            break
        models += [
            {"id": m["id"], "name": m.get("display_name", m["id"])} for m in reply.get("data", [])
        ]
        if not reply.get("has_more"):
            break
        after = reply.get("last_id")
    ok = status == HTTPStatus.OK
    message = None if ok else error_message(status, reply)
    with store() as data:
        current = find(data, key_id)
        if current:  # None: deleted meanwhile, nothing to record
            now = int(time.time())
            last_test: dict[str, Any] = {"ok": ok, "at": now}
            if ok:
                current["models"] = models
                current["models_at"] = now  # when the list was last fetched, not just tried
            else:
                last_test["error"] = message
            current["last_test"] = last_test
    return message


def models_stale(k: Key) -> bool:
    """Over a week since the list was last tried. A failed try counts too, so a revoked key isn't
    retried on every call."""
    at = (k.get("last_test") or {}).get("at")
    return at is None or int(time.time()) - at > MODELS_MAX_AGE


def try_refresh(key_id: str, seconds: float) -> None:
    """Refresh a key's model list on the way through messages: a failure here never hides the
    caller's own result."""
    try:
        error = refresh_models(key_id, seconds)
    except Fail as e:  # the key was deleted meanwhile
        error = str(e)
    if error:
        trick.log(f"messages: model list refresh for key {key_id} failed: {error}")


def chosen_key(data: Store, key_id: JSON, model: str) -> Key:
    """The caller's key, else the first that lists the model, else the first key: a model too new
    for the stored lists still gets a try."""
    if not data["keys"]:
        raise Fail("Add an Anthropic key in Claude Connector first.")
    if key_id:
        k = find(data, key_id)
        if not k:
            raise Fail("Unknown key")
        return k
    keys: list[Key] = data["keys"]
    listing = (k for k in keys if any(m["id"] == model for m in k.get("models", [])))
    return next(listing, keys[0])


def message_list(value: JSON) -> list[JSON]:
    """The Messages API `messages`: a list as is, or a plain string as one user message."""
    if value in (None, "", []):
        raise Fail("messages is required")
    if isinstance(value, str):
        return [{"role": "user", "content": value}]
    if not isinstance(value, list):
        raise Fail("messages must be a list of messages or a string")
    return value


class Call(NamedTuple):
    """One messages call, as the calls table keeps it."""

    trick_id: str
    model: str
    key_id: str
    tokens: Tokens
    ok: bool


def log_call(call: Call) -> None:
    now = int(time.time())
    with trick.db() as conn:
        conn.execute(
            "INSERT INTO calls (ts, trick_id, model, key_id, ok, input, output, cache_read,"
            " cache_write_5m, cache_write_1h) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (now, call.trick_id, call.model, call.key_id, int(call.ok), *call.tokens),
        )
        conn.execute("DELETE FROM calls WHERE ts < ?", (now - CALLS_KEPT_DAYS * DAY,))


@trick.handler("key_tested")
def key_tested() -> Result:
    owner_only()
    key_id = field("key_id")
    error = refresh_models(key_id)
    if error:
        raise Fail(error)
    k = find(load(), key_id)
    return {"models": k["models"] if k else []}


@trick.handler("list_keys")
def list_keys() -> Result:
    return {"keys": [public(k) for k in load()["keys"]]}


@trick.handler("usage_stats")
def usage_stats() -> Result:
    """The estimated cost of messages calls this month and last, by the caller's local month, and
    the calls per trick over 30 days. tz_offset is minutes east of UTC (UTC-5 is -300)."""
    offset = trick.param("tz_offset", int, default=0)
    if abs(offset) > MAX_TZ_OFFSET:
        raise Fail("tz_offset must be minutes east of UTC, between -840 and 840.")
    now = int(time.time())
    shift = offset * 60
    this_month = month_start(now + shift) - shift
    last_month = month_start(now + shift, months_back=1) - shift
    recent = now - 30 * DAY
    with trick.db() as conn:
        rows = conn.execute(
            "SELECT * FROM calls WHERE ts >= ?", (min(last_month, recent),)
        ).fetchall()
    months = {"month_to_date": 0.0, "last_month": 0.0}
    unpriced: set[str] = set()
    tricks: dict[str, dict[str, Any]] = {}
    for r in rows:
        used = Tokens(*(r[name] for name in Tokens._fields))
        # A failed call has no tokens, so it costs nothing whatever its model.
        cost = cost_of(r["model"], used) if r["ok"] else 0.0
        if cost is None:
            unpriced.add(r["model"])
        if r["ts"] >= last_month:
            months["month_to_date" if r["ts"] >= this_month else "last_month"] += cost or 0
        if r["ts"] >= recent:
            row = tricks.setdefault(
                r["trick_id"],
                {"calls": 0, "input": 0, "output": 0, "errors": 0, "cost": 0.0, "unpriced": 0},
            )
            row["calls"] += 1
            row["input"] += used.prompt
            row["output"] += used.output
            row["errors"] += 1 - r["ok"]
            row["cost"] += cost or 0
            row["unpriced"] += cost is None
    calls = [
        {"trick_id": trick_id, **row, "cost": round(row["cost"], 6)}
        for trick_id, row in sorted(tricks.items(), key=lambda i: (-i[1]["calls"], i[0]))
    ]
    return {
        "cost": {
            "currency": "USD",
            **{month: round(dollars, 6) for month, dollars in months.items()},
            "unpriced_models": sorted(unpriced),
        },
        "calls": calls,
    }


def no_guests() -> None:
    if trick.env.get("TRICK_CALLER_ROLE") == "guest":
        raise Fail("Guests can't call Claude with the owner's keys.")


class Request(NamedTuple):
    """One Messages API request, checked and ready to send."""

    trick_id: str
    key_id: str
    body: dict[str, Any]


def read_request(default_max_tokens: int, *, in_parts: bool = False) -> Request:
    """The request in the event's fields. in_parts also reads messages_2, system_2 and so on."""
    trick_id, model = text("trick_id"), text("model")
    if not trick_id:
        raise Fail("trick_id is required")
    if not model:
        raise Fail("model is required")
    read = joined if in_parts else field
    k = chosen_key(load(), field("key_id"), model)
    body: dict[str, Any] = {"model": model, "messages": message_list(read("messages"))}
    max_tokens = field("max_tokens", default_max_tokens)
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
        raise Fail("max_tokens must be a positive integer")
    body["max_tokens"] = max_tokens
    system = read("system", "")
    if not isinstance(system, str):
        raise Fail("system must be a string")
    if system:
        body["system"] = system
    return Request(trick_id, k["id"], body)


def send(request: Request, deadline: float) -> dict[str, Any]:
    """Send a request by `deadline` (time.monotonic), log the call, and return Claude's reply.
    An unknown model, or a list over a week old, fetches the key's model list again."""
    trick_id, _, body = request
    model = body["model"]
    k = find(load(), request.key_id)
    if not k:
        raise Fail("Unknown key")
    refreshed = models_stale(k)
    if refreshed:
        try_refresh(k["id"], REFRESH_TIMEOUT)
    status, reply = api(
        "POST", "/messages", k["key"], body, timeout=max(deadline - time.monotonic(), 1)
    )
    ok = status == HTTPStatus.OK
    tokens_used = read_tokens(reply.get("usage")) if ok else Tokens()
    log_call(Call(trick_id, model, k["id"], tokens_used, ok))
    if not ok:
        trick.log(f"messages: {trick_id} {model} key {k['id']}: HTTP {status} {reply}")
        error = reply.get("error") if isinstance(reply, dict) else None
        unknown_model = isinstance(error, dict) and error.get("type") == "not_found_error"
        left = deadline - time.monotonic()
        if status == HTTPStatus.NOT_FOUND and unknown_model and not refreshed and left > 1:
            try_refresh(k["id"], min(REFRESH_TIMEOUT, left))  # the model may have been retired
        raise Fail(error_message(status, reply))
    return {
        "text": "".join(
            b.get("text", "") for b in reply.get("content") or [] if b.get("type") == "text"
        ),
        "model": reply.get("model", model),
        "stop_reason": reply.get("stop_reason"),
        "usage": {"input": tokens_used.input, "output": tokens_used.output},
    }


@trick.handler("messages")
def messages() -> Result:
    """Call Claude for another trick with one of the stored keys, inside the 30 s handler limit.
    Any model id goes through, so a new model works before the stored lists know it."""
    no_guests()
    deadline = time.monotonic() + MESSAGES_BUDGET
    return send(read_request(DEFAULT_MAX_TOKENS), deadline)


@trick.handler("list_models")
def list_models() -> Result:
    """Every model the keys that last tested fine can call, newest first as Anthropic lists them,
    with the keys that list each. Reads the stored lists only: it never calls Anthropic."""
    models: dict[str, dict[str, Any]] = {}
    fetched: list[int] = []
    for k in load()["keys"]:
        last_test = k.get("last_test") or {}
        if not k.get("models") or not last_test.get("ok"):
            continue  # untested, or its last test failed (a revoked key, say)
        fetched.append(k.get("models_at") or last_test.get("at") or 0)
        for m in k["models"]:
            models.setdefault(m["id"], {**m, "key_ids": []})["key_ids"].append(k["id"])
    return {"models": list(models.values()), "fetched_at": min(fetched) if fetched else None}


# Background calls -------------------------------------------------------------


@trick.handler("message_started")
def message_started() -> Result:
    """Like messages, for a call that needs longer than a handler may run: a worker process makes
    it, and message_result reads the outcome. Also takes effort, and long text in parts."""
    no_guests()
    request = read_request(JOB_MAX_TOKENS, in_parts=True)
    effort = field("effort")
    if effort is not None:
        if effort not in EFFORTS:
            raise Fail("effort must be one of: " + ", ".join(EFFORTS))
        request.body["output_config"] = {"effort": effort}
    job_id = uuid.uuid4().hex
    now = int(time.time())
    with trick.db() as conn:
        conn.execute("DELETE FROM jobs WHERE started_at < ?", (now - DAY,))
        conn.execute(
            "INSERT INTO jobs (id, started_at, status, request) VALUES (?, ?, 'running', ?)",
            (job_id, now, json.dumps(request)),
        )
    start_worker(job_id)
    return {"job_id": job_id}


def start_worker(job_id: str) -> None:
    """Run the job in a process of its own, which outlives this handler. It must not hold the
    handler's stdout or stderr: Pana reads them to the end."""
    env = {k: v for k, v in trick.env.items() if not k.startswith("TRICK_PAYLOAD_")}
    subprocess.Popen(  # noqa: S603
        [sys.executable, str(Path(__file__).resolve()), WORKER_FLAG, job_id],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def run_job(job_id: str) -> None:
    """The worker: make the job's call and store the outcome in place of the prompt."""
    with trick.db() as conn:
        row = conn.execute(
            "SELECT request FROM jobs WHERE id = ? AND status = 'running'", (job_id,)
        ).fetchone()
    if not row:
        return
    try:
        request = Request(*json.loads(row["request"]))
        status, result = "done", send(request, time.monotonic() + JOB_BUDGET)
    except Fail as e:
        status, result = "error", {"error": e.message}
    except Exception as e:  # the caller is waiting: any failure must reach it
        status, result = "error", {"error": f"The call failed: {type(e).__name__}"}
    with trick.db() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, result = ?, request = '' WHERE id = ?",
            (status, json.dumps(result), job_id),
        )


@trick.handler("message_result")
def message_result() -> Result:
    no_guests()
    with trick.db() as conn:
        row = conn.execute(
            "SELECT started_at, status, result FROM jobs WHERE id = ?", (trick.param("job_id"),)
        ).fetchone()
    if not row:
        raise Fail("Unknown job")
    if row["status"] != "running":
        return {"status": row["status"], **json.loads(row["result"])}
    if int(time.time()) - row["started_at"] > JOB_BUDGET + JOB_GRACE:  # its worker died
        return {"status": "error", "error": "The call was interrupted. Try again."}
    return {"status": "running"}


# pana:handlers (npm run trick:add inserts new handlers above this line)


if __name__ == "__main__":
    if sys.argv[1:2] == [WORKER_FLAG]:
        run_job(sys.argv[2])
    else:
        trick.run()
