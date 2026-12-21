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
from fake_anthropic import GOOD_KEY, FakeAnthropic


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

    def test_legacy_usage_db_is_imported_once(self) -> None:
        legacy = sqlite3.connect(self.data / "usage.db")
        legacy.execute(
            "CREATE TABLE usage (ts INTEGER, key_id TEXT, trick_id TEXT, model TEXT,"
            " input_tokens INTEGER, output_tokens INTEGER, ok INTEGER)"
        )
        legacy.execute("INSERT INTO usage VALUES (1, 'k', 'com.x', 'm', 5, 7, 0)")
        legacy.commit()
        legacy.close()
        self.assertEqual(self.call("overview"), {"ok": True, "keys": 0, "calls": 1})
        (row,) = self.call("usage")["rows"]
        self.assertEqual((row["key"], row["errors"], row["output_tokens"]), ("(deleted)", 1, 7))
        self.assertFalse((self.data / "usage.db").exists())

    def test_crash_becomes_ok_false(self) -> None:
        with (
            mock.patch.object(trick, "db", side_effect=RuntimeError("disk full")),
            mock.patch("sys.stderr"),
        ):
            reply = self.call("usage")
        self.assertFalse(reply["ok"])


if __name__ == "__main__":
    unittest.main()
