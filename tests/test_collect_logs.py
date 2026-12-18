from contextlib import redirect_stderr, redirect_stdout
import errno
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from release.scripts import collect_logs as collector
import diagnostics_context


class CollectLogsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.package = self.base / "package"
        self.game = self.base / "游戏 目录"
        self.reports = self.game / "reports"
        self.gui = self.package / "bf1bot_logs"
        self.temp = self.base / "system-temp"
        self.output = self.base / "exports"
        for folder in (self.reports, self.gui, self.temp):
            folder.mkdir(parents=True)
        context = patch.object(diagnostics_context, "collect_context", return_value={"fixture": True})
        self.context = context.start()
        self.addCleanup(context.stop)

    def export(self, **kwargs):
        path = collector.collect(self.package, self.game, self.output, temp_dir=self.temp, gui_dir=self.gui,
                                 tell=lambda _: None, **kwargs)
        return ZipFile(path)

    def test_all_sessions_parent_pids_rotations_and_historical_copies_are_indexed(self):
        for pid in range(100, 111):
            (self.reports / f"startup_{pid}.log").write_text("worker.started\n", encoding="utf-8")
            (self.reports / f"runtime_{pid}.log").write_text(f"PID {pid}\n", encoding="utf-8")
        (self.reports / "startup_9.log").write_text("auth_token.absent\nbootstrap.child_pid=100\n", encoding="utf-8")
        oldest = self.reports / "runtime_100.log"
        os.utime(oldest, (1_600_000_000, 1_600_000_000))
        (self.game / "bf1bot_patch.log").write_text("patch summary: ok=116\n", encoding="utf-8")
        (self.game / "bf1bot_patch_last2.log").touch()
        (self.game / "bf1bot_patch_pid_100.log").touch()
        (self.temp / "BF1BOT-100-patch.log").touch()
        (self.temp / "BF1BOT-555-patch.log").touch()
        for i in range(8):
            (self.gui / f"bf1bot_gui_events.jsonl.{i}").write_text('{"level":"INFO"}\n', encoding="utf-8")
        operation = "operation-install-" + "a" * 32 + ".jsonl"
        (self.gui / operation).write_text('{"event":"finished"}\n', encoding="utf-8")
        (self.temp / "BF1BOT-OperationLogs").mkdir()
        (self.temp / "BF1BOT-OperationLogs" / operation).touch()
        for folder, name in ((self.game, "config.txt"), (self.reports, "startup_cookie.log"), (self.gui, "private.log"),
                             (self.game, "bf1bot_patch_pid_user.log"), (self.game, "BF1BOT-logs-old.zip")):
            (folder / name).write_text("DO-NOT-COLLECT", encoding="utf-8")
        with self.export() as data:
            index = json.loads(data.read("index.json"))
            self.assertEqual(index["mode"], "full")
            self.assertEqual(index["sessions"]["100"]["bootstrap_pids"], [9])
            self.assertEqual(index["sessions"]["9"]["missing"], ["runtime"])
            self.assertEqual(len(index["sessions"]), 12)
            rows = {row["path"]: row for row in index["files"]}
            self.assertIn("2020-", rows["reports/runtime_100.log"]["modified_utc"])
            self.assertEqual(rows["temp/BF1BOT-100-patch.log"]["relation"], "同 PID")
            self.assertIn("未与", rows["temp/BF1BOT-555-patch.log"]["relation"])
            for name in ("game/history/bf1bot_patch_last2.log", "game/history/bf1bot_patch_pid_100.log",
                         "gui/bf1bot_gui_events.jsonl.7", "gui/" + operation, "temp/operations/" + operation):
                self.assertIn(name, rows)
            self.assertTrue(all(b"DO-NOT-COLLECT" not in data.read(name) for name in data.namelist()))
            self.assertIsNone(data.testzip())

    def test_full_stream_preserves_long_lines_json_shapes_and_local_correlation_without_secrets(self):
        # Put the private value across a physical read boundary and a safe marker well past it.
        prefix = "note=" + "a " * ((collector.CHUNK - 19) // 2)
        long_line = prefix + ' authToken="PRIVATE-TOKEN" result=middle-safe ' + ("b " * 33000) + " end-safe"
        text = ("auth_token.absent\nsession.selected_slot_invalid\ncredentials_logged=0\n" + long_line +
                '\naccount_id=EA-PRIVATE next=ok\nengine payload={"personaId":"PERSONA-PRIVATE"}\n'
                "Cookie: session=COOKIE-PRIVATE\n SECOND-PART-PRIVATE\n"
                "Authorization: Bearer SECRET-AUTH\nC:\\Users\\PrivateOwner\\game\\local.txt\n"
                "ms=1 thread=2 bots_equipment asset=Gameplay/Weapons/ghp_FICTIONALABC123\n"
                "-----BEGIN PRIVATE KEY-----\nPRIVATE-CONTENT\n-----END PRIVATE KEY-----\n")
        (self.reports / "startup_1.log").write_text(text, encoding="utf-8")
        json_file = self.gui / "bf1bot_gui_events.jsonl"
        base = {"session_id": "sess_0123456789ab", "request_id": "req_abcdef012345", "reason": "selected_slot_invalid",
                "extra": list(range(120)), "detail": "x " * 15000 + "SAFE-DETAIL-END", "account_id": "PRIVATE-ACCOUNT",
                "nested": {"password": "PRIVATE-PASSWORD", "message": "C:\\Users\\PrivateOwner\\x",
                           "note": "-----BEGIN PRIVATE KEY-----\nOPAQUE-KEY\n-----END PRIVATE KEY-----"}}
        json_file.write_text("\n".join(json.dumps(base | {"index": n}) for n in (1, 2)), encoding="utf-8")
        (self.gui / "bf1bot_gui.log").write_text("[session=sess_0123456789ab] [req=req_abcdef012345] hello\n", encoding="utf-8")
        with self.export() as data:
            index = json.loads(data.read("index.json"))
            self.assertTrue(all(row["omitted_lines"] == 0 for row in index["files"]))
            saved = data.read("reports/startup_1.log").decode()
            for good in ("middle-safe", "end-safe", "auth_token.absent", "session.selected_slot_invalid", "credentials_logged=0"):
                self.assertIn(good, saved)
            for bad in ("PRIVATE-TOKEN", "EA-PRIVATE", "PERSONA-PRIVATE", "COOKIE-PRIVATE", "SECOND-PART-PRIVATE", "SECRET-AUTH",
                        "PrivateOwner", "PRIVATE-CONTENT", "ghp_FICTIONALABC123"):
                self.assertNotIn(bad, saved)
            rows = [json.loads(line) for line in data.read("gui/bf1bot_gui_events.jsonl").splitlines()]
            self.assertEqual([r["index"] for r in rows], [1, 2])
            for row in rows:
                for key in ("session_id", "request_id", "reason", "extra", "detail"):
                    self.assertEqual(row[key], base[key])
                self.assertNotIn("PRIVATE-ACCOUNT", str(row))
                self.assertNotIn("PRIVATE-PASSWORD", str(row))
                self.assertNotIn("OPAQUE-KEY", str(row))
                self.assertNotIn("PrivateOwner", str(row))
            self.assertIn(b"session=sess_0123456789ab", data.read("gui/bf1bot_gui.log"))

    def test_compact_limits_reads_from_a_large_file_and_discloses_omissions(self):
        path = self.reports / "runtime_2.log"
        with path.open("wb") as source:
            source.write(b"first-record\n")
            source.seek(55 * 1024 * 1024)
            source.write(b"\nmiddle-record\n")
            source.seek(110 * 1024 * 1024)
            source.write(b"\nlast-record\n")
        with self.export(compact=True) as data:
            row, = json.loads(data.read("index.json"))["files"]
            self.assertGreater(row["source_bytes"], 100 * 1024 * 1024)
            self.assertEqual(row["read_bytes"], collector.COMPACT_BYTES)
            self.assertIn("摘录", row["status"])
            log = data.read("reports/runtime_2.log")
            self.assertIn(b"first-record", log)
            self.assertIn(b"last-record", log)
            self.assertNotIn(b"middle-record", log)

    def test_full_keeps_a_valid_single_record_above_eight_mib(self):
        payload = "z" * (8 * 1024 * 1024 + 19)
        json_path = self.gui / "bf1bot_gui_events.jsonl"
        json_path.write_text(json.dumps({"message": payload, "token": "PRIVATE", "last": 42}), encoding="utf-8")
        with self.export() as output:
            row, = json.loads(output.read("index.json"))["files"]
            self.assertEqual(row["omitted_lines"], 0)
            restored = json.loads(output.read("gui/bf1bot_gui_events.jsonl"))
            self.assertEqual(restored, {"message": payload, "token": "<REDACTED>", "last": 42})

    def test_missing_files_still_give_context_and_unique_archives(self):
        self.reports.rmdir()
        with self.export() as first, self.export() as second:
            self.assertNotEqual(first.filename, second.filename)
            self.assertRegex(Path(first.filename).name, r"^BF1BOT-logs-\d{8}-\d{6}-[a-f0-9]{8}\.zip$")
            self.assertEqual(json.loads(first.read("context.json")), {"fixture": True})
            self.assertIn("reports/", first.read("INDEX.txt").decode())
            self.assertIn("以前的对局", first.read("INDEX.txt").decode())
            self.assertEqual(json.loads(first.read("index.json"))["sessions"], {})

    def test_nul_padding_readable_text_and_source_file_links(self):
        (self.reports / "runtime_4.log").write_bytes(b"lsx\x00_failed authTo\x00ken=HIDDEN status=0\n" + b"\0" * 12000)
        (self.reports / "startup_4.log").write_text("session.selected_slot_invalid\n", encoding="utf-16")
        (self.gui / "bf1bot_gui_events.jsonl").write_text('{"account_id":"broken-secret"\n', encoding="utf-8")
        private = self.base / "private.txt"
        private.write_text("OUTSIDE-ROOT", encoding="utf-8")
        try:
            (self.reports / "startup_5.log").symlink_to(private)
        except OSError:
            pass  # Windows installations may reserve symlink creation for administrators.
        with self.export() as data:
            rows = {r["path"]: r for r in json.loads(data.read("index.json"))["files"]}
            row = rows["reports/runtime_4.log"]
            self.assertEqual(row["omission_reasons"], {"纯 NUL 填充": 1})
            self.assertEqual(row["nul_bytes_removed"], 12002)
            self.assertIn(b"lsx_failed", data.read(row["path"]))
            self.assertNotIn(b"HIDDEN", data.read(row["path"]))
            self.assertIn(b"session.selected_slot_invalid", data.read("reports/startup_4.log"))
            self.assertNotIn("reports/startup_5.log", data.namelist())
            self.assertNotIn(b"broken-secret", data.read("gui/bf1bot_gui_events.jsonl"))

    def test_structured_bot_snapshots_exclude_identity_and_index_missing_or_invalid_sources(self):
        health = {"pid": 17, "ticks": 952, "stage": "idle", "context": "0xABCD", "manager": "0",
                  "tag": "PRIVATE-TAG", "account": "PRIVATE-ACCOUNT", "players": [
                      {"slot": 1, "team": 2, "ready": [1, 0, 1], "profile": True, "pointer": "000ABCD",
                       "name": "PRIVATE-NAME", "display_name": "PRIVATE-HANDLE", "soldier": "PRIVATE-POINTER"}]}
        (self.reports / "bots_17.json").write_text(json.dumps(health, indent=2), encoding="utf-8")
        (self.reports / "bots_18.json").write_bytes(b"\0" * 432)
        (self.reports / "bots_19.json").write_text('{"name":"BROKEN-CREDENTIAL"', encoding="utf-8")
        (self.reports / "runtime_17.log").touch()
        with self.export() as data:
            index = json.loads(data.read("index.json"))
            self.assertEqual(index["sessions"]["17"]["bots_snapshot"], "reports/bots_17.json")
            self.assertEqual(index["sessions"]["17"]["missing"], ["startup"])
            rows = {r["pid"]: r for r in index["files"] if r["kind"] == "bots_snapshot"}
            safe = json.loads(data.read("reports/bots_17.json"))
            self.assertEqual(safe["players"][0]["pointer"], safe["context"])
            self.assertNotIn("ABCD", str(safe))
            self.assertNotIn("PRIVATE", str(safe))
            self.assertEqual((safe["ticks"], safe["players"][0]["ready"]), (952, [1, 0, 1]))
            self.assertEqual(rows[17]["snapshot_fields_omitted"], 5)
            self.assertEqual(rows[18]["status"], "纯 NUL 填充")
            self.assertEqual(rows[18]["nul_bytes_removed"], 432)
            self.assertIn("JSON 无效", rows[19]["status"])
            self.assertNotIn(b"BROKEN-CREDENTIAL", data.read("reports/bots_19.json"))

    def test_destination_error_removes_partial_zip_and_source_error_remains_visible(self):
        (self.reports / "startup_3.log").touch()
        with patch.object(collector, "_export", side_effect=OSError(errno.ENOSPC, "disk full")):
            with self.assertRaises(OSError):
                self.export()
        self.assertEqual(list(self.output.iterdir()), [])
        with patch.object(collector, "_export", side_effect=collector.SourceReadError("source shortened")):
            with self.export() as data:
                row, = json.loads(data.read("index.json"))["files"]
                self.assertIn("source shortened", row["status"])
                self.assertIsNone(data.testzip())

    def test_saved_location_detect_and_output_fallback(self):
        (self.package / "gui").mkdir()
        (self.package / "gui/.gui_state.json").write_text(json.dumps({"game_dir": str(self.game)}), encoding="utf-8")
        with (patch.object(collector, "ROOT", self.package), patch.object(collector, "SOURCE_LAYOUT", False),
              patch.object(collector.tempfile, "gettempdir", return_value=str(self.temp))):
            with patch.object(collector, "collect") as probe, redirect_stdout(io.StringIO()) as display:
                self.assertEqual(collector.main(["--detect-game"]), 0)
                self.assertEqual(display.getvalue().strip(), str(self.game))
                probe.assert_not_called()
            original = collector.collect

            def deny_root(root, game, output, **kwargs):
                if output == self.package:
                    raise collector.DestinationUnavailable("read-only fixture")
                return original(root, game, output, **kwargs)

            with patch.object(collector, "collect", side_effect=deny_root), redirect_stdout(io.StringIO()) as display:
                self.assertEqual(collector.main([]), 0)
                self.assertIn(str(self.temp), display.getvalue())
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(collector.main(["--output-dir", str(self.package)]), 1)
            self.assertEqual(len(list(self.temp.glob("BF1BOT-logs-*.zip"))), 1)
            self.assertFalse(list(self.package.glob("*.zip")))


if __name__ == "__main__":
    unittest.main()
