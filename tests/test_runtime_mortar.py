import io
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

from tools import verify_runtime_log as runtime


SEAT = "mortar_seat_entered index=20 entity=00AA seat=0 model=Gameplay/Gadgets/Support/Mortar/Mortar_Deployed_HE"
SHOT = "mortar_native_shot index=20 rounds=1 ammo_before=5 ammo_after=4 kind=0 target=00BB"
HIT = "native_damage shooter=20 victim=69 shooter_vehicle=0xaa victim_body=bb before=100 after=46 flags=5 generation=1"
ROUND = "native_round_phase entity=CC generation=1 phase=0"
ASSETS = "mortar_impact_assets index=20 entity=aa rounds=1 target=BB target_role=local_soldier shell=stock impact=stock dud=no_effect"


def lines(*events):
    return [f"ms={ms} thread=19 {event}\n" for ms, event in events]


def counts(rows):
    count = Counter()
    runtime.read_log(rows, (count, [], Counter(), Counter(), []))
    return count


class MortarLogTests(unittest.TestCase):
    def test_current_seat_target_explosive_flag_and_observed_health(self):
        rows = lines(
            (0, ROUND), (1000, SEAT), (1100, SHOT), (1101, ASSETS), (1120, ROUND), (3335, HIT),
            (3350, "native_damage_mounted_giver shooter=20 victim=69 entity=AA seat=0 before=100 after=46"),
            (3400, HIT.replace("shooter=20", "shooter=19")), (3400, HIT.replace("body=bb", "body=bc")),
            (3400, HIT.replace("vehicle=0xaa", "vehicle=ab")), (3400, HIT.replace("flags=5", "flags=16")),
            (3400, HIT.replace("generation=1", "generation=2")), (3400, HIT.replace("after=46", "after=100")),
            (3400, HIT.replace("before=100", "before=nan")), (3400, HIT.replace("after=46", "after=-inf")),
            (3400, HIT.replace("flags=5", "flags=bad")), (3400, HIT.replace("flags=5", "flags=-1")),
            (3400, ASSETS.replace("entity=aa", "entity=0")), (16101, HIT),
            (16200, SHOT.replace("kind=0", "kind=1")), (17300, HIT),
            (17400, "native_vehicle_damage shooter=20 attacker_vehicle=aa target=bb before=36.2 after=15.0 flags=4"),
        )
        count = counts(rows)
        self.assertEqual(count["mortar_native_shot"], 2)
        self.assertEqual(count["mortar_target_soldier_damage"], 1)
        self.assertEqual(count["mortar_target_vehicle_damage"], 1)
        self.assertEqual(count["mortar_asset_samples"], 1)
        self.assertEqual(count["mortar_impact_stock"], 1)
        self.assertEqual(count["mortar_dud_no_effect"], 1)
        self.assertEqual(count["mortar_local_soldier_targets"], 1)
        self.assertEqual(count["mortar_local_soldier_damage"], 1)

    def test_target_identity_refers_to_the_same_shot(self):
        for asset in (ASSETS.replace("rounds=1", "rounds=2"), ASSETS.replace("target=BB", "target=bc"),
                      ASSETS.replace("local_soldier", "unknown"), ASSETS.replace("local_soldier", "other_soldier"),
                      ASSETS.replace("entity=aa", "entity=bb")):
            with self.subTest(asset=asset):
                count = counts(lines((0, SEAT), (10, SHOT), (11, asset), (2000, HIT.replace("victim=69", "victim=-1"))))
                self.assertEqual(count["mortar_target_soldier_damage"], 1)
                self.assertEqual(count["mortar_local_soldier_damage"], 0)
        count = counts(lines((0, SEAT), (10, SHOT), (11, ASSETS), (12, ASSETS)))
        self.assertEqual(count["mortar_soldier_identity_samples"], 1)

    def test_state_boundaries_and_incomplete_observations(self):
        for boundary in (
            "sparta_level_unload_cleanup", "sparta_level_loaded_ready", "bots_level level=another",
            ROUND.replace("generation=1", "generation=2"), ROUND.replace("phase=0", "phase=1"),
            "mortar_deploy_begin index=20 team_limit=1", "mortar_seat_exit index=20 entity=aa",
            "alpha_infantry_spawn_actual index=20", "vehicle_native_enter index=20 entity=de seat=0 confirmed=1",
            SEAT.replace("entity=00AA", "entity=ab"), SEAT.replace("Mortar_Deployed_HE", "Mortar_Deployed"),
            SEAT.replace("seat=0", "seat=1"), SHOT.replace("target=00BB", "target=bc"),
            SHOT.replace("target=00BB", "target=0000"), SHOT.replace("ammo_after=4", "ammo_after=5"),
            SHOT.replace("ammo_before=5", "ammo_before=unknown"),
        ):
            with self.subTest(boundary=boundary):
                rows = lines((0, ROUND), (10, SEAT), (100, SHOT), (200, boundary), (2000, HIT))
                self.assertEqual(counts(rows)["mortar_target_soldier_damage"], 0)
        for rows in (lines((1, SHOT), (3, HIT)), lines((2, SEAT), (1, SHOT), (3, HIT)),
                     lines((1, SEAT), (3, SHOT), (2, HIT))):
            self.assertEqual(counts(rows)["mortar_target_soldier_damage"], 0)

    def test_report_separates_missing_telemetry_from_a_missing_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runtime_56.log"
            rows = lines((10, SEAT), (100, SHOT))
            path.write_text("".join(rows), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as current:
                runtime.main(path)
            self.assertIn("此日志未记录", current.getvalue())
            self.assertIn("玩家本人是否掉血待确认", current.getvalue())
            path.write_text("".join(rows + lines((101, ASSETS), (2000, HIT))), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as observed:
                runtime.main(path)
            self.assertIn("步兵 1 条，载具 0 条", observed.getvalue())
            self.assertIn("正常弹着效果（原版路径 1）", observed.getvalue())
            self.assertIn("哑弹效果（缺效果引用 1）", observed.getvalue())
            self.assertIn("关联该玩家实际掉血 1 条", observed.getvalue())
            self.assertIn("客户端特效播放仍需单独证据", observed.getvalue())
