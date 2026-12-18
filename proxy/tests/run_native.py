"""Run the native fixtures with unpacked upstream code, never an installed game."""
from pathlib import Path
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[1]
FRAME = {"bot_names", "bot_respawn", "bot_weapon_preferences", "gameplay_frames", "operations_spawn",
         "respawn_observer", "vehicle_claims", "vehicle_side_routes"}
NO_INPUT = {"bfe_policy", "core_scheduling", "defender_relief_load", "player_priority", "repair_scenarios", "vehicle_routes"}


SYNTHETIC = {"defender_relief": ["--synthetic"], "bot_respawn": []}


def main(image=None, offline_pe=None, *, compile_all=False):
    standalone = image is None
    tests = sorted(TESTS.glob("*.c"))
    passed = compiled = 0
    with tempfile.TemporaryDirectory(prefix="bf1-native-") as directory:
        for src in tests:
            skip = standalone and src.stem not in NO_INPUT and src.stem not in SYNTHETIC
            if skip and not compile_all:
                continue
            exe = Path(directory) / (src.stem + ".exe")
            asm = [] if src.stem == "respawn_engine" else ["proxy/repair.S"]
            if src.stem in FRAME:
                asm.append("proxy/tests/gameplay_frame.S")
            subprocess.run(["gcc", "-O2", "-Iproxy", src, *asm, "-o", exe], cwd=ROOT, check=True)
            compiled += 1
            if skip:
                continue
            args = [] if src.stem in NO_INPUT else [offline_pe if src.stem == "respawn_engine" else image]
            if standalone and src.stem in SYNTHETIC:
                args = SYNTHETIC[src.stem]
            print(src.stem, flush=True)
            subprocess.run([exe, *args], cwd=ROOT, check=True, timeout=120)
            passed += 1
    print(f"{compiled} compiled, {passed} passed, {len(tests)-passed} skipped (need external images)")


if __name__ == "__main__":
    if sys.argv[1:] in (["--standalone"], ["--standalone", "--compile-all"]):
        main(compile_all="--compile-all" in sys.argv)
    elif len(sys.argv) == 3:
        main(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
    else:
        sys.exit("usage: run_native.py --standalone [--compile-all] | STOCK_MOD_RVA_IMAGE OFFLINE_RUNTIME_PE")
