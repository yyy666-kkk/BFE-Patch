"""Exercise release gates and integrity using disposable checkouts and offline fixtures."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import pack_release as pack
from tools.elite_deploy.verify_package import VERDUN_EBX, VERDUN_TITLE

if __package__:
    from .test_elite_package import fbmod, record
else:
    from test_elite_package import fbmod, record


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class PackageVersionTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enter_temp())
        self.repo = self.work / "source"
        self.repo.mkdir()
        files = ["VERSION", ".gitignore", ".gitattributes", *pack.GUI_FILES,
                 *("patches/" + name for name in pack.PATCH_FILES),
                 *("release/" + name for name in (*pack.RELEASE_FILES, *pack.ELITE_PREPARE_SCRIPTS, *pack.LOG_COLLECTOR_FILES))]
        for name in files:
            dest = self.repo / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pack.REPO / name, dest)
        self.git("init", "--quiet")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "fixture")
        self.info = pack.build_info(self.repo)
        self.tag = self.info["tag"]
        self.folder = pack.archive_folder(self.info)
        self.out = self.work / "publication" / (self.folder + ".zip")

        self.inputs = self.work / "external build inputs"
        self.inputs.mkdir()
        self.binaries = [self.inputs / Path(p).name for p in
                         (pack.PROXY, pack.CONQUEST_PLUGIN, pack.ELITE_PLUGIN, pack.ELITE_PREPARE)]
        for path in self.binaries:
            path.write_bytes(f"fixture {path.name}".encode("ascii"))
        self.runtime = self.inputs / "embedded.zip"
        with ZipFile(self.runtime, "w") as archive:
            archive.writestr("runtime.dat", b"fixture runtime")
        upstream = b"runtime.dat\0" + hashlib.sha256(b"fixture runtime").digest()
        self.replace("REPO", self.repo)
        self.replace("GUI_RUNTIME_SHA256", sha256(self.runtime.read_bytes()))
        self.replace("GUI_RUNTIME_CONTENTS", sha256(upstream))
        self.replace("verify_proxy_pe")
        self.inspect_versions = self.replace("verify_binary_versions")

    def enter_temp(self):
        directory = tempfile.TemporaryDirectory(prefix="bf1-version-")
        self.addCleanup(directory.cleanup)
        return directory.name

    def replace(self, name, *value):
        swap = patch.object(pack, name, *value)
        self.addCleanup(swap.stop)
        return swap.start()

    def git(self, *args):
        result = subprocess.run(["git", "-c", "user.name=Package Fixture", "-c", "user.email=qa@example.invalid",
                                 "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", *args], cwd=self.repo,
                                text=True, capture_output=True, check=True)
        return result.stdout.strip()

    def build(self, out=None, *, development=False, mods=None, verdun=None):
        out = out or self.out
        proxy, conquest, elite, helper = self.binaries
        with redirect_stdout(io.StringIO()):
            pack.build_zip(out, self.inputs / "objdump", proxy, conquest, elite, elite_mods=mods,
                           gui_runtime=self.runtime, elite_prepare=helper,
                           tag=None if development else self.tag, development=development, verdun_mod=verdun)
        return out

    def rewrite_archive(self, path, entries):
        with ZipFile(path, "w") as archive:
            for name, data in entries.items():
                archive.writestr(name, data)
        path.with_name(pack.CHECKSUM_NAME).write_text(pack.checksum_line(path), encoding="ascii", newline="\n")

    def test_requires_exact_tag_at_clean_head_and_real_checkout(self):
        with self.assertRaisesRegex(ValueError, "--tag"):
            pack.source_info(self.repo, None, require_tag=True)
        with self.assertRaisesRegex(ValueError, "exactly"):
            pack.source_info(self.repo, self.tag + "0", require_tag=True)
        with self.assertRaisesRegex(ValueError, "point at HEAD"):
            pack.source_info(self.repo, self.tag, require_tag=True)
        self.git("tag", "-a", self.tag, "-m", "annotated test tag")
        self.assertEqual(pack.source_info(self.repo, self.tag, require_tag=True), self.info)
        (self.repo / "another file").touch()
        with self.assertRaisesRegex(ValueError, "clean"):
            pack.source_info(self.repo, self.tag, require_tag=True)
        self.git("add", "another file")
        self.git("commit", "-qm", "new HEAD")
        with self.assertRaisesRegex(ValueError, "point at HEAD"):
            pack.source_info(self.repo, self.tag, require_tag=True)

        extracted = self.work / "extracted"
        extracted.mkdir()
        shutil.copyfile(self.repo / "VERSION", extracted / "VERSION")
        (extracted / "manifest.json").write_text(json.dumps(self.info), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Git checkout"):
            pack.source_info(extracted, self.tag, require_tag=True)

    def test_source_check_rejects_duplicate_version_files_and_accepts_future_majors(self):
        for name in ("VERSION.txt", "gui/VERSION", "gui/VERSION.txt", "release/VERSION", "release/VERSION.txt"):
            duplicate = self.repo / name
            duplicate.write_text(self.info["version"], encoding="ascii")
            error = io.StringIO()
            with self.subTest(name=name), redirect_stderr(error):
                with self.assertRaises(SystemExit) as failure:
                    pack.main(["--check"])
                self.assertEqual(failure.exception.code, 1)
                self.assertIn(f"duplicate version source {name}", error.getvalue())
            duplicate.unlink()
        (self.repo / "VERSION").write_text("12.4.0-rc.2\n", encoding="ascii")
        self.git("add", "VERSION")
        self.git("commit", "-qm", "future version")
        self.git("tag", "v12.4.0-rc.2")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(pack.main(["--check", "--tag", "v12.4.0-rc.2"]), 0)
        self.assertEqual(json.loads(output.getvalue())["windows_version"], "12.4.0.0")

    def test_source_counts_follow_shipped_extension_defaults(self):
        patches = self.repo / "patches"
        path = patches / "extensions/vehicle_goal_hysteresis.json"
        spec = json.loads(path.read_bytes())
        meta = pack.patch_metadata(self.repo)
        self.assertFalse(spec["default"])
        spec["default"] = True
        path.write_text(json.dumps(spec), encoding="utf-8")
        enabled = pack.patch_metadata(self.repo)
        self.assertEqual(enabled["patch_count"], meta["patch_count"])
        self.assertEqual(enabled["default_patch_count"], meta["default_patch_count"] + len(spec["patches"]))
        spec["default"] = "false"
        path.write_text(json.dumps(spec), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid shipped patch extension"):
            pack.patch_metadata(self.repo)
        (path.parent / "unlisted.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "release file list disagree"):
            pack.patch_metadata(self.repo)

    def test_release_checks_all_components_and_publishes_both_digests(self):
        self.git("tag", self.tag)
        # An ignored in-checkout destination may be used without dirtying the build.
        with patch.object(pack, "publish_file", side_effect=AssertionError("Expected a single directory rename")):
            out = self.build(self.repo / "out" / self.folder / self.out.name)
        self.assertFalse(self.git("status", "--porcelain"))
        self.inspect_versions.assert_called_once()
        paths, info = self.inspect_versions.call_args.args
        self.assertEqual({path.name for path in paths}, {path.name for path in self.binaries})
        self.assertEqual(info, self.info)
        self.assertEqual(out.with_name("SHA256SUMS.txt").read_bytes(),
                         (sha256(out.read_bytes()) + "  " + out.name + "\n").encode("ascii"))
        with ZipFile(out) as archive:
            manifest = json.loads(archive.read(self.folder + "/manifest.json"))
            self.assertEqual(manifest["git_commit"], self.git("rev-parse", "HEAD"))
            self.assertFalse(manifest["development"])
            self.assertEqual(manifest["config_schema"], pack.CONFIG_SCHEMA_VERSION)
            self.assertEqual(manifest["upstream_compatibility"], pack.UPSTREAM_COMPATIBILITY)
            self.assertEqual(manifest["patch_baseline"], "v3.5")
            self.assertEqual(manifest["patch_count"], 113)
            self.assertEqual(manifest["default_patch_count"], 116)
            expected = {p.removeprefix(self.folder + "/"): sha256(archive.read(p)) for p in archive.namelist()
                        if p != self.folder + "/manifest.json"}
            self.assertEqual(manifest["files"], expected)
            self.assertTrue(set(pack.LOG_COLLECTOR_FILES) <= expected.keys())
        self.assertEqual(pack.verify_archive(out), manifest)

    def test_legacy_layout_and_renamed_archives_fail_even_with_matching_checksum(self):
        self.git("tag", self.tag)
        self.build()
        with ZipFile(self.out) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        for stem in ("BF1BOT-AI-3.6.14", "BF1BOT-AI-Patch-12.4", "latest", self.folder + "-development"):
            path = self.out.with_name(stem + ".zip")
            with self.subTest(stem=stem):
                self.rewrite_archive(path, original)
                with self.assertRaisesRegex(ValueError, "root different from its filename"):
                    pack.verify_archive(path)
        self.rewrite_archive(self.out, {
            self.folder + "/VERSION.txt": b"version=3.6.14\n",
            self.folder + "/一键安装.bat": b"@echo off\r\n",
        })
        with self.assertRaisesRegex(ValueError, "root VERSION and manifest"):
            pack.verify_archive(self.out)

    def test_missing_equipment_extensions_or_updater_rejected_even_with_rebuilt_manifest(self):
        self.git("tag", self.tag)
        self.build()
        with ZipFile(self.out) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        manifest_name = self.folder + "/manifest.json"
        required = ("gui/data/class_equipment.json", "files/extensions/corridor_roof_guard.json",
                    "files/extensions/vehicle_goal_hysteresis.json", "scripts/check_update.ps1", "scripts/update_local.ps1",
                    "scripts/update_release.py", "scripts/update_mirrors.txt", "一键检查更新.bat", "一键更新-本地包.bat",
                    "新手请先看.txt", *pack.LOG_COLLECTOR_FILES)
        for path in required:
            with self.subTest(path=path):
                entries = original.copy()
                del entries[self.folder + "/" + path]
                manifest = json.loads(entries[manifest_name])
                del manifest["files"][path]
                entries[manifest_name] = json.dumps(manifest).encode()
                self.rewrite_archive(self.out, entries)
                with self.assertRaisesRegex(ValueError, "Missing archive members"):
                    pack.verify_archive(self.out)

        # Complete archives published before the collector was introduced remain verifiable.
        historical = original.copy()
        manifest = json.loads(historical[manifest_name])
        for path in pack.LOG_COLLECTOR_FILES:
            del historical[self.folder + "/" + path]
            del manifest["files"][path]
        historical[manifest_name] = json.dumps(manifest).encode()
        self.rewrite_archive(self.out, historical)
        self.assertEqual(pack.verify_archive(self.out), manifest)

    def test_windows_launchers_reject_encoding_damage_in_source_and_rehashed_zip(self):
        self.git("tag", self.tag)
        self.build()
        with ZipFile(self.out) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        manifest_name = f"{self.folder}/manifest.json"
        for name, error in (("scripts/install.ps1", "BOM"), ("gui/launch_gui.ps1", "BOM"),
                             ("一键安装.bat", "CRLF"), ("一键打包日志.bat", "CRLF"), ("gui/launch_gui.bat", "CRLF")):
            with self.subTest(path=name):
                member = f"{self.folder}/{name}"
                good = original[member]
                bad = good.removeprefix(pack.BOM_UTF8) if error == "BOM" else good.replace(b"\r\n", b"\n", 1)
                source = self.repo / (name if name.startswith("gui/") else f"release/{name}")
                source.write_bytes(bad)
                errors = io.StringIO()
                with redirect_stderr(errors), self.assertRaises(SystemExit):
                    pack.main(["--check"])
                self.assertIn(name, errors.getvalue())
                self.assertIn(error, errors.getvalue())
                source.write_bytes(good)

                manifest = json.loads(original[manifest_name])
                manifest["files"][name] = sha256(bad)
                self.rewrite_archive(self.out, original | {member: bad, manifest_name: json.dumps(manifest).encode()})
                with self.assertRaisesRegex(ValueError, error):
                    pack.verify_archive(self.out)

    def test_names_worktree_output_and_existing_files_are_protected(self):
        self.git("tag", self.tag)
        with self.assertRaisesRegex(ValueError, "filename"):
            self.build(self.work / "latest.zip")
        with self.assertRaisesRegex(ValueError, "Git-ignored"):
            self.build(self.repo / self.folder / self.out.name)
        self.assertFalse((self.repo / self.folder).exists())
        self.out.parent.mkdir()
        for target in (self.out, self.out.with_name("SHA256SUMS.txt")):
            with self.subTest(target=target.name):
                target.write_bytes(b"keep my release")
                with self.assertRaises(FileExistsError):
                    self.build()
                self.assertEqual(list(self.out.parent.iterdir()), [target])
                self.assertEqual(target.read_bytes(), b"keep my release")
                target.unlink()
        self.assertFalse(self.git("status", "--porcelain"))

    def test_development_artifact_cannot_use_public_name_and_records_dirty_revision(self):
        (self.repo / "local-change").touch()
        with self.assertRaisesRegex(ValueError, "filename"):
            self.build(development=True)
        dev = self.work / "dev" / (self.folder + "-development.zip")
        self.build(dev, development=True)
        manifest = pack.verify_archive(dev)
        self.assertTrue(manifest["development"])
        self.assertTrue(manifest["dirty"])
        self.assertEqual(manifest["revision"], self.info["git_commit"][:12] + "-dirty")
        self.assertEqual(sorted(p.name for p in dev.parent.iterdir()), sorted([dev.name, "SHA256SUMS.txt"]))

    def test_build_failure_and_concurrent_publication_leave_no_partial_pair(self):
        self.git("tag", self.tag)
        self.inspect_versions.side_effect = ValueError("stale binary")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.build()
        self.assertFalse(self.out.parent.exists())
        self.inspect_versions.side_effect = lambda paths, info: (self.repo / "concurrent change").touch()
        with self.assertRaisesRegex(ValueError, "clean"):
            self.build()
        self.assertFalse(self.out.parent.exists())

        # Another process wins the ZIP name after validation and before the second exclusive rename.
        self.out.parent.mkdir()
        self.out.write_bytes(b"winning artifact")
        ready = self.work / "ready"
        ready.mkdir()
        (ready / self.out.name).write_bytes(b"losing artifact")
        (ready / "SHA256SUMS.txt").write_bytes(b"losing checksum")
        with self.assertRaises(FileExistsError):
            pack.publish_pair(ready, self.out)
        self.assertEqual(self.out.read_bytes(), b"winning artifact")
        self.assertFalse(self.out.with_name("SHA256SUMS.txt").exists())

    def test_formal_package_checks_selected_mods_against_release(self):
        self.git("tag", self.tag)
        with self.assertRaisesRegex(ValueError, "both --conquest-plugin and --elite-plugin"):
            pack.build_zip(self.out, self.inputs / "objdump", self.binaries[0], tag=self.tag)
        for name in pack.MOD_TITLES:
            (self.inputs / name).write_bytes(b"fixture")
        with patch.object(pack, "verify_pair", side_effect=ValueError("old resource")) as verify:
            with self.assertRaisesRegex(ValueError, "old resource"):
                self.build(mods=self.inputs)
        self.assertEqual(verify.call_args.kwargs, {"expected_release": self.info["version"]})
        self.assertFalse(self.out.parent.exists())

    def test_optional_verdun_is_independent_and_checks_title_resource_identity_and_data(self):
        self.git("tag", self.tag)
        path = self.inputs / pack.VERDUN_FILENAME
        good = fbmod(VERDUN_TITLE, version=b"1.0", rows=[record(name=VERDUN_EBX)])
        bad_map = fbmod(VERDUN_TITLE, version=b"1.0", rows=[record(name=b"Other/Map")])
        for data, message in (
            (fbmod(b"Another mod", version=b"1.0"), "title"),
            (fbmod(VERDUN_TITLE, profile=b"bfv"), "profile"),
            (fbmod(VERDUN_TITLE, version=b"1.1", rows=[record(name=VERDUN_EBX)]), "Gameplay/1.0"),
            (bad_map, "one modified EBX"),
            (fbmod(VERDUN_TITLE, version=b"1.0", rows=[record(name=VERDUN_EBX), record(name=VERDUN_EBX)]),
             "one modified EBX"),
            (good[:-1] + bytes([good[-1] ^ 1]), "corrupted EBX"),
        ):
            path.write_bytes(data)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                pack.verify_verdun(path)
        wrong_name = path.with_name("renamed.fbmod")
        wrong_name.write_bytes(good)
        with self.assertRaisesRegex(ValueError, pack.VERDUN_FILENAME):
            self.build(verdun=wrong_name)
        path.write_bytes(good)
        self.build(verdun=path)
        self.assertIn(pack.VERDUN_MOD, pack.verify_archive(self.out)["files"])
        with ZipFile(self.out) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        mods = [name for name in entries if name.endswith(".fbmod")]
        self.assertEqual(mods, [self.folder + "/" + pack.VERDUN_MOD])
        self.assertEqual(entries[mods[0]], good)

        manifest_name = self.folder + "/manifest.json"
        manifest = json.loads(entries[manifest_name])
        entries[mods[0]] = bad_map
        manifest["files"][pack.VERDUN_MOD] = sha256(bad_map)
        entries[manifest_name] = json.dumps(manifest).encode()
        self.rewrite_archive(self.out, entries)
        with self.assertRaisesRegex(ValueError, "one modified EBX"):
            pack.verify_archive(self.out)

    def test_verifier_detects_outer_tampering_and_inner_manifest_mismatches(self):
        self.git("tag", self.tag)
        self.build()
        sums = self.out.with_name("SHA256SUMS.txt")
        sums.write_text("0" * 64 + "  " + self.out.name + "\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "complete ZIP"):
            pack.verify_archive(self.out)

        with ZipFile(self.out) as archive:
            original = {p: archive.read(p) for p in archive.namelist()}
        manifest_name = self.folder + "/manifest.json"
        runtime_path = "gui/runtime/runtime.dat"
        for defect, error in (("payload", "Payload SHA-256"), ("self hash", "exactly every"),
                              ("wrong revision", "revision"), ("changed runtime", "pinned Windows"),
                              ("wrong total", "patch counts"), ("missing total", "patch counts"),
                              ("changed default", "patch counts")):
            with self.subTest(defect=defect):
                entries = dict(original)
                manifest = json.loads(entries[manifest_name])
                if defect == "payload":
                    entries[self.folder + "/files/bf1bot_tweaks.ini"] += b"# changed"
                elif defect == "self hash":
                    manifest["files"]["manifest.json"] = "0" * 64
                elif defect == "wrong revision":
                    manifest["revision"] = "0" * 12
                elif defect == "changed runtime":
                    entries[self.folder + "/" + runtime_path] = b"different runtime"
                    manifest["files"][runtime_path] = sha256(b"different runtime")
                elif defect == "wrong total":
                    manifest["default_patch_count"] = manifest["patch_count"]
                elif defect == "missing total":
                    del manifest["default_patch_count"]
                else:
                    extension = "files/extensions/vehicle_goal_hysteresis.json"
                    spec = json.loads(entries[self.folder + "/" + extension])
                    spec["default"] = True
                    data = json.dumps(spec).encode()
                    entries[self.folder + "/" + extension] = data
                    manifest["files"][extension] = sha256(data)
                entries[manifest_name] = json.dumps(manifest).encode("utf-8")
                self.rewrite_archive(self.out, entries)
                with self.assertRaisesRegex(ValueError, error):
                    pack.verify_archive(self.out)


class BinaryVersionTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Win32 version resources")
    def test_real_pe_requires_exact_prerelease_full_commit_and_numeric_version(self):
        csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        if not csc.is_file():
            self.skipTest("The .NET Framework compiler is unavailable")
        commit = "abcdef012345" + "a" * 28
        revision = commit[:12]
        info = dict(version="1.2.3-beta.1", windows_version="1.2.3.0", git_commit=commit, revision=revision)
        with tempfile.TemporaryDirectory(prefix="pe version fixture ") as temp:
            fixture = Path(temp)
            dll = fixture / "example.dll"
            source = fixture / "example.cs"
            source.write_text(
                'using System.Reflection;\n[assembly: AssemblyFileVersion("1.2.3.0")]\n'
                '[assembly: AssemblyInformationalVersion("1.2.3-beta.1")]\n'
                f'[assembly: AssemblyDescription("git={commit} revision={revision}")]\nclass Fixture {{}}\n',
                encoding="ascii")
            subprocess.run([str(csc), "/nologo", "/target:library", "/platform:x64", "/out:" + str(dll),
                            str(source)], cwd=temp, check=True, capture_output=True)
            pack.verify_binary_versions([dll], info)
            for field, invalid, error in (("version", "1.2.3-beta.2", "ProductVersion"),
                                          ("git_commit", revision + "b" * 28, "Comments"),
                                          ("revision", revision + "-dirty", "Comments"),
                                          ("windows_version", "1.2.4.0", "FileVersion")):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                    pack.verify_binary_versions([dll], dict(info, **{field: invalid}))


if __name__ == "__main__":
    unittest.main()
