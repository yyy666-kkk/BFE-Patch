import io
import json
import os
from pathlib import Path
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
import unittest
from unittest.mock import patch

from gui import logging_sys as logs


class DiagnosticLogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "bf1bot_logs"

    def read_lines(self, name):
        return (self.directory / name).read_text(encoding="utf-8").splitlines()

    def test_utc_timestamp_stays_rfc3339_on_python_310(self):
        # datetime.UTC only exists from 3.11, so the shipped sources must not use it.
        import re
        value = logs.utc_timestamp()
        self.assertRegex(value, r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$")
        self.assertIsNone(getattr(logs, "UTC", None))

    def test_default_and_overridden_directories_utf8_and_schema(self):
        with patch.object(os, "environ", os.environ | {"BF1BOT_LOG_DIR": ""}):
            logger = logs.DiagnosticLog(repo=self.root)
        self.assertTrue(self.directory.is_dir())
        with patch.object(os, "environ", os.environ | {"BF1BOT_LOG_DIR": str(self.root / "from-env")}):
            self.assertEqual(logs.DiagnosticLog(repo=self.root).directory, self.root / "from-env")
            self.assertEqual(logs.DiagnosticLog(self.directory).directory, self.directory)
        with logs.bind(logger, request_id="req_0123456789ab"):
            event_id, written = logger.emit("engine", "config_load", "读取成功", stage="parse", row_count=107)
        self.assertTrue(written)
        text, = self.read_lines(logs.TEXT_FILE)
        raw, = self.read_lines(logs.EVENT_FILE)
        event = json.loads(raw)
        self.assertIn("[req=req_0123456789ab] [engine] [config_load] 读取成功", text)
        self.assertRegex(event["timestamp"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
        self.assertRegex(event["session_id"], r"^sess_[0-9a-f]{12}$")
        self.assertRegex(event_id, r"^evt_[0-9a-f]{12}$")
        self.assertEqual(event["event_id"], event_id)
        self.assertEqual(event["request_id"], "req_0123456789ab")
        self.assertEqual(event["row_count"], 107)

    def test_recursive_privacy_error_chain_and_bounded_fields(self):
        game = self.root / "custom-private-install"
        with patch.object(os, "environ", os.environ | {"USERNAME": "SensitiveUser", "USER": "SensitiveUser",
                                                       "COMPUTERNAME": "LOCAL-DEVICE", "PRIVATE_TEST_ENV": "env-value"}):
            logger = logs.DiagnosticLog(self.directory, repo=self.root)
        values = [
            r"C:\Users\secret_alice\Games\BF1", r"C:\\Users\\escaped_alice\\Games\\BF1",
            "/home/secret_bob/bf1", "/Users/secret_charlie/bf1", r"\\MY-PC-NAME\Share\bf1",
            r"\\?\UNC\MY-PC-NAME\Share\bf1", "SensitiveUser", "LOCAL-DEVICE", "alice@example.com",
            "Bearer sk-secret1234567890", "ghp_token123", "github_pat_token123", "AIzaToken123",
            "api_key=my_secret_value", "token='quoted secret'", "password=private-password",
            "Cookie: session=topsecret\r\n\tcontinued-cookie", "Set-Cookie: session=set-secret",
            "Authorization: Basic private-basic", "Proxy-Authorization: private-proxy",
            "X-Api-Key: private-api-key", "X-Auth-Token: private-auth-token", "198.51.100.33",
            "2001:db8::ce", "::ffff:192.0.2.5", "S-1-5-21-87654-32145-1011",
            "PRIVATE_TEST_ENV=env-value", "https://remote-machine.test:443/page?query=raw-value",
        ]
        forbidden = [
            "secret_alice", "escaped_alice", "secret_bob", "secret_charlie", "MY-PC-NAME", "SensitiveUser",
            "LOCAL-DEVICE", "alice@example.com", "sk-secret1234567890", "ghp_token123", "github_pat_token123",
            "AIzaToken123", "my_secret_value", "quoted secret", "private-password", "topsecret", "continued-cookie",
            "set-secret", "private-basic", "private-proxy", "private-api-key", "private-auth-token", "198.51.100.33",
            "2001:db8::ce", "192.0.2.5", "S-1-5-21-87654-32145-1011", "env-value", "remote-machine.test", "raw-value",
            "nested-cookie", "nested-env", "nested-auth", "full binary body", "traceback_local_secret",
            str(self.root), str(game),
        ]
        with logs.bind(logger, game_dir=game):
            for index, value in enumerate(values):
                logger.emit("engine", "privacy_test", value, entry=[{value: value}], index=index)
            logger.emit("engine", "privacy_test", f"repo {self.root / 'gui'} and game {game / 'config.txt'}",
                        nested={"Cookie": "nested-cookie", "environment": {"SECRET": "nested-env"},
                                "Authorization": "nested-auth", "PRIVATE_TEST_ENV": "env-value"},
                        binary=b"full binary body", hex_dump="AB " * 1000, long_note="文" * 2000,
                        local_ips=["127.0.0.1", "::1"])
            traceback_local_secret = object()
            try:
                try:
                    raise ValueError(r"C:\\Users\\escaped_alice\\Games\\BF1")
                except ValueError as exc:
                    raise RuntimeError(f"verifier failed at {game / 'config.txt'}") from exc
            except RuntimeError as exc:
                logger.emit("engine", "failed", "Unexpected failure", level="ERROR",
                            **logger.problem(exc, stage="verify_subprocess", duration_ms=3))
            self.assertIsNotNone(traceback_local_secret)
        events = logger.query()["events"]
        event = events[0]
        self.assertEqual(event["error_category"], "internal_error")
        self.assertIn("RuntimeError:", event["root_cause"])
        self.assertIn("ValueError:", event["root_cause"])
        self.assertEqual(set(event["traceback"][0]), {"file", "line", "function"})
        self.assertEqual(events[1]["nested"], {})
        self.assertEqual(events[1]["hex_dump"].strip(), "<HEX_DATA>")
        self.assertEqual(events[1]["local_ips"], ["127.0.0.1", "::1"])
        self.assertLessEqual(len(events[1]["long_note"]), logs.MAX_TEXT + 1)
        for output in (" ".join(self.read_lines(logs.TEXT_FILE)), " ".join(self.read_lines(logs.EVENT_FILE)),
                       json.dumps(events, ensure_ascii=False), logger.export()["text"]):
            for secret in forbidden:
                self.assertNotIn(secret, output)
            for marker in ("<REPO_DIR>", "<GAME_DIR>", "<USER>", "<HOST>", "<EMAIL>", "<SID>", "<IP>"):
                self.assertIn(marker, output)
        self.assertEqual(len(self.read_lines(logs.TEXT_FILE)), len(events))

    def test_traceback_and_redaction_use_path_aliases(self):
        repo_alias = logs.REPO / "gui" / ".."
        game = self.root / "game"
        (game / "alias").mkdir(parents=True)
        game_alias = game / "alias" / ".."
        with patch.object(logs, "_REPO_ABSOLUTE", repo_alias):
            logger = logs.DiagnosticLog(self.directory)

        with logs.bind(logger, game_dir=game_alias):
            for repo_path, game_path in ((repo_alias, game_alias), (logs.REPO, game.resolve())):
                with self.subTest(repo=repo_path, game=game_path):
                    message = f"{repo_path.as_posix()}/gui {game_path.as_posix()}/config.txt"
                    self.assertEqual(logger.sanitizer.text(message), "<REPO_DIR>/gui <GAME_DIR>/config.txt")

        with logs.bind(logger):
            logs.add_game_dir(str(game_alias))
            self.assertEqual(logger.sanitizer.text(game.resolve().as_posix()), "<GAME_DIR>")

        code = compile("raise RuntimeError('unexpected error')", str(repo_alias / "gui" / "server.py"), "exec")
        try:
            exec(code)
        except RuntimeError as exc:
            frames = logger.problem(exc, stage="test", duration_ms=0)["traceback"]
        self.assertEqual(frames[-1]["file"], "gui/server.py")

    def test_rotation_and_queries_under_concurrent_writes(self):
        logger = logs.DiagnosticLog(self.directory, max_bytes=1024, backup_count=3)
        second = logs.DiagnosticLog(self.directory, max_bytes=1024, backup_count=3)

        def write(index):
            with logs.bind(logger, request_id=f"req_{index:012x}"):
                return (second if index % 2 else logger).emit("http", "sample", f"candidate {index}", index=index)

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertTrue(all(written for _, written in pool.map(write, range(40))))
        files = {entry["name"] for entry in logger.query()["files"]}
        self.assertEqual(files, {name + suffix for name in logs.LOG_NAMES for suffix in ("", ".1", ".2", ".3")})
        for name in files:
            data = (self.directory / name).read_text(encoding="utf-8")
            self.assertTrue(data.endswith("\n"))
            if name.startswith(logs.EVENT_FILE):
                self.assertTrue(all(json.loads(line)["event"] == "sample" for line in data.splitlines()))
        all_events = logger.query(limit=500)
        self.assertEqual(all_events["counts"]["total"], len(all_events["events"]))
        self.assertLess(all_events["counts"]["total"], 40)
        self.assertEqual(len({e["event_id"] for e in all_events["events"]}), len(all_events["events"]))
        self.assertEqual(logger.query(limit=1)["events"], all_events["events"][:1])
        self.assertEqual(logger.query(event="sample", component="http")["events"], all_events["events"])
        self.assertFalse(logger.query(q="not present")["events"])

    def test_reader_resanitizes_records_and_skips_bad_lines(self):
        logger = logs.DiagnosticLog(self.directory)
        logger.emit("server", "start", "valid")
        path = self.directory / logs.EVENT_FILE
        row = logger.query()["events"][0] | {"message": "alice@example.com", "metadata": {"Cookie": "sensitive"}}
        with path.open("ab") as stream:
            stream.write(b"\xff\n{bad json\n")
            stream.write(b"x" * (logs.MAX_RECORD + 50) + b"\n")
            stream.write(json.dumps(row).encode() + b"\n")
            stream.write(b"{incomplete")
        query = logger.query()
        self.assertEqual(query["counts"]["total"], 2)
        self.assertEqual(query["events"][0]["message"], "<EMAIL>")
        self.assertEqual(query["events"][0]["metadata"], {})
        self.assertNotIn("alice@example.com", logger.export()["text"])

    def test_disk_errors_are_silent_and_logger_reports_failed_persistence(self):
        with redirect_stderr(io.StringIO()) as stderr:
            self.directory.write_text("regular file", encoding="utf-8")
            unavailable = logs.DiagnosticLog(self.directory)
            self.assertFalse(unavailable.emit("server", "start", "safe")[1])
            self.assertFalse(unavailable.query()["events"])
            self.directory.unlink()
            logger = logs.DiagnosticLog(self.directory)
            with patch.object(logs._QuietRotatingHandler, "_open", side_effect=PermissionError("password=private")):
                self.assertFalse(logger.emit("server", "start", "safe")[1])
            self.assertTrue(logger.emit("server", "start", "Recovered")[1])
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(logger.query()["counts"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
