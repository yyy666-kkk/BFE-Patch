import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from gui import engine as e, server as srv, compat as c


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="bf1 temp ")
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name)
        self.cfg = e.default_config()
        preview = e._checked_preview(self.cfg)
        for k in c.TEXTS:
            (self.game / k).write_text(preview["files"][k], encoding="utf-8")
        (self.game / e.MOD_FILE).write_bytes(b"protected")
        self.before = e._snapshot(self.game, c.TEXTS)
        self.layout = patch.object(c, "layout", return_value="patch")
        self.mode = self.layout.start()
        self.addCleanup(self.layout.stop)

    def tearDown(self):
        self.assertEqual((self.game / e.MOD_FILE).read_bytes(), b"protected")

    def change(self):
        self.cfg["rules"]["ban_assault"] = not self.cfg["rules"]["ban_assault"]
        return c.plan(self.game, self.cfg)[0]

    def test_no_implicit_writes(self):
        self.cfg["operations"]["InitialTickets"] = 420
        summary = c.plan(self.game, self.cfg)[0]
        self.assertEqual(summary["changed"], [])
        self.assertEqual(summary["row_count"], 116)
        self.assertIsNone(c.deploy(self.game, self.cfg, summary["token"])["backup_id"])
        self.assertFalse((self.game / e.BACKUP_ROOT).exists())

    def test_backup_and_undo(self):
        plan = self.change()
        self.assertEqual(plan["changed"], [e.TWEAK_FILE])
        saved = c.deploy(self.game, self.cfg, plan["token"])["backup_id"]
        self.assertFalse(c.plan(self.game, self.cfg)[0]["changed"])
        result = c.rollback(self.game, saved)
        self.assertIsNotNone(result["undo"])
        self.assertEqual(e._snapshot(self.game, c.TEXTS), self.before)

    def test_corrupt_backup(self):
        saved = c.deploy(self.game, self.cfg, self.change()["token"])["backup_id"]
        (self.game / e.BACKUP_ROOT / saved / e.TWEAK_FILE).write_bytes(b"bad")
        with self.assertRaises(e.ConfigError):
            c.rollback(self.game, saved)

    def test_stale_preview(self):
        plan = self.change()
        with (self.game / e.SPOT_FILE).open("ab") as stream:
            stream.write(b"\n")
        with self.assertRaises(e.ConfigError):
            c.deploy(self.game, self.cfg, plan["token"])

    def test_zero(self):
        for module in self.cfg["modules"].values():
            module["enabled"] = False
        self.cfg["weapon_extensions"] = {}
        with self.assertRaisesRegex(e.ConfigError, "空补丁表"):
            self.change()

    def test_refuse_wrong_installations(self):
        for self.mode.return_value in ("steam", "msk"):
            with self.assertRaises(e.ConfigError):
                self.change()

    def test_write_recovery(self):
        token = self.change()["token"]
        original = e._atomic_write
        corrupted = []
        def short_write(path, content):
            if path == self.game / e.TWEAK_FILE and not corrupted:
                corrupted.append(path)
                content = b"short"
            original(path, content)
        with patch.object(e, "_atomic_write", side_effect=short_write):
            with self.assertRaisesRegex(e.ConfigError, "回读校验失败"):
                c.deploy(self.game, self.cfg, token)
        self.assertEqual(e._snapshot(self.game, c.TEXTS), self.before)

    def test_msk_never_reuses_patch_options(self):
        self.mode.return_value = "msk"
        with patch.object(c.subprocess, "Popen") as launch, patch.object(c, "_receipt", return_value={}), \
                patch.object(e, "launch_selection", side_effect=AssertionError("unexpected profile")):
            c.launch(self.game, "auto")
        self.assertFalse(launch.call_args.kwargs["shell"])
        self.assertEqual(launch.call_args.args[0], c.subprocess.list2cmdline([str(self.game / "BF1OFFLINE.exe")]))
        self.assertEqual(launch.call_args.kwargs["cwd"], str(self.game))

    def test_reused_pid(self):
        report = self.game / "reports"
        report.mkdir()
        parent = report / "startup_17.log"
        child = report / "runtime_18.log"
        parent.write_bytes(b"bootstrap.child_pid=18\r\n")
        child.write_bytes(b"frontend_install_verified ready=true\n")
        proc = Mock(pid=17)
        proc.poll.return_value = 0
        offsets = c._log_offsets(report)
        self.assertIsNone(c._receipt(report, offsets, proc, None, 0)["child"])
        with parent.open("ab") as out:
            out.write(b"bootstrap.child_pid=18\r\n")
        self.assertIn("未确认", c._receipt(report, offsets, proc, None, 0)["progress"])
        with child.open("ab") as out:
            out.write(b"frontend_install_verified ready=true\n")
        self.assertIn("日志已确认", c._receipt(report, offsets, proc, None, 0)["progress"])

    def test_controller(self):
        handler = srv.Handler.__new__(srv.Handler)
        handler.server = Mock(game_dir=str(self.game))
        self.change()
        body = dict(game_dir=str(self.game), config=self.cfg)
        with patch.object(srv, "COMPAT", c):
            for path in ("/api/save", "/api/save-repo", "/api/game-dir/import-mod"):
                with self.assertRaises(srv.HTTPError):
                    handler._post(path, body)
            preview = handler._post("/api/game-dir/local-preview", body)[1]
            body["token"] = preview["token"]
            with patch.object(srv, "_running_game", return_value=("bf1.exe", 1000)):
                with self.assertRaises(srv.HTTPError):
                    handler._post("/api/game-dir/deploy", body)
            with patch.object(srv, "_running_game", return_value=None):
                result = handler._post("/api/game-dir/deploy", body)[1]
                self.assertEqual(result["written"], [e.TWEAK_FILE])

class NativeImageChecks(unittest.TestCase):
    def test_proxy_allowlist_and_msk_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            for name in c.TEXTS:
                (game / name).touch()
            (game / "navigation.bf1pack").write_bytes(b"test")
            files = {**c.MSK, "bf1.exe": c.GAME_IMAGE, "bf1bot.dll": c.MSK_IMAGE}
            with patch.object(c, "file_id", side_effect=lambda path: files.get(path.name)), \
                    patch.object(c, "NAVIGATION_SIZE", 4):
                for proxy in (c.PATCH_IMAGE, c.BFE_IMAGE):
                    files[e.PROXY_FILE] = proxy
                    self.assertEqual(c.layout(game), "patch")
                files[e.PROXY_FILE] = "f" * 64
                with self.assertRaises(e.ConfigError):
                    c.layout(game)
                files[e.PROXY_FILE] = c.BFE_IMAGE
                files["bf1bot.dll"] = c.PATCH_IMAGE
                with self.assertRaises(e.ConfigError):
                    c.layout(game)
