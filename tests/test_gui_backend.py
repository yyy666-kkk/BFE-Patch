import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from gui import engine, logging_sys as diagnostics, server
from gui.elite_resources import RELEASE_CATEGORY


def write_text(path, text):
    path.write_text(text, encoding="utf-8", newline="")


def upstream_dll_fixture():
    # Only a PE header and padding. No executable code or upstream resources.
    image = bytearray(engine.OFFLINE_MOD_MIN_BYTES)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 60, 0x80)
    struct.pack_into("<IH", image, 0x80, 0x4550, 0x8664)
    struct.pack_into("<HH", image, 0x96, 0x2000, 0x20B)
    struct.pack_into("<I", image, 0xD0, 0x1000000)
    return bytes(image)


def rows_at(rows):
    return {int(row["rva"], 16): row for row in rows}


def frosty_profile(game, name, *titles):
    profile = game / "ModData" / name
    (profile / "Data").mkdir(parents=True, exist_ok=True)
    patch_dir = profile / "Patch"
    patch_dir.mkdir(exist_ok=True)
    (patch_dir / "layout.toc").write_bytes(b"\x82\x0b\x08head\0" + struct.pack("<i", 32) + b"\0")
    mods = [{"name": title, "version": "1.2.0"} for title in titles]
    write_text(patch_dir / "mods.json", json.dumps([{"name": "Other mod", "version": "1.0"}] + mods))
    return profile


def fixture_logs(directory):
    reports = directory / "reports"
    reports.mkdir()
    log = reports / "runtime_42.log"
    write_text(log, """ms=1000 thread=1 setbot_command effective=72
ms=1000 thread=1 bots_spawn_requested result=0
ms=1200 thread=1 grenade_prepare
ms=1300 thread=1 support_begin kind=heal
ms=1400 thread=1 mortar_deploy_begin team_limit=1
ms=1500 thread=1 navigation_goal team=1 index=2 goal=7
ms=2000 thread=1 operations_retreat_phase_begin serial=5
ms=3000 thread=1 navigation_goal team=1 index=2 goal=8
ms=4500 thread=1 navigation_stuck index=2 goal=8 measured_seconds=1.8
ms=4650 thread=1 vault_candidate index=2
ms=4700 thread=1 vault_candidate index=9
ms=4850 thread=1 vault_native_accepted index=2
ms=4900 thread=1 route_local_recovery_begin index=9
ms=5000 thread=1 route_local_recovery_result moved=1
ms=5200 thread=1 navigation_stuck index=3 goal=6 measured_seconds=2.0
ms=5300 thread=1 vault_candidate index=3
ms=5650 thread=1 vault_native_accepted index=3
ms=5700 thread=1 navigation_stuck index=4 goal=6 measured_seconds=2.1
ms=5750 thread=1 vault_candidate index=4
ms=6000 thread=1 operations_defender_spawn_choice objective=4 point=5 front_distance=32.5
ms=6400 thread=1 vault_native_accepted index=4
ms=61000 thread=1 sparta_level_unload_cleanup
""")
    events = (
        (41, "=== dinput8 proxy attach (build 2 / v3.2) ==="),
        (41, "spot_stats total=99 infantry=99 vehicle=0 aa=0"),
        (42, "=== dinput8 proxy attach (build 3 / v3.3) ==="),
        (42, "patch summary: ok=97 fail=0 skipped=0"),
        (42, "spot_config inf=230 veh=650 aa=400 bot_cd=3500 target_cd=5500"),
        (42, "spot_hooks installed=3"),
        (42, "spot_engine ready native_active=0x153DC00"),
        (42, "spot_hooks watchdog intact=3 total=3"),
        (42, "watchdog end: applied=96 failed=1 total=97"),
        (42, "patch 0x227800: REVERTED detected; live code left untouched"),
        (42, "spot_stats total=5 infantry=3 vehicle=1 aa=1"),
        (41, "spot_stats total=99 infantry=99 vehicle=0 aa=0"),
        (42, "spot_stats total=7 infantry=4 vehicle=2 aa=1"),
    )
    write_text(directory / engine.LOG_FILE, "".join(f"[12:00:{i:02d}.000 pid={pid}] {body}\n"
                                                   for i, (pid, body) in enumerate(events)))
    return log


class CompilerTests(unittest.TestCase):
    def test_individual_vehicle_claims_deploy_reload_and_reset(self):
        defaults = engine.default_config()["vehicle_claims"]
        self.assertEqual({key for key, value in defaults.items() if value != 100},
                         {"heavy_tank", "landship", "light_tank", "assault_tank"})
        self.assertEqual({defaults[key] for key in defaults if defaults[key] != 100}, {50})
        self.assertEqual(engine.normalize_config({})["vehicle_claims"], defaults)
        self.assertEqual(engine.load_repo_config()["vehicle_claims"], defaults)
        changes = {"heavy_tank": 0, "landship": 80, "fighter": 23, "stationary_aa": 2}
        config = {"vehicle_claims": changes}
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            tweaks = game / engine.TWEAK_FILE
            old = "[vehicle_claims]\r\nHEAVY_TANK = 65 ; keep\r\nunknown=7\r\n[foreign]"
            tweaks.write_bytes(old.encode("utf-16"))
            result = engine.deploy_to_game_dir(config, game)
            self.assertEqual(engine.load_game_config(game)["config"]["vehicle_claims"], defaults | changes)
            text = tweaks.read_bytes().decode("utf-16")
            self.assertIn("HEAVY_TANK = 0 ; keep\r\nunknown=7\r\n", text)
            self.assertIn("[foreign]", text)
            engine.rollback_backup(game, result["backup_id"])
            self.assertEqual(tweaks.read_bytes(), old.encode("utf-16"))
        for bad in (-1, 101, 1.5, True, "20"):
            with self.subTest(value=bad), self.assertRaises(engine.ConfigError):
                engine.normalize_config({"vehicle_claims": {"fighter": bad}})

    def test_ini_input_and_bot_only_extra_wait(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            engine.deploy_to_game_dir({}, game)
            tweaks = game / engine.TWEAK_FILE
            write_text(tweaks, '[VeHiCle_Claims]\nheavy_tank="0" ; reserved\nlight_tank=-1\n'
                       'fighter=5_0\nlandship=101\n[respawn]\nenabled=0\nseconds=nan\nbot_extra_seconds=7\n')
            config = engine.load_game_config(game)["config"]
            self.assertEqual(config["vehicle_claims"], engine.default_config()["vehicle_claims"] | {"heavy_tank": 0})
            self.assertEqual(config["respawn"]["seconds"], 15)
            self.assertEqual(config["respawn"]["bot_extra_seconds"], 7)
            self.assertEqual(engine.launch_args(game, profile="none"), "")
            config["respawn"]["bot_extra_seconds"] = 9
            engine.deploy_to_game_dir(config, game)
            self.assertEqual(engine.load_game_config(game)["config"]["respawn"]["bot_extra_seconds"], 9)
            self.assertEqual(engine.launch_args(game, profile="none"), "")
            for opt_in in ("0", "False", "invalid"):
                with self.subTest(opt_in=opt_in):
                    write_text(tweaks, f"[respawn]\nenabled=1\nseconds=0\napply_to_bots={opt_in}\n")
                    self.assertEqual(engine.respawn_launch_args(game), "")
            for invalid in (-1, 86401, 1.5):
                with self.subTest(invalid=invalid), self.assertRaises(engine.ConfigError):
                    engine.normalize_config({"respawn": {"bot_extra_seconds": invalid}})

    def test_respawn_options_reach_both_launchers_with_the_selected_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            exe = game / "BF1OFFLINE.exe"
            exe.touch()
            frosty_profile(game, "自选 方案")
            state = game / "state.json"
            write_text(state, json.dumps({"game_dir": str(game), "launch_profile": "custom:自选 方案"}))
            prefix = '-dataPath "ModData/自选 方案"'
            self.assertEqual(engine.respawn_launch_args(game), "")
            for seconds, scale, down in ((0, "0", "0"), (7.5, "0.5", "0.258620689655"),
                                          (30, "2", "1"), (86400, "5760", "1")):
                with self.subTest(seconds=seconds):
                    cfg = {"respawn": {"enabled": True, "seconds": seconds, "apply_to_bots": True}}
                    engine.deploy_to_game_dir(cfg, game)
                    self.assertEqual(engine.load_game_config(game)["config"]["respawn"], engine.normalize_config(cfg)["respawn"])
                    args = f"-Server.SoldierRespawnTimeScale {scale} -SyncedGame.ManDownTimeModifier {down}"
                    with patch.object(server.os, "startfile", create=True) as start, patch.object(server, "STATE_PATH", state):
                        server.launch_offline_game(game, original_resources=True)
                        start.assert_called_once_with(str(exe), arguments=args, cwd=str(game))
                        start.reset_mock()
                        server.launch_from_package(None)
                        start.assert_called_once_with(str(exe), arguments=f"{prefix} {args}", cwd=str(game))
            for cfg in ({"enabled": False, "seconds": 0}, {"enabled": True, "seconds": 30, "apply_to_bots": False}):
                engine.deploy_to_game_dir({"respawn": cfg}, game)
                self.assertEqual(engine.launch_args(game, profile="custom:自选 方案"), prefix)
            for value in (-1, 86401, float("nan"), float("inf"), True):
                with self.subTest(value=value), self.assertRaises(engine.ConfigError):
                    engine.normalize_config({"respawn": {"seconds": value}})

    def test_elite_config_round_trip_and_legacy_ini(self):
        elite = dict(enabled=True, max_per_team=2, respawn_cooldown_s=0, classes="runner, SENTRY")
        built = self.round_trip({"elite_kits": elite})
        self.assertEqual(built["row_count"], 116)
        written = built["files"][engine.TWEAK_FILE]
        self.assertIn("classes=Sentry,Runner", written)
        self.assertIn("[elite_kits]", written)
        self.assertIn("enabled=1", written)
        self.assertNotIn("player_enabled=1", written)
        # 越界值仍然被拒绝
        for values in ({"max_per_team": 257}, {"respawn_cooldown_s": -1}, {"classes": "Unknown"}):
            self.assertFalse(engine.preview_config({"elite_kits": values})["valid"])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (engine.PATCH_FILE, engine.SPOT_FILE):
                write_text(root / name, built["files"][name])
            legacy = "[custom]\r\nkeep=yes\r\n"
            tweaks = root / engine.TWEAK_FILE
            write_text(tweaks, legacy)
            config = engine.parse_config_from_files(root / engine.PATCH_FILE, root / engine.SPOT_FILE)
            self.assertEqual(config["elite_kits"], engine.default_config()["elite_kits"])
            saved = engine.update_tweaks(legacy, config)
            self.assertTrue(saved.startswith(legacy))
            self.assertIn("[elite_kits]\r\nenabled=0", saved)
            write_text(tweaks, "[elite_kits]\nenabled=2\nplayer_enabled=-1\nmax_per_team=500\nclasses=unknown,sentry\n")
            parsed = engine.parse_config_from_files(root / engine.PATCH_FILE, root / engine.SPOT_FILE)
            self.assertEqual(parsed["elite_kits"], dict(enabled=False, player_enabled=False, max_per_team=256,
                                                       respawn_cooldown_s=120, classes="Sentry"))
            self.assertIsNone(engine.elite_launch_profile(root))

    def test_launch_profiles_detect_and_select_frosty_schemes(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            self.assertEqual(engine.elite_launch_args(game), "")
            ai = frosty_profile(game, "BF1Bot-Elite-AI", engine.ELITE_AI_MOD)
            human = frosty_profile(game, "BF1Bot-Elite-Player", engine.ELITE_PLAYER_MOD)
            both = frosty_profile(game, "BF1Bot-Elite-Both", engine.ELITE_AI_MOD, engine.ELITE_PLAYER_MOD)
            for bots, player, profile in ((True, False, ai), (False, True, human), (True, True, both), (False, False, None)):
                cfg = engine.normalize_config({"elite_kits": {"enabled": bots, "player_enabled": player}})
                write_text(game / engine.TWEAK_FILE, engine.update_tweaks("", cfg))
                self.assertEqual(engine.elite_launch_args(game), f'-dataPath "{profile}"' if profile else "")

            for setting in ("max_per_team=0", "max_per_team=257", "classes=", "classes=Sentry Medic"):
                with self.subTest(setting=setting):
                    write_text(game / engine.TWEAK_FILE, f"[elite_kits]\nenabled=1\nplayer_enabled=1\n{setting}\n")
                    self.assertEqual(engine.elite_launch_profile(game), human)
                    write_text(game / engine.TWEAK_FILE, f"[elite_kits]\nenabled=1\n{setting}\n")
                    self.assertIsNone(engine.elite_launch_profile(game))

            # Earlier releases used the Player profile for both mods. It remains usable for this combination only.
            write_text(game / engine.TWEAK_FILE, "[elite_kits]\nenabled=1\nplayer_enabled=1\n")
            manifest = both / "Patch/mods.json"
            entries = engine.read_json(manifest)
            entries[-1]["version"] = "1.3.0"
            write_text(manifest, json.dumps(entries))
            with self.assertRaisesRegex(engine.ConfigError, "版本不一致"):
                engine.elite_launch_profile(game)
            entries[-1]["version"] = "1.2"
            write_text(manifest, json.dumps(entries))
            self.assertEqual(engine.elite_launch_profile(game), both)
            (both / "Patch/layout.toc").write_bytes(b"")
            frosty_profile(game, human.name, engine.ELITE_PLAYER_MOD, engine.ELITE_AI_MOD)
            self.assertEqual(engine.elite_launch_profile(game), human)
            write_text(game / engine.TWEAK_FILE, "[elite_kits]\nplayer_enabled=1\n")
            with self.assertRaisesRegex(engine.ConfigError, "资源组合"):
                engine.elite_launch_profile(game)

    def test_elite_launch_rejects_stale_or_incomplete_frosty_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            write_text(game / engine.TWEAK_FILE, "[elite_kits]\nplayer_enabled=1\n")
            name, title = "BF1Bot-Elite-Player", engine.ELITE_PLAYER_MOD
            profile = frosty_profile(game, name, title)
            manifest = profile / "Patch/mods.json"
            for data in ("{", "{}", "[{}]", "[]", json.dumps([{"name": title}]),
                         json.dumps([{"name": title, "version": "1.0"}]),
                         json.dumps([{"name": title, "version": "1.1.0"}] * 2)):
                with self.subTest(data=data), self.assertRaises(engine.ConfigError):
                    write_text(manifest, data)
                    engine.elite_launch_profile(game)
            for relative in ("Data", "Patch/layout.toc", "Patch/mods.json"):
                with self.subTest(relative=relative), self.assertRaises(engine.ConfigError):
                    frosty_profile(game, name, title)
                    path = profile / relative
                    if path.is_dir():
                        path.rmdir()
                    else:
                        path.unlink()
                    engine.elite_launch_profile(game)
            frosty_profile(game, name, title)
            (game / "Patch").mkdir()
            layout = (profile / "Patch/layout.toc").read_bytes()
            (game / "Patch/layout.toc").write_bytes(layout[:-5] + struct.pack("<i", 33) + b"\0")
            with self.assertRaisesRegex(engine.ConfigError, "补丁版本"):
                engine.elite_launch_profile(game)
            (game / "Patch/layout.toc").write_bytes(layout)
            self.assertEqual(engine.elite_launch_profile(game), profile)
            (game / "Update").mkdir()
            with self.assertRaisesRegex(engine.ConfigError, "Update"):
                engine.elite_launch_profile(game)
            (profile / "Update").mkdir()
            (game / "Patch/initfs_win32").write_bytes(b"initfs")
            with self.assertRaisesRegex(engine.ConfigError, "initfs"):
                engine.elite_launch_profile(game)

    def test_applied_frosty_categories_distinguish_project_and_legacy_resource_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            write_text(game / engine.TWEAK_FILE, "[elite_kits]\nenabled=1\nplayer_enabled=1\n")
            profile = frosty_profile(game, "我的方案", engine.ELITE_AI_MOD, engine.ELITE_PLAYER_MOD)
            manifest = profile / "Patch/mods.json"
            ai, player = engine.read_json(manifest)[1:]
            for category, ai_version, player_version, ready in (
                (RELEASE_CATEGORY, "0.3.0-beta.1", "0.3.0-beta.1", True),
                (RELEASE_CATEGORY, "1.0.0", "1.0.0", True),
                (RELEASE_CATEGORY, "1.2.0+local.1", "1.2.0+local.2", False),
                (RELEASE_CATEGORY, "1.2.0-beta.01", "1.2.0-beta.01", False),
                (RELEASE_CATEGORY, "1.2", "1.2", False),
                ("Gameplay", "1.0.0", "1.0.0", False),
                ("Gameplay", "0.3.0-beta.1", "0.3.0-beta.1", False),
                ("Gameplay", "1.1.0", "1.1.0", False),
                ("Gameplay", "1.2", "1.2.0.0", True),
                ("", "1.2", "1.2.0", True),
                ("Other", "1.2", "1.2", False),
            ):
                with self.subTest(category=category, ai=ai_version, player=player_version):
                    mods = [ai | dict(category=category, version=ai_version), player | dict(category=category, version=player_version)]
                    write_text(manifest, json.dumps(mods))
                    self.assertIs(engine.elite_profile_status(game)["ready"], ready)
            write_text(manifest, json.dumps([ai, player | dict(category=RELEASE_CATEGORY)]))
            with self.assertRaisesRegex(engine.ConfigError, "版本不一致"):
                engine.elite_launch_profile(game)

    def test_custom_elite_profiles_and_deployed_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            cfg = {"elite_kits": {"player_enabled": True}}
            result = engine.deploy_to_game_dir(cfg, game)
            self.assertTrue(result["elite_profile"]["enabled"])
            self.assertFalse(result["elite_profile"]["ready"])
            self.assertEqual(engine.inspect_game_dir(game)["elite_profile"], result["elite_profile"])
            custom = frosty_profile(game, "我的离线方案", engine.ELITE_PLAYER_MOD)
            manifest = custom / "Patch/mods.json"
            entries = engine.read_json(manifest)
            entries[-1]["version"] = "1.1.0"
            write_text(manifest, json.dumps(entries))
            self.assertIn("1.2.0", engine.elite_profile_status(game)["error"])
            frosty_profile(game, custom.name, engine.ELITE_PLAYER_MOD)
            self.assertEqual(engine.elite_profile_status(game), dict(enabled=True, ready=True, profile=custom.name, error=None))
            self.assertFalse(engine.launch_profile_status(game, "auto")["elite_ai_ready"])
            frosty_profile(game, "另一套", engine.ELITE_PLAYER_MOD)
            with self.assertRaisesRegex(engine.ConfigError, "多个"):
                engine.elite_launch_profile(game)
            chosen = frosty_profile(game, "BF1Bot-Elite-Player", engine.ELITE_PLAYER_MOD)
            self.assertEqual(engine.elite_launch_profile(game), chosen)
            legacy_ai = frosty_profile(game, "旧人机", engine.ELITE_AI_MOD)
            manifest = legacy_ai / "Patch/mods.json"
            entries = engine.read_json(manifest)
            entries[-1]["version"] = "1.1.0"
            write_text(manifest, json.dumps(entries))
            result = engine.deploy_to_game_dir({"elite_kits": {"enabled": True}}, game)
            self.assertEqual(result["elite_profile"]["profile"], legacy_ai.name)

    def test_auto_detects_ready_ai_resources_before_enabling_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            write_text(game / engine.TWEAK_FILE, "[elite_kits]\nenabled=0\n")
            self.assertFalse(engine.launch_profile_status(game, "auto")["elite_ai_ready"])
            profile = frosty_profile(game, "BF1Bot-Elite-AI", engine.ELITE_AI_MOD)
            status = engine.launch_profile_status(game, "auto")
            self.assertTrue(status["elite_ai_ready"])
            self.assertTrue(status["ready"])
            self.assertIsNone(status["profile"])
            write_text(game / engine.TWEAK_FILE, "[elite_kits]\nenabled=1\n")
            status = engine.launch_profile_status(game, "auto")
            self.assertEqual(status["profile"], profile.name)
            self.assertFalse(status["custom"])
            self.assertEqual(status["mods"], ["Other mod", engine.ELITE_AI_MOD])
            self.assertEqual(status["third_party_mods"], ["Other mod"])

    def test_custom_profile_mod_inventory_and_elite_ai_readiness_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            name = "真实 战场-2"
            key = f"custom:{name}"
            profile = frosty_profile(game, name)
            manifest = profile / "Patch/mods.json"
            status = engine.launch_profile_status(game, key)
            self.assertTrue(status["ready"] and status["custom"] and status["mods_json_present"])
            self.assertEqual(status["mods"], ["Other mod"])
            self.assertEqual(status["third_party_mods"], ["Other mod"])
            self.assertFalse(status["elite_ai_ready"])
            self.assertEqual(engine.launch_selection(game, key), (name, f'-dataPath "ModData/{name}"'))

            mods = engine.read_json(manifest) + [{"name": engine.ELITE_PLAYER_MOD}, {"name": engine.FRONTLINE_MOD}]
            for ai, ready in (({"category": RELEASE_CATEGORY, "version": "0.4.1"}, True),
                              ({"version": "1.2.0"}, True), ({"category": "Gameplay", "version": "1.0"}, False)):
                with self.subTest(ai=ai):
                    write_text(manifest, json.dumps(mods + [ai | {"name": engine.ELITE_AI_MOD}]))
                    status = engine.launch_profile_status(game, key)
                    self.assertTrue(status["ready"])
                    self.assertIs(status["elite_ai_ready"], ready)
                    self.assertEqual(status["mods"], [m["name"] for m in mods] + [engine.ELITE_AI_MOD])
                    self.assertEqual(status["third_party_mods"], ["Other mod"])

            manifest.unlink()
            status = engine.launch_profile_status(game, key)
            self.assertTrue(status["ready"])
            self.assertFalse(status["mods_json_present"])
            self.assertFalse(status["elite_ai_ready"])
            self.assertEqual((status["mods"], status["third_party_mods"]), ([], []))
            self.assertEqual(engine.launch_selection(game, key), (name, f'-dataPath "ModData/{name}"'))

    def test_custom_profile_requires_current_frosty_layout_and_valid_manifest_if_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            key = "custom:Default"
            profile = frosty_profile(game, "Default")
            (game / "Update").mkdir()
            (game / "Data").mkdir()
            (game / "Patch").mkdir()
            (profile / "Update").mkdir()
            layout = (profile / "Patch/layout.toc").read_bytes()
            (game / "Patch/layout.toc").write_bytes(layout)
            for relative in ("Data/layout.toc", "Patch/initfs_win32"):
                (game / relative).write_bytes(b"base")
                (profile / relative).write_bytes(b"base")
            self.assertTrue(engine.launch_profile_status(game, key)["ready"])

            for relative, reason in (("Data", "Data 或 Update"), ("Update", "Data 或 Update"),
                                     ("Data/layout.toc", "Data/layout.toc"), ("Patch/initfs_win32", "Patch/initfs_win32")):
                with self.subTest(relative=relative):
                    path = profile / relative
                    path.rename(profile / "removed")
                    self.assertIn(reason, engine.launch_profile_status(game, key)["reason"])
                    with self.assertRaisesRegex(engine.ConfigError, reason):
                        engine.launch_selection(game, key)
                    (profile / "removed").rename(path)
            for content, reason in ((b"", "Patch/layout.toc"),
                                    (layout[:-5] + struct.pack("<i", 33) + b"\0", "补丁版本")):
                (profile / "Patch/layout.toc").write_bytes(content)
                with self.assertRaisesRegex(engine.ConfigError, reason):
                    engine.launch_selection(game, key)
            (profile / "Patch/layout.toc").write_bytes(layout)
            for data in ("{", "{}", "[null]", "[{}]", '[{"name":42}]', '[{"name":"Mod", "version":NaN}]'):
                with self.subTest(data=data):
                    write_text(profile / "Patch/mods.json", data)
                    status = engine.launch_profile_status(game, key)
                    self.assertFalse(status["ready"])
                    self.assertTrue(status["mods_json_present"])
                    with self.assertRaisesRegex(engine.ConfigError, "Patch/mods.json"):
                        engine.launch_selection(game, key)

    def test_standalone_launcher_uses_same_profile_without_opening_gui(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "离线 游戏"
            game.mkdir()
            exe = game / "BF1OFFLINE.exe"
            exe.touch()
            state = root / "state.json"
            write_text(state, json.dumps({"game_dir": str(game)}))
            with (patch.object(server, "STATE_PATH", state), patch.object(server.os, "startfile", create=True) as start,
                  patch.object(server, "create_server", side_effect=AssertionError("opened the GUI"))):
                self.assertEqual(server.main(["--launch-game"]), 0)
                start.assert_called_once_with(str(exe), arguments="", cwd=str(game))
                start.reset_mock()
                write_text(game / engine.TWEAK_FILE, "[elite_kits]\nplayer_enabled=1\n")
                self.assertEqual(server.main(["--launch-game"]), 1)
                self.assertEqual(server.main(["--launch-game", "--game-dir", str(root / "missing")]), 1)
                start.assert_not_called()
                profile = frosty_profile(game, "默认方案", engine.ELITE_PLAYER_MOD)
                state.unlink()
                self.assertEqual(server.main(["--launch-game", "--game-dir", str(game)]), 0)
                start.assert_called_once_with(str(exe), arguments=f'-dataPath "{profile}"', cwd=str(game))


    def test_explicit_launch_profiles_select_the_applied_frosty_scheme(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            self.assertEqual(engine.launch_args(game, profile="none"), "")
            status = engine.launch_profile_status(game, "elite")
            self.assertFalse(status["ready"])
            self.assertEqual(status["profile"], engine.ELITE_AI_PROFILE)
            with self.assertRaises(engine.ConfigError):
                engine.launch_args(game, profile="elite")
            for profile, mod in ((engine.ELITE_AI_PROFILE, engine.ELITE_MOD),
                                 (engine.FRONTLINE_PROFILE, engine.FRONTLINE_MOD)):
                directory = frosty_profile(game, profile, mod)
                write_text(directory / "Patch/mods.json", json.dumps([{"name": mod, "category": RELEASE_CATEGORY,
                                                                      "version": "0.4.0-beta.1"}]))
            self.assertTrue(engine.launch_profile_status(game, "elite")["ready"])
            self.assertEqual(engine.launch_args(game, profile="elite"),
                             '-dataPath "ModData/BF1Bot-Elite-AI-PostSpawn"')
            self.assertEqual(engine.launch_args(game, profile="frontline"),
                             '-dataPath "ModData/' + engine.FRONTLINE_PROFILE + '"')
            self.assertEqual(engine.launch_args(game, frontline=True),
                             '-dataPath "ModData/' + engine.FRONTLINE_PROFILE + '"')
            self.assertEqual(engine.launch_args(game, frontline=False), "")

    def test_elite_launch_rejects_old_or_player_profiles_and_requires_frontline(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            def scheme(name, *mods):
                directory = frosty_profile(game, name, *mods)
                write_text(directory / "Patch/mods.json", json.dumps([{"name": mod, "category": RELEASE_CATEGORY,
                                                                      "version": "0.4.0-beta.1"} for mod in mods]))

            scheme("BF1Bot-Elite-AI", engine.ELITE_MOD)
            self.assertFalse(engine.launch_profile_status(game, "elite")["ready"])
            scheme(engine.ELITE_AI_PROFILE, engine.ELITE_MOD, "BF1 Player Elite Menu")
            with self.assertRaisesRegex(engine.ConfigError, "玩家精英兵菜单"):
                engine.launch_args(game, profile="elite")
            combined = "BF1Bot-Elite-AI-PostSpawn-Frontline"
            scheme(combined, engine.ELITE_MOD)
            with self.assertRaisesRegex(engine.ConfigError, engine.FRONTLINE_MOD):
                engine.launch_args(game, profile="elite-frontline")
            scheme(combined, engine.ELITE_MOD, engine.FRONTLINE_MOD)
            self.assertEqual(engine.launch_args(game, profile="elite-frontline"),
                             '-dataPath "ModData/BF1Bot-Elite-AI-PostSpawn-Frontline"')
            self.assertEqual(engine.elite_launch_args(game), "")

    def test_legacy_player_setting_survives_preview_and_ini_round_trip(self):
        cfg = engine.normalize_config({"elite_kits": {"enabled": True, "player_enabled": True}})
        self.assertTrue(cfg["elite_kits"]["player_enabled"])
        self.assertFalse(engine.get_schema()["default_config"]["elite_kits"]["player_enabled"])
        written = engine.update_tweaks("[elite_kits]\nplayer_enabled=0\n", cfg)
        self.assertIn("player_enabled=1", written)

    def test_postspawn_scheme_distinguishes_the_reused_legacy_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            name = engine.ELITE_AI_PROFILE
            profile = frosty_profile(game, name, engine.ELITE_AI_MOD)
            manifest = profile / "Patch/mods.json"
            ai = {"name": engine.ELITE_AI_MOD, "category": "Gameplay", "version": "1.0"}
            write_text(manifest, json.dumps([ai]))
            self.assertIn("重新应用", engine.launch_profile_status(game, "elite")["reason"])
            graph = b"test post-spawn graph"
            digest = hashlib.sha1(graph).digest()
            catalog = profile / "Patch/Win32/installation/mp"
            catalog.mkdir(parents=True)
            header = bytes(0x22c) + b"NyanNyanNyanNyan" + struct.pack("<II", 1, 0)
            (catalog / "cas.cat").write_bytes(header + digest + struct.pack("<4I", 7, len(graph), 0, 4))
            cas = catalog / "cas_04.cas"
            with patch("gui.elite_resources.POSTSPAWN_GRAPH", (digest, len(graph))):
                self.assertFalse(engine.launch_profile_status(game, "elite")["ready"])
                cas.write_bytes(bytes(7) + graph)
                self.assertTrue(engine.launch_profile_status(game, "elite")["ready"])
                write_text(game / engine.TWEAK_FILE, "[elite_kits]\nenabled=1\n")
                self.assertEqual(engine.elite_launch_profile(game), profile)
                cas.write_bytes(bytes(7 + len(graph)))
                self.assertFalse(engine.launch_profile_status(game, "elite")["ready"])
                cas.write_bytes(bytes(7) + graph)
                legacy = profile.with_name("BF1Bot-Elite-AI")
                profile.rename(legacy)
                self.assertFalse(engine.elite_profile_status(game)["ready"])
                legacy.rename(profile)
            write_text(manifest, json.dumps([ai | dict(category=RELEASE_CATEGORY, version="0.3.0-beta.1")]))
            self.assertFalse(engine.launch_profile_status(game, "elite")["ready"])
            write_text(manifest, json.dumps([ai | dict(category=RELEASE_CATEGORY, version="0.4.0-beta.1")]))
            self.assertTrue(engine.launch_profile_status(game, "elite")["ready"])

    def test_default_extensions_and_user_preset_migration(self):
        schema = engine.get_schema()
        self.assertEqual((schema["baseline_rows"], schema["default_patch_count"]), (113, 116))
        self.assertEqual(schema["default_config"]["weapon_extensions"], {"corridor_roof_guard": True})
        for selected in ({}, {"vehicle_goal_hysteresis": True}, {"corridor_roof_guard": True, "vehicle_goal_hysteresis": True}):
            self.assertEqual(self.round_trip({"weapon_extensions": selected})["config"]["weapon_extensions"], selected)
        with tempfile.TemporaryDirectory() as tmp:
            preset = Path(tmp) / "user-legacy.json"
            write_text(preset, json.dumps({"name": "legacy", "description": "", "config": {"elite_kits": {"player_enabled": True}}}))
            migrated = engine._preset(preset, preset.stem, False)["config"]
            self.assertTrue(migrated["elite_kits"]["player_enabled"])
            self.assertEqual(migrated["weapon_extensions"], {})

    def test_defender_reinforcements_round_trip(self):
        cfg = engine.normalize_config({})
        self.assertTrue(cfg["tweak_operations"]["defender_reinforcements"])
        self.assertTrue(engine.get_schema()["tweak_operations"]["defender_reinforcements"]["default"])
        written = engine.update_tweaks("", cfg)
        self.assertIn("[operations]\ndefender_reinforcements=1", written)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_text(root / engine.PATCH_FILE, engine.format_patch_text(engine.compile_patches(engine.default_config())))
            parsed = engine.parse_config_from_files(root / engine.PATCH_FILE, root / engine.SPOT_FILE)
            self.assertTrue(parsed["tweak_operations"]["defender_reinforcements"])
            off = engine.normalize_config({"tweak_operations": {"defender_reinforcements": False}})
            write_text(root / engine.TWEAK_FILE, engine.update_tweaks("", off))
            parsed = engine.parse_config_from_files(root / engine.PATCH_FILE, root / engine.SPOT_FILE)
            self.assertFalse(parsed["tweak_operations"]["defender_reinforcements"])

    def test_ai_weapon_preference_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            patch = root / engine.PATCH_FILE
            ini = root / engine.TWEAK_FILE
            for accuracy, usage in ((0, 0), (42, 73), (65, 150), (100, 200)):
                with self.subTest(accuracy=accuracy, usage=usage):
                    modules = {"mortar_nerf": {"aim_accuracy_pct": accuracy},
                               "fixed_weapons": {"use_frequency_pct": usage}}
                    cfg = engine.normalize_config({"modules": modules})
                    write_text(patch, engine.format_patch_text(engine.compile_patches(cfg)))
                    write_text(ini, engine.update_tweaks("[unrelated]\nkey=1\n", cfg))
                    self.assertIn("key=1", ini.read_text(encoding="utf-8-sig"))
                    readback = engine.load_game_config(root)["config"]["modules"]
                    self.assertEqual(readback["mortar_nerf"]["aim_accuracy_pct"], accuracy)
                    self.assertEqual(readback["fixed_weapons"]["use_frequency_pct"], usage)
            ini.unlink()
            old = engine.load_game_config(root)["config"]["modules"]
            self.assertEqual(old["mortar_nerf"]["aim_accuracy_pct"], 65)
            self.assertEqual(old["fixed_weapons"]["use_frequency_pct"], 150)
            for module, key, n in (("mortar_nerf","aim_accuracy_pct",101),("fixed_weapons","use_frequency_pct",-1)):
                with self.assertRaises(engine.ConfigError):
                    engine.normalize_config({"modules": {module: {key: n}}})

    def test_cpu_and_elite_settings_deploy_and_rollback(self):
        key = "prefer_vcache_or_pcores"
        self.assertEqual(engine.get_schema()["performance"][key]["choices"], ["auto", "soft", "force", "all", "off"])
        for mode in ("auto", "soft", "force", "all", "off"):
            with self.subTest(mode=mode):
                self.round_trip({"performance": {key: mode, "spread_infantry_path_work": mode == "auto"}})
        self.assertFalse(engine.preview_config({"performance": {key: "high"}})["valid"])
        config = engine.normalize_config({
            "elite_kits": {"enabled": True, "max_per_team": 2, "respawn_cooldown_s": 37, "classes": "AntiTank,Runner"},
            "performance": {key: "all"},
        })
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            initial = b"[performance]\r\nPrefer_VCache_Or_PCores = FALSE ; keep\r\nboost_priority=1\r\n[third_party]\r\nkey=123\r\n"
            path = root / engine.TWEAK_FILE
            path.write_bytes(initial)
            (root / engine.PATCH_FILE).write_text(engine.format_patch_text(engine.compile_patches(config)), encoding="utf-8")
            self.assertEqual(engine.load_game_config(root)["config"]["performance"][key], "off")
            result = engine.deploy_to_game_dir(config, root)
            self.assertEqual(engine.load_game_config(root)["config"], config)
            self.assertIn(initial.replace(b"FALSE", b"all").replace(b"boost_priority=1", b"boost_priority=0"),
                          path.read_bytes())
            reset = engine.update_tweaks(path.read_text(), engine.default_config())
            self.assertIn("Prefer_VCache_Or_PCores = auto ; keep", reset)
            engine.rollback_backup(root, result["backup_id"])
            self.assertEqual(path.read_bytes(), initial)

    def test_combat_sight_round_trip(self):
        result = self.round_trip({"rules": {"shotgun_reaction_ms": 400, "smoke_sight": True}})
        tweaks = result["files"][engine.TWEAK_FILE]
        self.assertIn("shotgun_reaction_ms=400", tweaks)
        self.assertIn("smoke_sight=1", tweaks)
        reset = engine.update_tweaks(tweaks, engine.default_config())
        self.assertIn("shotgun_reaction_ms=0", reset)
        self.assertIn("smoke_sight=0", reset)
        self.assertFalse(engine.preview_config({"rules": {"shotgun_reaction_ms": 801}})["valid"])

    def test_infantry_restrictions_round_trip(self):
        rules = {"ban_scout": True, "banned_weapons": "RemingtonM10, U_M1911", "soldier_damage_percent": 200}
        built = self.round_trip({"rules": rules})
        self.assertIn("ban_scout=1", built["files"][engine.TWEAK_FILE])
        self.assertIn("banned_weapons=RemingtonM10,U_M1911", built["files"][engine.TWEAK_FILE])
        self.assertIn("soldier_damage_percent=200", built["files"][engine.TWEAK_FILE])
        for invalid in ({key: True for key in engine.INFANTRY_BANS},
                        {"banned_weapons": "a/b"}, {"banned_weapons": "a,"}):
            self.assertFalse(engine.preview_config({"rules": invalid})["valid"])

    def round_trip(self, config):
        result = engine.preview_config(config)
        self.assertTrue(result["valid"], result["errors"])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, text in result["files"].items():
                write_text(root / name, text)
            map_path = root / engine.MAP_FILE
            parsed = engine.parse_config_from_files(
                root / engine.PATCH_FILE, root / engine.SPOT_FILE, root / engine.MOD_FILE,
                map_path if map_path.is_file() else None)
        self.assertEqual(parsed, engine.normalize_config(config))
        return result

    def test_canonical_default_both_formats(self):
        # Read the committed baseline representation separately from the compiler.
        spec = engine.read_json(engine.PATCHES / "all.json")
        text = (engine.PATCHES / engine.PATCH_FILE).read_text(encoding="utf-8")
        baseline_config = {"weapon_extensions": {}}
        rows = engine.compile_patches(baseline_config)
        self.assertEqual(len(rows), 113)
        self.assertEqual(spec["area"], "all_v3_5")
        self.assertEqual(spec["patches"], rows)
        self.assertEqual(text.splitlines()[0], "# Target BF1BOT v0.3 / patch baseline v3.5 / 113 entries: RVA | EXPECT | BYTES | WHY")
        self.assertIn("# [模块] 翻越阈值优化", text.splitlines())
        self.assertEqual(engine.parse_patch_text(text), rows)
        preview = self.round_trip(baseline_config)
        self.assertEqual(json.loads(preview["files"]["all.json"]), spec)
        self.assertEqual(engine.parse_patch_text(preview["files"][engine.PATCH_FILE]), rows)
        for name in (engine.PATCH_FILE, "all.json"):
            canonical = (engine.PATCHES / name).read_bytes()
            compiled = preview["files"][name].encode("utf-8")
            self.assertEqual(compiled, canonical)
        self.assertEqual(preview["diff"], {"added": [], "removed": [], "changed": [], "unchanged": 113, "no_ops": []})

    def test_all_module_toggles_and_cave_accounting(self):
        counts = dict(dense_contact=4, driver_retry=2, grenades=8, support=9, vehicle_crew=15, autoboard=10, mortar_nerf=10, aircraft_anti_aa=6,
                      dynamic_deploy=10, fixed_weapons=11, frontline_fix=9, stuck_recovery=9, vault_optimization=10)
        self.assertEqual({name: spec["patch_count"] for name, spec in engine.get_schema()["modules"].items()}, counts)
        for off, expected in [(set(), 113), (set(counts), 0), *(({key}, 113 - count) for key, count in counts.items())]:
            with self.subTest(off=off):
                config = {"modules": {key: {"enabled": False} for key in off}, "weapon_extensions": {}}
                result = self.round_trip(config)
                self.assertEqual(result["files"][engine.PATCH_FILE].splitlines()[0],
                                 f"# Target BF1BOT v0.3 / patch baseline v3.5 / {expected} entries: RVA | EXPECT | BYTES | WHY")
                self.assertEqual(result["row_count"], expected)
                cave = result["cave_map"]
                self.assertEqual(cave["size"], 0x227FFF - 0x22725C + 1)
                self.assertEqual(cave["size"], cave["used_bytes"] + cave["free_bytes"])
                if not off:
                    self.assertEqual((cave["used_bytes"], cave["free_bytes"]), (2288, 1204))
                    self.assertEqual([segment for segment in cave["allocations"] if segment["module"] == "vault_optimization"], [
                        {"start_rva": "0x227E20", "end_rva": "0x227E7B", "size": 92, "module": "vault_optimization"},
                        {"start_rva": "0x227E7C", "end_rva": "0x227E8F", "size": 20, "module": "vault_optimization"},
                    ])
                self.assertTrue(off.isdisjoint(segment["module"] for segment in cave["allocations"]))
                positions = sorted((int(s["start_rva"], 16), int(s["end_rva"], 16))
                                   for s in cave["allocations"] + cave["free_gaps"])
                self.assertEqual(positions[0][0], 0x22725C)
                self.assertEqual(positions[-1][1], 0x227FFF)
                self.assertTrue(all(a[1] + 1 == b[0] for a, b in zip(positions, positions[1:])))

    def test_every_parameter_min_max_custom_and_invalid(self):
        for module, parameters in {**engine.PARAMETERS, "spot": engine.SPOT_PARAMETERS}.items():
            for key, spec in parameters.items():
                kind = spec["type"]
                if kind in {"int", "float"}:
                    low, high = spec["min"], spec["max"]
                    custom = (low + high) // 2 if kind == "int" else round(low + (high - low) * 0.37, 3)
                    valid, invalid = (low, high, custom), (low - 1, high + 1, True, "5", float("nan"))
                elif kind == "enum":
                    valid, invalid = spec["choices"], ("unknown", 0, True)
                else:
                    valid, invalid = (False, True), (0, 1, "true")
                for value in valid:
                    with self.subTest(module=module, parameter=key, value=value):
                        config = {"spot": {key: value}} if module == "spot" else {"modules": {module: {key: value}}}
                        self.round_trip(config)
                for value in invalid:
                    with self.subTest(module=module, parameter=key, invalid=value):
                        config = {"spot": {key: value}} if module == "spot" else {"modules": {module: {key: value}}}
                        self.assertFalse(engine.preview_config(config)["valid"])
                        with self.assertRaises(engine.ConfigError):
                            engine.compile_patches(config)

    def test_independent_machine_code_checks(self):
        expected = {36: 0x273570, 38: 0x273574, 40: 0x229158, 50: 0x273588}
        for distance, target in expected.items():
            result = self.round_trip({"modules": {"grenades": {"max_distance_m": distance}}})
            rows = rows_at(json.loads(result["files"]["all.json"])["patches"])
            for rva, length, opcode in [(0x11CF43, 7, "0F 2F 35"), (0x11D219, 9, "F3 44 0F 10 0D")]:
                raw = bytes.fromhex(rows[rva]["bytes"])
                self.assertEqual(raw[:-4], bytes.fromhex(opcode))
                self.assertEqual(rva + length + struct.unpack("<i", raw[-4:])[0], target)
            if distance in (36, 38):
                no_op = 0x11CF43 if distance == 38 else 0x11D219
                self.assertEqual(rows[no_op]["expect"], rows[no_op]["bytes"])
                self.assertEqual(result["diff"]["no_ops"], [f"0x{no_op:X}"])

        rows = rows_at(engine.compile_patches({"modules": {
            "autoboard": {"max_horizontal_m": 12.5, "max_altitude_m": 8, "team_vehicle_cap": 32},
            "fixed_weapons": {"no_target_approach_m": 25, "standby_hold_m": 30, "max_height_diff_m": 10, "allow_heavy_mg": False},
            "mortar_nerf": {"team_limit": 0},
            "stuck_recovery": {"prefer_lateral_detour": False},
        }}))
        for rva, offset, fmt, value in (
            (0x2274C0, 17, "<f", 156.25), (0x22778A, 0, "<f", 8.0), (0x227570, 4, "<b", 32),
            (0x227A80, 18, "<f", 625.0), (0x227AA8, 17, "<f", 900.0), (0x227ACF, 18, "<f", 10.0),
            (0x11DC02, 1, "<I", 0), (0x11E25A, 1, "<I", 0), (0x11E262, 2, "<b", 0),
        ):
            self.assertEqual(struct.unpack_from(fmt, bytes.fromhex(rows[rva]["bytes"]), offset)[0], value)
        self.assertTrue({0x6C9D4, 0x6CC15, 0xD23BE, 0x83DC0, 0x13DD3C, 0x13DD47}.isdisjoint(rows))
        self.assertEqual(rows[0x227DF0]["bytes"], rows_at(engine.baseline_rows())[0x227DF0]["bytes"])

    def test_vault_operand_encodings_and_height_order(self):
        settings = {
            "low_motion_trigger_seconds": 0.51, "low_probe_height_m": 0.44, "low_motion_step_m": 0.033,
            "candidate_min_height_m": 0.31, "candidate_max_height_m": 3.25,
            "success_cooldown_ticks": 55, "probe_retry_ticks": 17,
        }
        result = self.round_trip({"modules": {"vault_optimization": settings}})
        rows = rows_at(json.loads(result["files"]["all.json"])["patches"])
        self.assertEqual(bytes.fromhex(rows[0x227E7C]["bytes"]), struct.pack("<5f", 0.51, 0.44, 0.033, 0.31, 3.25))
        self.assertEqual(bytes.fromhex(rows[0xF5165]["bytes"]), b"\xB9" + struct.pack("<I", 55))
        self.assertEqual(bytes.fromhex(rows[0xF5AFD]["bytes"]), b"\x48\x83\xC1" + struct.pack("<b", 17))
        self.assertEqual(result["diff"]["changed"], ["0xF5165", "0xF5AFD", "0x227E7C"])

        for minimum in (1.8, 2.0):
            with self.subTest(minimum=minimum):
                invalid = {"candidate_min_height_m": minimum, "candidate_max_height_m": 1.8}
                with self.assertRaisesRegex(engine.ConfigError, "candidate_min_height_m must be less than"):
                    engine.compile_patches({"modules": {"vault_optimization": invalid}})
                rows = engine.baseline_rows()
                pool = rows_at(rows)[0x227E7C]
                data = bytearray.fromhex(pool["bytes"])
                struct.pack_into("<2f", data, 12, minimum, 1.8)
                pool["bytes"] = data.hex(" ").upper()
                checked = engine.validate_patch_table(rows)
                self.assertFalse(checked["valid"])
                self.assertIn("candidate_min_height_m must be less than", checked["errors"][0])

    def test_legacy_97_row_files_load_without_vault(self):
        text = (engine.PATCHES / engine.PATCH_FILE).read_text(encoding="utf-8")
        legacy, header, _ = text.partition("\n# [模块] 翻越阈值优化\n")
        self.assertTrue(header)
        self.assertEqual(len(engine.parse_patch_text(legacy)), 97)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for version in ("v3.2", "v3.3"):
                with self.subTest(version=version):
                    _, newline, rows = legacy.partition("\n")
                    write_text(root / engine.PATCH_FILE, f"# BF1BOT v0.3 / {version} / 97 entries: RVA | EXPECT | BYTES | WHY" + newline + rows)
                    config = engine.parse_config_from_files(root / engine.PATCH_FILE, root / engine.SPOT_FILE)
                    self.assertFalse(config["modules"]["vault_optimization"]["enabled"])
                    self.assertTrue(all(settings["enabled"] for name, settings in config["modules"].items()
                                        if name not in {"vault_optimization", "dense_contact", "driver_retry"}))
                    self.assertEqual(engine.compile_patches(config), engine.parse_patch_text(legacy))

    def test_bad_table_overlap_bytes_and_atomicity(self):
        baseline = engine.baseline_rows()
        overlap = baseline + [{"rva": "0x227803", "expect": "00", "bytes": "90"}]
        self.assertIn("overlapping", " ".join(engine.validate_patch_table(overlap)["errors"]))
        for rva in (0x227800, 0x227741, 0x6CBD9, 0x227DB5, 0x11D2D5, 0xF5A49, 0x227E7C):
            rows = [row for row in baseline if int(row["rva"], 16) != rva]
            self.assertFalse(engine.validate_patch_table(rows)["valid"])
        for expect, data in [("00", "123"), ("00", "90 90"), ("00 " * 97, "90 " * 97), ("?0", "00")]:
            with self.subTest(expect=expect, data=data):
                self.assertFalse(engine.validate_patch_table([dict(baseline[0], expect=expect, bytes=data)])["valid"])
        redirect = copy.deepcopy(baseline)
        row = rows_at(redirect)[0x11EFE0]
        row["bytes"] = "F3 0F 10 05 1C 88 10 00"
        self.assertFalse(engine.validate_patch_table(redirect)["valid"])
        inconsistent = copy.deepcopy(baseline)
        rows_at(inconsistent)[0x7D4E1]["bytes"] = "83 FE 04"
        self.assertFalse(engine.validate_patch_table(inconsistent)["valid"])

    def test_stock_optional_rows_and_dormant_parameter_round_trip(self):
        rows = engine.baseline_rows()
        for rva in (0x11D2CB, 0x11D2D5):
            row = rows_at(rows)[rva]
            row["bytes"] = row["expect"]
        self.assertTrue(engine.validate_patch_table(rows)["valid"])
        result = self.round_trip({"modules": {
            "autoboard": {"enabled": False, "max_horizontal_m": 6.375},
            "vault_optimization": {"enabled": False, "probe_retry_ticks": 27},
        }})
        self.assertIn("dormant parameters", result["files"][engine.PATCH_FILE])
        self.assertEqual(result["row_count"], 96)

    def test_random_bot_names_round_trip_and_old_presets(self):
        config = engine.default_config()
        del config["rules"]
        self.assertFalse(self.round_trip(config)["config"]["rules"]["random_bot_names"])
        config["rules"] = {"random_bot_names": True}
        self.assertIn("random_bot_names=1", self.round_trip(config)["files"][engine.TWEAK_FILE])
        existing = "[Rules]\r\nRandom_Bot_Names = 1 ; keep\r\nother=9\r\n"
        disabled = engine.update_tweaks(existing, engine.default_config())
        self.assertIn(existing.replace("= 1", "= 0"), disabled)

    def test_shipped_sources_stay_python_310_compatible(self):
        # The release bundles 3.14, but running from sources on 3.10 must work too:
        # the launcher prints a single readable line instead of an ImportError.
        GUI = engine.GUI
        forbidden = ("from datetime import UTC", "import tomllib", "from tomllib",
                     "ExceptionGroup", "TaskGroup", "typing.Self")
        for path in sorted(GUI.glob("*.py")) + [GUI.parent / "tools" / "verify_runtime_log.py"]:
            text = path.read_text("utf-8")
            for token in forbidden:
                with self.subTest(path=path.name, token=token):
                    self.assertNotIn(token, text)
        server = (GUI / "server.py").read_text("utf-8")
        self.assertIn("sys.version_info < (3, 10)", server)

    def test_banned_weapon_list_has_no_small_cap(self):
        many = [f"U_Weapon{i}" for i in range(200)]
        result = self.round_trip({"rules": {"banned_weapons": ",".join(many)}})
        self.assertIn("banned_weapons=" + ",".join(many), result["files"][engine.TWEAK_FILE])
        self.assertEqual(engine.normalize_config({"rules": {"banned_weapons": " U_A , U_A,U_B "}})["rules"]["banned_weapons"],
                         "U_A,U_B")
        over = ",".join(f"U_W{i}" for i in range(engine.MAX_BANNED_WEAPONS + 1))
        self.assertFalse(engine.preview_config({"rules": {"banned_weapons": over}})["valid"])

    def test_banned_gadget_list_round_trip(self):
        result = self.round_trip({"rules": {"banned_gadgets": "FlareGun, Mortar,Syringe"}})
        self.assertIn("banned_gadgets=FlareGun,Mortar,Syringe", result["files"][engine.TWEAK_FILE])
        # Defaults stay unwritten so an untouched tweaks file keeps its shape.
        self.assertNotIn("banned_gadgets", self.round_trip({"rules": {}})["files"][engine.TWEAK_FILE])
        # Gadgets are a separate list from the primary/sidearm one.
        self.assertEqual(engine.normalize_config({"rules": {"banned_gadgets": "U_Mortar_HE"}})["rules"]["banned_weapons"], "")
        for invalid in ("bad/id", "a,", ",".join(f"G{i}" for i in range(engine.MAX_BANNED_GADGETS + 1))):
            with self.subTest(invalid=invalid[:24]):
                self.assertFalse(engine.preview_config({"rules": {"banned_gadgets": invalid}})["valid"])

    def test_operations_tickets_round_trip(self):
        operations = {"InitialTickets": 250, "Battalion2Tickets": 300, "SectorMinimumTickets": 0}
        result = self.round_trip({"operations": operations})
        mod = result["files"][engine.MOD_FILE]
        self.assertIn("[Operations]", mod)
        self.assertIn("InitialTickets=250", mod)
        self.assertIn("Battalion3Tickets=-1", mod)
        self.assertTrue(engine.operations_active(engine.normalize_config({"operations": operations})["operations"]))
        self.assertFalse(engine.operations_active(engine.default_config()["operations"]))
        self.assertEqual(engine.parse_operations("[operations]\r\ninitialtickets = many\r\n"),
                         engine.defaults(engine.OPERATIONS_PARAMETERS))
        self.assertEqual(engine.parse_operations("[Operations]\r\nInitialTickets = 250 ; keep\r\n")["InitialTickets"], 250)
        # Native reader: -1 or 1..65535 for battalion counts, -1 or 0..65535 for budgets.
        for key in ("InitialTickets", "Battalion2Tickets", "Battalion3Tickets", "Battalion4Tickets"):
            self.assertEqual(engine.normalize_config({"operations": {key: -1}})["operations"][key], -1)
            self.assertEqual(engine.normalize_config({"operations": {key: 65535}})["operations"][key], 65535)
            for bad in (0, 65536, -2):
                with self.subTest(key=key, bad=bad):
                    self.assertFalse(engine.preview_config({"operations": {key: bad}})["valid"])
        for key in ("SectorMinimumTickets", "RetreatKillTickets"):
            self.assertEqual(engine.normalize_config({"operations": {key: 0}})["operations"][key], 0)
            self.assertFalse(engine.preview_config({"operations": {key: 65536}})["valid"])
        self.assertEqual(engine.parse_operations("[Operations]\r\nInitialTickets=0\r\n")["InitialTickets"], -1)
        self.assertEqual(engine.parse_operations("[Operations]\r\nInitialTickets=65535\r\n")["InitialTickets"], 65535)

    def test_map_list_mode_is_written_only_when_requested(self):
        original = ("Levels/MP/MP_Amiens/MP_Amiens;Conquest0;2\r\n"
                    "Levels/MP/MP_Argonne/MP_Argonne;Conquest0;1\r\n").encode("utf-8")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / engine.MOD_FILE).write_bytes(b"[Bots]\r\nCount=0\r\n")
            (root / engine.MAP_FILE).write_bytes(original)
            self.assertEqual(engine.parse_map_list(original.decode())["mode"], "Conquest0")
            result = engine.deploy_to_game_dir({"map_list": {"mode": "Breakthrough0"}}, root)
            self.assertIn(engine.MAP_FILE, result["written"])
            text = (root / engine.MAP_FILE).read_text("utf-8")
            self.assertIn("MP_Amiens;Breakthrough0;2", text)
            self.assertIn("MP_Argonne;Breakthrough0;1", text)
            self.assertEqual(engine.load_game_config(root)["config"]["map_list"]["mode"], "Breakthrough0")
            engine.rollback_backup(root, result["backup_id"])
            self.assertEqual((root / engine.MAP_FILE).read_bytes(), original)
            quiet = engine.deploy_to_game_dir(engine.default_config(), root)
            self.assertNotIn(engine.MAP_FILE, quiet["written"])
            self.assertEqual((root / engine.MAP_FILE).read_bytes(), original)
            with self.subTest("round trip"):
                self.round_trip({"map_list": {"mode": "Breakthrough0"}})

    def test_bot_switch_list_matches_the_module_key_table(self):
        # Every name below has a direct code reference in the decrypted AI module.
        expected = ("Combat", "Grenades", "Mortars", "BayonetCharge", "Support", "ArmorResponse",
                    "DefenderCounterattack", "Vehicles", "VehicleDeploy", "VehicleDrive", "Aircraft", "AircraftCombat",
                    "Cavalry", "Behemoths", "WaterTransport", "Squad", "AutoBoard", "Navigate", "Traverse",
                    "SwimAssault", "MajorRoutes")
        self.assertEqual(engine.BOT_SWITCHES, expected)
        self.assertEqual(engine.BOT_COUNT_KEY, "Count")
        schema = engine.get_schema()["mod_config"]["bots_switches"]
        self.assertEqual(tuple(schema), expected)

    def test_operations_deploy_without_mod_config_flag(self):
        source = ("# comment\r\n[Player]\r\nName=Tester\r\n[Bots]\r\nCount=0\r\n"
                  "[Operations]\r\n# 行动模式兵力\r\nInitialTickets=-1\r\nBattalion2Tickets=-1\r\n")
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            game.mkdir()
            (game / engine.MOD_FILE).write_bytes(source.encode("utf-8"))
            result = engine.deploy_to_game_dir({"operations": {"InitialTickets": 420}}, game)
            self.assertIn(engine.MOD_FILE, result["written"])
            text = (game / engine.MOD_FILE).read_text("utf-8")
            self.assertIn("InitialTickets=420", text)
            self.assertIn("Battalion2Tickets=-1", text)
            self.assertIn("Count=0", text)
            self.assertIn("# 行动模式兵力", text)
            self.assertEqual(engine.load_game_config(game)["config"]["operations"]["InitialTickets"], 420)
            engine.rollback_backup(game, result["backup_id"])
            self.assertEqual((game / engine.MOD_FILE).read_bytes(), source.encode("utf-8"))
            quiet = engine.deploy_to_game_dir(engine.default_config(), game)
            self.assertNotIn(engine.MOD_FILE, quiet["written"])
            self.assertEqual((game / engine.MOD_FILE).read_bytes(), source.encode("utf-8"))

    def test_names_deploy_to_an_existing_proxy_install(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            game.mkdir()
            source = Path(temp) / engine.PROXY_FILE
            old = b"old dinput8 proxy attach"
            new = b"new dinput8 proxy attach"
            source.write_bytes(new)
            target = game / engine.PROXY_FILE
            target.write_bytes(old)
            config = {"rules": {"random_bot_names": True}}
            with patch.object(engine, "PROXY_OVERRIDE", source):
                self.assertFalse(engine._proxy_update_available(game))
                (game / "bf1bot.dll").write_bytes(upstream_dll_fixture())
                self.assertTrue(engine.inspect_game_dir(game)["proxy_update_available"])
                engine.deploy_to_game_dir(config, game, {"copy_proxy_dll": False})
                self.assertEqual(target.read_bytes(), old)
                result = engine.deploy_to_game_dir(config, game)
                self.assertEqual(target.read_bytes(), new)
                self.assertTrue(engine.load_game_config(game)["config"]["rules"]["random_bot_names"])
                self.assertFalse(engine.inspect_game_dir(game)["proxy_update_available"])
                engine.rollback_backup(game, result["backup_id"])
                self.assertEqual(target.read_bytes(), old)
                target.write_bytes(b"original game module")
                self.assertFalse(engine._proxy_update_available(game))

    def test_older_console_cannot_deploy_its_proxy_over_a_newer_semver(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            game.mkdir()
            source = Path(temp) / engine.PROXY_FILE
            source.write_bytes(b"old dinput8 proxy attach")
            target = game / engine.PROXY_FILE
            newer = b"new dinput8 proxy attach"
            target.write_bytes(newer)
            (game / "bf1bot.dll").write_bytes(upstream_dll_fixture())
            marker = game / "bf1bot_patch_version.txt"
            with patch.object(engine, "PROXY_OVERRIDE", source), patch.object(engine, "RELEASE_VERSION", "v0.4.0-beta.1"):
                for value in ("0.4.0-beta.10", "0.4.0", "3.6.14"):
                    with self.subTest(installed=value):
                        write_text(marker, f"version={value}\nversion_scheme=semver\n")
                        status = engine.inspect_game_dir(game)
                        self.assertEqual(status["installed_version"], value)
                        self.assertTrue(status["proxy_downgrade_blocked"])
                        self.assertFalse(status["proxy_update_available"])
                        self.assertFalse(engine._proxy_update_available(game))
                        with self.assertRaisesRegex(engine.ConfigError, "新版补丁包"):
                            engine.deploy_to_game_dir({}, game, {"copy_proxy_dll": True})
                        self.assertFalse((game / engine.VANILLA_DIR).exists())
                for options in (None, {"copy_proxy_dll": False}):
                    result = engine.deploy_to_game_dir({}, game, options)
                    self.assertNotIn(engine.PROXY_FILE, result["written"])
                    self.assertEqual(target.read_bytes(), newer)
                for legacy_or_same in ("version=3.6.14\n", "version=0.4.0-beta.1+other\nversion_scheme=semver\n"):
                    write_text(marker, legacy_or_same)
                    self.assertFalse(engine.inspect_game_dir(game)["proxy_downgrade_blocked"])
                    self.assertTrue(engine._proxy_update_available(game))

    def test_mortar_repo_deploy_rollback_preserve_bytes(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(engine, "PATCHES", Path(temp)):
            root = Path(temp)
            game = root / "game"
            game.mkdir()
            path = root / engine.TWEAK_FILE
            src = "; 保留注释\r\n[vehicles]\r\nunstuck_trigger_ms=1234\r\n[performance]\nfuture=7\n[mortar]\r\nEnabled = 1 ; keep\r\npost_shot_ticks=128\r\n"
            path.write_bytes(src.encode("utf-16"))
            game_path = game / engine.TWEAK_FILE
            before = b"\xef\xbb\xbf[unknown]\nraw=\xfe\n"
            game_path.write_bytes(before)
            config = engine.default_config()
            (root / engine.PATCH_FILE).write_text(engine.format_patch_text(engine.compile_patches(config)), "utf8")
            config = engine.load_repo_config()
            self.assertEqual(config["modules"]["mortar_nerf"]["post_shot_ticks"], 127)
            config["mortar_enabled"] = False
            config["modules"]["mortar_nerf"]["team_limit"] = 4
            engine.save_repo(config)
            elite_default = "[elite_kits]\nenabled=0\nplayer_enabled=0\nmax_per_team=1\nrespawn_cooldown_s=120\nclasses=Sentry,Flamethrower\n"
            aircraft_default = "[aircraft]\nfixed_aa_pause_ticks=24\n"
            operations_default = "[operations]\ndefender_reinforcements=1\n"
            expected = (src.replace("= 1 ;", "= 0 ;").replace("=128", "=127")
                        + aircraft_default.replace("\n", "\r\n")
                        + operations_default.replace("\n", "\r\n") + elite_default.replace("\n", "\r\n"))
            self.assertEqual(path.read_bytes(), expected.encode("utf-16"))
            self.assertEqual(engine.load_repo_config(), config)
            result = engine.deploy_to_game_dir(config, game)
            self.assertEqual(game_path.read_bytes(), before + b"[mortar]\nenabled=0\npost_shot_ticks=127\n"
                             + aircraft_default.encode("ascii") + operations_default.encode("ascii")
                             + elite_default.encode("ascii"))
            self.assertEqual(engine.load_game_config(game)["config"], config)
            engine.rollback_backup(game, result["backup_id"])
            self.assertEqual(game_path.read_bytes(), before)

    def test_save_and_reset_uses_immutable_snapshot(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(engine, "PATCHES", Path(temp)):
            custom = {"modules": {"support": {"enabled": False}, "grenades": {"max_distance_m": 50}}}
            self.assertEqual(engine.save_repo(custom)["row_count"], 104)
            root = Path(temp)
            loaded = engine.parse_config_from_files(root / engine.PATCH_FILE, root / engine.SPOT_FILE)
            self.assertEqual(loaded, engine.normalize_config(custom))
            engine.save_repo({})
            self.assertEqual(engine.read_json(root / "all.json")["patches"], engine.baseline_rows())

    def test_all_builtin_presets_round_trip(self):
        presets = engine.list_presets()
        self.assertEqual(tuple(p["id"] for p in presets if p["builtin"]), engine.BUILTINS)
        for preset in presets:
            if preset["builtin"]:
                with self.subTest(preset=preset["id"]):
                    result = self.round_trip(preset["config"])
                    self.assertEqual(result["config"]["modules"]["vault_optimization"]["enabled"], preset["id"] != "stock_gameplay")
        default = next(preset for preset in presets if preset["id"] == "v34_default")
        self.assertEqual(default["name"], "推荐全开（默认）")
        self.assertEqual(default["config"] | {"mod_config": engine.default_config()["mod_config"]}, engine.default_config())
        self.assertEqual(default["config"]["mod_config"]["AimErrorPercent"], 100)
        self.assertTrue(default["config"]["spot"]["enable_auto_spot"])

    def test_weapon_registry_discovery_round_trip_and_dependencies(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(engine, "PATCHES", Path(temp)):
            root = Path(temp) / "extensions"
            root.mkdir()
            entry = {
                "id": "primary_weapon_rules", "title": "Synthetic extension", "requires_modules": ["support"],
                "requires_rows": ["0x227800"],
                "patches": [{"rva": "0x222222", "expect": "?? 90", "bytes": "90 ??"}],
            }
            write_text(root / "test.json", engine.json_text(entry))
            slots = {item["id"]: item for item in engine.get_schema()["weapon_extensions"]}
            self.assertEqual(slots["primary_weapon_rules"]["status"], "available")
            self.assertEqual(slots["secondary_weapon_rules"]["status"], "reserved")
            selected = {"weapon_extensions": {"primary_weapon_rules": True}}
            self.assertEqual(self.round_trip(selected)["row_count"], 114)
            selected["modules"] = {"support": {"enabled": False}}
            self.assertFalse(engine.preview_config(selected)["valid"])

    def test_spot_ini_backwards_compatibility_and_clamps(self):
        default = engine.default_config()["spot"]
        self.assertEqual(engine.parse_spot_ini("[bf1bot]\nenable_auto_spot=1\n"), default)
        self.assertEqual(engine.parse_spot_ini(""), default | {"enable_auto_spot": False})
        self.assertEqual(engine.parse_spot_ini("""
[BF1Bot]
enable_auto_spot = 1
spot_infantry_range_m = -5
spot_vehicle_range_m = 999 ; too high
spot_aa_range_m = garbage
spot_bot_cooldown_ms = 999
spot_target_cooldown_ms = 999999999999999999
"""), default | {"spot_infantry_range_m": 30, "spot_vehicle_range_m": 800,
                 "spot_bot_cooldown_ms": 1000, "spot_target_cooldown_ms": 30000})
        custom = default | {"enable_auto_spot": False, "spot_infantry_range_m": 342,
                            "spot_vehicle_range_m": 798, "spot_aa_range_m": 123,
                            "spot_bot_cooldown_ms": 30000, "spot_target_cooldown_ms": 1000}
        self.assertEqual(engine.parse_spot_ini(engine.format_spot_ini(custom)), custom)

    def test_mod_config_writes_the_keys_the_module_reads(self):
        # The AI module reads [Bots] Count; a root "bots=" line is only a migration hint.
        self.assertEqual(engine.parse_mod_config("bots=63\r\n[Bots]\r\nSupport=1\r\n")["bots"], None)
        self.assertEqual(engine.parse_mod_config("[Bots]\r\nCount=7\r\n")["bots"], 7)
        self.assertIsNone(engine.parse_mod_config("[Bots]\r\nSupport=1\r\n")["bots"])
        old = "\ufeff; intro\r\n BoTs = 90  # legacy, ignored by the module\r\nopaque?\r\n[Bots]\r\nCount=12\r\nSupport=off\r\nCustom=1\r\n[Other]\r\nbots=17"
        value = engine.parse_mod_config(old)
        self.assertEqual(value["bots"], 12)
        self.assertIs(value["bots_switches"]["Support"], False)
        value.update(bots=255)
        value["bots_switches"].update(Support=True, Aircraft=False)
        expected = old.replace("Count=12", "Count=255").replace(
            "Support=off", "Support=1").replace("[Other]", "Aircraft=0\r\n[Other]")
        actual = engine.update_mod_config(old, value)
        self.assertEqual(actual, expected)
        self.assertEqual(engine.parse_mod_config(actual), value)
        self.assertEqual(engine.update_mod_config(old, {}), old)
        raw = b"\xff\xfe" + old[1:].encode("utf-16-le")
        self.assertEqual(engine._ini_update_bytes(raw, value, engine.update_mod_config), b"\xff\xfe" + expected[1:].encode("utf-16-le"))
        bad = {"mod_config": {"bots": 256}}
        self.assertFalse(engine.preview_config(bad)["valid"])


class GameDirectoryTests(unittest.TestCase):
    def test_first_gui_deploy_cannot_overwrite_only_upstream_dll(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / "BF1OFFLINE.exe").touch()
            active = game / engine.PROXY_FILE
            original = upstream_dll_fixture()
            active.write_bytes(original)
            with self.assertRaisesRegex(engine.ConfigError, "一键安装"):
                engine.deploy_to_game_dir({}, game, {"copy_proxy_dll": True})
            self.assertEqual(set(p.name for p in game.iterdir()), {"BF1OFFLINE.exe", engine.PROXY_FILE})
            engine.check_launch_proxy_layout(game)  # The standalone upstream mod can launch.
            result = engine.deploy_to_game_dir({}, game)
            self.assertTrue(result["proxy_install_hint"])
            self.assertNotIn(engine.PROXY_FILE, result["written"])
            self.assertEqual(active.read_bytes(), original)
            self.assertFalse(engine.inspect_game_dir(game)["proxy_update_available"])

    def test_launch_layout_distinguishes_missing_and_renamed_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            active, upstream = game / engine.PROXY_FILE, game / "bf1bot.dll"
            active.write_bytes(b"test dinput8 proxy attach")
            for candidate in (None, b"", active.read_bytes(), bytes(engine.OFFLINE_MOD_MIN_BYTES)):
                with self.subTest(length=None if candidate is None else len(candidate)):
                    if candidate is not None:
                        upstream.write_bytes(candidate)
                    with self.assertRaisesRegex(engine.ConfigError, "bf1bot.dll"):
                        engine.check_launch_proxy_layout(game)
                    with self.assertRaisesRegex(engine.ConfigError, "一键安装"):
                        engine.deploy_to_game_dir({}, game, {"copy_proxy_dll": True})
            upstream.write_bytes(upstream_dll_fixture())
            engine.check_launch_proxy_layout(game)
            active.unlink()
            with self.assertRaisesRegex(engine.ConfigError, "缺少.*dinput8.dll"):
                engine.check_launch_proxy_layout(game)
            upstream.unlink()
            write_text(game / "bf1bot_patch_version.txt", "version=0.4.1\nversion_scheme=semver\n")
            with self.assertRaisesRegex(engine.ConfigError, "缺少.*dinput8.dll"):
                engine.check_launch_proxy_layout(game)

    def test_deploy_inspect_rollback_and_do_not_modify_protected_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            protected = {name: f"protected {name}".encode() for name in
                         ("BF1OFFLINE.exe", "bf1bot.dll", "2042LSX.dll", "navigation.bf1pack")}
            protected["bf1bot.dll"] = upstream_dll_fixture()
            prior = {engine.TWEAK_FILE: b"[performance]\r\nboost_priority=1\r\n", engine.PATCH_FILE: b"previous patches\r\n", engine.SPOT_FILE: b"[BF1Bot]\r\n",
                     engine.MOD_FILE: b"\xef\xbb\xbf; original\r\nbots=33\r\nuntouched=\xfe\r\n",
                     engine.PROXY_FILE: b"previous proxy"}
            for name, data in (prior | protected).items():
                (root / name).write_bytes(data)
            proxy = root / "build"
            proxy.mkdir()
            (proxy / engine.PROXY_FILE).write_bytes(b"new proxy")
            fixture_logs(root)
            config = {"mod_config": {"bots": 99}}
            with patch.object(engine, "PROXY", proxy):
                result = engine.deploy_to_game_dir(config, root, {"copy_proxy_dll": True, "write_mod_config": True})
            self.assertEqual(set(result["written"]), set(prior))
            self.assertEqual((root / engine.PROXY_FILE).read_bytes(), b"new proxy")
            updated = (root / engine.MOD_FILE).read_bytes()
            self.assertIn(b"Count=99\r\n", updated)
            self.assertIn(b"untouched=\xfe\r\n", updated)
            state = engine.inspect_game_dir(root)
            self.assertEqual(state["patch_log"]["watchdog"]["applied"], 96)
            self.assertEqual(state["runtime_logs"][0]["pid"], 42)
            self.assertEqual(state["backups"], engine.list_backups(root))
            backup = root / engine.BACKUP_ROOT / result["backup_id"]
            for name, data in prior.items():
                self.assertEqual(engine._backup_file(backup, name, True).read_bytes(), data)
            engine.rollback_backup(root, result["backup_id"])
            for name, data in (prior | protected).items():
                self.assertEqual((root / name).read_bytes(), data)

    def test_deploy_absent_files_invalid_config_and_partial_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(engine.ConfigError):
                engine.deploy_to_game_dir({"modules": {"grenades": {"min_targets": 5}}}, root)
            self.assertEqual(list(root.iterdir()), [])
            result = engine.deploy_to_game_dir({}, root)
            self.assertFalse((root / engine.MOD_FILE).exists())
            with self.assertRaises(engine.ConfigError):
                engine.rollback_backup(root, "../etc")
            engine.rollback_backup(root, result["backup_id"])
            self.assertFalse((root / engine.PATCH_FILE).exists())
            self.assertFalse((root / engine.SPOT_FILE).exists())
            original_write = engine._atomic_write

            def fail_once(path, data):
                if path == root / engine.SPOT_FILE:
                    raise PermissionError("test write failure")
                original_write(path, data)

            prior = b"previous patch file"
            (root / engine.PATCH_FILE).write_bytes(prior)
            with patch.object(engine, "_atomic_write", side_effect=fail_once):
                with self.assertRaisesRegex(engine.ConfigError, "backup available"):
                    engine.deploy_to_game_dir({}, root, {"write_mod_config": True})
            self.assertEqual((root / engine.PATCH_FILE).read_bytes(), prior)
            self.assertFalse((root / engine.MOD_FILE).exists())
            self.assertEqual(len(engine.list_backups(root)), 2)

    def test_deploy_explicit_creation_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = engine.deploy_to_game_dir({"mod_config": {"bots": 16}}, root, {"write_mod_config": True})
            self.assertEqual((root / engine.MOD_FILE).read_bytes(), b"[Bots]\nCount=16\n")
            rolled = engine.rollback_backup(root, result["backup_id"])
            self.assertEqual(set(rolled["removed"]), {engine.PATCH_FILE, engine.SPOT_FILE, engine.MOD_FILE, engine.TWEAK_FILE})
            self.assertFalse((root / engine.MOD_FILE).exists())

    def test_mixed_revision_logs_select_last_attachment_and_reset_reused_pid(self):
        events = (
            (55696, "=== dinput8 proxy attach (build 3 / v3.3) ==="),
            (55696, "patch summary: ok=107 fail=0 skipped=0"),
            (18528, "=== dinput8 proxy attach revision=previous ==="),
            (18528, "spot_stats total=99 infantry=99 vehicle=0 aa=0"),
            (18528, "=== dinput8 proxy attach revision=443aea654fb6 ==="),
            (18528, "elite_startup ai_enabled=1 player_enabled=1 data_path_arg=0"),
            (18528, "patch summary: ok=113 fail=0 skipped=0"),
            (18528, "elite_deployment companion_missing_mask=31 ordinary_deployment=1"),
            (55696, "watchdog end: applied=107 failed=0 total=107"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / engine.LOG_FILE
            rows = [f"[12:00:{i:02d}.000 pid={pid}] {msg}\n" for i, (pid, msg) in enumerate(events)]
            path.write_text("".join(rows), encoding="utf-8-sig")
            current = engine.read_patch_log(path)
            self.assertEqual(current, engine.read_patch_log(path, 18528))
            self.assertEqual((current["pid"], current["revision"], current["patch_summary"]["ok"]), (18528, "443aea654fb6", 113))
            self.assertEqual(current["elite_startup"]["data_path_arg"], 0)
            self.assertEqual(current["elite_deployment"]["companion_missing_mask"], 31)
            self.assertEqual(current["spot_stats_samples"], [])
            self.assertEqual(engine.read_patch_log(path, 55696)["build"], 3)
            with path.open("a", encoding="utf-8") as f:
                f.write("[12:00:10.000 pid=18528] elite_deployment companion_ready_mask=31 team=1\n")
            self.assertEqual(engine.read_patch_log(path)["elite_deployment"]["companion_missing_mask"], 0)

    def test_partial_patch_log_without_attach(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / engine.LOG_FILE
            write_text(path, "[12:00:00.000 pid=43] spot_stats total=1 infantry=0 vehicle=0 aa=1\n")
            latest = engine.read_patch_log(path)
            self.assertEqual(latest["pid"], 43)
            self.assertIsNone(latest["version"])
            self.assertEqual(latest["spot_stats"]["aa"], 1)

    def test_runtime_dashboard_and_pid_association(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = fixture_logs(root)
            result = engine.analyze_runtime_log(root)
            self.assertEqual(result, engine.analyze_runtime_log(path))
            self.assertEqual(result["pid"], 42)
            self.assertEqual(result["patch_log"]["version"], "v3.3")
            self.assertEqual(result["patch_log"]["patch_summary"], {"ok": 97, "fail": 0, "skipped": 0})
            self.assertEqual(result["patch_log"]["spot_hooks"]["watchdog"], {"intact": 3, "total": 3})
            self.assertTrue(result["patch_log"]["spot_engine"].startswith("ready"))
            self.assertEqual(len(result["patch_log"]["reverted"]), 1)
            self.assertEqual(result["spot_stats"], {"total": 7, "infantry": 4, "vehicle": 2, "aa": 1})
            self.assertEqual(len(result["patch_log"]["spot_stats_samples"]), 2)
            self.assertEqual(result["spot_config"], {"inf": 230, "veh": 650, "aa": 400, "bot_cd": 3500, "target_cd": 5500})
            metrics = result["metrics"]
            self.assertEqual(metrics["active_minutes"], 1.0)
            self.assertEqual(metrics["effective_bots"], [72])
            self.assertEqual(metrics["events"]["heal"], {"count": 1, "per_minute": 1.0})
            self.assertEqual(metrics["telemetry"]["mortar_limit_1"], 1)
            self.assertEqual(metrics["movement"]["phases"][0]["changed_goals"], 1)
            self.assertEqual(metrics["movement"]["vault"], {
                "candidates": 4, "accepted": 3, "detours": 1, "vault_ratio": 0.75,
                "stuck_to_accept": {"count": 3, "mean_seconds": 0.5, "median_seconds": 0.45},
                "candidate_to_accept": {"count": 3, "mean_seconds": 0.4, "median_seconds": 0.35},
            })
            self.assertEqual(metrics["deployment"]["front_distance_m"]["median"], 32.5)
            self.assertIn(path.name, result["report"])

    def test_runtime_with_no_vault_samples(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "runtime_42.log"
            write_text(path, "ms=1000 thread=1 grenade_prepare\n")
            vault = engine.analyze_runtime_log(path)["metrics"]["movement"]["vault"]
        empty = {"count": 0, "mean_seconds": None, "median_seconds": None}
        self.assertEqual(vault, {"candidates": 0, "accepted": 0, "detours": 0, "vault_ratio": None,
                                 "stuck_to_accept": empty, "candidate_to_accept": empty})


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.game_dir = root / "game"
        self.game_dir.mkdir()
        self.static = root / "static"
        self.static.mkdir()
        self.state_path = root / ".gui_state.json"
        write_text(self.static / "index.html", "Smoke test fixture")
        write_text(root / "private.txt", "outside static root")
        presets = root / "presets"
        shutil.copytree(engine.PRESETS, presets, ignore=shutil.ignore_patterns("user"))
        self.addCleanup(patch.stopall)
        patch.object(engine, "PRESETS", presets).start()
        self.log_dir = root / "bf1bot_logs"
        self.httpd = server.create_server(0, static_root=self.static, state_path=self.state_path, log_dir=self.log_dir)
        self.addCleanup(self.httpd.server_close)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.httpd.shutdown()
        self.thread.join(timeout=5)

    def request(self, method, path, body=None, *, headers=None, status=200):
        hdr = {} if headers is None else headers.copy()
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            hdr.setdefault("Content-Type", "application/json")
        with closing(http.client.HTTPConnection(*self.httpd.server_address, timeout=10)) as connection:
            connection.request(method, path, body=raw, headers=hdr)
            response = connection.getresponse()
            content = response.read()
            self.assertEqual(response.status, status, content)
            self.last_request_id = response.getheader("X-Request-Id")
            self.assertRegex(self.last_request_id or "", r"^req_[0-9a-f]{12}$")
            return json.loads(content) if content and response.getheader("Content-Type").startswith("application/json") else content

    def test_game_launch_uses_deployed_profile_and_one_time_original(self):
        game = self.game_dir / "离线 游戏"
        game.mkdir()
        body = {"game_dir": str(game)}
        self.request("POST", "/api/game-dir/inspect", body)
        route = "/api/game/launch"
        with patch.object(server.os, "startfile", create=True) as start:
            self.request("POST", route, body, status=404)
            exe = game / "BF1OFFLINE.exe"
            exe.touch()
            self.request("POST", route, {"game_dir": str(self.game_dir)}, status=409)
            self.request("POST", route, body | {"original_resources": "1"}, status=400)
            ini = game / engine.TWEAK_FILE
            write_text(ini, "[elite_kits]\nplayer_enabled=1\n")
            saved = ini.read_bytes()
            self.request("POST", route, body, status=400)
            start.assert_not_called()
            self.assertIsNone(self.request("POST", route, body | {"original_resources": True})["profile"])
            start.assert_called_once_with(str(exe), arguments="", cwd=str(game))
            self.assertEqual(ini.read_bytes(), saved)
            start.reset_mock()
            profile = frosty_profile(game, "BF1Bot-Elite-Player", engine.ELITE_PLAYER_MOD)
            self.assertEqual(self.request("POST", route, body)["profile"], profile.name)
            start.assert_called_once_with(str(exe), arguments=f'-dataPath "{profile}"', cwd=str(game))
            self.assertEqual(ini.read_bytes(), saved)
            start.reset_mock()
            write_text(ini, "[elite_kits]\nenabled=0\nplayer_enabled=0\n")
            self.assertIsNone(self.request("POST", route, body)["profile"])
            start.assert_called_once_with(str(exe), arguments="", cwd=str(game))

    @unittest.skipUnless(os.name == "nt", "uses live Windows process images")
    def test_launch_matches_only_the_selected_installation_and_allows_retry_after_exit(self):
        game = self.game_dir
        other = game.parent / "其他 游戏目录"
        other.mkdir()
        (game / "BF1OFFLINE.exe").touch()
        self.request("POST", "/api/game-dir/inspect", {"game_dir": str(game)})
        route = "/api/game/launch"
        cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
        for directory, name in ((other, "BF1OFFLINE.exe"), (game, "bf1.exe"), (game, "BF1OFFLINE.exe")):
            with self.subTest(directory=directory, name=name), patch.object(server.os, "startfile") as start:
                fixture = directory / name
                shutil.copyfile(cmd, fixture)
                with subprocess.Popen([str(fixture), "/d", "/q"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                    try:
                        # Keep a file reader open to simulate an installer inspecting the selected EXE.
                        with (game / "BF1OFFLINE.exe").open("rb"):
                            if directory == other:
                                self.assertTrue(self.request("POST", route, {})["launched"])
                                start.assert_called_once()
                                with patch.object(server, "_process_image", side_effect=PermissionError("fixture access denied")):
                                    self.assertTrue(self.request("POST", route, {})["launched"])
                                warnings = self.request("GET", "/api/app-logs?event=game_launch_check")["events"]
                                self.assertTrue(any(f"PID {proc.pid}" in row["message"] for row in warnings))
                            else:
                                message = self.request("POST", route, {}, status=409)["error"]
                                self.assertIn(name, message)
                                self.assertIn(f"PID {proc.pid}", message)
                                with redirect_stderr(io.StringIO()) as err:
                                    self.assertEqual(server.main(["--launch-game", "--game-dir", str(game)]), 1)
                                self.assertIn(f"PID {proc.pid}", err.getvalue())
                                start.assert_not_called()
                    finally:
                        proc.communicate(b"exit\r\n", timeout=10)
                start.reset_mock()
                self.assertTrue(self.request("POST", route, {})["launched"])
                start.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "uses a Windows named mutex in two processes")
    def test_pending_gui_launch_blocks_a_separate_cli_and_shell_failure_releases_the_lock(self):
        game = self.game_dir
        (game / "BF1OFFLINE.exe").touch()
        other = game.parent / "other"
        other.mkdir()
        (other / "BF1OFFLINE.exe").touch()
        self.request("POST", "/api/game-dir/inspect", {"game_dir": str(game)})
        route = "/api/game/launch"
        starting, finish = threading.Event(), threading.Event()

        def delayed_failure(path, *, arguments, cwd):
            if Path(cwd) == other:
                return
            starting.set()
            if not finish.wait(15):
                raise AssertionError("CLI did not finish its overlapping launch")
            raise OSError("fixture shell launch failed")

        cli = """from pathlib import Path
import sys
from unittest.mock import patch
from gui import server
server.STATE_PATH = Path(sys.argv[1])
with patch.object(server.os, 'startfile', side_effect=AssertionError('duplicate shell launch')):
    sys.exit(server.main(['--launch-game', '--game-dir', sys.argv[2]]))
"""
        with patch.object(server.os, "startfile", side_effect=delayed_failure), ThreadPoolExecutor(max_workers=1) as pool:
            gui_request = pool.submit(self.request, "POST", route, {}, status=400)
            try:
                self.assertTrue(starting.wait(5))
                self.assertIsNone(server.launch_offline_game(other))
                result = subprocess.run([sys.executable, "-X", "utf8", "-c", cli, str(self.state_path), str(game)],
                                        cwd=engine.REPO, capture_output=True, encoding="utf-8", timeout=10)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("启动请求正在处理", result.stderr)
            finally:
                finish.set()
            self.assertIn("fixture shell launch failed", gui_request.result(timeout=5)["error"])
        with patch.object(server.os, "startfile") as start:
            self.assertTrue(self.request("POST", route, {})["launched"])
            start.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "uses the Windows process snapshot")
    def test_unavailable_process_check_warns_and_preserves_both_start_entries(self):
        (self.game_dir / "BF1OFFLINE.exe").touch()
        self.request("POST", "/api/game-dir/inspect", {"game_dir": str(self.game_dir)})
        route = "/api/game/launch"
        with (patch.object(server, "_running_game", side_effect=OSError("fixture check failed")),
              patch.object(server, "STATE_PATH", self.state_path),
              patch.object(server.os, "startfile") as start):
            self.assertTrue(self.request("POST", route, {})["launched"])
            start.assert_called_once()
            warning, = self.request("GET", "/api/app-logs?event=game_launch_check")["events"]
            self.assertEqual(warning["level"], "WARNING")
            self.assertIn("fixture check failed", warning["root_cause"])
            start.reset_mock()
            with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out:
                self.assertEqual(server.main(["--launch-game"]), 0)
            start.assert_called_once()
            self.assertIn("Windows 无法检查", err.getvalue())
            self.assertIn("已向 Windows 提交启动请求", out.getvalue())

    def test_persisted_profile_and_one_time_original_match_the_standalone_launcher(self):
        game = self.game_dir
        (game / "BF1OFFLINE.exe").touch()
        self.request("POST", "/api/game-dir/inspect", {"game_dir": str(game)})
        self.assertEqual(self.request("GET", "/api/launch-options")["profile_key"], "auto")
        frosty_profile(game, engine.FRONTLINE_PROFILE, engine.FRONTLINE_MOD)
        status = self.request("POST", "/api/launch-options", {"frontline": True})
        self.assertTrue(status["profile"]["ready"])
        status = self.request("POST", "/api/launch-options", {"profile": None, "frontline": True})
        self.assertEqual(status["profile_key"], "frontline")
        self.assertEqual(server._stored_state(self.state_path)["launch_profile"], "frontline")
        with patch.object(server.os, "startfile", create=True) as start, patch.object(server, "STATE_PATH", self.state_path):
            self.assertEqual(self.request("POST", "/api/game/launch", {})["profile"], engine.FRONTLINE_PROFILE)
            args = start.call_args
            self.assertEqual(server.launch_from_package(None), engine.FRONTLINE_PROFILE)
            self.assertEqual(start.call_args, args)
            self.assertIsNone(self.request("POST", "/api/game/launch", {"original_resources": True})["profile"])
            self.assertEqual(self.request("GET", "/api/launch-options")["profile_key"], "frontline")
            self.request("POST", "/api/launch-options", {"profile": "none"})
            self.assertEqual(server._stored_state(self.state_path)["launch_profile"], "none")
        write_text(self.state_path, json.dumps({"game_dir": str(game), "frontline": True}))
        self.assertEqual(server._stored_state(self.state_path)["launch_profile"], "frontline")

    def test_custom_profile_api_persists_and_launches_for_both_entry_points(self):
        game = self.game_dir
        exe = game / "BF1OFFLINE.exe"
        exe.touch()
        name = "真实 Default"
        key = f"custom:{name}"
        options_route, launch_route = "/api/launch-options", "/api/game/launch"
        self.request("POST", options_route, {"profile": key})
        unscanned = self.request("GET", options_route)
        self.assertEqual(unscanned["custom_profiles"], [key])
        self.assertIn(name, unscanned["labels"][key])
        self.assertEqual(unscanned["profiles"], {})
        self.assertIsNone(unscanned["profile"])

        self.request("POST", "/api/game-dir/inspect", {"game_dir": str(game)})
        profile = frosty_profile(game, name)
        frosty_profile(game, "Default")
        options = self.request("GET", options_route)
        self.assertEqual(options["custom_profiles"], ["custom:Default", key])
        self.assertEqual(list(options["profiles"]), [*engine.LAUNCH_PROFILES, "custom:Default", key])
        self.assertEqual(list(options["labels"]), list(options["profiles"]))
        self.assertIn(name, options["labels"][key])
        self.assertEqual(options["profiles"][key]["third_party_mods"], ["Other mod"])
        self.assertEqual(options["profile"], options["profiles"][key])
        self.assertTrue(options["profile"]["ready"])
        self.assertEqual(self.request("POST", options_route, {"profile": "custom:Default"})["profile_key"], "custom:Default")
        self.assertEqual(self.request("POST", options_route, {"profile": key})["profile_key"], key)
        persisted = self.state_path.read_bytes()
        self.assertEqual(json.loads(persisted)["launch_profile"], key)
        self.assertEqual(server._stored_state(self.state_path)["launch_profile"], key)
        for bad in (None, [], {}, "custom:../escape", r"custom:..\escape", 'custom:bad"', "custom:", "custom:Default."):
            with self.subTest(profile=bad):
                body = {"profile": bad} if bad is None else {"profile": bad, "frontline": True}
                error = self.request("POST", options_route, body, status=400)
                self.assertIn("有效的 ModData 文件夹名", error["error"])
                self.assertEqual(self.state_path.read_bytes(), persisted)

        with patch.object(server.os, "startfile", create=True) as start, patch.object(server, "STATE_PATH", self.state_path):
            for launch in (lambda: self.request("POST", launch_route, {})["profile"], lambda: server.launch_from_package(None)):
                start.reset_mock()
                self.assertEqual(launch(), name)
                start.assert_called_once_with(str(exe), arguments=f'-dataPath "ModData/{name}"', cwd=str(game))
            start.reset_mock()
            self.assertEqual(server.main(["--launch-game"]), 0)
            start.assert_called_once_with(str(exe), arguments=f'-dataPath "ModData/{name}"', cwd=str(game))
            start.reset_mock()
            self.assertIsNone(self.request("POST", launch_route, {"original_resources": True})["profile"])
            start.assert_called_once_with(str(exe), arguments="", cwd=str(game))

            shutil.rmtree(profile)
            options = self.request("GET", options_route)
            self.assertEqual(options["profile_key"], key)
            self.assertEqual(options["custom_profiles"], ["custom:Default", key])
            self.assertIn(name, options["labels"][key])
            self.assertFalse(options["profile"]["ready"])
            reason = f"缺少 ModData/{name} 方案"
            self.assertIn(reason, options["profile"]["reason"])
            start.reset_mock()
            self.assertIn(reason, self.request("POST", launch_route, {}, status=400)["error"])
            with self.assertRaisesRegex(engine.ConfigError, reason):
                server.launch_from_package(None)
            start.assert_not_called()
            self.assertEqual(self.state_path.read_bytes(), persisted)

    def test_pristine_packaged_defaults_and_explicit_empty_selection(self):
        root = self.state_path.parent / "package"
        files = root / "files"
        shutil.copytree(engine.PATCHES, files)
        digest = hashlib.sha256((files / engine.PATCH_FILE).read_bytes()).hexdigest()
        write_text(root / "manifest.json", json.dumps({"files": {"files/" + engine.PATCH_FILE: digest}}))
        with patch.object(engine, "REPO", root), patch.object(engine, "PATCHES", files), patch.object(engine, "PACKAGED", True):
            initial = self.request("GET", "/api/state")
            self.assertEqual(initial["config_source"], "package_defaults")
            self.assertEqual(initial["config"]["weapon_extensions"], {"corridor_roof_guard": True})
            self.request("POST", "/api/save-repo", {"config": {"weapon_extensions": {}}})
            saved = self.request("GET", "/api/state")
            self.assertEqual(saved["config_source"], "repo")
            self.assertEqual(saved["config"]["weapon_extensions"], {})
            self.assertTrue(server._stored_state(self.state_path)["package_saved"])

    def test_conquest_export_preference(self):
        path = self.state_path.parent / "BF1BotPatch" / "conquest-target.txt"
        with patch.object(engine.os, "environ", engine.os.environ | {"LOCALAPPDATA": str(self.state_path.parent)}):
            self.assertEqual(self.request("GET", "/api/conquest-target"), {"target": 1000})
            self.assertFalse(path.exists())
            for score in (1, 100000, 1500):
                self.assertEqual(self.request("POST", "/api/conquest-target", {"target": score}), {"target": score})
                self.assertEqual(path.read_bytes(), f"{score}\n".encode("ascii"))
            for invalid in (0, 100001, 1.5, True, "500"):
                self.request("POST", "/api/conquest-target", {"target": invalid}, status=400)
            self.assertEqual(self.request("GET", "/api/conquest-target"), {"target": 1500})
            path.write_bytes(b"1500\n" + b" " * 64 + b"invalid")
            self.request("GET", "/api/conquest-target", status=400)
            self.assertEqual(self.request("POST", "/api/conquest-target", {"target": 500}), {"target": 500})

    def test_live_routes_mutations_and_path_traversal(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        self.assertEqual(self.request("GET", "/"), b"Smoke test fixture")
        schema = self.request("GET", "/api/schema")
        self.assertEqual(self.httpd.RequestHandlerClass.server_version, "BF1BOT-GUI/" + engine.RELEASE_VERSION.removeprefix("v"))
        self.assertEqual(schema["release"], engine.RELEASE_VERSION)
        self.assertEqual(schema["version"], "v3.5")
        self.assertEqual(schema["patch_baseline"], schema["version"])
        self.assertEqual(schema["config_schema"], 1)
        self.assertEqual(schema["upstream_compatibility"], "BF1BOT_3779779 Pre-Alpha v0.3")
        self.assertEqual(schema["build"]["version"], (engine.REPO / "VERSION").read_text("ascii").strip())
        self.assertEqual(schema["build"]["tag"], schema["release"])
        self.assertEqual(schema["baseline_rows"], 113)
        self.assertEqual(schema["default_config"], engine.default_config())
        vault = schema["modules"]["vault_optimization"]
        self.assertEqual((vault["title"], vault["default_enabled"], vault["patch_count"]), ("翻越阈值优化", True, 10))
        self.assertEqual(len(vault["parameters"]), 7)
        self.assertIsNone(self.request("GET", "/api/state")["game_dir"])
        self.assertEqual(len(self.request("GET", "/api/presets")["presets"]), len(engine.BUILTINS))
        item = self.request("POST", "/api/presets", {"name": "测试", "description": "Custom", "config": {}}, status=201)
        self.assertFalse(item["builtin"])
        self.assertEqual(len(self.request("GET", "/api/presets")["presets"]), len(engine.BUILTINS)+1)
        self.request("DELETE", f"/api/presets/{item['id']}")
        self.request("DELETE", "/api/presets/v34_default", status=400)
        preview = self.request("POST", "/api/preview", {"config": {}})
        self.assertEqual(preview["row_count"], 116)
        invalid = self.request("POST", "/api/preview", {"config": {"spot": {"spot_aa_range_m": 0}}})
        self.assertFalse(invalid["valid"])
        game = {"game_dir": str(self.game_dir)}
        info = self.request("POST", "/api/game-dir/inspect", game)
        self.assertFalse(info["files"][engine.PATCH_FILE]["exists"])
        self.assertEqual(self.request("GET", "/api/state")["game_dir"], str(self.game_dir))
        self.assertEqual(engine.read_json(self.state_path), game)
        deploy = self.request("POST", "/api/game-dir/deploy", game | {"config": {}})
        self.assertEqual(deploy["row_count"], 116)
        self.assertEqual(self.request("POST", "/api/game-dir/load", game)["config"], engine.default_config())
        fixture_logs(self.game_dir)
        logs = self.request("POST", "/api/logs/verify", game)
        self.assertEqual(logs["spot_stats"]["total"], 7)
        self.assertEqual(logs["metrics"]["movement"]["vault"]["vault_ratio"], 0.75)
        self.assertIn("gcc_available", self.request("POST", "/api/proxy/status"))
        self.request("POST", "/api/game-dir/rollback", game | {"backup_id": deploy["backup_id"]})
        self.assertFalse((self.game_dir / engine.PATCH_FILE).exists())
        for path in ("/../private.txt", "/%2e%2e/private.txt", "/%2e%2e%5cprivate.txt", "//private.txt", "/C%3A/private.txt"):
            with self.subTest(path=path):
                self.request("GET", path, status=403)
        self.request("GET", "/api/schema", headers={"Host": "rebind.invalid"}, status=403)
        self.request("POST", "/api/preview", {"config": {}}, headers={"Origin": "http://outside.invalid"}, status=403)

    def test_busy_port_falls_back_and_saved_state_reloads(self):
        self.request("POST", "/api/game-dir/inspect", {"game_dir": str(self.game_dir)})
        with server.create_server(self.httpd.server_address[1], state_path=self.state_path, log_dir=self.log_dir) as second:
            self.assertNotEqual(second.server_address[1], self.httpd.server_address[1])
            self.assertEqual(second.game_dir, str(self.game_dir))
        with server.create_server(0, state_path=self.state_path, game_dir=self.static, log_dir=self.log_dir) as overridden:
            self.assertEqual(overridden.game_dir, str(self.static))
            self.assertEqual(engine.read_json(self.state_path), {"game_dir": str(self.static)})


    def traced_request(self, method, path, body=None, *, headers=None, status=200):
        result = self.request(method, path, body, headers=headers, status=status)
        return result, self.last_request_id

    def events_for(self, request_id):
        return self.request("GET", f"/api/app-logs?request_id={request_id}")["events"]

    def test_lifecycle_and_config_fallback_events(self):
        events = self.request("GET", "/api/app-logs")["events"]
        start = next(event for event in events if event["event"] == "server_start")
        self.assertIsNone(start["request_id"])
        self.assertEqual(start["app_version"], engine.RELEASE_VERSION)
        self.assertEqual(start["build"], engine.BUILD_INFO)
        self.assertEqual(start["patch_baseline"], "v3.5")
        self.assertEqual(start["config_schema"], 1)
        self.assertEqual(start["baseline_rows"], 113)
        self.assertEqual(start["config_source"], "repo")
        self.assertEqual(start["port"], self.httpd.server_address[1])
        self.assertIn("exists", start["proxy"])
        self.assertIn("needs_recompile", start["proxy"])
        self.assertEqual(start["session_id"], self.httpd.diagnostics.session_id)
        broken = self.game_dir / "broken"
        broken.mkdir()
        write_text(broken / engine.PATCH_FILE, "malformed patch line\n")
        with patch.object(engine, "PATCHES", broken):
            state, req = self.traced_request("GET", "/api/state")
        self.assertEqual(state["config_source"], "baseline")
        event = next(e for e in self.events_for(req) if e["event"] == "config_load")
        self.assertEqual(event["fallback_source"], "baseline")
        self.assertEqual(event["error_category"], "config_parse_error")
        self.assertEqual(event["stage"], "parse")
        self.assertIn("patch text line 1", event["root_cause"])
        with server.create_server(self.httpd.server_address[1], state_path=self.state_path, log_dir=self.log_dir):
            pass
        events = self.request("GET", "/api/app-logs")["events"]
        self.assertIn("port_fallback", {e["event"] for e in events})
        self.assertIn("server_stop", {e["event"] for e in events})

    def test_request_ids_guard_failures_validation_and_parser_errors(self):
        _, req = self.traced_request("GET", "/api/schema")
        events = self.events_for(req)
        self.assertEqual([(e["event"], e["status"]) for e in events], [("http_request", 200)])
        self.assertEqual(events[0]["path"], "/api/schema")
        invalid = {"config": {"spot": {"spot_aa_range_m": 0}}}
        for path, status in (("/api/preview", 200), ("/api/save-repo", 400)):
            with self.subTest(path=path):
                payload, req = self.traced_request("POST", path, invalid, status=status)
                self.assertEqual(payload["request_id"], req)
                self.assertEqual(payload["error_category"], "validation_error")
                self.assertTrue(payload["errors"])
                events = self.events_for(req)
                self.assertIn("config_preview", {e["event"] for e in events})
                self.assertTrue(all(e["request_id"] == req for e in events))
                audit = next(e for e in events if e["event"] == "http_request")
                self.assertEqual(audit["error_category"], "validation_error")
                self.assertEqual(audit["stage"], "validate")
                self.assertIn("spot_aa_range_m", audit["root_cause"])
        for path, headers, rule in (
            ("/api/schema", {"Host": "private-machine"}, "host"),
            ("/api/schema", {"Origin": "http://outside.invalid"}, "origin"),
            ("/api/schema", {"Sec-Fetch-Site": "cross-site"}, "sec_fetch_site"),
            ("/%2e%2e/private.txt", {}, "path_traversal"),
        ):
            with self.subTest(rule=rule):
                error, req = self.traced_request("GET", path, headers=headers, status=403)
                self.assertEqual(error["request_id"], req)
                self.assertEqual(error["error_category"], "security_guard")
                entry = next(e for e in self.events_for(req) if e["event"] == "security_rejected")
                self.assertEqual(entry["rule"], rule)
                self.assertEqual(entry["stage"], "guard")
                self.assertGreaterEqual(entry["duration_ms"], 0)
                self.assertTrue(entry["root_cause"])
        for method, path, status, category in (
            ("HEAD", "/api/schema", 200, None),
            ("GET", "/api/does-not-exist", 404, "not_found"),
            ("INVALID", "/api/schema", 501, "client_error"),
            ("GET", "/%XX", 400, "client_error"),
        ):
            with self.subTest(method=method, path=path):
                body, req = self.traced_request(method, path, status=status)
                if category:
                    self.assertEqual(body["request_id"], req)
                    self.assertEqual(body["error_category"], category)
                self.assertEqual(self.events_for(req)[0]["status"], status)
        with socket.create_connection(self.httpd.server_address, timeout=10) as connection:
            connection.sendall(b"INVALID REQUEST LINE DO NOT LOG alice@example.com\r\n\r\n")
            with connection.makefile("rb") as stream:
                response = stream.read()
        header, _, data = response.partition(b"\r\n\r\n")
        error = json.loads(data)
        self.assertIn(b"X-Request-Id: " + error["request_id"].encode(), header)
        self.assertNotIn(b"alice@example.com", response)

    def test_game_events_success_and_automatic_recovery(self):
        game = {"game_dir": str(self.game_dir)}
        deploy, req = self.traced_request("POST", "/api/game-dir/deploy", game | {"config": {}, "write_mod_config": True})
        steps = [e for e in reversed(self.events_for(req)) if e["event"] == "game_deploy"]
        self.assertEqual([e["stage"] for e in steps], ["validate", "backup", "commit"])
        self.assertEqual(steps[1]["backup_id"], deploy["backup_id"])
        self.assertEqual(steps[2]["written"], deploy["written"])
        self.assertEqual(steps[2]["game_dir"], "<GAME_DIR>")
        self.assertEqual(steps[2]["row_count"], 116)
        self.assertTrue(steps[2]["write_mod_config"])
        self.assertFalse(steps[2]["copy_proxy_dll"])
        _, req = self.traced_request("POST", "/api/game-dir/load", game)
        self.assertEqual(next(e for e in self.events_for(req) if e["event"] == "game_load")["row_count"], 116)
        rolled, req = self.traced_request("POST", "/api/game-dir/rollback", game | {"backup_id": deploy["backup_id"]})
        entry = next(e for e in self.events_for(req) if e["event"] == "game_rollback")
        self.assertEqual(entry["removed"], rolled["removed"])
        self.assertEqual(entry["backup_id"], deploy["backup_id"])
        self.assertEqual(entry["stage"], "rollback")
        original = engine._atomic_write

        def fail_write(path, data):
            if path == self.game_dir / engine.SPOT_FILE:
                raise PermissionError(f"test write failure at {path}: password=raw-write-password")
            return original(path, data)

        with patch.object(engine, "_atomic_write", side_effect=fail_write):
            error, req = self.traced_request("POST", "/api/game-dir/deploy", game | {"config": {}}, status=400)
        self.assertEqual(error["error_category"], "io_error")
        self.assertNotIn("raw-write-password", str(error))
        self.assertFalse((self.game_dir / engine.PATCH_FILE).exists())
        steps = [e for e in self.events_for(req) if e["event"] == "game_deploy"]
        self.assertEqual(steps[0]["stage"], "commit")
        self.assertEqual(steps[0]["error_category"], "io_error")
        self.assertGreaterEqual(steps[0]["duration_ms"], 0)
        self.assertIn("PermissionError", steps[0]["root_cause"])
        self.assertIn("<GAME_DIR>", steps[0]["root_cause"])
        self.assertIn(steps[0]["backup_id"], steps[0]["rollback_hint"])
        self.assertEqual(steps[1]["stage"], "rollback")
        self.assertEqual(steps[1]["restored"], [engine.PATCH_FILE])
        fixture_logs(self.game_dir)
        _, req = self.traced_request("POST", "/api/game-dir/inspect", game)
        inspect = next(e for e in self.events_for(req) if e["event"] == "game_inspect")
        self.assertEqual(inspect["patch_log"]["pid"], 42)
        self.assertEqual(inspect["patch_log"]["build"], 3)
        self.assertEqual(inspect["patch_log"]["reverted_count"], 1)
        self.assertEqual(inspect["patch_log"]["watchdog"]["applied"], 96)
        self.assertTrue(inspect["files"][engine.LOG_FILE])

    def test_runtime_proxy_version_and_commit_in_inspection_report_and_diagnostics(self):
        game = {"game_dir": str(self.game_dir)}
        fixture_logs(self.game_dir)
        commit = "0123456789abcdef" * 4
        version, revision = "0.3.0-beta.9+test.2", commit[:12] + "-dirty"
        with (self.game_dir / engine.LOG_FILE).open("a", encoding="utf-8") as stream:
            stream.write(f"[13:00:00.000 pid=42] === dinput8 proxy attach revision={revision} version={version} commit={commit} ===\n")
            stream.write("[13:00:01.000 pid=41] patch summary: ok=97 fail=0 skipped=0\n")
        expected = dict(pid=42, version=version, revision=revision, git_commit=commit, build=None)
        inspection, req = self.traced_request("POST", "/api/game-dir/inspect", game)
        self.assertEqual(engine.proxy_identity(inspection["patch_log"]), expected)
        event = next(e for e in self.events_for(req) if e["event"] == "game_inspect")
        self.assertEqual(engine.proxy_identity(event["patch_log"]), expected)
        verification = self.request("POST", "/api/logs/verify", game)
        self.assertEqual(engine.proxy_identity(verification["patch_log"]), expected)
        self.assertIn(version, verification["report"])
        self.assertIn(commit, verification["report"])
        report = self.request("GET", "/api/app-logs/export")
        self.assertEqual(report["versions"]["runtime_proxy"], expected)
        self.assertEqual(report["versions"]["build"], engine.BUILD_INFO)
        self.assertIn(commit, report["text"].splitlines()[0])
        self.assertIn(version, report["text"].splitlines()[0])
        (self.game_dir / engine.LOG_FILE).unlink()
        self.assertIsNone(self.request("GET", "/api/app-logs/export")["versions"]["runtime_proxy"])

    def test_runtime_verifier_and_unexpected_exception_details(self):
        game = {"game_dir": str(self.game_dir)}
        fixture_logs(self.game_dir)
        _, req = self.traced_request("POST", "/api/logs/verify", game)
        entry = next(e for e in self.events_for(req) if e["event"] == "runtime_log_verify")
        self.assertEqual(entry["pid"], 42)
        self.assertEqual(entry["active_minutes"], 1.0)
        self.assertEqual(entry["exit_code"], 0)
        self.assertEqual(entry["runtime_proxy"]["version"], "v3.3")
        with patch.object(engine.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 7, "", "irrelevant output\nCookie: session=private-verifier\n")):
            error, req = self.traced_request("POST", "/api/logs/verify", game, status=400)
        self.assertEqual(error["error_category"], "subprocess_error")
        entry = next(e for e in self.events_for(req) if e["event"] == "runtime_log_verify")
        self.assertEqual(entry["exit_code"], 7)
        self.assertEqual(entry["stage"], "verify_subprocess")
        self.assertIn("exited 7", entry["root_cause"])
        self.assertEqual(entry["stderr"], "<REDACTED>")

        def unexpected():
            try:
                raise ValueError(r"C:\Users\secret_alice\Games\BF1")
            except ValueError as cause:
                raise RuntimeError("unexpected verifier fault for alice@example.com") from cause

        with patch.object(engine, "get_schema", side_effect=unexpected):
            error, req = self.traced_request("GET", "/api/schema", status=500)
        self.assertEqual(error["error"], "internal server error")
        self.assertEqual(error["request_id"], req)
        self.assertEqual(error["error_category"], "internal_error")
        event = self.events_for(req)[0]
        self.assertIn("RuntimeError: unexpected verifier fault for <EMAIL>", event["root_cause"])
        self.assertIn("ValueError:", event["root_cause"])
        self.assertTrue(any(frame["file"] == "gui/server.py" for frame in event["traceback"]))
        self.assertTrue(all(set(frame) == {"file", "line", "function"} for frame in event["traceback"]))

    def test_diagnostics_filters_export_and_client_privacy(self):
        _, related = self.traced_request("GET", "/api/schema")
        # Keep separate fields to also exercise recursive sanitization and header boundaries.
        message = (
            r"Privacy sample C:\Users\secret_alice\Games\BF1 \\MY-PC-NAME\Share\bf1 "
            "/home/secret_bob/bf1 alice@example.com Bearer sk-secret1234567890 api_key=my_secret_value"
        )
        error, req = self.traced_request("POST", "/api/logs/client-error", {
            "message": message, "kind": "unhandledrejection", "source": "http://127.0.0.1/error.js?token=source-secret",
            "line": 9, "col": 12, "stack": "Cookie: session=topsecret\n at error.js:9", "tab": "diagnostics",
            "action": "verify", "request_id": related, "Authorization": "private-header",
        }, headers={"Cookie": "session=real-cookie-value", "X-Api-Key": "real-api-header"})
        self.assertTrue(error["logged"])
        self.assertEqual(error["request_id"], req)
        response = self.request("GET", f"/api/app-logs?level=error&q=privacy%20sample&request_id={req}&limit=1")
        self.assertEqual(response["log_dir_name"], "bf1bot_logs")
        self.assertEqual({f["name"] for f in response["files"]}, {diagnostics.TEXT_FILE, diagnostics.EVENT_FILE})
        entry, = response["events"]
        self.assertEqual(entry["event_id"], error["event_id"])
        self.assertEqual(entry["related_request_id"], related)
        self.assertEqual(entry["stage"], "client_error")
        self.assertEqual(entry["error_category"], "client_error")
        self.assertGreaterEqual(entry["duration_ms"], 0)
        self.assertIn("Privacy sample", entry["root_cause"])
        self.assertEqual(entry["source"], "http://127.0.0.1/error.js")
        self.assertEqual(entry["line"], 9)
        self.assertFalse(self.request("GET", f"/api/app-logs?level=INFO&request_id={req}&q=privacy")["events"])
        self.assertEqual(self.request("GET", "/api/app-logs?component=client&event=client_error"
                                            "&error_category=client_error&limit=1")["events"], [entry])
        self.request("GET", "/api/app-logs?limit=900")
        self.request("GET", "/api/app-logs?limit=0", status=400)
        self.request("POST", "/api/logs/client-error", {"message": "A" * server.CLIENT_MAX_JSON}, status=413)
        self.request("POST", "/api/logs/client-error", {"message": "bad", "line": {}}, status=400)
        self.request("POST", "/api/app-logs/clear", {}, status=404)
        report = self.request("GET", "/api/app-logs/export")
        self.assertEqual(report["session_id"], response["session_id"])
        self.assertTrue(report["filename"].endswith(".txt"))
        self.assertGreaterEqual(report["summary"]["ERROR"], 1)
        self.assertIn(error["event_id"], report["text"])
        outputs = [
            json.dumps(self.request("GET", "/api/app-logs"), ensure_ascii=False),
            json.dumps(report, ensure_ascii=False),
            (self.log_dir / diagnostics.TEXT_FILE).read_text(encoding="utf-8"),
            (self.log_dir / diagnostics.EVENT_FILE).read_text(encoding="utf-8"),
        ]
        for output in outputs:
            for secret in ("secret_alice", "secret_bob", "MY-PC-NAME", "alice@example.com", "sk-secret1234567890",
                           "my_secret_value", "topsecret", "source-secret", "private-header", "real-cookie-value",
                           "real-api-header"):
                self.assertNotIn(secret, output)

    def test_query_default_and_maximum_limit_keep_unfiltered_counts(self):
        query = self.request("GET", "/api/app-logs")
        template = query["events"][0]
        with (self.log_dir / diagnostics.EVENT_FILE).open("a", encoding="utf-8") as handle:
            for index in range(520):
                event = template | {"event": "limit_test", "message": f"entry {index}",
                                    "event_id": f"evt_{index:012x}", "index": index}
                handle.write(json.dumps(event) + "\n")
        result = self.request("GET", "/api/app-logs?event=limit_test")
        self.assertEqual([e["index"] for e in result["events"]], list(range(519, 419, -1)))
        capped = self.request("GET", "/api/app-logs?event=limit_test&limit=900")
        self.assertEqual([e["index"] for e in capped["events"]], list(range(519, 19, -1)))
        self.assertGreaterEqual(capped["counts"]["total"], 520)
        report = self.request("GET", "/api/app-logs/export")
        self.assertEqual(report["summary"]["included"], 500)

    def test_repository_save_and_preset_events(self):
        with patch.object(engine, "PATCHES", self.game_dir):
            saved, req = self.traced_request("POST", "/api/save-repo", {"config": {}})
        operation = next(e for e in self.events_for(req) if e["event"] == "repo_save")
        self.assertEqual(operation["stage"], "commit")
        self.assertEqual(operation["saved"], saved["saved"])
        self.assertEqual(operation["row_count"], 113)
        preset, req = self.traced_request("POST", "/api/presets",
                                          {"name": "Private Display Name", "config": {}}, status=201)
        created = next(e for e in self.events_for(req) if e["event"] == "preset_save")
        self.assertNotIn("private-display-name", created["preset_id"])
        with patch.object(engine, "_atomic_write", side_effect=PermissionError(
                rf"C:\Presets\{preset['id']}.json")):
            fault, fault_req = self.traced_request("POST", "/api/presets",
                                                  {"name": "Private Display Name", "config": {}}, status=400)
        self.assertNotIn("private-display-name", str(fault))
        self.assertNotIn("private-display-name", str(self.events_for(fault_req)))
        _, req = self.traced_request("DELETE", f"/api/presets/{preset['id']}")
        deleted = next(e for e in self.events_for(req) if e["event"] == "preset_delete")
        self.assertEqual(deleted["preset_id"], created["preset_id"])
        error, req = self.traced_request("DELETE", "/api/presets/v34_default", status=400)
        self.assertEqual(error["error_category"], "security_guard")
        guarded = next(e for e in self.events_for(req) if e["event"] == "preset_delete")
        self.assertTrue(guarded["builtin"])
        self.assertEqual(guarded["preset_id"], "v34_default")
        self.assertEqual(guarded["stage"], "validate")
        self.assertIn("only user preset IDs", guarded["root_cause"])

    def test_log_storage_failure_does_not_break_server(self):
        blocked = self.game_dir / "blocked"
        write_text(blocked, "logging target is a file")
        with server.create_server(0, static_root=self.static, state_path=self.state_path, log_dir=blocked) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 5)
            try:
                with patch.object(self, "httpd", httpd):
                    self.assertEqual(self.request("GET", "/api/schema")["version"], "v3.5")
                    self.assertFalse(self.request("GET", "/api/app-logs")["events"])
                    self.assertFalse(self.request("POST", "/api/logs/client-error", {"message": "test"})["logged"])
            finally:
                httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
