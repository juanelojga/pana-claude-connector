"""Handlers for com.turbo.claude-connector. See docs/backend.md for the contract.

The user's own Anthropic API keys, and their organization's usage. Keys, and the one Admin API
key that reads usage, live in $TRICK_APP_SUPPORT/keys.json (mode 600) and are never returned raw.
usage_synced copies Anthropic's usage and cost reports into data.db; usage_stats reads them.

pana_trick.py is shared by every trick; do not edit it here.

Try it: TRICK_APP_SUPPORT=/tmp/cc TRICK_PAYLOAD_LABEL='"Me"' TRICK_PAYLOAD_KEY='"sk-ant-..."' \
    python3 backend/app.py key_added
"""

import fcntl
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterator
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
]

trick = Trick(MIGRATIONS)

TRICK_ID: Final = "com.turbo.claude-connector"
DEFAULT_API: Final = "https://api.anthropic.com/v1"
MASK_MIN_LENGTH: Final = 12  # shorter keys show only "…"
HOUR: Final = 3600
DAY: Final = 86400
HISTORY_DAYS: Final = 31  # how far back the first sync reaches
RESYNC_HOURS: Final = 48  # Anthropic can revise recent hours, so every sync reads them again
SYNC_BUDGET: Final = 18  # seconds a sync may spend reading; handlers die at 30 s
REQUEST_TIMEOUT: Final = 8  # seconds per report page, so the last page still ends by ~26 s
TOKEN_FIELDS: Final = ("input", "output", "cache_read", "cache_write")
MAX_TZ_OFFSET: Final = 14 * 60  # minutes; UTC+14 is the furthest zone
MODELS_MAX_AGE: Final = 7 * DAY  # a key's model list older than this is fetched again
REFRESH_TIMEOUT: Final = 4  # seconds a model-list refresh may take inside messages
MESSAGES_BUDGET: Final = 24  # seconds messages may spend on Anthropic in all; handlers die at 30 s
DEFAULT_MAX_TOKENS: Final = 1024
CALLS_KEPT_DAYS: Final = 90

type JSON = Any  # a decoded JSON value: callers check its shape
type Key = dict[str, Any]
type Row = tuple[Any, ...]
type Store = dict[str, Any]  # {"keys": [Key, ...], "admin"?: {key, created_at, last_sync}}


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


# Usage ------------------------------------------------------------------------


class SyncError(Exception):
    """Anthropic refused or failed a usage read: the message is for the person."""


def admin_error(status: int, reply: JSON) -> str:
    if status == HTTPStatus.UNAUTHORIZED:
        return "Anthropic rejected this admin key."
    if status == HTTPStatus.FORBIDDEN:
        return "This key can't read usage: use an Admin API key (sk-ant-admin…)."
    return error_message(status, reply)


def rfc3339(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp())


def iso_day(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d")


def month_start(ts: int, months_back: int = 0) -> int:
    """The first second of the UTC month `months_back` before the one holding ts."""
    d = datetime.fromtimestamp(ts, UTC)
    index = d.year * 12 + d.month - 1 - months_back
    return int(datetime(index // 12, index % 12 + 1, 1, tzinfo=UTC).timestamp())


def usage_path(start: int, end: int, page: str | None) -> str:
    query = {
        "starting_at": rfc3339(start),
        "ending_at": rfc3339(end),
        "bucket_width": "1h",
        "limit": "168",
    }
    if page:
        query["page"] = page
    return "/organizations/usage_report/messages?" + urllib.parse.urlencode(query)


def cost_path(start: int, end: int, page: str | None) -> str:
    query = {"starting_at": rfc3339(start), "ending_at": rfc3339(end), "limit": "31"}
    if page:
        query["page"] = page
    return "/organizations/cost_report?" + urllib.parse.urlencode(query)


class Pages:
    """A report's pages, oldest first. Stops at the last page, or before starting a request once
    the deadline has passed, so a sync ends well inside the 30 s handler limit. `complete` says
    whether the last page was reached."""

    def __init__(self, path: Callable[[str | None], str], key: str, deadline: float) -> None:
        self.path, self.key, self.deadline = path, key, deadline
        self.complete = False

    def __iter__(self) -> Iterator[list[JSON]]:
        page: str | None = None
        while time.monotonic() < self.deadline:
            status, reply = api("GET", self.path(page), self.key, timeout=REQUEST_TIMEOUT)
            if status != HTTPStatus.OK:
                raise SyncError(admin_error(status, reply))
            yield reply.get("data") or []
            page = reply.get("next_page")
            if not reply.get("has_more") or not page:
                self.complete = True
                return


def read_usage(key: str, start: int, end: int, deadline: float) -> tuple[list[Row], bool]:
    """(hour, input, output, cache_read, cache_write) per hour bucket, and whether every page
    was read. Empty buckets come back too, as zeros, so revised hours are overwritten."""
    rows: list[Row] = []
    pages = Pages(lambda page: usage_path(start, end, page), key, deadline)
    for buckets in pages:
        for b in buckets:
            results = b.get("results") or []
            cache = [r.get("cache_creation") or {} for r in results]
            rows.append(
                (
                    epoch(b["starting_at"]),
                    sum(r.get("uncached_input_tokens", 0) for r in results),
                    sum(r.get("output_tokens", 0) for r in results),
                    sum(r.get("cache_read_input_tokens", 0) for r in results),
                    sum(
                        c.get("ephemeral_5m_input_tokens", 0)
                        + c.get("ephemeral_1h_input_tokens", 0)
                        for c in cache
                    ),
                )
            )
    return rows, pages.complete


def read_cost(key: str, start: int, end: int, deadline: float) -> tuple[list[Row], bool]:
    """(day, cents) per UTC day, and whether every page was read. Amounts are decimal strings
    in cents."""
    rows: list[Row] = []
    pages = Pages(lambda page: cost_path(start, end, page), key, deadline)
    for buckets in pages:
        for b in buckets:
            cents = sum(float(r.get("amount") or 0) for r in b.get("results") or [])
            rows.append((iso_day(epoch(b["starting_at"])), cents))
    return rows, pages.complete


def clear_usage() -> None:
    with trick.db() as conn:
        conn.execute("DELETE FROM usage_hours")
        conn.execute("DELETE FROM cost_days")


def record_sync(at: int, error: str | None) -> None:
    with store() as data:
        if "admin" in data:  # None: deleted meanwhile
            data["admin"]["last_sync"] = (
                {"ok": True, "at": at} if error is None else {"ok": False, "at": at, "error": error}
            )


def tokens(row: sqlite3.Row | None) -> dict[str, int]:
    counts = {n: (row[n] or 0) if row else 0 for n in TOKEN_FIELDS}
    return {**counts, "total": sum(counts.values())}


def total(days: list[dict[str, Any]]) -> dict[str, int]:
    return {n: sum(d[n] for d in days) for n in (*TOKEN_FIELDS, "total")}


# Handlers ---------------------------------------------------------------------


# A cheap read-only query that touches the data: a smoke test after each install
# (`curl .../_api/queries/overview`). A convention, not a platform requirement (docs/testing.md §8).
@trick.handler("overview")
def overview() -> Result:
    with trick.db() as conn:
        hours = conn.execute("SELECT COUNT(*) FROM usage_hours").fetchone()[0]
    data = load()
    return {"keys": len(data["keys"]), "admin_key": "admin" in data, "usage_hours": hours}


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
    tokens: dict[str, int]  # {"input", "output"}
    ok: bool


def log_call(call: Call) -> None:
    now = int(time.time())
    with trick.db() as conn:
        conn.execute(
            "INSERT INTO calls VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                now,
                call.trick_id,
                call.model,
                call.key_id,
                call.tokens["input"],
                call.tokens["output"],
                int(call.ok),
            ),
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


@trick.handler("admin_key_saved")
def admin_key_saved() -> Result:
    """Check the key can read usage (a one-hour report), then keep it. Replaces any earlier one."""
    owner_only()
    key = trick.payload("key").strip()
    if not key:
        raise Fail("Admin key is required")
    now = int(time.time())
    status, reply = api("GET", usage_path(now - 2 * HOUR, now, None), key, timeout=20)
    if status != HTTPStatus.OK:
        raise Fail(admin_error(status, reply))
    with store() as data:
        previous = data.get("admin")
        data["admin"] = {"key": key, "created_at": now, "last_sync": None}
    if previous and previous["key"] != key:
        clear_usage()  # it may be another org's key: its usage must not mix with the last one's
    return {"admin_key": {"masked": mask(key)}}


@trick.handler("admin_key_deleted")
def admin_key_deleted() -> Result:
    """Forget the admin key and the usage it synced: another org's key must not mix with it."""
    owner_only()
    with store() as data:
        data.pop("admin", None)
    clear_usage()
    return None


@trick.handler("usage_synced")
def usage_synced() -> Result:
    """Copy Anthropic's hourly token usage and daily cost into data.db. The first sync reaches
    back HISTORY_DAYS; later ones start RESYNC_HOURS before the newest stored hour. A sync that
    runs out of time keeps what it read, and the next one carries on from there."""
    owner_only()
    admin = load().get("admin")
    if not admin:
        raise Fail("Add an Admin API key on the Usage tab first.")
    key: str = admin["key"]
    now = int(time.time())
    deadline = time.monotonic() + SYNC_BUDGET
    earliest = (now - HISTORY_DAYS * DAY) // HOUR * HOUR
    with trick.db() as conn:
        newest = conn.execute("SELECT MAX(hour) FROM usage_hours").fetchone()[0]
    start = earliest if newest is None else max(earliest, newest - RESYNC_HOURS * HOUR)
    try:
        # Cost first: two small pages at most, so a long usage backfill can't starve it.
        days, cost_complete = read_cost(key, month_start(now, months_back=1), now, deadline)
        hours, usage_complete = read_usage(key, start, now, deadline)
    except SyncError as e:
        record_sync(now, str(e))
        raise Fail(str(e)) from None
    with trick.db() as conn:
        conn.executemany("INSERT OR REPLACE INTO usage_hours VALUES (?, ?, ?, ?, ?)", hours)
        conn.executemany("INSERT OR REPLACE INTO cost_days VALUES (?, ?)", days)
    record_sync(now, None)
    return {"hours": len(hours), "days": len(days), "complete": cost_complete and usage_complete}


@trick.handler("usage_stats")
def usage_stats() -> Result:
    """Token totals for the local today, yesterday, 7 and 30 days, a 30-day daily series and
    the cost this month and last. tz_offset is minutes east of UTC (UTC-5 is -300)."""
    offset = trick.param("tz_offset", int, default=0)
    if abs(offset) > MAX_TZ_OFFSET:
        raise Fail("tz_offset must be minutes east of UTC, between -840 and 840.")
    now = int(time.time())
    shift = offset * 60
    today = (now + shift) // DAY * DAY - shift  # the local midnight, as a UTC timestamp
    first = today - 29 * DAY
    with trick.db() as conn:
        rows = conn.execute(
            "SELECT (hour + ?) / ? AS d, SUM(input) AS input, SUM(output) AS output,"
            " SUM(cache_read) AS cache_read, SUM(cache_write) AS cache_write"
            " FROM usage_hours WHERE hour >= ? GROUP BY d",
            (shift, DAY, first),
        ).fetchall()
        through = conn.execute("SELECT MAX(hour) FROM usage_hours").fetchone()[0]
        this_month, last_month = month_start(now), month_start(now, months_back=1)
        cost = conn.execute(
            "SELECT SUM(CASE WHEN day >= ? THEN cents END) AS mtd,"
            " SUM(CASE WHEN day < ? THEN cents END) AS last, MAX(day) AS through"
            " FROM cost_days WHERE day >= ?",
            (iso_day(this_month), iso_day(this_month), iso_day(last_month)),
        ).fetchone()
        calls = conn.execute(
            "SELECT trick_id, COUNT(*) AS calls, SUM(input) AS input, SUM(output) AS output,"
            " SUM(1 - ok) AS errors FROM calls WHERE ts >= ?"
            " GROUP BY trick_id ORDER BY calls DESC, trick_id",
            (now - 30 * DAY,),
        ).fetchall()
    by_day = {r["d"]: tokens(r) for r in rows}
    days = [
        {"date": iso_day(day + shift), **by_day.get((day + shift) // DAY, tokens(None))}
        for day in range(first, today + DAY, DAY)
    ]
    admin = load().get("admin")
    return {
        "calls": [dict(r) for r in calls],
        "admin_key": {"masked": mask(admin["key"])} if admin else None,
        "last_sync": admin.get("last_sync") if admin else None,
        "usage_through": through + HOUR if through is not None else None,
        "today": days[-1],
        "yesterday": days[-2],
        "last_7_days": total(days[-7:]),
        "last_30_days": total(days),
        "days": days,
        "cost": {
            "currency": "USD",
            "month_to_date": round((cost["mtd"] or 0) / 100, 2),
            "last_month": round((cost["last"] or 0) / 100, 2),
            "through": cost["through"],
        },
    }


@trick.handler("messages")
def messages() -> Result:
    """Call Claude for another trick with one of the stored keys, inside the 30 s handler limit.
    Any model id goes through, so a new model works before the stored lists know it. An unknown
    model, or a list over a week old, fetches the key's model list again."""
    if trick.env.get("TRICK_CALLER_ROLE") == "guest":
        raise Fail("Guests can't call Claude with the owner's keys.")
    deadline = time.monotonic() + MESSAGES_BUDGET
    trick_id, model = text("trick_id"), text("model")
    if not trick_id:
        raise Fail("trick_id is required")
    if not model:
        raise Fail("model is required")
    k = chosen_key(load(), field("key_id"), model)
    body: dict[str, Any] = {"model": model, "messages": message_list(field("messages"))}
    max_tokens = field("max_tokens", DEFAULT_MAX_TOKENS)
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
        raise Fail("max_tokens must be a positive integer")
    body["max_tokens"] = max_tokens
    system = field("system", "")
    if not isinstance(system, str):
        raise Fail("system must be a string")
    if system:
        body["system"] = system
    refreshed = models_stale(k)
    if refreshed:
        try_refresh(k["id"], REFRESH_TIMEOUT)
    status, reply = api(
        "POST", "/messages", k["key"], body, timeout=max(deadline - time.monotonic(), 1)
    )
    ok = status == HTTPStatus.OK
    usage = reply.get("usage") if ok and isinstance(reply.get("usage"), dict) else {}
    tokens_used = {"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)}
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
        "usage": tokens_used,
    }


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


# pana:handlers (npm run trick:add inserts new handlers above this line)


if __name__ == "__main__":
    trick.run()
