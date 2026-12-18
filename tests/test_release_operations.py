import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == "nt", "Windows release scripts")
class ReleaseOperationTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory(prefix="bf1-release-operations-")
        self.addCleanup(self.workspace.cleanup)
        root = Path(self.workspace.name)
        self.package = root / "private-package-fixture"
        self.game = root / "private-game-fixture"
        self.temp = root / "temp"
        self.logs = self.package / "bf1bot_logs"
        self.game.mkdir()
        self.temp.mkdir()
        (self.package / "scripts").mkdir(parents=True)
        source = Path(__file__).resolve().parents[1] / "release/scripts"
        for name in ("install", "uninstall", "check_update", "update_local", "operation_log"):
            shutil.copyfile(source / (name + ".ps1"), self.package / "scripts" / (name + ".ps1"))
        (self.package / "VERSION").write_text("0.4.2-beta.1\n", encoding="ascii")

    def run_script(self, name, code, *args):
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                 str(self.package / "scripts" / (name + ".ps1")), *map(str, args)],
                                cwd=self.package, env=os.environ | {"TMP": str(self.temp), "TEMP": str(self.temp)},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", timeout=45)
        self.assertEqual(result.returncode, code, result.stdout)
        return result.stdout

    def records(self, operation, directory=None):
        path, = (directory or self.logs).glob(f"operation-{operation}-*.jsonl")
        self.assertRegex(path.name, rf"^operation-{operation}-[0-9a-f]{{32}}\.jsonl$")
        raw = path.read_text(encoding="utf-8")
        for private in (str(self.package.parent), self.package.name, self.game.name, "private-tag-value"):
            self.assertNotIn(private, raw)
        rows = [json.loads(line) for line in raw.splitlines()]
        for row in rows:
            self.assertEqual(row["operation"], operation)
            self.assertEqual(row["version"], "0.4.2-beta.1")
            self.assertRegex(row["package_id"], "^[a-f0-9]{16}$")
        self.assertEqual(rows[0]["event"], "started")
        return rows

    def test_four_script_failures_are_distinct_and_path_free(self):
        self.run_script("install", 1, "-NonInteractive", "-GameDir", self.game)
        self.run_script("uninstall", 1, "-NonInteractive", "-GameDir", self.game)
        self.run_script("check_update", 1, "-CheckOnly", "-Tag", "private-tag-value", "-GameDir", self.game)
        self.run_script("update_local", 1, "-DryRun", "-GameDir", self.game)
        target_id = hashlib.sha256(str(self.game).lower().encode()).hexdigest()[:16]
        for name, stage in (("install", "package_integrity_failed"), ("uninstall", "executable_missing"),
                            ("update_online", "runtime_missing"), ("update_local", "runtime_missing")):
            rows = self.records(name)
            self.assertEqual((rows[-1]["event"], rows[-1]["exit_code"]), (stage, 1))
            if name != "install":
                self.assertIn(target_id, [row.get("target_id") for row in rows])

    def test_probe_output_and_readonly_fallback(self):
        self.logs.write_text("log directory is unavailable", encoding="ascii")
        (self.package / "BF1OFFLINE.exe").touch()
        self.assertEqual(self.run_script("install", 0, "-DetectOnly").strip(), str(self.package))
        fallback = self.temp / "BF1BOT-OperationLogs"
        last = self.records("install", fallback)[-1]
        self.assertEqual((last["event"], last["exit_code"]), ("detect_found", 0))
        fallback.rename(self.temp / "saved-log")
        fallback.touch()
        self.assertIn("缺少随包 Python", self.run_script("update_local", 1, "-NonInteractive"))
        (self.package / "scripts/operation_log.ps1").write_bytes(b"")
        self.assertIn("缺少随包 Python", self.run_script("check_update", 1, "-NonInteractive"))
        (self.package / "scripts/operation_log.ps1").unlink()
        self.assertIn("缺少随包 Python", self.run_script("check_update", 1, "-NonInteractive"))

    def test_successful_uninstall_flushes_final_record(self):
        sample = bytearray(1_000_000)
        struct.pack_into("<H", sample, 0, 0x5A4D)
        struct.pack_into("<I", sample, 0x3C, 0x80)
        struct.pack_into("<IH", sample, 0x80, 0x4550, 0x8664)
        struct.pack_into("<HH", sample, 0x96, 0x2000, 0x20B)
        struct.pack_into("<I", sample, 0xD0, 0x1000000)
        (self.game / "bf1bot.dll").write_bytes(sample)
        (self.game / "BF1OFFLINE.exe").touch()
        self.run_script("uninstall", 0, "-NonInteractive", "-GameDir", self.game)
        rows = self.records("uninstall")
        self.assertIn("restoring_upstream", [row["event"] for row in rows])
        self.assertEqual((rows[-1]["event"], rows[-1]["exit_code"]), ("completed", 0))
        self.assertEqual((self.game / "dinput8.dll").read_bytes(), sample)
