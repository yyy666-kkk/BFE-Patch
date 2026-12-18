import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools import verify_runtime_log as runtime


def log_rows(*events):
    return [f"ms={n} thread=19 {event}\n" for n, event in enumerate(events)]


WAIT = "bots_spawn_wait index=1 reason=no_enabled_team_spawn"
ALPS = "navigation_resource_unavailable map=MP_Alps mode=AirAssault0"


class AirDeploymentTests(unittest.TestCase):
    def test_server_loads_bound_the_counts(self):
        lines = log_rows(
            "frontend_local_level_mode mode=AirAssault0 actual=AirAssault0", WAIT,
            "vehicle_deployment_census points=12", ALPS, WAIT,
            "bots_spawn_wait index=1 permission=0", "vehicle_deployment_census points=0",
            "sparta_level_unload_cleanup", WAIT, "vehicle_deployment_census points=50",
            "navigation_resource map=MP_Other mode=AirAssault0 loaded=1",
            "vehicle_navigation_resource map=MP_Other mode=AirAssault0 loaded=1",
            "vehicle_deployment_census points=2", "vehicle_deployment_census points=6",
            "vehicle_deployment_census points=1", WAIT, WAIT,
            "navigation_resource_unavailable map=MP_Scar mode=Conquest0", WAIT,
            "vehicle_deployment_census points=99", ALPS, WAIT,
            "vehicle_navigation_resource map=MP_Scar mode=Conquest0 loaded=1", WAIT,
            "vehicle_deployment_census points=60", ALPS, "vehicle_deployment_census points=bad",
        )
        rounds = []
        result = runtime.read_log(iter(lines), air_deployment=rounds)
        self.assertEqual(result, runtime.read_log(iter(lines)))
        self.assertEqual(rounds, [
            dict(map="MP_Alps", navigation_missing=True, peak_points=0, wait_events=1),
            dict(map="MP_Other", navigation_missing=False, peak_points=6, wait_events=2),
            dict(map="MP_Alps", navigation_missing=True, peak_points=None, wait_events=1),
            dict(map="MP_Alps", navigation_missing=True, peak_points=None, wait_events=0),
        ])

    def test_cli_distinguishes_an_empty_catalog_from_no_observation(self):
        rows = log_rows(ALPS, "vehicle_deployment_census points=0", WAIT,
                        "navigation_resource map=MP_Alps mode=AirAssault0 loaded=0")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runtime_99.log"
            path.write_text("".join(rows), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                runtime.main(path)
        self.assertIn("第 1 次 MP_Alps，导航资源缺失，载具部署点峰值 0，等待可用阵营出生点 1 次", out.getvalue())
        self.assertIn("第 2 次 MP_Alps，导航资源缺失，载具部署点峰值 未记录，等待可用阵营出生点 0 次", out.getvalue())
