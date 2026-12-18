"""内置和自定义 Frosty 启动选项测试。"""
import json
import shutil
import sys
import unittest
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gui import engine  # noqa: E402


def write_profile(game, name, mods, *, layout=True):
    patch = game / "ModData" / name / "Patch"
    patch.mkdir(parents=True, exist_ok=True)
    (patch.parent / "Data").mkdir(exist_ok=True)
    if layout:
        (patch / "layout.toc").write_bytes(b"layout")
    else:
        (patch / "layout.toc").unlink(missing_ok=True)
    (patch / "mods.json").write_text(json.dumps([{"name": m} for m in mods]), encoding="utf-8")


def main():
    root = Path(tempfile.mkdtemp(prefix="bf1bot-launch-"))
    try:
        game = root / "game"
        game.mkdir()
        # 关闭时恒为空参数
        assert engine.launch_args(game, frontline=False) == ""
        # 开启但方案缺失：给出可操作的报错
        status = engine.frontline_profile(game)
        assert not status["ready"] and "BF1Bot-Frontline" in status["reason"], status
        try:
            engine.launch_args(game, frontline=True)
        except engine.ConfigError as exc:
            assert "BF1-Verdun-Frontline.fbmod" in str(exc), str(exc)
            print("missing scheme rejected with guidance")
        else:
            raise AssertionError("missing scheme must raise")
        # 方案里有但不含出生点修正
        write_profile(game, "BF1Bot-Frontline", ["BF1 Bot Elite Deployment"])
        assert not engine.frontline_profile(game)["ready"]
        print("scheme without the spawn fix is not selected")
        # 正常方案
        write_profile(game, "BF1Bot-Frontline", [engine.FRONTLINE_MOD])
        status = engine.frontline_profile(game)
        assert status["ready"], status
        args = engine.launch_args(game, frontline=True)
        assert args == '-dataPath "ModData/BF1Bot-Frontline"', args
        print("ready scheme -> " + args)
        # 缺 layout.toc 不算就绪
        write_profile(game, "BF1Bot-Frontline", [engine.FRONTLINE_MOD], layout=False)
        assert not engine.frontline_profile(game)["ready"]
        print("missing layout.toc is not ready")
        # 已部署的精英开关关闭时，自动启动不选择资源。
        assert engine.elite_launch_args(game) == ""
        print("PASS launch options")
    finally:
        shutil.rmtree(root, ignore_errors=True)


class LaunchOptionsTests(unittest.TestCase):
    def test_frontline_and_original_resources(self):
        main()

    def test_custom_profile_key_validation(self):
        for name in ("Default", "真实 战场-2_1", "a" * 128):
            with self.subTest(name=name):
                key = "custom:" + name
                self.assertEqual(engine.custom_profile_name(key), name)
                self.assertTrue(engine.is_valid_launch_profile_key(key))
        for key in engine.LAUNCH_PROFILES:
            self.assertTrue(engine.is_valid_launch_profile_key(key))
            self.assertIsNone(engine.custom_profile_name(key))
        rejected = ("", " ", " .", " leading", "trailing ", "name.", ".", "..", "../escape", "a/b", "a\\b",
                    'a"b', "C:drive", "name:stream", "a" * 129, *(f"a{c}b" for c in '*?<>|\0\t\n\x1f\x7f\ud800'))
        for key in (None, [], {}, 1, "Default", *("custom:" + name for name in rejected)):
            with self.subTest(key=key):
                self.assertIsNone(engine.custom_profile_name(key))
                self.assertFalse(engine.is_valid_launch_profile_key(key))
                with self.assertRaisesRegex(engine.ConfigError, "未知的启动方案"):
                    engine.launch_selection(".", key)

    def test_discovers_direct_custom_profile_folders_in_case_insensitive_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ModData"
            self.assertEqual(engine.discover_custom_profiles(tmp), [])
            root.mkdir()
            (root / "not a scheme").touch()
            for name in ("zebra", "真实 战场", "Default", "alpha Pack", ".hidden/Nested", engine.FRONTLINE_PROFILE.lower(),
                         engine.ELITE_AI_PROFILE.upper(), engine.ELITE_AI_FRONTLINE_PROFILE):
                (root / name).mkdir(parents=True)
            self.assertEqual(engine.discover_custom_profiles(tmp), [
                ("custom:" + name, name) for name in ("alpha Pack", "Default", "zebra", "真实 战场")
            ])


if __name__ == "__main__":
    unittest.main()
