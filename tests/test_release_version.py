import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from gui.release_version import build_info, parse_version, read_version, release_fields


class ReleaseVersionTests(unittest.TestCase):
    def test_semver_precedence_and_project_release_channels(self):
        ordered = ("1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                   "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0")
        keys = [parse_version(v).precedence_key() for v in ordered]
        self.assertEqual(keys, sorted(set(keys)))
        self.assertEqual(parse_version("1.2.3+one").precedence_key(), parse_version("1.2.3+002").precedence_key())
        self.assertLess(parse_version("0.3.0-beta.1").precedence_key(), parse_version("3.5.0").precedence_key())
        for invalid in ("v1.2.3", "1.2", "01.2.3", "1.2.3-beta.02", "1.2.3-", "1.2.3+",
                        "1.2.3-a..b", "1.2.3-β", "v3.5-r3", "3.5-r2-preview1", "1.2.3\n"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_version(invalid)
        for invalid in ("1.0.0-preview1", "1.0.0-beta", "1.0.0-rc.0", "65535.0.0"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                release_fields(invalid)
        self.assertEqual(release_fields("1.4.2-alpha.10+sdk.3")["channel"], "alpha")
        self.assertEqual(release_fields("1.4.2")["windows_version"], "1.4.2.0")
        self.assertEqual(release_fields("1.4.2")["channel"], "stable")

    def test_packaged_build_uses_its_own_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = "0.4.0-beta.2"
            (root / "VERSION").write_bytes((raw + "\r\n").encode())
            self.assertEqual(build_info(root)["revision"], "unknown")
            manifest = dict(release_fields(raw), git_commit="a1" * 20, dirty=False, revision="a1" * 6)
            path = root / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(build_info(root)["git_commit"], manifest["git_commit"])
            for fields in ({"version": "0.4.0"}, {"channel": "stable"}, {"revision": "a1" * 6 + "-dirty"},
                           {"tag": "v3.5-r3"}, {"dirty": True}, {"git_commit": None}, {"development": "false"}):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    path.write_text(json.dumps(manifest | fields), encoding="utf-8")
                    build_info(root)
            (root / "VERSION").write_text(raw + "\n\n", encoding="ascii")
            with self.assertRaises(ValueError):
                read_version(root)

    def test_source_identity_tracks_staged_unstaged_and_untracked_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Version Test", "-c", "user.email=test@invalid",
                                                "-c", "commit.gpgsign=false", "-C", str(root), *args]).decode().strip()

            git("init", "--quiet")
            (root / "VERSION").write_text("0.4.0-rc.1\n", encoding="ascii")
            git("add", "VERSION")
            git("commit", "--quiet", "-m", "fixture")
            sha = git("rev-parse", "HEAD")
            self.assertEqual(build_info(root)["revision"], sha[:12])
            item = root / "new.txt"
            item.touch()
            self.assertTrue(build_info(root)["dirty"])
            git("add", "new.txt")
            self.assertEqual(build_info(root)["revision"], sha[:12] + "-dirty")
            git("commit", "--quiet", "-m", "fixture update")
            self.assertFalse(build_info(root)["dirty"])
            item.write_text("edited", encoding="ascii")
            self.assertTrue(build_info(root)["dirty"])
