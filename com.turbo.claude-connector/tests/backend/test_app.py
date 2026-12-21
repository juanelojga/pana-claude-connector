"""Unit tests: each handler in-process with trick.call(), against a temp data folder and a fake
Anthropic API. Run with backend/ on the path: bash tests/run.sh."""

import json
import stat
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from app import trick
from fake_anthropic import ADMIN_KEY, GOOD_KEY, FakeAnthropic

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
