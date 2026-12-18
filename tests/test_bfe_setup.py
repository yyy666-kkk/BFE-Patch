"""BFE lifecycle tests with synthetic installations only."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gui import bfe_setup as setup, compat, engine, server


def snapshot(game):
    return {str(p.relative_to(game)): p.read_bytes() if p.is_file() else None
            for p in game.rglob("*")}


@unittest.skipUnless(os.name == "nt", "Windows file transaction")
class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bfe-lifecycle-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.game = game = root / "离线 MSK 1"
        self.home = home = root / "Installer"
        game.mkdir()
        payload = home / "payload"
        payload.mkdir(parents=True)
        for name in ("bf1.exe", "dinput8.dll", "navigation.bf1pack", *compat.MSK,
                     "config.txt", "BF1Offline.db", "license_cache.txt"):
            (game / name).write_bytes(name.encode())
        data = engine._checked_preview(engine.default_config())["files"]
        for name in setup.TEXTS:
            (payload / name).write_bytes(data[name].encode("utf-8"))
        (payload / setup.PROXY).write_bytes(b"candidate")
        self.start = snapshot(game)
        hashes = {p.name: compat.file_id(p) for p in payload.iterdir()}
        attrs = dict(GAME_IMAGE=compat.file_id(game / "bf1.exe"),
                     NAVIGATION_HASH=compat.file_id(game / "navigation.bf1pack"),
                     NAVIGATION_SIZE=(game / "navigation.bf1pack").stat().st_size,
                     MSK={k: compat.file_id(game / k) for k in compat.MSK},
                     MSK_IMAGE=compat.file_id(game / setup.PROXY), BFE_IMAGE=hashes[setup.PROXY])
        for mock in (patch.multiple(compat, **attrs), patch.object(setup, "PAYLOAD", hashes),
                     patch.object(server, "_running_game", return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def action(self, action):
        return setup.run(action, self.game, self.home)

    def same(self):
        self.assertEqual(self.start, snapshot(self.game))

    def test_repeat_preserve_changes(self):
        self.action("status")
        self.same()
        self.assertFalse((self.home / "Backups").exists())
        original = (self.game / setup.PROXY).stat().st_ino
        self.action("install")
        self.action("install")
        self.assertEqual(len(list((self.home / "Backups").iterdir())), 1)
        self.assertEqual((self.game / setup.ORIGINAL).stat().st_ino, original)
        self.assertEqual(compat.file_id(self.game / setup.PROXY), compat.BFE_IMAGE)
        cfg = compat.read_text_config(self.game)
        cfg["rules"]["ban_scout"] = not cfg["rules"]["ban_scout"]
        plan = compat.plan(self.game, cfg)[0]
        compat.deploy(self.game, cfg, plan["token"])
        (self.game / setup.LOG).write_bytes(b"sample")
        self.start["BF1Offline.db"] = b"progress"
        (self.game / "BF1Offline.db").write_bytes(b"progress")
        self.action("uninstall")
        self.assertEqual((self.game / setup.PROXY).stat().st_ino, original)
        self.same()
        self.action("uninstall")
        self.same()
        self.assertEqual(next(self.home.rglob(setup.LOG)).read_bytes(), b"sample")
        self.assertTrue(list(self.home.rglob(compat.STAMP)))

    def test_running_game(self):
        with patch.object(server, "_running_game", return_value=("bf1.exe", 456)):
            with self.assertRaises(server.HTTPError):
                self.action("install")
        self.same()

    def test_refuse_unknown_install(self):
        for name in (setup.ORIGINAL, setup.LOG, *setup.TEXTS, "bf1bot_patch_version.txt"):
            path = self.game / name
            path.write_bytes(b"foreign")
            with self.assertRaises(ValueError):
                self.action("install")
            self.assertEqual(path.read_bytes(), b"foreign")
            path.unlink()
        self.same()

    def test_bad_payload(self):
        (self.home / "payload" / setup.PROXY).write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.action("install")
        self.same()

    def test_bad_navigation(self):
        nav = self.game / "navigation.bf1pack"
        nav.write_bytes(b"x" * nav.stat().st_size)
        with self.assertRaises(ValueError):
            self.action("install")
        self.assertFalse((self.home / "Backups").exists())

    def test_partial_publication(self):
        real = os.rename
        def fail(src, dst):
            if Path(dst).name == engine.SPOT_FILE:
                raise OSError("disk full")
            return real(src, dst)
        with patch.object(os, "rename", side_effect=fail):
            with self.assertRaisesRegex(ValueError, "已撤销"):
                self.action("install")
        self.same()

    def test_failure_after_activation(self):
        with patch.object(setup, "status", side_effect=OSError("failed readback")):
            with self.assertRaisesRegex(ValueError, "已撤销"):
                self.action("install")
        self.same()

    def test_restart_after_interruption(self):
        real = os.replace
        def stop(src, dst):
            if Path(dst).name == setup.PROXY:
                raise SystemExit(9)
            return real(src, dst)
        with patch.object(os, "replace", side_effect=stop):
            with self.assertRaises(SystemExit):
                self.action("install")
        with self.assertRaises(ValueError):
            self.action("install")
        self.action("uninstall")
        self.same()

    def test_uninstall_missing_candidate_or_original(self):
        for name in (setup.ORIGINAL, setup.PROXY):
            self.action("install")
            (self.game / name).unlink()
            self.action("uninstall")
            self.same()

    def test_uninstall_after_payload_loss(self):
        self.action("install")
        (self.home / "payload" / setup.PROXY).unlink()
        self.action("uninstall")
        self.same()

    def test_wrong_dll_is_never_overwritten(self):
        self.action("install")
        (self.game / setup.PROXY).write_bytes(b"foreign")
        before = snapshot(self.game)
        with self.assertRaises(ValueError):
            self.action("uninstall")
        self.assertEqual(snapshot(self.game), before)

    def test_bad_backup_rejected(self):
        self.action("install")
        (self.game / setup.ORIGINAL).unlink()
        next(self.home.rglob(setup.ORIGINAL_COPY)).write_bytes(b"bad backup")
        before = snapshot(self.game)
        with self.assertRaises(ValueError):
            self.action("uninstall")
        self.assertEqual(snapshot(self.game), before)

    def test_unknown_history_preserved(self):
        self.action("install")
        history = self.game / setup.HISTORY
        history.mkdir()
        (history / "user").write_bytes(b"unrelated")
        with self.assertRaises(ValueError):
            self.action("uninstall")
        self.assertEqual((history / "user").read_bytes(), b"unrelated")
        (history / "user").unlink()
        self.action("uninstall")
        self.same()

    def test_locked_archive_can_retry(self):
        self.action("install")
        with patch.object(setup, "archive_changes", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.action("uninstall")
        self.assertEqual(compat.file_id(self.game / setup.PROXY), compat.MSK_IMAGE)
        self.action("uninstall")
        self.same()

    def test_hardlinked_foreign_log(self):
        self.action("install")
        os.link(self.game / "config.txt", self.game / setup.LOG)
        with self.assertRaises(ValueError):
            self.action("uninstall")
        self.assertEqual((self.game / "config.txt").read_bytes(), b"config.txt")

    def test_fresh_tool_without_external_vault(self):
        self.action("install")
        replacement = self.home.parent / "new installer"
        replacement.mkdir()
        setup.run("uninstall", self.game, replacement)
        self.same()

    def test_move_installer(self):
        self.action("install")
        self.home = self.home.rename(self.home.parent / "moved")
        self.action("uninstall")
        self.same()

    def test_bad_embedded_receipt_does_not_own_files(self):
        self.action("install")
        stage = setup.working_dir(self.game)
        (stage / setup.LOCAL_RECEIPT).write_bytes(b"{}")
        replacement = self.home.parent / "fresh"
        replacement.mkdir()
        before = snapshot(self.game)
        with self.assertRaises(ValueError):
            setup.run("uninstall", self.game, replacement)
        self.assertEqual(snapshot(self.game), before)

    def test_changed_game_build_allows_recovery(self):
        self.action("install")
        self.start["bf1.exe"] = b"steam update"
        (self.game / "bf1.exe").write_bytes(b"steam update")
        self.assertIn("异常", self.action("uninstall"))
        self.same()

    def test_foreign_file_during_install_is_preserved(self):
        real = os.rename
        def conflict(src, dst):
            if Path(dst).name == engine.SPOT_FILE:
                Path(dst).write_bytes(b"foreign")
                raise FileExistsError()
            return real(src, dst)
        with patch.object(os, "rename", side_effect=conflict):
            with self.assertRaises(ValueError):
                self.action("install")
        self.assertEqual((self.game / engine.SPOT_FILE).read_bytes(), b"foreign")
        (self.game / engine.SPOT_FILE).unlink()
        self.action("uninstall")
        self.same()
