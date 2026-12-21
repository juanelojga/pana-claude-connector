"""Unit tests: each handler in-process with trick.call(), against a temp data folder and a fake
Anthropic API. Run with backend/ on the path: bash tests/run.sh."""

import json
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from app import trick
from fake_anthropic import ADMIN_KEY, GOOD_KEY, FakeAnthropic
from pana_trick import Fail

NOW = 1_797_867_000  # 2026-12-21 15:30 UTC


class ConnectorTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.fake = FakeAnthropic()
        self.addCleanup(self.fake.close)
        self.env = {"CC_API_BASE": self.fake.base}

    def call(self, name: str, **payload: object) -> dict[str, Any]:
        return trick.call(name, app_support=self.data, payload=payload, env=self.env)

    def add_key(self, key: str = GOOD_KEY, label: str = "Personal") -> str:
        reply = self.call("key_added", label=label, key=key)
        self.assertTrue(reply["ok"], reply)
        key_id: str = reply["key"]["id"]
        return key_id

    def tested_key(self) -> str:
        key_id = self.add_key()
        self.assertTrue(self.call("key_tested", key_id=key_id)["ok"])
        return key_id

    # Keys ---------------------------------------------------------------------

    def test_added_key_is_masked_and_stored_private(self) -> None:
        reply = self.call("key_added", label=" Work ", key=f" {GOOD_KEY} ")
        self.assertEqual(reply["key"]["label"], "Work")
        self.assertEqual(reply["key"]["masked"], "sk-ant-…0000")
        self.assertNotIn(GOOD_KEY, json.dumps(self.call("list_keys")))
        keys = self.data / "keys.json"
        self.assertEqual(json.loads(keys.read_text())["keys"][0]["key"], GOOD_KEY)
        self.assertEqual(stat.S_IMODE(keys.stat().st_mode), 0o600)

    def test_key_is_required_and_label_defaults(self) -> None:
        self.assertEqual(
            self.call("key_added", label="x", key="  "), {"ok": False, "error": "Key is required"}
        )
        self.assertEqual(self.call("key_added", label="", key=GOOD_KEY)["key"]["label"], "Key 1")

    def test_delete(self) -> None:
        key_id = self.add_key()
        self.assertEqual(self.call("key_deleted", key_id=key_id), {"ok": True})
        self.assertEqual(self.call("list_keys")["keys"], [])

    def test_test_loads_every_page_of_models(self) -> None:
        key_id = self.add_key()
        reply = self.call("key_tested", key_id=key_id)
        self.assertEqual(
            [m["id"] for m in reply["models"]], ["claude-opus-4-6", "claude-haiku-4-5"]
        )
        (k,) = self.call("list_keys")["keys"]
        self.assertTrue(k["last_test"]["ok"])

    def test_rejected_key_records_the_failure(self) -> None:
        key_id = self.add_key(key="sk-ant-bad-0000000000")
        reply = self.call("key_tested", key_id=key_id)
        self.assertEqual(
            reply, {"ok": False, "error": "Anthropic rejected this key (invalid x-api-key)."}
        )
        self.assertFalse(self.call("list_keys")["keys"][0]["last_test"]["ok"])

    def test_unknown_key(self) -> None:
        self.assertEqual(
            self.call("key_tested", key_id="nope"), {"ok": False, "error": "Unknown key"}
        )

    def test_a_test_keeps_a_key_added_while_it_ran(self) -> None:
        key_id = self.tested_key()

        def models_reply(*_args: object, **_kwargs: object) -> tuple[int, dict[str, Any]]:
            self.add_key(label="Work")
            return 200, {"data": [{"id": "m", "display_name": "M"}], "has_more": False}

        with mock.patch("app.api", side_effect=models_reply):
            self.assertTrue(self.call("key_tested", key_id=key_id)["ok"])
        first, second = self.call("list_keys")["keys"]
        self.assertEqual([m["id"] for m in first["models"]], ["m"])
        self.assertEqual(second["label"], "Work")

    def test_guests_cannot_manage_keys(self) -> None:
        key_id = self.tested_key()
        self.env["TRICK_CALLER_ROLE"] = "guest"
        refused = {"ok": False, "error": "Only the owner can manage Anthropic keys."}
        self.assertEqual(self.call("key_added", label="x", key=GOOD_KEY), refused)
        self.assertEqual(self.call("key_deleted", key_id=key_id), refused)
        self.assertEqual(self.call("key_tested", key_id=key_id), refused)
        self.assertEqual(len(self.call("list_keys")["keys"]), 1)

    # Usage --------------------------------------------------------------------

    def at_now(self) -> "mock._patch[Any]":
        """Freeze the clock at NOW, 2026-12-21 15:30 UTC."""
        return mock.patch("app.time.time", return_value=NOW)

    def add_admin(self) -> None:
        reply = self.call("admin_key_saved", key=f" {ADMIN_KEY} ")
        self.assertEqual(reply, {"ok": True, "admin_key": {"masked": "sk-ant-…0000"}})

    def stats(self, tz_offset: str = "0") -> dict[str, Any]:
        with self.at_now():
            return trick.call(
                "usage_stats", app_support=self.data, params={"tz_offset": tz_offset}, env=self.env
            )

    def test_admin_key_is_checked_masked_and_stored_private(self) -> None:
        self.add_admin()
        self.assertNotIn(ADMIN_KEY, json.dumps(self.stats()))
        keys = self.data / "keys.json"
        self.assertEqual(json.loads(keys.read_text())["admin"]["key"], ADMIN_KEY)
        self.assertEqual(stat.S_IMODE(keys.stat().st_mode), 0o600)
        self.assertEqual(self.stats()["admin_key"], {"masked": "sk-ant-…0000"})

    def test_admin_key_must_read_usage(self) -> None:
        self.assertEqual(
            self.call("admin_key_saved", key=GOOD_KEY),
            {"ok": False, "error": "Anthropic rejected this admin key."},
        )
        self.assertEqual(
            self.call("admin_key_saved", key=" "), {"ok": False, "error": "Admin key is required"}
        )
        self.assertIsNone(self.stats()["admin_key"])

    def test_sync_needs_an_admin_key(self) -> None:
        self.assertEqual(
            self.call("usage_synced"),
            {"ok": False, "error": "Add an Admin API key on the Usage tab first."},
        )

    def test_first_sync_reads_31_days_of_hours_and_two_months_of_cost(self) -> None:
        self.add_admin()
        with self.at_now():
            reply = self.call("usage_synced")
        self.assertEqual(reply, {"ok": True, "hours": 31 * 24, "days": 50, "complete": True})
        stats = self.stats()
        self.assertEqual(stats["last_sync"], {"ok": True, "at": NOW})
        self.assertEqual(stats["usage_through"], NOW - 30 * 60)  # 15:00, the last whole hour

    def test_stats_for_the_local_day(self) -> None:
        self.add_admin()
        with self.at_now():
            self.call("usage_synced")
        utc = self.stats()
        hour = {"input": 100, "output": 50, "cache_read": 10, "cache_write": 5, "total": 165}
        self.assertEqual(
            utc["today"], {"date": "2026-12-21", **{k: v * 15 for k, v in hour.items()}}
        )
        self.assertEqual(utc["yesterday"]["total"], 165 * 24)
        self.assertEqual(utc["last_7_days"]["input"], 100 * (6 * 24 + 15))
        self.assertEqual(len(utc["days"]), 30)
        self.assertEqual(utc["days"][0]["date"], "2026-11-22")
        self.assertEqual(
            utc["cost"],
            {"currency": "USD", "month_to_date": 30.0, "last_month": 45.0, "through": "2026-12-20"},
        )
        # UTC-5: it is 10:30 on the 21st, so today started at 05:00 UTC.
        self.assertEqual(self.stats("-300")["today"]["input"], 100 * 10)

    def test_stats_refuse_a_bad_offset(self) -> None:
        self.assertFalse(self.stats("abc")["ok"])
        self.assertEqual(
            self.stats("900")["error"],
            "tz_offset must be minutes east of UTC, between -840 and 840.",
        )

    def test_empty_stats(self) -> None:
        stats = self.stats()
        self.assertIsNone(stats["last_sync"])
        self.assertIsNone(stats["usage_through"])
        self.assertEqual(stats["last_30_days"]["total"], 0)
        self.assertEqual(stats["cost"]["month_to_date"], 0)

    def test_a_sync_out_of_time_resumes_from_what_it_kept(self) -> None:
        self.add_admin()
        # Time for three report pages: both cost pages and one page of hours.
        clock = iter([0.0, 0.0, 1.0, 2.0, 99.0])
        with self.at_now(), mock.patch("app.time.monotonic", lambda: next(clock, 99.0)):
            reply = self.call("usage_synced")
        self.assertEqual((reply["hours"], reply["days"], reply["complete"]), (168, 50, False))
        with self.at_now():
            reply = self.call("usage_synced")
        # From 48 hours before the newest stored hour, up to now.
        self.assertEqual((reply["hours"], reply["complete"]), (31 * 24 - 168 + 48 + 1, True))

    def test_failed_sync_is_recorded(self) -> None:
        self.add_admin()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["admin"]["key"] = "sk-ant-admin01-revoked"
        keys.write_text(json.dumps(data))
        refused = {"ok": False, "error": "Anthropic rejected this admin key."}
        with self.at_now():
            self.assertEqual(self.call("usage_synced"), refused)
        self.assertEqual(
            self.stats()["last_sync"], {"ok": False, "at": NOW, "error": refused["error"]}
        )

    def test_a_different_admin_key_starts_afresh(self) -> None:
        self.add_admin()
        with self.at_now():
            self.call("usage_synced")
        self.add_admin()  # the same key again keeps the usage
        self.assertGreater(self.stats()["last_30_days"]["total"], 0)
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["admin"]["key"] = "sk-ant-admin01-other-org"
        keys.write_text(json.dumps(data))
        self.add_admin()
        self.assertEqual(self.stats()["last_30_days"]["total"], 0)

    def test_deleting_the_admin_key_forgets_its_usage(self) -> None:
        self.add_admin()
        with self.at_now():
            self.call("usage_synced")
        self.assertEqual(self.call("admin_key_deleted"), {"ok": True})
        stats = self.stats()
        self.assertIsNone(stats["admin_key"])
        self.assertEqual((stats["last_30_days"]["total"], stats["cost"]["last_month"]), (0, 0))

    def test_guests_cannot_manage_or_sync_usage(self) -> None:
        self.add_admin()
        self.env["TRICK_CALLER_ROLE"] = "guest"
        refused = {"ok": False, "error": "Only the owner can manage Anthropic keys."}
        self.assertEqual(self.call("admin_key_saved", key=ADMIN_KEY), refused)
        self.assertEqual(self.call("admin_key_deleted"), refused)
        self.assertEqual(self.call("usage_synced"), refused)
        self.assertTrue(self.stats()["ok"])

    # Models and messages ------------------------------------------------------

    def ask(self, **payload: object) -> dict[str, Any]:
        return self.call(
            "messages", **{"trick_id": "com.you.app", "model": "claude-haiku-4-5", **payload}
        )

    def test_models_come_from_every_tested_key(self) -> None:
        self.assertEqual(self.call("list_models"), {"ok": True, "models": [], "fetched_at": None})
        first = self.tested_key()
        second = self.tested_key()
        self.add_key(label="Untested")
        reply = self.call("list_models")
        self.assertEqual(
            reply["models"],
            [
                {"id": "claude-opus-4-6", "name": "Claude Opus 4.6", "key_ids": [first, second]},
                {"id": "claude-haiku-4-5", "name": "Claude Haiku 4.5", "key_ids": [first, second]},
            ],
        )
        self.assertIsInstance(reply["fetched_at"], int)

    def test_list_models_never_calls_anthropic(self) -> None:
        self.tested_key()
        with mock.patch("app.api", side_effect=AssertionError("no network")):
            self.assertTrue(self.call("list_models")["ok"])

    def test_messages_replies_with_text_and_usage(self) -> None:
        self.tested_key()
        reply = self.ask(messages=[{"role": "user", "content": "hi"}], system="Be brief")
        self.assertEqual(
            reply,
            {
                "ok": True,
                "text": "Echo: hi",
                "model": "claude-haiku-4-5",
                "stop_reason": "end_turn",
                "usage": {"input": 12, "output": 7},
            },
        )
        (sent,) = self.fake.requests
        self.assertEqual(sent["max_tokens"], 1024)
        self.assertEqual(sent["system"], "Be brief")

    def test_a_plain_string_is_one_user_message(self) -> None:
        self.tested_key()
        self.assertEqual(self.ask(messages="hello", max_tokens=50)["text"], "Echo: hello")
        (sent,) = self.fake.requests
        self.assertEqual(sent["messages"], [{"role": "user", "content": "hello"}])
        self.assertEqual(sent["max_tokens"], 50)
        self.assertNotIn("system", sent)

    def test_messages_checks_its_input(self) -> None:
        self.assertEqual(
            self.ask(messages="hi"),
            {"ok": False, "error": "Add an Anthropic key in Claude Connector first."},
        )
        self.tested_key()
        cases: dict[str, dict[str, object]] = {
            "trick_id is required": {"trick_id": " ", "messages": "hi"},
            "model is required": {"model": "", "messages": "hi"},
            "messages is required": {},
            "messages must be a list of messages or a string": {"messages": 3},
            "max_tokens must be a positive integer": {"messages": "hi", "max_tokens": 0},
            "Unknown key": {"messages": "hi", "key_id": "nope"},
            "system must be a string": {"messages": "hi", "system": ["x"]},
        }
        for error, payload in cases.items():
            with self.subTest(error):
                self.assertEqual(self.ask(**payload), {"ok": False, "error": error})
        self.assertEqual(self.fake.requests, [])

    def test_messages_picks_a_key_that_lists_the_model(self) -> None:
        bad = self.add_key(key="sk-ant-bad-0000000000", label="Untested")
        good = self.tested_key()
        self.assertTrue(self.ask(messages="hi")["ok"])
        self.assertEqual(self.ask(messages="hi", key_id=bad)["error"][:9], "Anthropic")
        # A model no key lists (a newer one, say) still goes to the first key.
        self.assertFalse(self.ask(messages="hi", model="claude-next")["ok"])
        rows = self.calls()
        self.assertEqual([r["key_id"] for r in rows], [good, bad, bad])

    def test_any_model_id_is_passed_through(self) -> None:
        key_id = self.tested_key()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["keys"][0]["models"] = []  # the list predates the model
        keys.write_text(json.dumps(data))
        self.assertTrue(self.ask(messages="hi", key_id=key_id)["ok"])

    def test_an_unknown_model_refreshes_the_list(self) -> None:
        key_id = self.tested_key()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["keys"][0]["models"].append({"id": "claude-gone", "name": "Retired"})
        keys.write_text(json.dumps(data))
        reply = self.ask(messages="hi", model="claude-gone")
        self.assertEqual(reply, {"ok": False, "error": "model: claude-gone (HTTP 404)"})
        ids = [m["id"] for m in self.call("list_models")["models"]]
        self.assertNotIn("claude-gone", ids)
        self.assertEqual(self.call("list_keys")["keys"][0]["id"], key_id)

    def test_a_list_older_than_a_week_is_refreshed_first(self) -> None:
        self.tested_key()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["keys"][0]["last_test"]["at"] = NOW - 8 * 86400
        keys.write_text(json.dumps(data))
        with self.at_now():
            self.assertTrue(self.ask(messages="hi")["ok"])
        self.assertEqual(self.call("list_models")["fetched_at"], NOW)
        with self.at_now(), mock.patch("app.refresh_models") as refresh:
            self.ask(messages="hi")
        refresh.assert_not_called()

    def test_a_failed_refresh_keeps_the_last_good_list_time(self) -> None:
        with mock.patch("app.time.time", return_value=NOW - 3600):
            good = self.tested_key()
            revoked = self.tested_key()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["keys"][1]["key"] = "sk-ant-revoked-000000"
        keys.write_text(json.dumps(data))
        with self.at_now():
            self.assertFalse(self.call("key_tested", key_id=revoked)["ok"])
        reply = self.call("list_models")
        self.assertEqual(reply["models"][0]["key_ids"], [good])  # the revoked key drops out
        self.assertEqual(reply["fetched_at"], NOW - 3600)

    def test_a_stale_list_and_an_unknown_model_refresh_once(self) -> None:
        self.tested_key()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        data["keys"][0]["last_test"]["at"] = NOW - 8 * 86400
        keys.write_text(json.dumps(data))
        with self.at_now(), mock.patch("app.refresh_models", return_value=None) as refresh:
            self.assertFalse(self.ask(messages="hi", model="claude-gone")["ok"])
        self.assertEqual(refresh.call_count, 1)

    def test_a_key_deleted_during_the_call_keeps_the_real_error(self) -> None:
        self.tested_key()
        with mock.patch("app.refresh_models", side_effect=Fail("Unknown key")):
            reply = self.ask(messages="hi", model="claude-gone")
        self.assertEqual(reply, {"ok": False, "error": "model: claude-gone (HTTP 404)"})

    def test_the_claude_call_gets_only_the_time_left(self) -> None:
        self.tested_key()
        clock = iter([0.0, 20.0])  # 20 s gone (a slow refresh, say) before the call
        seen: list[float] = []

        def fake_api(*_args: object, timeout: float = 0, **_kw: object) -> tuple[int, Any]:
            seen.append(timeout)
            return 200, {"content": [], "usage": {}}

        with (
            mock.patch("app.time.monotonic", lambda: next(clock, 20.0)),
            mock.patch("app.api", side_effect=fake_api),
        ):
            self.assertTrue(self.ask(messages="hi")["ok"])
        self.assertEqual(seen, [4.0])

    def test_calls_are_logged_per_trick_and_kept_90_days(self) -> None:
        self.tested_key()
        with mock.patch("app.time.time", return_value=NOW - 91 * 86400):
            self.ask(messages="old")
        with self.at_now():
            self.ask(messages="hi")
            self.ask(messages="hi", trick_id="com.other.trick", model="claude-gone")
        rows = self.calls()
        self.assertEqual(
            [(r["trick_id"], r["model"], r["input"], r["output"], r["ok"]) for r in rows],
            [
                ("com.you.app", "claude-haiku-4-5", 12, 7, 1),
                ("com.other.trick", "claude-gone", 0, 0, 0),
            ],
        )
        self.assertEqual(
            self.stats()["calls"],
            [
                {"trick_id": "com.other.trick", "calls": 1, "input": 0, "output": 0, "errors": 1},
                {"trick_id": "com.you.app", "calls": 1, "input": 12, "output": 7, "errors": 0},
            ],
        )

    def test_guests_cannot_call_claude(self) -> None:
        self.tested_key()
        self.env["TRICK_CALLER_ROLE"] = "guest"
        self.assertEqual(
            self.ask(messages="hi"),
            {"ok": False, "error": "Guests can't call Claude with the owner's keys."},
        )
        self.assertTrue(self.call("list_models")["ok"])

    def calls(self) -> list[sqlite3.Row]:
        conn = sqlite3.connect(self.data / "data.db")
        conn.row_factory = sqlite3.Row
        try:
            return list(conn.execute("SELECT * FROM calls ORDER BY ts, rowid"))
        finally:
            conn.close()

    def test_overview(self) -> None:
        self.add_admin()
        self.assertEqual(
            self.call("overview"), {"ok": True, "keys": 0, "admin_key": True, "usage_hours": 0}
        )

    def test_crash_becomes_ok_false(self) -> None:
        with (
            mock.patch.object(trick, "db", side_effect=RuntimeError("disk full")),
            mock.patch("sys.stderr"),
        ):
            reply = self.call("overview")
        self.assertFalse(reply["ok"])


if __name__ == "__main__":
    unittest.main()
