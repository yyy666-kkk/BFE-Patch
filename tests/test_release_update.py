"""Release updater regression tests. Network responses and packages live in temporary fixtures."""
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from release.scripts import update_release as updater


def digest(data):
    return hashlib.sha256(data).hexdigest()


def record(version, *, names=None, **changes):
    tag = "v" + version
    names = (updater.archive_name(version), updater.CHECKSUMS) if names is None else names
    entry = dict(tag_name=tag, draft=False, prerelease="-" in version, assets=[
        dict(name=name, browser_download_url=updater.asset_url(tag, name), digest="sha256:" + "a" * 64)
        for name in names])
    return entry | changes


def contents(version):
    files = {name: b"fixture" for name in updater.CORE_FILES | updater.UPDATE_FILES if name != "manifest.json"}
    files["VERSION"] = (version + "\r\n").encode()
    files["files/bf1bot_patches.txt"] = b"0x10 | 01 | 02 | fixture\n"
    files["files/extensions/corridor_roof_guard.json"] = b'{"default": true, "patches": [{}]}'
    files["files/extensions/vehicle_goal_hysteresis.json"] = b'{"default": false, "patches": [{}]}'
    manifest = dict(project="BF1BOT AI Patch", development=False, git_commit="f" * 40, dirty=False,
                    revision="f" * 12, patch_count=1, default_patch_count=2, **updater.release_fields(version),
                    files={p: digest(b) for p, b in files.items()})
    return files, manifest


def write_archive(path, files, manifest):
    with ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(path.stem + "/" + name, data)
        archive.writestr(path.stem + "/manifest.json", json.dumps(manifest))
    value = digest(path.read_bytes())
    path.with_name(updater.CHECKSUMS).write_text(value + "  " + path.name + "\n", encoding="ascii")
    return value


class VersionSelectionTests(unittest.TestCase):
    def test_legacy_github_latest_and_old_asset_aliases_do_not_win(self):
        records = [record("3.6.14", names=["BF1BOT-AI-3.6.14.zip"]),
                   record("3.6.7", names=["BF1BOT-AI-12.4.zip"], prerelease=True),
                   record("3.5-r3", names=["BF1BOT-AI-12.3.zip"]),
                   record("12.4.6", names=["BF1BOT-AI-12.4.zip"]),
                   record("0.3.0-beta.1"), record("0.4.0-beta.2"), record("0.4.0-beta.10")]
        self.assertEqual(updater.select_release(records, "0.3.0-beta.1", "beta").version, "0.4.0-beta.10")
        self.assertIsNone(updater.select_release(records, "0.3.0", "stable"))
        self.assertEqual(updater.select_release(records + [record("3.6.15")], "0.3.0", "stable").version, "3.6.15")

    def test_channels_and_equal_precedence(self):
        rows = list(map(record, ("0.4.0-alpha.3", "0.4.0-beta.8", "0.4.0-rc.1", "0.4.0", "0.5.0-alpha.2")))
        for channel, wanted in (("alpha", "0.5.0-alpha.2"), ("beta", "0.4.0"), ("rc", "0.4.0"), ("stable", "0.4.0")):
            with self.subTest(channel=channel):
                self.assertEqual(updater.select_release(rows, "0.3.0", channel).version, wanted)
        self.assertIsNone(updater.select_release([record("0.4.0-beta.1+other")], "0.4.0-beta.1+old", "beta"))
        for bad in [record("9.0.0", draft=True), record("9.0.0", prerelease=True), record("9.0.0-beta.1", prerelease=False),
                    record("9.0.0", names=["other.zip", updater.CHECKSUMS]), record("9.0.0-beta.01")]:
            with self.subTest(bad=bad):
                self.assertIsNone(updater.published_release(bad))
        foreign = record("2.0.0")
        foreign["assets"][0]["browser_download_url"] = "https://example.invalid/release.zip"
        self.assertIsNone(updater.published_release(foreign))
        for tag in ("v0.3.0", "v0.2.0", "v0.4.0-beta.8", "v3.5-r3"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                updater.select_release(rows, "0.3.0", "stable", tag)

    def test_marker_migration_and_future_standard_versions(self):
        with TemporaryDirectory() as temp:
            game = Path(temp)
            marker = game / "bf1bot_patch_version.txt"
            for old in ("v3.5-r2-preview3", "3.5-r11", "3.6.14", "v12.4.7"):
                marker.write_text("version=" + old, encoding="utf-8")
                self.assertEqual(updater.installed_version(game), (old, True))
                updater.install_guard("0.4.0-beta.1", game)
            for unknown in ("99.1.0", "custom"):
                marker.write_text("version=" + unknown, encoding="utf-8")
                with self.assertRaises(ValueError):
                    updater.install_guard("0.4.0-beta.1", game)
            marker.write_text("version=3.6.14\nversion_scheme=semver\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                updater.install_guard("0.4.0-beta.1", game)
            updater.install_guard("3.6.14", game)
            marker.write_text("version=0.3.0-beta.1", encoding="utf-8")
            updater.install_guard("0.4.0-beta.1", game)

    def test_local_auto_uses_semver_and_refuses_explicit_older_packages(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for version in ("0.4.0-beta.10", "0.4.0-beta.2", "0.5.0-alpha.1"):
                (folder / updater.archive_name(version)).touch()
            (folder / "BF1BOT-AI-3.6.14.zip").touch()
            path, version = updater.local_archive(None, [folder], "0.4.0-beta.1", "beta")
            self.assertEqual(version, "0.4.0-beta.10")
            for current, channel in ((version, "beta"), ("0.4.0", "alpha"), ("0.3.0", "stable")):
                with self.subTest(current=current, channel=channel), self.assertRaises(ValueError):
                    updater.local_archive(path, (), current, channel)

    def test_update_keeps_user_presets_and_launch_profile(self):
        with TemporaryDirectory() as temp:
            old, new = (Path(temp) / name for name in ("old", "new"))
            users = old / "gui/presets/user"
            users.mkdir(parents=True)
            (new / "gui").mkdir(parents=True)
            (users / "user-custom.json").write_bytes(b'{"name": "example"}')
            target = new / "gui/.gui_state.json"
            for selection in ({"launch_profile": "frontline", "frontline": True}, {"launch_profile": "custom:真实 战场"}):
                with self.subTest(selection=selection):
                    (old / "gui/.gui_state.json").write_text(json.dumps(selection | {"package_saved": True, "game_dir": "old"}))
                    updater.migrate_gui_settings(old, new)
                    self.assertEqual(json.loads(target.read_text(encoding="utf-8")), selection)
                    target.unlink()
            self.assertEqual((new / "gui/presets/user/user-custom.json").read_bytes(), b'{"name": "example"}')


class PackageIntegrityTests(unittest.TestCase):
    def test_complete_archive_and_embedded_identity_before_extraction(self):
        version = "0.4.0-beta.10+sdk.2"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / updater.archive_name(version)
            files, manifest = contents(version)
            expected = write_archive(path, files, manifest)
            actual = updater.checksum_value((root / updater.CHECKSUMS).read_bytes(), path.name)
            self.assertEqual(actual, expected)
            dest = root / "test extraction"
            self.assertEqual(updater.verify_archive(path, version, actual, dest), manifest)
            self.assertEqual((dest / path.stem / updater.INSTALLER).read_bytes(), files[updater.INSTALLER])
            for bad_sum in (expected + "  other.zip", (expected + "  " + path.name + "\n") * 2):
                with self.assertRaises(ValueError):
                    updater.checksum_value(bad_sum.encode(), path.name)

    def test_mismatch_or_unknown_payload_never_reaches_extraction(self):
        version = "0.4.0-beta.2"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / updater.archive_name(version)
            dest = root / "must not extract"
            for flaw in ("zip SHA", "version", "tag", "development", "project", "unlisted installer", "payload change",
                         "missing helper", "missing extension", "patch_count", "default_patch_count",
                         "../escape", "a\\b", "AUX.txt", "ads:stream", "VERSION.", "version", "files/dinput8.dll/child"):
                with self.subTest(flaw=flaw):
                    files, manifest = contents(version)
                    if flaw == "version":
                        files["VERSION"] = b"2.3.0\n"
                        manifest["files"]["VERSION"] = digest(files["VERSION"])
                    elif flaw == "tag":
                        manifest["tag"] = "v2.3.0"
                    elif flaw == "project":
                        manifest["project"] = "different project"
                    elif flaw == "development":
                        manifest["development"] = True
                    elif flaw == "unlisted installer":
                        del manifest["files"][updater.INSTALLER]
                    elif flaw in ("missing helper", "missing extension"):
                        name = "scripts/update_release.py" if flaw == "missing helper" else "files/extensions/corridor_roof_guard.json"
                        del files[name]
                        del manifest["files"][name]
                    elif flaw in ("patch_count", "default_patch_count"):
                        manifest[flaw] = True
                    elif flaw == "payload change":
                        files[updater.INSTALLER] += b" altered"
                    elif flaw != "zip SHA":
                        files[flaw] = b"extra"
                        manifest["files"][flaw] = digest(b"extra")
                    expected = write_archive(path, files, manifest)
                    with self.assertRaises(ValueError):
                        updater.verify_archive(path, version, "0" * 64 if flaw == "zip SHA" else expected, dest)
                    self.assertFalse(dest.exists())

    def test_a_mirror_can_never_supply_the_trusted_hash(self):
        release = updater.published_release(record("0.4.0"))
        trusted = record("0.4.0")
        trusted["assets"][0]["digest"] = "sha256:" + "b" * 64
        with patch.object(updater, "read_url", return_value=json.dumps(trusted).encode()) as fetch:
            self.assertEqual(updater.official_digest(release, False), "b" * 64)
            self.assertEqual(fetch.call_args.args[0], updater.API + "/tags/v0.4.0")
            self.assertTrue(fetch.call_args.kwargs["official"])
        sums = ("c" * 64 + "  " + updater.archive_name("0.4.0")).encode()
        with patch.object(updater, "read_url", side_effect=[OSError("rate limit"), sums]) as fetch:
            self.assertEqual(updater.official_digest(release, False), "c" * 64)
            self.assertEqual(fetch.call_args.args[0], updater.asset_url("v0.4.0", updater.CHECKSUMS))
            self.assertTrue(fetch.call_args.kwargs["official"])
        with patch.object(updater, "read_url", side_effect=OSError("offline")), self.assertRaises(OSError):
            updater.official_digest(release, False)
        with patch.object(updater, "read_url", return_value=json.dumps(record("9.0.0")).encode()), self.assertRaises(ValueError):
            updater.official_digest(release, False)

    def test_official_catalogue_paginates_past_full_legacy_page(self):
        old = record("3.6.14", names=["BF1BOT-AI-3.6.14.zip"])
        with patch.object(updater, "read_url", side_effect=[json.dumps([old] * 100), json.dumps([record("0.4.1")])]) as fetch:
            records, official = updater.read_releases(["{url}"])
        self.assertTrue(official)
        self.assertIn("page=2", fetch.call_args.args[0])
        self.assertEqual(updater.select_release(records, "0.4.0", "stable").version, "0.4.1")

    def test_mirror_fallback_discards_wrong_payload(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / updater.archive_name("0.4.0")
            templates = ("{url}", "https://mirror.invalid/{url}")
            with patch.object(updater, "open_url", side_effect=[io.BytesIO(b"wrong"), io.BytesIO(b"verified")]):
                updater.download(templates, path, "0.4.0", digest(b"verified"))
            self.assertEqual(path.read_bytes(), b"verified")


class PersistentUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old = self.root / "old package"
        (self.old / "gui/presets/user").mkdir(parents=True)
        (self.old / "gui/presets/user/custom.json").write_bytes(b"preserved")
        (self.old / "gui/.gui_state.json").write_text('{"launch_profile": "frontline"}', encoding="utf-8")
        self.version = "0.4.0-beta.2"
        self.path = self.old / updater.archive_name(self.version)
        self.files, self.manifest = contents(self.version)
        write_archive(self.path, self.files, self.manifest)
        self.args = Namespace(command="local", zip=self.path, desktop=self.root, channel="beta",
                              dry_run=False, non_interactive=True)
        self.enterContext(patch.object(updater, "PACKAGE_ROOT", self.old))
        self.enterContext(patch.dict(os.environ, {"SystemRoot": str(self.root / "Windows"),
                                                "LOCALAPPDATA": str(self.root / "AppData")}))
        self.out, self.err = io.StringIO(), io.StringIO()
        self.enterContext(redirect_stdout(self.out))
        self.enterContext(redirect_stderr(self.err))

    def test_success_publishes_a_sibling_without_replacing_an_existing_package(self):
        existing = self.root / self.path.stem
        existing.mkdir()
        (existing / "keep.txt").write_bytes(b"older package")

        def install(command, *, cwd, check):
            self.assertNotIn("更新成功", self.out.getvalue())
            self.assertEqual(cwd.parent, self.root)
            self.assertNotEqual(cwd, existing)
            self.assertTrue(cwd.name.startswith(self.path.stem + "-"))
            self.assertIn(str(cwd / updater.INSTALLER), command)
            self.assertIn("-NonInteractive", command)
            self.assertEqual((cwd / updater.INSTALLER).read_bytes(), self.files[updater.INSTALLER])
            self.assertEqual((cwd / "gui/presets/user/custom.json").read_bytes(), b"preserved")
            self.assertEqual(json.loads((cwd / "gui/.gui_state.json").read_text("utf-8")), {"launch_profile": "frontline"})
            return subprocess.CompletedProcess(command, 0)

        with patch.object(updater.subprocess, "run", side_effect=install) as run:
            self.assertEqual(updater.update(self.args, "0.4.0-beta.1", None), 0)
        package = run.call_args.kwargs["cwd"]
        self.assertTrue(package.is_dir())
        self.assertEqual((existing / "keep.txt").read_bytes(), b"older package")
        self.assertFalse(list(self.root.glob(".bf1bot-staging-*")))
        for entry in ("参数控制台.bat", "启动离线游戏.bat", "一键检查更新.bat"):
            self.assertIn(str(package / entry), self.out.getvalue())

    def test_read_only_parent_fallback_and_installer_failure(self):
        def stage(*args, **kwargs):
            if kwargs.get("dir") == self.root:
                raise PermissionError("read-only package parent")
            return TemporaryDirectory(*args, **kwargs)

        with (patch.object(tempfile, "TemporaryDirectory", side_effect=stage),
              patch.object(updater.subprocess, "run", return_value=subprocess.CompletedProcess([], 7)) as run):
            self.assertEqual(updater.update(self.args, "0.4.0-beta.1", None), 7)
        parent = Path(os.environ["LOCALAPPDATA"]) / "BF1BOT-AI-Patch/packages"
        self.assertEqual(run.call_args.kwargs["cwd"], parent / self.path.stem)
        self.assertEqual(list(parent.iterdir()), [parent / self.path.stem])
        self.assertNotIn("更新成功", self.out.getvalue())
        self.assertIn(str(self.old), self.err.getvalue())
        self.assertIn("保持可用", self.err.getvalue())

    def test_failed_file_verification_cleans_staging_and_never_runs_installer(self):
        self.files[updater.INSTALLER] += b" altered after hash"
        write_archive(self.path, self.files, self.manifest)
        with (patch.object(updater.subprocess, "run") as run,
              self.assertRaisesRegex(ValueError, "安装文件 SHA-256 不匹配")):
            updater.update(self.args, "0.4.0-beta.1", None)
        run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [self.old])
        self.assertEqual((self.old / "gui/presets/user/custom.json").read_bytes(), b"preserved")

    def test_missing_localappdata_falls_back_to_home_appdata(self):
        home = self.root / "home"
        parent = home / "AppData/Local/BF1BOT-AI-Patch/packages"
        package = parent / self.path.stem
        with (patch.dict(os.environ), patch.object(Path, "home", return_value=home),
              patch.object(updater, "stage_package", side_effect=[PermissionError(), package]) as stage,
              patch.object(updater.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run):
            del os.environ["LOCALAPPDATA"]
            self.assertEqual(updater.update(self.args, "0.4.0-beta.1", None), 0)
        self.assertEqual(stage.call_args.args[-1], parent)
        self.assertTrue(parent.is_dir())
        self.assertEqual(run.call_args.kwargs["cwd"], package)


@unittest.skipUnless(os.name == "nt", "Windows installer BAT")
class InstallerDiagnosticsTests(unittest.TestCase):
    def test_missing_and_tampered_proxy_list_problems_before_touching_game(self):
        release = Path(__file__).resolve().parents[1] / "release"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            package, game = root / "package", root / "game"
            game.mkdir()
            before = {"BF1OFFLINE.exe": b"fixture", "dinput8.dll": b"original", "bf1bot_patches.txt": b"user"}
            for name, data in before.items():
                (game / name).write_bytes(data)
            files, manifest = contents("0.4.0-beta.1")
            for name, data in files.items():
                path = package / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            for name in ("一键安装.bat", updater.INSTALLER):
                shutil.copyfile(release / name, package / name)
                manifest["files"][name] = digest((package / name).read_bytes())
            (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            proxy = package / "files/dinput8.dll"
            tweak = package / "files/bf1bot_tweaks.ini"
            for defect in ("缺失", "校验失败"):
                with self.subTest(defect=defect):
                    if defect == "缺失":
                        proxy.unlink()
                        tweak.unlink()
                    else:
                        proxy.write_bytes(b"X" * len(files["files/dinput8.dll"]))
                        tweak.write_bytes(files["files/bf1bot_tweaks.ini"])
                    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "一键安装.bat -NonInteractive -GameDir ../game"],
                                            cwd=package, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, timeout=25)
                    output = result.stdout.decode("utf-8", errors="replace")
                    self.assertEqual(result.returncode, 1, output)
                    self.assertIn("files/dinput8.dll " + defect, output)
                    if defect == "缺失":
                        self.assertIn("files/bf1bot_tweaks.ini 缺失", output)
                    self.assertIn("SHA256SUMS.txt", output)
                    self.assertIn("隔离历史", output)
                    self.assertEqual({p.name: p.read_bytes() for p in game.iterdir()}, before)


if __name__ == "__main__":
    unittest.main()
