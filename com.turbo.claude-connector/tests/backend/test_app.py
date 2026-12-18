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

from app import effort_levels, trick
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
        self.assertEqual(k["models"][0]["effort"], ["low", "medium", "high", "max"])
        self.assertEqual(k["models"][1]["effort"], [])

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

    # Grants -------------------------------------------------------------------

    def test_grant_models_and_effort_then_revoke(self) -> None:
        key_id = self.tested_key()
        reply = self.call(
            "assignment_set", key_id=key_id, trick_id="com.x", models=["claude-opus-4-6"]
        )
        self.assertEqual(reply["assignments"], {"com.x": ["claude-opus-4-6"]})
        reply = self.call("assignment_set", key_id=key_id, trick_id="com.x", effort="high")
        self.assertEqual(reply["efforts"], {"com.x": "high"})
        reply = self.call("assignment_set", key_id=key_id, trick_id="com.x", effort="default")
        self.assertEqual(reply["efforts"], {})
        reply = self.call("assignment_set", key_id=key_id, trick_id="com.x", remove=True)
        self.assertEqual(reply["assignments"], {})

    def test_grant_errors(self) -> None:
        key_id = self.tested_key()
        self.assertEqual(
            self.call("assignment_set", key_id=key_id, trick_id="com.x")["error"],
            "models required for a new grant",
        )
        self.assertEqual(
            self.call("assignment_set", key_id="nope", trick_id="com.x")["error"],
            "key_id and trick_id required",
        )
        reply = self.call("assignment_set", key_id=key_id, trick_id="com.x", models=[], effort="x")
        self.assertEqual(reply["error"], "effort must be one of low, medium, high, max")

    def test_a_test_keeps_a_grant_made_while_it_ran(self) -> None:
        key_id = self.tested_key()

        def models_reply(*_args: object, **_kwargs: object) -> tuple[int, dict[str, Any]]:
            self.call("assignment_set", key_id=key_id, trick_id="com.x", models=["m"])
            return 200, {"data": [{"id": "m", "display_name": "M"}], "has_more": False}

        with mock.patch("app.api", side_effect=models_reply):
            self.assertTrue(self.call("key_tested", key_id=key_id)["ok"])
        (k,) = self.call("list_keys")["keys"]
        self.assertEqual(k["assignments"], {"com.x": ["m"]})
        self.assertEqual([m["id"] for m in k["models"]], ["m"])

    def test_guests_cannot_manage_or_spend_keys(self) -> None:
        key_id = self.tested_key()
        self.env["TRICK_CALLER_ROLE"] = "guest"
        refused = {"ok": False, "error": "Only the owner can manage Anthropic keys."}
        self.assertEqual(self.call("key_added", label="x", key=GOOD_KEY), refused)
        self.assertEqual(self.call("key_deleted", key_id=key_id), refused)
        self.assertEqual(self.call("key_tested", key_id=key_id), refused)
        self.assertEqual(
            self.call("assignment_set", key_id=key_id, trick_id="com.x", models=["m"]), refused
        )
        reply = self.call(
            "messages",
            trick_id="playground",
            key_id=key_id,
            model="claude-haiku-4-5",
            messages="hi",
        )
        self.assertEqual(reply, refused)
        self.assertEqual(len(self.call("list_keys")["keys"]), 1)

    # Messages -----------------------------------------------------------------

    def test_granted_trick_calls_claude_with_its_default_effort(self) -> None:
        key_id = self.tested_key()
        self.call(
            "assignment_set",
            key_id=key_id,
            trick_id="com.x",
            models=["claude-opus-4-6"],
            effort="low",
        )
        reply = self.call(
            "messages",
            trick_id="com.x",
            model="claude-opus-4-6",
            messages=[{"role": "user", "content": "hi"}],
            system="Be brief.",
        )
        self.assertTrue(reply["ok"], reply)
        self.assertEqual((reply["text"], reply["effort"]), ("Hello!", "low"))
        sent = self.fake.requests[-1]
        self.assertEqual(sent["output_config"], {"effort": "low"})
        self.assertEqual((sent["system"], sent["max_tokens"]), ("Be brief.", 1024))

    def test_effort_is_dropped_for_models_without_it(self) -> None:
        key_id = self.tested_key()
        self.call("assignment_set", key_id=key_id, trick_id="com.x", models=["claude-haiku-4-5"])
        reply = self.call(
            "messages", trick_id="com.x", model="claude-haiku-4-5", messages="hi", effort="max"
        )
        self.assertIsNone(reply["effort"])
        self.assertNotIn("output_config", self.fake.requests[-1])
        self.assertEqual(self.fake.requests[-1]["messages"], [{"role": "user", "content": "hi"}])

    def test_refusals(self) -> None:
        key_id = self.tested_key()
        msgs = [{"role": "user", "content": "hi"}]
        reply = self.call("messages", trick_id="com.x", model="claude-opus-4-6", messages=msgs)
        self.assertEqual(reply["error"], "Trick com.x has no Anthropic key assigned")
        self.call("assignment_set", key_id=key_id, trick_id="com.x", models=["claude-haiku-4-5"])
        reply = self.call("messages", trick_id="com.x", model="claude-opus-4-6", messages=msgs)
        self.assertEqual(reply["error"], "Model claude-opus-4-6 is not allowed for com.x")
        reply = self.call("messages", trick_id="com.x", model="claude-opus-4-6")
        self.assertEqual(reply["error"], "trick_id, model and messages are required")
        self.assertEqual(self.fake.requests, [])

    def test_grants_are_per_use(self) -> None:
        key_id = self.tested_key()
        self.call(
            "assignment_set", key_id=key_id, trick_id="com.x#summary", models=["claude-opus-4-6"]
        )
        reply = self.call(
            "messages", trick_id="com.x", use="summary", model="claude-opus-4-6", messages="hi"
        )
        self.assertTrue(reply["ok"], reply)

    def test_playground_uses_any_key_and_usage_is_logged(self) -> None:
        key_id = self.tested_key()
        reply = self.call(
            "messages",
            trick_id="playground",
            key_id=key_id,
            model="claude-haiku-4-5",
            messages="hi",
        )
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(
            self.call("usage")["rows"],
            [
                {
                    "trick_id": "playground",
                    "model": "claude-haiku-4-5",
                    "key": "Personal",
                    "calls": 1,
                    "input_tokens": 12,
                    "output_tokens": 3,
                    "errors": 0,
                }
            ],
        )

    def test_large_fields_come_from_the_payload_file(self) -> None:
        key_id = self.tested_key()
        payload = self.data / "payload.json"
        payload.write_text(json.dumps({"messages": [{"role": "user", "content": "x" * 200_000}]}))
        self.env["CC_PAYLOAD_FILE"] = str(payload)
        reply = self.call("messages", trick_id="playground", key_id=key_id, model="claude-opus-4-6")
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(len(self.fake.requests[-1]["messages"][0]["content"]), 200_000)

    # Tricks and usage ---------------------------------------------------------

    def test_list_tricks_reads_manifests_and_uses(self) -> None:
        root = self.data / "tricks"
        for folder, manifest in {
            "com.a": {"id": "com.a", "name": "A"},
            "com.b": {"id": "com.b", "name": "B", "claude_uses": [{"id": "s", "name": "Summary"}]},
            "com.turbo.claude-connector": {"id": "com.turbo.claude-connector"},
            "broken": "not json",
        }.items():
            (root / folder).mkdir(parents=True)
            (root / folder / "manifest.json").write_text(json.dumps(manifest))
        self.env["CC_TRICK_DIRS"] = str(root)
        with mock.patch("sys.stderr"):
            reply = self.call("list_tricks")
        self.assertEqual(
            reply["tricks"],
            [
                {"id": "com.a", "name": "A", "system": False},
                {"id": "com.b#s", "name": "B: Summary", "system": False},
            ],
        )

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

    def test_effort_levels(self) -> None:
        self.assertEqual(effort_levels("claude-opus-4-5-20251101"), ["low", "medium", "high"])
        self.assertEqual(effort_levels("claude-sonnet-4-5"), [])
        self.assertEqual(effort_levels("claude-sonnet-4-6"), ["low", "medium", "high", "max"])
        self.assertEqual(effort_levels("claude-opus-5"), ["low", "medium", "high", "max"])
        self.assertEqual(effort_levels("claude-haiku-5"), [])

    def test_crash_becomes_ok_false(self) -> None:
        with (
            mock.patch.object(trick, "db", side_effect=RuntimeError("disk full")),
            mock.patch("sys.stderr"),
        ):
            reply = self.call("usage")
        self.assertFalse(reply["ok"])


if __name__ == "__main__":
    unittest.main()
