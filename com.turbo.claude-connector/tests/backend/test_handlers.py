"""Integration tests: install.sh, then the handlers the way Pana runs them
(bash scripts/run.sh, TRICK_* variables, 30 s, one JSON document on stdout),
plus the manifest checks the validator and the installer make."""

import json
import os
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from fake_anthropic import GOOD_KEY, FakeAnthropic

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "scripts" / "run.sh"
MANIFEST = json.loads((ROOT / "manifest.json").read_text())
TYPES = {"string", "integer", "number", "boolean"}


class Handlers(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"  # install.sh creates it
        self.fake = fake = FakeAnthropic()
        self.addCleanup(fake.close)
        self.env = {**os.environ, "TRICK_APP_SUPPORT": str(self.data), "CC_API_BASE": fake.base}
        for _ in range(2):  # install.sh must be safe to run again
            subprocess.run(["bash", ROOT / "install.sh"], env=self.env, check=True, timeout=30)

    def run_handler(self, kind: str, name: str, /, **values: object) -> dict[str, Any]:
        env = {**self.env, f"TRICK_{kind}": name}
        for key, value in values.items():
            if kind == "EVENT":
                env[f"TRICK_PAYLOAD_{key.upper()}"] = json.dumps(value)
            else:
                env[f"TRICK_PARAM_{key.upper()}"] = str(value)
        out = subprocess.run(
            ["bash", RUN],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        reply: dict[str, Any] = json.loads(out.stdout)  # the server's "invalid JSON" check
        return reply

    def test_overview_counts(self) -> None:
        self.assertEqual(
            self.run_handler("QUERY", "overview"),
            {"ok": True, "keys": 0, "calls": 0},
        )
        self.run_handler("EVENT", "key_added", label="Personal", key=GOOD_KEY)
        self.assertEqual(self.run_handler("QUERY", "overview")["keys"], 1)

    def test_install_keeps_the_data_private(self) -> None:
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.data / "data.db").stat().st_mode), 0o600)

    def test_uninstall_removes_the_data(self) -> None:
        self.run_handler("EVENT", "key_added", label="Personal", key=GOOD_KEY)
        self.assertTrue(self.data.is_dir())
        subprocess.run(["bash", ROOT / "uninstall.sh"], env=self.env, check=True, timeout=30)
        self.assertFalse(self.data.exists())

    def add_key(self) -> str:
        reply = self.run_handler("EVENT", "key_added", label="Personal", key=GOOD_KEY)
        self.assertTrue(reply["ok"], reply)
        key_id: str = reply["key"]["id"]
        return key_id

    def test_key_added_replies(self) -> None:
        reply = self.run_handler("EVENT", "key_added", label="Personal", key=GOOD_KEY)
        self.assertEqual(reply["key"]["masked"], "sk-ant-…0000")
        self.assertNotIn(GOOD_KEY, json.dumps(reply))

    def test_key_deleted_replies(self) -> None:
        key_id = self.add_key()
        self.assertEqual(self.run_handler("EVENT", "key_deleted", key_id=key_id), {"ok": True})
        self.assertEqual(self.run_handler("QUERY", "list_keys"), {"ok": True, "keys": []})

    def test_key_tested_replies(self) -> None:
        key_id = self.add_key()
        reply = self.run_handler("EVENT", "key_tested", key_id=key_id)
        self.assertEqual(len(reply["models"]), 2)
        missing = self.run_handler("EVENT", "key_tested", key_id="nope")
        self.assertEqual(missing, {"ok": False, "error": "Unknown key"})

    def test_list_keys_replies(self) -> None:
        self.add_key()
        (key,) = self.run_handler("QUERY", "list_keys")["keys"]
        self.assertEqual(key["label"], "Personal")
        self.assertNotIn(GOOD_KEY, json.dumps(key))

    def test_reinstalling_erases_the_old_admin_key(self) -> None:
        self.add_key()
        keys = self.data / "keys.json"
        data = json.loads(keys.read_text())
        keys.write_text(json.dumps({**data, "admin": {"key": "sk-ant-admin01-old"}}))
        subprocess.run(["bash", ROOT / "install.sh"], env=self.env, check=True, timeout=30)
        self.assertEqual(json.loads(keys.read_text()), data)
        self.assertEqual(stat.S_IMODE(keys.stat().st_mode), 0o600)

    def test_usage_stats_replies(self) -> None:
        reply = self.run_handler("QUERY", "usage_stats", tz_offset="-300")
        self.assertEqual((reply["cost"]["month_to_date"], reply["calls"]), (0, []))
        bad = self.run_handler("QUERY", "usage_stats", tz_offset="abc")
        self.assertFalse(bad["ok"])

    def test_messages_replies(self) -> None:
        key_id = self.add_key()
        self.run_handler("EVENT", "key_tested", key_id=key_id)
        messages = [{"role": "user", "content": 'say "hi"\nñ'}]
        reply = self.run_handler(
            "EVENT", "messages", trick_id="com.you.app", model="claude-haiku-4-5", messages=messages
        )
        self.assertEqual(reply["text"], 'Echo: say "hi"\nñ')
        self.assertEqual(reply["usage"], {"input": 12, "output": 7})
        stats = self.run_handler("QUERY", "usage_stats", tz_offset="0")
        self.assertEqual(stats["calls"][0]["trick_id"], "com.you.app")

    def test_list_models_replies(self) -> None:
        key_id = self.add_key()
        self.run_handler("EVENT", "key_tested", key_id=key_id)
        reply = self.run_handler("QUERY", "list_models")
        self.assertEqual(
            [(m["id"], m["key_ids"]) for m in reply["models"]],
            [("claude-opus-4-6", [key_id]), ("claude-haiku-4-5", [key_id])],
        )

    def wait_for(self, job_id: str) -> dict[str, Any]:
        for _ in range(100):
            reply = self.run_handler("QUERY", "message_result", job_id=job_id)
            if reply.get("status") != "running":
                return reply
            time.sleep(0.1)
        raise AssertionError("the job never ended")

    def test_message_started_replies(self) -> None:
        self.add_key()
        self.fake.handler.delay = 1.5
        began = time.monotonic()
        reply = self.run_handler(
            "EVENT",
            "message_started",
            trick_id="com.you.app",
            model="claude-haiku-4-5",
            messages="a" * 100_000,
            messages_2="ñ" * 15_000,  # each field stays under Linux's 128 KB per variable
            system="Be ",
            system_2="brief",
            effort="high",
        )
        self.assertEqual(set(reply), {"ok", "job_id"}, reply)
        self.assertLess(time.monotonic() - began, 1.5)  # it didn't wait for Claude
        self.assertEqual(
            self.run_handler("QUERY", "message_result", job_id=reply["job_id"]),
            {"ok": True, "status": "running"},
        )
        done = self.wait_for(reply["job_id"])
        self.assertEqual((done["status"], done["stop_reason"]), ("done", "end_turn"))
        self.assertEqual(done["text"], "Echo: " + "a" * 100_000 + "ñ" * 15_000)
        (sent,) = self.fake.requests
        self.assertEqual(sent["system"], "Be brief")
        self.assertEqual(sent["output_config"], {"effort": "high"})
        stats = self.run_handler("QUERY", "usage_stats", tz_offset="0")
        self.assertEqual(stats["calls"][0]["calls"], 1)

    def test_message_result_replies(self) -> None:
        missing = self.run_handler("QUERY", "message_result", job_id="nope")
        self.assertEqual(missing, {"ok": False, "error": "Unknown job"})
        self.add_key()
        reply = self.run_handler(
            "EVENT", "message_started", trick_id="com.you.app", model="claude-gone", messages="hi"
        )
        self.assertEqual(
            self.wait_for(reply["job_id"]),
            {"ok": True, "status": "error", "error": "model: claude-gone (HTTP 404)"},
        )

    # pana:tests (npm run trick:add inserts handler tests above this line)


@unittest.skipIf(ROOT.name == "svelte-trick", "the unscaffolded template")
class Manifest(unittest.TestCase):
    """What validate_trick and the installer check (docs/testing.md §2)."""

    def test_required_fields_and_folder_name(self) -> None:
        for key in ("id", "name", "version", "entrypoint"):
            self.assertIn(key, MANIFEST)
        self.assertEqual(MANIFEST["id"], ROOT.name.removesuffix(".beta"))
        self.assertTrue((ROOT / MANIFEST["entrypoint"]).is_file(), "run npm run trick:build")

    def test_scripts_exist_and_are_executable(self) -> None:
        handlers = [
            s["handler"] for k in ("events", "queries") for s in MANIFEST.get(k, {}).values()
        ]
        for path in [*handlers, "install.sh", "uninstall.sh"]:
            self.assertTrue(os.access(ROOT / path, os.X_OK), f"{path} missing or not executable")

    def test_schema_types(self) -> None:
        for name, ev in MANIFEST.get("events", {}).items():
            for field, kind in ev.get("schema", {}).items():
                self.assertIn(kind, TYPES, f"{name}.{field}")
        for name, q in MANIFEST.get("queries", {}).items():
            for field, kind in q.get("params", {}).items():
                self.assertEqual(kind, "string", f"query param {name}.{field} arrives as a string")


if __name__ == "__main__":
    unittest.main()
