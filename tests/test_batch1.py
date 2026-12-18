import tempfile
import unittest
from pathlib import Path

from gui import engine
from tools.export_weapon_factions import render


class BatchOneTests(unittest.TestCase):
    def test_only_gameplay_assignments_are_parsed_even_with_invalid_bytes(self):
        original = "[Bots]\r\nCount=031 ; kept\r\nEA_password=不公开\r\n[Player]\r\nName=不公开\r\n"
        config = engine.normalize_config({"mod_config":{"bots":32, "AimErrorPercent":400}})
        for codec, bom in (("gbk", b""), ("utf-8", b"\xef\xbb\xbf"), ("utf-16-be", b"\xfe\xff")):
            prior = bom+original.encode(codec)
            self.assertNotIn("不公开", engine._game_document(prior))
            out = engine._game_document(prior, config, engine.update_game_config)
            expected = original.replace("031","32").replace("[Player]", "AimErrorPercent=400\r\n[Player]")
            self.assertEqual(out, bom+expected.encode(codec))
        for section, match, _ in engine._ini_lines(original, engine.GAME_KEYS):
            if match:
                self.assertEqual((section,match[2]),("bots","Count"))
        invalid_private_utf16 = b"\xff\xfe"+"[Player]\r\nName=".encode("utf-16-le")+b"\x00\xd8"
        self.assertNotIn("Name",engine._game_document(invalid_private_utf16))
        self.assertEqual(engine._game_document(invalid_private_utf16, {}, lambda text,_:text), invalid_private_utf16)
        with self.assertRaises(engine.ConfigError):
            engine.normalize_config({"mod_config": {"bots_switches": {"VehicleProbe": True}}})
        self.assertIsNone(engine.parse_mod_config("bots=91\n[Other]\nCount=62")["bots"])

    def test_name_pool_bytes_and_gbk(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t)/"pool.txt"
            path.write_bytes("半夏\r\n半夏\r\nEcho\r\necho\r\n".encode("gbk"))
            self.assertEqual(engine.read_names(path), ["半夏","Echo"])
            credential=Path(t)/engine.MOD_FILE
            credential.write_bytes(b"")
            alias=Path(t)/"names.txt"
            alias.hardlink_to(credential)
            for item in (credential,alias):
                with self.assertRaises(engine.ConfigError):
                    engine.read_names(item)
        self.assertEqual(engine.normalize_names(["中"*7+"zz"]),["中"*7+"zz"])
        for invalid in (["中"*8], ["inside\ttab"], [str(i) for i in range(256)]):
            with self.assertRaises(engine.ConfigError):
                engine.normalize_names(invalid)

    def test_catalog_matches_compiled_families(self):
        data = engine.load_equipment_catalog()
        table = (engine.REPO/"proxy"/"faction_families.inc").read_text()
        self.assertEqual(table,render(data))

    def test_scenario_sync_support_and_split_damage(self):
        presets = {p["id"]:p["config"] for p in engine.list_presets() if p["builtin"]}
        self.assertEqual(len(presets),6)
        self.assertFalse(presets["no_mortar_infantry"]["mod_config"]["bots_switches"]["Aircraft"])
        self.assertTrue(all(v==0 for v in presets["no_mortar_infantry"]["vehicle_claims"].values()))
        self.assertEqual(presets["training_range"]["mod_config"]["AimErrorPercent"],400)
        self.assertTrue(presets["stock_gameplay"]["rules"]["upstream_only"])
        rules={"faction_weapons":"strict","team1_faction":"central","class_weight_scout":0,
               "prefer_antitank_gadgets":True,"prefer_smoke_grenade":100,
               "player_damage_dealt_percent":300,"player_damage_taken_percent":25,"ai_damage_percent":125}
        config={"rules":rules,"performance":{"high_precision_timer":False,"prefer_vcache_or_pcores":"soft"},
                "modules":{"support":{"search_radius_m":30,"ammo_reserve_threshold":5}}}
        with tempfile.TemporaryDirectory() as t:
            game=Path(t)
            engine.deploy_to_game_dir(config,game)
            ini=(game/engine.TWEAK_FILE).read_text()
            for setting in ("radius_m=30.0","ammo_threshold=5","prefer_smoke_grenade=100","high_precision_timer=0"):
                self.assertIn(setting,ini)
            loaded=engine.load_game_config(game)["config"]
            self.assertEqual(loaded["rules"],engine.normalize_config(config)["rules"])
            self.assertEqual(loaded["modules"]["support"],engine.normalize_config(config)["modules"]["support"])
        self.assertFalse(engine.preview_config({"rules":{"ai_damage_percent":301}})["valid"])

    def test_stock_restores_an_absent_config_without_removing_later_player_data(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            deploy=lambda c: engine.deploy_to_game_dir(c,root,{"write_mod_config":True})
            deploy({"mod_config":{"AimErrorPercent":250}})
            path=root/engine.MOD_FILE
            stock=next(p["config"] for p in engine.list_presets() if p["id"]=="stock_gameplay")
            deploy(stock)
            self.assertFalse(path.exists())
            deploy({"mod_config":{"AimErrorPercent":250}})
            with path.open("ab") as f:
                f.write(b"[Player]\nEA_password=PRIVATE-NEW\n")
            deploy(stock)
            self.assertEqual(path.read_bytes(),b"[Player]\nEA_password=PRIVATE-NEW\n")
