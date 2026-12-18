"""Exercise configuration selection through the same loopback routes as the browser."""

from contextlib import closing, redirect_stdout
import http.client
import io
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from gui import engine, server


class ConfigSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / "离线 游戏"
        self.game.mkdir()
        self.state_path = self.root / ".gui_state.json"
        package = self.root / "files"
        shutil.copytree(engine.PATCHES, package)
        package_path = patch.object(engine, "PATCHES", package)
        package_path.start()
        self.addCleanup(package_path.stop)

    def serve(self, port=0, game_dir=None):
        httpd = server.create_server(
            port, game_dir=game_dir, state_path=self.state_path, log_dir=self.root / "logs",
        )
        self.addCleanup(httpd.server_close)
        thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(httpd.shutdown)
        return httpd

    def request(self, httpd, route, body=None):
        method = "GET" if body is None else "POST"
        with closing(http.client.HTTPConnection(*httpd.server_address, timeout=5)) as connection:
            connection.request(method, route, body=None if body is None else json.dumps(body),
                               headers={"Content-Type": "application/json"})
            with connection.getresponse() as response:
                data = json.load(response)
                self.assertEqual(response.status, 200, data)
                return data

    def test_gameplay_and_names_through_loopback_keep_private_bytes_local(self):
        httpd = self.serve(game_dir=str(self.game))
        path = self.game / engine.MOD_FILE
        original = ("; 注释\r\n[Player]\r\nName=PRIVATE-HANDLE\r\nEA_email=PRIVATE-MAIL\r\n"
                    "[Bots]\r\n Count = \"61\"  ; 数量\r\nEA_password=PRIVATE-PASS\r\nModProbe=PRIVATE-KEY\r\n")
        path.write_bytes(original.encode("utf-16"))
        names = self.request(httpd, "/api/names")["names"]
        self.assertGreaterEqual(len(names), 60)
        target = {"game_dir": str(self.game)}
        config = {"bot_names": ["蓝杉", "Lark", "lark"], "mod_config": {
            "AimErrorPercent": 375, "UnlockAll": True, "MaxVehicleCrewPerTeam": 5, "bots": 64,
            "bots_switches": {"Combat": True, "Mortars": False}}, "operations": {"InitialTickets": 620}}
        deploy = lambda c: self.request(httpd, "/api/game-dir/deploy",
                                       target | {"config": c, "write_mod_config": True})
        result = deploy(config)
        self.assertEqual((self.game/f"config.txt.{result['backup_id']}.bak").read_bytes(), original.encode("utf-16"))
        loaded = self.request(httpd, "/api/game-dir/load", target)
        self.assertEqual(loaded["config"]["bot_names"], ["蓝杉", "Lark"])
        self.assertEqual(loaded["config"]["mod_config"]["MaxVehicleCrewPerTeam"], 5)
        self.assertEqual(loaded["config"]["operations"]["InitialTickets"], 620)
        self.assertTrue(loaded["config"]["mod_config"]["UnlockAll"])
        updated = path.read_bytes().decode("utf-16")
        self.assertIn(' Count = "64"  ; 数量\r\n', updated)
        path.write_bytes(updated.replace("PRIVATE-PASS","PRIVATE-NEW").encode("utf-16"))
        self.assertNotIn("PRIVATE-", json.dumps([result,loaded,self.request(httpd,"/api/state"),
                                                self.request(httpd,"/api/game-dir/inspect",target)]))
        deploy(next(p["config"] for p in engine.list_presets() if p["id"]=="stock_gameplay"))
        self.assertEqual(path.read_bytes(),original.replace("PRIVATE-PASS","PRIVATE-NEW").encode("utf-16"))
        logs = b"".join(p.read_bytes() for p in (self.root/"logs").rglob("*") if p.is_file())
        self.assertNotIn(b"PRIVATE-", logs)

    def test_legacy_state_reads_installed_configuration_without_writing_it(self):
        # Earlier releases stored only game_dir, even after deploying both elite switches.
        self.state_path.write_text(json.dumps({"game_dir": str(self.game)}), encoding="utf-8")
        engine.deploy_to_game_dir({"elite_kits": {"enabled": True, "player_enabled": True}}, self.game)
        (self.game / engine.MOD_FILE).write_bytes(b"\xef\xbb\xbf; original\r\n[Bots]\r\nCount=73\r\nunknown=\xff\r\n")
        before = {p: p.read_bytes() for p in self.game.rglob("*") if p.is_file()}
        httpd = self.serve()
        state = self.request(httpd, "/api/state")
        self.assertEqual((state["config_dir"], state["config_source"], state["load_error"]), ("files", "game", None))
        self.assertTrue(state["config"]["elite_kits"]["enabled"])
        self.assertTrue(state["config"]["elite_kits"]["player_enabled"])
        self.assertEqual(state["config"]["mod_config"]["bots"], 73)
        self.request(httpd, "/api/game-dir/inspect", {"game_dir": str(self.game)})
        self.assertEqual(before, {p: p.read_bytes() for p in self.game.rglob("*") if p.is_file()})
        self.assertEqual(json.loads(self.state_path.read_text()), {"game_dir": str(self.game)})

    def test_deploy_save_package_and_manual_load_restore_the_chosen_source(self):
        httpd = self.serve()
        target = {"game_dir": str(self.game)}
        self.assertEqual(self.request(httpd, "/api/state")["config_source"], "repo")
        deployed = self.request(httpd, "/api/game-dir/deploy", target | {"config": {"elite_kits": {"player_enabled": True}}})
        self.assertTrue(deployed["elite_profile"]["enabled"])
        self.assertFalse(deployed["elite_profile"]["ready"])
        self.assertEqual(self.request(self.serve(), "/api/state")["config_source"], "game")
        self.request(httpd, "/api/save-repo", {"config": {}})
        self.request(httpd, "/api/game-dir/inspect", target)
        package = self.request(self.serve(), "/api/state")
        self.assertEqual(package["config_source"], "repo")
        self.assertFalse(package["config"]["elite_kits"]["player_enabled"])
        self.assertTrue(self.request(httpd, "/api/game-dir/load", target)["config"]["elite_kits"]["player_enabled"])
        reopened = self.request(self.serve(), "/api/state")
        self.assertEqual(reopened["config_source"], "game")
        self.assertTrue(reopened["config"]["elite_kits"]["player_enabled"])
        other = self.root / "另一套安装"
        other.mkdir()
        fresh = self.request(self.serve(game_dir=other), "/api/state")
        self.assertEqual((fresh["game_dir"], fresh["config_source"], fresh["load_error"]), (str(other), "repo", None))

    def test_unreadable_install_falls_back_visibly_and_can_recover(self):
        httpd = self.serve()
        target = {"game_dir": str(self.game)}
        self.request(httpd, "/api/game-dir/deploy", target | {"config": {"elite_kits": {"enabled": True}}})
        patches = self.game / engine.PATCH_FILE
        original = patches.read_bytes()
        patches.write_bytes(b"malformed patch\n")
        failed = self.request(httpd, "/api/state")
        self.assertEqual(failed["config_source"], "repo")
        self.assertIn("游戏目录配置读取失败", failed["load_error"])
        self.assertEqual(patches.read_bytes(), b"malformed patch\n")
        patches.write_bytes(original)
        restored = self.request(httpd, "/api/state")
        self.assertEqual((restored["config_source"], restored["load_error"]), ("game", None))
        self.assertTrue(restored["config"]["elite_kits"]["enabled"])

    def test_rollback_to_uninstalled_configuration_remembers_package_source(self):
        httpd = self.serve()
        target = {"game_dir": str(self.game)}
        deployment = self.request(httpd, "/api/game-dir/deploy", target | {"config": {}})
        self.request(httpd, "/api/game-dir/rollback", target | {"backup_id": deployment["backup_id"]})
        state = self.request(self.serve(), "/api/state")
        self.assertEqual((state["config_source"], state["load_error"]), ("repo", None))
        self.assertFalse((self.game / engine.PATCH_FILE).exists())

    def test_occupied_port_prints_the_new_url_and_release(self):
        old = self.serve()
        port = old.server_address[1]
        new = server.create_server(port, state_path=self.state_path, log_dir=self.root / "logs")
        self.addCleanup(new.server_close)
        self.assertNotEqual(new.server_address[1], port)
        output = io.StringIO()
        with patch.object(server, "create_server", return_value=new), patch.object(new, "serve_forever"), redirect_stdout(output):
            server.main(["--port", str(port), "--no-browser"])
        self.assertIn(f"BF1BOT GUI: http://{new.authority}/", output.getvalue())
        self.assertIn(engine.RELEASE_VERSION, output.getvalue())
        self.assertIn(f"端口 {port} 已被占用", output.getvalue())
