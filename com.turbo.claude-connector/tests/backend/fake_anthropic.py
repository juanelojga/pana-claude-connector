"""A stand-in for the Anthropic API on 127.0.0.1, so tests never reach the network.
Point the handlers at it with CC_API_BASE=<server.base>."""

import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

GOOD_KEY = "sk-ant-good-0000000000"
ADMIN_KEY = "sk-ant-admin01-good-0000"
# Every hour of usage the fake reports, and every day of cost.
HOUR_USAGE = {
    "uncached_input_tokens": 100,
    "output_tokens": 50,
    "cache_read_input_tokens": 10,
    "cache_creation": {"ephemeral_5m_input_tokens": 4, "ephemeral_1h_input_tokens": 1},
}
DAY_CENTS = "150.000000"
MODELS = [
    {"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"},
    {"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5"},
]


def iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def report(query: dict[str, list[str]], step: timedelta, results: list[Any]) -> dict[str, Any]:
    """Buckets of `step` from starting_at (or the page cursor) that end by ending_at, `limit` per
    page, oldest first, the way the usage and cost reports page."""
    start = datetime.fromisoformat((query.get("page") or query["starting_at"])[0])
    end = datetime.fromisoformat(query["ending_at"][0])
    limit = int(query.get("limit", ["7"])[0])
    data: list[dict[str, Any]] = []
    while start + step <= end and len(data) < limit:
        data.append({"starting_at": iso(start), "ending_at": iso(start + step), "results": results})
        start += step
    more = start + step <= end
    return {"data": data, "has_more": more, "next_page": iso(start) if more else None}


class FakeAnthropic:
    """Serves GET /v1/models in two pages, POST /v1/messages (an echo; unknown models get 404),
    and the usage and cost reports for ADMIN_KEY. `requests` keeps each messages body."""

    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            pages: ClassVar[int] = 0
            requests: ClassVar[list[dict[str, Any]]] = []

            def log_message(self, format: str, *args: object) -> None:
                pass

            def reply(self, status: int, body: object) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def authorized(self, key: str = GOOD_KEY) -> bool:
                if self.headers.get("x-api-key") == key:
                    return True
                error = {"type": "authentication_error", "message": "invalid x-api-key"}
                self.reply(401, {"type": "error", "error": error})
                return False

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                if url.path.startswith("/organizations/"):
                    if not self.authorized(ADMIN_KEY):
                        return
                    query = parse_qs(url.query)
                    if url.path.endswith("/usage_report/messages"):
                        self.reply(200, report(query, timedelta(hours=1), [HOUR_USAGE]))
                    else:
                        cost = [{"amount": DAY_CENTS, "currency": "USD"}]
                        self.reply(200, report(query, timedelta(days=1), cost))
                    return
                if not self.authorized():
                    return
                # Two pages, to exercise after_id paging.
                if "after_id" in self.path:
                    self.reply(200, {"data": MODELS[1:], "has_more": False})
                else:
                    self.reply(200, {"data": MODELS[:1], "has_more": True, "last_id": "x"})

            def do_POST(self) -> None:
                if not self.authorized():
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
                if self.path != "/messages":
                    self.reply(404, {"type": "error", "error": {"type": "not_found_error"}})
                    return
                if body["model"] not in {m["id"] for m in MODELS}:
                    error = {"type": "not_found_error", "message": f"model: {body['model']}"}
                    self.reply(404, {"type": "error", "error": error})
                    return
                Handler.requests.append(body)
                last = body["messages"][-1]["content"]
                self.reply(
                    200,
                    {
                        "model": body["model"],
                        "content": [{"type": "text", "text": f"Echo: {last}"}],
                        "stop_reason": "end_turn",
                        "usage": {"input_tokens": 12, "output_tokens": 7},
                    },
                )

        self.requests = Handler.requests
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
