import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from release.scripts import diagnostics_context as context


system_events = context._events


class DiagnosticContextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.package = self.root / "package"
        self.game = self.root / "private-player-folder"
        self.package.mkdir()
        self.game.mkdir()
        events = mock.patch.object(context, "_events", return_value={"status": "unavailable", "events": []})
        events.start()
        self.addCleanup(events.stop)
        env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def write(self, folder, name, value):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value.encode("utf-8") if isinstance(value, str) else value)
        return path

    def test_release_components_identity_and_config_differences(self):
        version = "0.4.2-beta.1"
        self.write(self.package, "VERSION", version + "\n")
        proxy = b"package-native"
        sha = hashlib.sha256(proxy).hexdigest()
        self.write(self.package, "files/dinput8.dll", proxy)
        self.write(self.package, "files/bf1bot_patches.txt", "# header\n 0x1 | aa | bb | why\n")
        self.write(self.package, "manifest.json", json.dumps({
            "project": "BF1BOT AI Patch", "version": version, "development": False, "dirty": False,
            "git_commit": "1" * 40, "build_time_utc": "2026-12-04T10:12:19Z",
            "config_schema": 1, "patch_baseline": "v3.5", "patch_count": 1, "default_patch_count": 2,
            "upstream_compatibility": "BF1BOT_3779779 Pre-Alpha v0.3",
            "files": {"files/dinput8.dll": sha, "files/bf1bot_patches.txt": "0" * 64}}))
        self.write(self.game, "dinput8.dll", b"previous proxy")
        self.write(self.game, "bf1bot_patches.txt", "0x1 | aa | bb | why\n0x2 | aa | cc | why\n")
        self.write(self.game, "bf1bot_patch_version.txt", "version=0.4.1\nversion_scheme=semver\npatches=3\n"
                   "installed=2026-12-04 16:38:22\nignored=user-secret\n")
        self.write(self.game, "bf1bot_tweaks.ini", ("[elite_kits]\nenabled=1\nclasses=anon,secret\n"
                   "[rules]\nbanned_weapons=a,b\nsmoke_sight=private-value\n").encode("utf-16"))
        self.write(self.package, "gui/.gui_state.json", '{"game_dir":"secret-path","launch_profile":"custom:private-name",'
                   '"package_saved":true,"config_source":"game"}')
        result = context.collect_context(self.game, self.package)
        package, game = result["package"], result["game"]
        self.assertEqual(package["version"], version)
        self.assertTrue(package["manifest"]["build_identity_consistent"])
        self.assertTrue(package["manifest"]["upstream_matches_supported"])
        self.assertEqual(package["manifest"]["git_commit"], "1" * 40)
        self.assertTrue(package["components"]["files/dinput8.dll"]["matches_manifest_sha256"])
        self.assertFalse(package["components"]["files/bf1bot_patches.txt"]["matches_manifest_sha256"])
        self.assertEqual(package["patch_table"]["rows"], 1)
        self.assertEqual(package["gui_state"]["launch_profile"], "custom")
        self.assertFalse(game["installed_proxy_matches_package"])
        self.assertEqual(game["installation_marker"]["version"], "0.4.1")
        self.assertFalse(game["marker_rows_match_table"])
        self.assertEqual(game["patch_table"]["rows"], 2)
        self.assertEqual(game["configuration"]["bf1bot_tweaks.ini"]["explicit_values"], {
            "elite_kits.enabled": 1, "elite_kits.classes_count": 2, "rules.banned_weapons_count": 2,
            "rules.smoke_sight": "unrecognized"})
        report = json.dumps(result)
        for secret in ("secret", "private-name", "private-value", str(self.root)):
            self.assertNotIn(secret, report)

    def test_private_configuration_game_assets_and_dumps_are_never_opened(self):
        sensitive = [self.write(self.game, n, "CanarySecret") for n in
                     ("config.txt", "MapList.txt", "BF1OFFLINE.exe", "bf1.exe", "navigation.bf1pack", "reports/PrivateDump.dmp")]
        self.write(self.game, "ModData/PrivateAccount/Patch/mods.json", "CanarySecret")
        self.write(self.game, "ModData/BF1Bot-Frontline/Patch/layout.toc", "layout")
        self.write(self.package, "manifest.json", '{"files":{"PrivateAccount":"CanarySecret"},"git_commit":"CanarySecret"}')
        self.write(self.package, "VERSION", "0.4.1+PrivateAccount")
        self.write(self.root, "CrashDumps/BF1OFFLINE.exe.672.dmp", "relevant")
        self.write(self.root, "CrashDumps/PrivateAccount.exe.73.dmp", "unrelated")
        real_open = Path.open

        def checked_open(path, *args, **kwargs):
            self.assertNotIn(path, sensitive)
            self.assertNotIn(path.suffix.lower(), (".dmp", ".mdmp"))
            return real_open(path, *args, **kwargs)

        with mock.patch.object(Path, "open", checked_open):
            report = context.collect_context(self.game, self.package)
        self.assertEqual(report["game"]["components"]["BF1OFFLINE.exe"]["bytes"], len("CanarySecret"))
        self.assertNotIn("config.txt", report["game"]["components"])
        self.assertEqual(report["game"]["frosty"]["other_profile_directories"], 1)
        self.assertEqual(report["game"]["frosty"]["profiles_with_layout"], 1)
        self.assertEqual(report["game"]["crash_dumps"]["reports"]["latest"][0]["bytes"], len("CanarySecret"))
        system_dumps = context._dump_files(self.root, "CrashDumps", system_directory=True)
        self.assertEqual(system_dumps["count_in_scan"], 1)
        self.assertEqual(system_dumps["latest"][0]["bytes"], len("relevant"))
        flat = json.dumps(report)
        for value in ("CanarySecret", "private-player-folder", "PrivateAccount", "PrivateDump", str(self.root)):
            self.assertNotIn(value, flat)

    def test_broken_inputs_limits_and_missing_game_remain_collectable(self):
        self.write(self.package, "manifest.json", b"{bad-json")
        self.write(self.package, "VERSION", "C:\\private-path\n")
        self.write(self.game, "bf1bot_spot.ini", b"x" * (context.TEXT_LIMIT + 1))
        module = self.game / "bf1bot.dll"
        with module.open("wb") as handle:
            handle.truncate(context.HASH_LIMIT + 1)
        first = context.collect_context(None, self.package)
        self.assertIsNone(first["game"])
        self.assertIsNone(first["package"]["version"])
        self.assertEqual(first["package"]["manifest"]["read_status"], "invalid")
        game = context.collect_context(self.game, self.package)["game"]
        self.assertEqual(game["components"]["bf1bot.dll"]["hash_status"], "too_large")
        self.assertEqual(game["components"]["2042LSX.dll"]["status"], "missing")
        self.assertEqual(game["configuration"]["bf1bot_spot.ini"]["read_status"], "too_large")
        self.assertIsNone(game["marker_rows_match_table"])

    def test_directory_links_are_never_traversed(self):
        target = self.root / "elsewhere"
        self.write(target, "BF1OFFLINE.exe.42.dmp", "private")
        self.write(target, "mods.json", "private")
        try:
            (self.game / "reports").symlink_to(target, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"directory symlinks unavailable (errno {error.errno})")
        self.assertEqual(context._dump_files(self.game, "reports"), {"scan_status": "link", "count_in_scan": 0, "latest": []})
        self.assertEqual(context._small(self.game, "reports/mods.json")[0], "link")

    @unittest.skipUnless(os.name == "nt", "Windows Application event query")
    def test_event_access_denied_does_not_expose_exception_or_block_collection(self):
        with mock.patch.object(context.subprocess, "run", side_effect=PermissionError("PrivateUser")) as run:
            result = system_events()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["events"], [])
        self.assertNotIn("PrivateUser", json.dumps(result))
        args, kwargs = run.call_args
        self.assertGreater(kwargs["timeout"], 0)
        self.assertIn("bf1.exe", args[0][3])
        self.assertIn("BF1OFFLINE.exe", args[0][3])

    def test_event_summary_drops_private_payload_unrelated_events_and_modules(self):
        template = ('<Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event"><System>'
                    '<Provider Name="{}"/><EventID>{}</EventID><TimeCreated SystemTime="2026-12-04T21:01:59.1234567Z"/>'
                    '<Computer>PrivateHost</Computer></System><EventData>{}</EventData></Event>')
        def event(provider, eid, fields):
            data = "".join(f'<Data Name="{name}">{value}</Data>' for name, value in fields.items())
            return template.format(provider, eid, data)
        xml = ("<Events>" + event("Application Error", 1000, {"AppName": "BF1OFFLINE.exe",
               "ModuleName": "C:\\Users\\PrivateUser\\KERNELBASE.dll", "ExceptionCode": "c0000005",
               "AppPath": "C:\\PrivatePath"}) +
               event("Windows Error Reporting", 1001, {"EventName": "APPCRASH", "P1": "BF1.exe",
                     "P4": "PrivateUser.dll", "P7": "0XC000001D", "P8": "PrivateToken"}) +
               event("Application Error", 1000, {"AppName": "unrelated.exe", "ModuleName": "ntdll.dll"}) +
               event("Windows Error Reporting", 1001, {"EventName": "OTHER", "P1": "BF1OFFLINE.exe"}) + "</Events>")
        rows = context._event_rows(xml.encode("utf-16"))
        self.assertEqual([r["exception_code"] for r in rows], ["0xc0000005", "0xc000001d"])
        self.assertEqual([r["fault_module"] for r in rows], ["kernelbase.dll", "other_or_unknown"])
        self.assertEqual([r["process"] for r in rows], ["bf1offline.exe", "bf1.exe"])
        self.assertNotIn("Private", json.dumps(rows))
