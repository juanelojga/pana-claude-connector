"""Handlers for com.turbo.claude-connector. See docs/backend.md for the contract.

The user's own Anthropic API keys, and the gate other tricks go through to call Claude with them.
Keys live in $TRICK_APP_SUPPORT/keys.json (mode 600) and are never returned raw. Each key has
assignments: grant id (a trick id, or "<trick id>#<use>") -> the model ids it may call.
Calls are logged per grant and model in data.db.

pana_trick.py is shared by every trick; do not edit it here.

Try it: TRICK_APP_SUPPORT=/tmp/cc TRICK_PAYLOAD_LABEL='"Me"' TRICK_PAYLOAD_KEY='"sk-ant-..."' \
    python3 backend/app.py key_added
"""

import fcntl
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path
from typing import Any, Final

from pana_trick import Fail, Result, Trick

# The database schema, one step per entry. Only ever append: never edit a step that shipped.
MIGRATIONS = [
    "CREATE TABLE IF NOT EXISTS usage(ts INTEGER, key_id TEXT, trick_id TEXT, model TEXT,"
    " input_tokens INTEGER, output_tokens INTEGER, ok INTEGER)",
]

trick = Trick(MIGRATIONS)

TRICK_ID: Final = "com.turbo.claude-connector"
PLAYGROUND: Final = "playground"  # the GUI's own grant: any key, any model
EFFORTS: Final = ("low", "medium", "high", "max")
DEFAULT_API: Final = "https://api.anthropic.com/v1"
MASK_MIN_LENGTH: Final = 12  # shorter keys show only "…"
DEFAULT_TRICK_DIRS: Final = "/home/mano/tricks:/opt/mano/tricks"

type JSON = Any  # a decoded JSON value: callers check its shape
type Key = dict[str, Any]
type Store = dict[str, list[Key]]


# Input ------------------------------------------------------------------------


def field(name: str, default: object = None) -> JSON:
    """An event field, schema or not. Large fields (messages, system) may come in the JSON file
    named by CC_PAYLOAD_FILE, since each env var caps at 128 KB. A value that is not JSON is
    taken as the raw string, as callers of earlier versions sent it."""
    path = trick.env.get("CC_PAYLOAD_FILE")
    if path:
        try:
            data = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict) and name in data:
            return data[name]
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
    """Keys and grants are the owner's: a guest of a shared copy may not change or spend them."""
    if trick.env.get("TRICK_CALLER_ROLE") == "guest":
        raise Fail("Only the owner can manage Anthropic keys.")


def find(data: Store, key_id: object) -> Key | None:
    return next((k for k in data["keys"] if k["id"] == key_id), None)


def mask(secret: str) -> str:
    return secret[:7] + "…" + secret[-4:] if len(secret) > MASK_MIN_LENGTH else "…"


def effort_levels(model: str) -> list[str]:
    """Effort (output_config.effort) support by model id. Opus 4.5: low/medium/high; Opus 4.6+,
    Sonnet 4.6+ and any later family: all, including max. Haiku and older models: none."""
    m = re.match(r"claude-(opus|sonnet|haiku)-(\d+)(?:-(\d{1,2}))?(?:-|$)", model or "")
    if not m or m.group(1) == "haiku":
        return []
    version = (int(m.group(2)), int(m.group(3) or 0))
    if version >= (4, 6):
        return list(EFFORTS)
    if m.group(1) == "opus" and version == (4, 5):
        return ["low", "medium", "high"]
    return []


def public(k: Key) -> Key:
    """A key as the GUI and other tricks see it: masked, never the secret."""
    return {
        "id": k["id"],
        "label": k["label"],
        "masked": mask(k["key"]),
        "models": [{**m, "effort": effort_levels(m["id"])} for m in k.get("models", [])],
        "last_test": k.get("last_test"),
        "assignments": k.get("assignments", {}),
        "efforts": k.get("efforts", {}),
        "created_at": k.get("created_at"),
    }


# Anthropic --------------------------------------------------------------------


def api(
    method: str, path: str, key: str, body: object = None, timeout: int = 120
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


def import_legacy_usage() -> None:
    """Versions up to 0.2 logged calls to usage.db: copy them in once, then set the file aside."""
    old = trick.data_dir / "usage.db"
    if not old.is_file():
        return
    legacy = sqlite3.connect(old)
    try:
        rows = legacy.execute(
            "SELECT ts, key_id, trick_id, model, input_tokens, output_tokens, ok FROM usage"
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []
        trick.log("usage.db has no usage table; nothing to import")
    finally:
        legacy.close()
    with trick.db() as conn:
        conn.executemany("INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    old.rename(old.with_name("usage.db.imported"))


def log_call(key_id: str, grant: str, model: str, reply: JSON, ok: bool) -> None:
    u = reply.get("usage") if isinstance(reply, dict) else None
    u = u if isinstance(u, dict) else {}
    with trick.db() as conn:
        conn.execute(
            "INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                int(time.time()),
                key_id,
                grant,
                model,
                u.get("input_tokens", 0),
                u.get("output_tokens", 0),
                1 if ok else 0,
            ),
        )
    (trick.data_dir / "data.db").chmod(0o600)


# Handlers ---------------------------------------------------------------------


# A cheap read-only query that touches the data: a smoke test after each install
# (`curl .../_api/queries/overview`). A convention, not a platform requirement (docs/testing.md §8).
@trick.handler("overview")
def overview() -> Result:
    import_legacy_usage()
    with trick.db() as conn:
        calls = conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0]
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
            "assignments": {},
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


@trick.handler("key_tested")
def key_tested() -> Result:
    """GET /v1/models with the key, and store the models it can call. The calls run without the
    lock; the result goes into the store as it is by then, so changes made meanwhile survive."""
    owner_only()
    key_id = field("key_id")
    k = find(load(), key_id)
    if not k:
        raise Fail("Unknown key")
    models: list[dict[str, str]] = []
    after: str | None = None
    while True:
        query = "/models?limit=1000" + (f"&after_id={after}" if after else "")
        status, reply = api("GET", query, k["key"], timeout=30)
        if status != HTTPStatus.OK:
            break
        models += [
            {"id": m["id"], "name": m.get("display_name", m["id"])} for m in reply.get("data", [])
        ]
        if not reply.get("has_more"):
            break
        after = reply.get("last_id")
    ok = status == HTTPStatus.OK
    message = "" if ok else error_message(status, reply)
    with store() as data:
        current = find(data, key_id)
        if current:  # None: deleted meanwhile, nothing to record
            last_test: dict[str, Any] = {"ok": ok, "at": int(time.time())}
            if ok:
                current["models"] = models
            else:
                last_test["error"] = message
            current["last_test"] = last_test
    if not ok:
        raise Fail(message)
    return {"models": models}


@trick.handler("assignment_set")
def assignment_set() -> Result:
    """Grant, change or revoke one trick's access to a key: models[] and a default effort."""
    owner_only()
    with store() as data:
        k = find(data, field("key_id"))
        grant = field("trick_id")
        if not k or not grant:
            raise Fail("key_id and trick_id required")
        models = field("models")
        if isinstance(models, str):
            models = [m for m in models.split(",") if m]
        assignments = k.setdefault("assignments", {})
        efforts = k.setdefault("efforts", {})
        if field("remove"):
            assignments.pop(grant, None)
            efforts.pop(grant, None)
        else:
            if models is not None:
                assignments[grant] = list(models)
            elif grant not in assignments:
                raise Fail("models required for a new grant")
            effort = field("effort")
            if effort is not None:
                if effort in ("", "default"):
                    efforts.pop(grant, None)
                elif effort in EFFORTS:
                    efforts[grant] = effort
                else:
                    raise Fail("effort must be one of " + ", ".join(EFFORTS))
    return {"assignments": assignments, "efforts": efforts}


def granted_key(data: Store, grant: str, model: str, key_id: JSON) -> Key:
    """The key a grant may use for `model`; the Playground may pick any key."""
    if grant == PLAYGROUND:
        owner_only()
        k = find(data, key_id)
        if not k:
            raise Fail("Pick a key")
        return k
    candidates = [
        c
        for c in data["keys"]
        if grant in c.get("assignments", {}) and (not key_id or c["id"] == key_id)
    ]
    if not candidates:
        raise Fail(f"Trick {grant} has no Anthropic key assigned")
    k = next((c for c in candidates if model in c["assignments"][grant]), None)
    if not k:
        raise Fail(f"Model {model} is not allowed for {grant}")
    return k


def chosen_effort(k: Key, grant: str) -> str | None:
    """The caller's effort, else the grant's default. None: let Anthropic decide."""
    effort = field("effort")
    if effort in (None, "", "default") and grant != PLAYGROUND:
        effort = k.get("efforts", {}).get(grant)
    if effort in (None, "", "default"):
        return None
    if effort not in EFFORTS:
        raise Fail("effort must be one of " + ", ".join(EFFORTS))
    return str(effort)


def request_body(model: str, msgs: JSON, applied: str | None) -> dict[str, JSON]:
    try:
        max_tokens = int(field("max_tokens") or 1024)
    except (TypeError, ValueError):
        raise Fail("max_tokens must be a whole number") from None
    body: dict[str, JSON] = {"model": model, "messages": msgs, "max_tokens": max_tokens}
    if applied:
        body["output_config"] = {"effort": applied}
    system = field("system")
    if system:
        body["system"] = system
    for extra in ("temperature", "stop_sequences"):
        value = field(extra)
        if value is not None:
            body[extra] = value
    return body


@trick.handler("messages")
def messages() -> Result:
    """Call POST /v1/messages for another trick, with the key the user granted it."""
    grant, model, use = field("trick_id"), field("model"), field("use")
    if use and grant != PLAYGROUND:
        grant = f"{grant}#{use}"  # grants are per use, not per trick
    msgs = field("messages")
    if isinstance(msgs, str):
        try:
            msgs = json.loads(msgs)
        except ValueError:
            msgs = [{"role": "user", "content": msgs}]
    if not grant or not model or not msgs:
        raise Fail("trick_id, model and messages are required")
    grant, model = str(grant), str(model)
    k = granted_key(load(), grant, model, field("key_id"))
    effort = chosen_effort(k, grant)
    applied = effort if effort in effort_levels(model) else None
    timeout = int(trick.env.get("CC_TIMEOUT") or 120)
    body = request_body(model, msgs, applied)
    status, reply = api("POST", "/messages", k["key"], body, timeout=timeout)
    ok = status == HTTPStatus.OK
    log_call(k["id"], grant, model, reply, ok)
    if not ok:
        raise Fail(error_message(status, reply))
    content = reply.get("content", [])
    answer = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    return {"text": answer, "effort": applied, "response": reply}


@trick.handler("list_keys")
def list_keys() -> Result:
    return {"keys": [public(k) for k in load()["keys"]]}


@trick.handler("list_tricks")
def list_tricks() -> Result:
    """Installed tricks, one grant per trick, or one per use it declares in `claude_uses`."""
    found: list[dict[str, Any]] = []
    roots = (trick.env.get("CC_TRICK_DIRS") or DEFAULT_TRICK_DIRS).split(":")
    manifests = sorted(p for root in roots if root for p in Path(root).glob("*/manifest.json"))
    for path in manifests:
        try:
            m = json.loads(path.read_text())
            if m.get("id") == TRICK_ID:
                continue
            name = m.get("name", m["id"])
            system = str(path).startswith("/opt/")
            uses = m.get("claude_uses") or []
            if not uses:
                found.append({"id": m["id"], "name": name, "system": system})
            found += [
                {"id": f"{m['id']}#{u['id']}", "name": f"{name}: {u['name']}", "system": system}
                for u in uses
            ]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            trick.log(f"list_tricks: skipped {path}")
    return {"tricks": found}


@trick.handler("usage")
def usage() -> Result:
    import_legacy_usage()
    with trick.db() as conn:
        rows = conn.execute(
            "SELECT trick_id, model, key_id, COUNT(*) AS calls, SUM(input_tokens) AS input,"
            " SUM(output_tokens) AS output, SUM(1 - ok) AS errors"
            " FROM usage GROUP BY trick_id, model, key_id ORDER BY MAX(ts) DESC"
        ).fetchall()
    labels = {k["id"]: k["label"] for k in load()["keys"]}
    return {
        "rows": [
            {
                "trick_id": r["trick_id"],
                "model": r["model"],
                "key": labels.get(r["key_id"], "(deleted)"),
                "calls": r["calls"],
                "input_tokens": r["input"] or 0,
                "output_tokens": r["output"] or 0,
                "errors": r["errors"] or 0,
            }
            for r in rows
        ]
    }


# pana:handlers (npm run trick:add inserts new handlers above this line)


if __name__ == "__main__":
    trick.run()
