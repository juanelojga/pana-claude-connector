"""A stand-in for the Anthropic API on 127.0.0.1, so tests never reach the network.
Point the handlers at it with CC_API_BASE=<server.base>."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

GOOD_KEY = "sk-ant-good-0000000000"
MODELS = [
    {"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"},
    {"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5"},
]


class FakeAnthropic:
    """Serves GET /v1/models in two pages, and POST /v1/messages (an echo; unknown models get
    404). `requests` keeps each messages body; `handler.delay` slows its replies, in seconds."""

    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            pages: ClassVar[int] = 0
            requests: ClassVar[list[dict[str, Any]]] = []
            delay: ClassVar[float] = 0

            def log_message(self, format: str, *args: object) -> None:
                pass

            def reply(self, status: int, body: object) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def authorized(self) -> bool:
                if self.headers.get("x-api-key") == GOOD_KEY:
                    return True
                error = {"type": "authentication_error", "message": "invalid x-api-key"}
                self.reply(401, {"type": "error", "error": error})
                return False

            def do_GET(self) -> None:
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
                time.sleep(Handler.delay)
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
        self.handler = Handler
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
