import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import venv

from gui import server


ROOT = Path(__file__).resolve().parents[1]
RECORDER = """\
import json, os, sys
from pathlib import Path
Path(os.environ['BF1_TEST_RECORD']).write_text(
    json.dumps([sys.executable, sys.argv[1:]]), encoding='utf-8')
raise SystemExit(int(os.environ.get('BF1_TEST_EXIT', 0)))
"""


class BrowserFailureTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Frontend regression tests use Node.js")
    def test_frontend_connection_recovery(self):
        node = shutil.which("node")
        version = subprocess.check_output([node, "--version"], text=True).strip()
        if int(version.lstrip("v").split(".")[0]) < 18:
            self.skipTest("Frontend regression tests use node:test from Node.js 18+")
        result = subprocess.run([node, "-"], cwd=ROOT, input=(ROOT / "tests/gui_connection.cjs").read_text("utf-8"),
                                capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_startup_auto_detects_with_remembered_game_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            state.write_text(json.dumps({"game_dir": tmp, "config_source": "game"}), encoding="utf-8")
            with (patch.object(server, "STATE_PATH", state), patch.object(server, "discover_game_dir", return_value=tmp) as detect,
                  patch.object(server, "create_server") as create, contextlib.redirect_stdout(io.StringIO())):
                server.main(["--port", "0", "--no-browser"])
                detect.assert_called_once_with(tmp)
                create.assert_called_once_with(0, game_dir=tmp)

    def test_prints_bound_url_and_serves_if_browser_fails(self):
        for failure in (False, OSError("no browser registered")):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                http = server.create_server(0, log_dir=tmp)
                opener = Mock(side_effect=failure) if isinstance(failure, Exception) else Mock(return_value=False)
                output = io.StringIO()
                with patch.object(server, "create_server", return_value=http), patch.object(server.webbrowser, "open", opener), \
                        patch.object(http, "serve_forever") as serve, contextlib.redirect_stdout(output):
                    server.main(["--port", "0"])
                opener.assert_called_once_with(f"http://{http.authority}/")
                serve.assert_called_once()
                self.assertIn(f"手动打开 http://{http.authority}/", output.getvalue())


class GameDiscoveryTests(unittest.TestCase):
    def test_saved_package_and_parent_precede_windows_probes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved, package = root / "saved", root / "package"
            saved.mkdir()
            package.mkdir()
            for directory in (saved, package, root):
                (directory / "BF1OFFLINE.exe").touch()
            with patch.object(server.engine, "REPO", package), patch.object(server, "_registry_game_dirs") as registry:
                self.assertEqual(server.discover_game_dir(str(saved)), str(package))
                (saved / "bf1bot.dll").touch()
                self.assertEqual(server.discover_game_dir(str(saved)), str(saved))
                (saved / "bf1bot.dll").unlink()
                (saved / "bf1bot_patch_version.txt").write_text("version=0.4.1\nversion_scheme=semver\n", encoding="ascii")
                self.assertEqual(server.discover_game_dir(str(saved)), str(saved))
                (package / "BF1OFFLINE.exe").unlink()
                self.assertEqual(server.discover_game_dir(None), str(root))
                registry.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows registry and drive paths")
    def test_registry_views_and_steam_libraries_precede_the_fixed_drive_fallback(self):
        import ctypes
        import winreg

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ea, uninstall, steam, library = (root / name for name in ("EA", "Uninstall", "Steam", "游戏库"))
            steam_game = library / server.STEAM_GAME
            common_game = root / "Games/BF1"
            for directory in (ea, uninstall, steam_game, common_game):
                directory.mkdir(parents=True)
                (directory / "BF1OFFLINE.exe").touch()
            (steam / "steamapps").mkdir(parents=True)
            vdf = steam / "steamapps/libraryfolders.vdf"
            path = str(library).replace("\\", "\\\\")
            vdf.write_text(f'"libraryfolders" {{ "1" {{ "path" "{path}" }} }}', encoding="utf-8-sig")
            hklm, hkcu = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER
            view = winreg.KEY_WOW64_32KEY
            uninstall_key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
            entries = {
                (hklm, r"SOFTWARE\Origin Games\Battlefield 1", view): {"Install Dir": f'"{ea}"'},
                (hklm, uninstall_key, view): {"subkeys": ("NoAccess", "Game")},
                ((hklm, uninstall_key, view), "Game", view): {
                    "DisplayName": "Battlefield 1 (Steam)", "InstallLocation": str(uninstall)},
                (hkcu, r"SOFTWARE\Valve\Steam", 0): {"SteamPath": str(steam)},
            }

            def open_key(hive, key, reserved, access):
                entry = (hive, key, access & (winreg.KEY_WOW64_32KEY | winreg.KEY_WOW64_64KEY))
                if entry not in entries:
                    raise PermissionError(key)
                return contextlib.nullcontext(entry)

            def query(key, name):
                if name not in entries[key]:
                    raise FileNotFoundError(name)
                return entries[key][name], winreg.REG_SZ

            with (patch.object(server.engine, "REPO", root / "package"),
                  patch.object(winreg, "OpenKey", side_effect=open_key),
                  patch.object(winreg, "QueryValueEx", side_effect=query),
                  patch.object(winreg, "QueryInfoKey", return_value=(2, 0, 0)),
                  patch.object(winreg, "EnumKey", side_effect=lambda key, i: entries[key]["subkeys"][i]),
                  patch.object(server, "_fixed_drives", return_value=iter([root])) as fixed,
                  patch.object(server.subprocess, "run", side_effect=AssertionError("unexpected process"))):
                for directory in (ea, uninstall, steam_game, common_game):
                    self.assertEqual(server.discover_game_dir(None), str(directory))
                    (directory / "BF1OFFLINE.exe").unlink()
                fixed.assert_called_once_with()

            with patch.object(ctypes.windll, "kernel32") as kernel:
                kernel.GetLogicalDrives.return_value = 0b11100
                kernel.GetDriveTypeW.side_effect = {"C:\\": 3, "D:\\": 4, "E:\\": 5}.__getitem__
                self.assertEqual(list(server._fixed_drives()), [Path("C:\\")])


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell and cmd.exe")
class WindowsLauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.venv = Path(temp.name) / "runtime template"
        venv.EnvBuilder(with_pip=False).create(cls.venv)
        system = Path(os.environ["SystemRoot"]) / "System32"
        cls.ps = str(system / "WindowsPowerShell/v1.0/powershell.exe")
        cls.cmd = str(system / "cmd.exe")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.gui = self.root / "测试发布包 & GUI" / "gui"
        self.gui.mkdir(parents=True)
        for name in ("launch_gui.bat", "launch_gui.ps1"):
            shutil.copy2(ROOT / "gui" / name, self.gui)
        self.script = self.gui / "server.py"
        self.script.write_text(RECORDER, encoding="utf-8")
        self.bin = self.root / "test-path"
        self.bin.mkdir()
        self.record = self.root / "arguments.json"
        self.trace = self.root / "probes.txt"
        self.env = dict(os.environ, PATH=str(self.bin), BF1_TEST_RECORD=str(self.record),
                        BF1_TEST_TRACE=str(self.trace), BF1_TEST_PYTHON=sys.executable,
                        BF1BOT_LOG_DIR=str(self.root / "logs"))
        self.env.pop("VIRTUAL_ENV", None)

    def install_runtime(self):
        runtime = self.gui / "runtime"
        runtime.mkdir()
        shutil.copy2(self.venv / "Scripts/python.exe", runtime)
        shutil.copy2(self.venv / "pyvenv.cfg", self.gui)
        return runtime / "python.exe"

    def command(self, entry, *args):
        if entry == "bat":
            return [self.cmd, "/d", "/c", "launch_gui.bat", *args]
        return [self.ps, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(self.gui / "launch_gui.ps1"), *args]

    def run_launcher(self, entry, *args):
        return subprocess.run(self.command(entry, *args), cwd=self.gui, env=self.env, input=b"\r\n",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)

    def shim(self, name, body):
        (self.bin / (name + ".cmd")).write_text(
            f'@echo off\n>>"%BF1_TEST_TRACE%" echo {name}\n{body}\n', encoding="ascii")

    def test_bundled_python_precedes_virtualenv_and_preserves_paths(self):
        runtime = self.install_runtime()
        self.env["VIRTUAL_ENV"] = str(self.venv)
        for entry, options in (("bat", ("--port", "--game-dir", "--proxy-dll", "--no-browser")),
                               ("ps", ("-Port", "-GameDir", "-ProxyDll", "-NoBrowser"))):
            with self.subTest(entry=entry):
                game = str(self.root / "游戏 & Game") + "\\"
                proxy = str(self.root / "补丁 版本" / "dinput8.dll")
                result = self.run_launcher(entry, options[0], "0", options[1], game,
                                           options[2], proxy, options[3])
                self.assertEqual(result.returncode, 0, result.stdout)
                python, args = json.loads(self.record.read_text("utf-8"))
                self.assertEqual(Path(python), runtime)
                self.assertEqual(args, ["--port", "0", "--game-dir", game, "--proxy-dll", proxy, "--no-browser"])

    def test_broken_launcher_and_old_python_fall_back_to_python3(self):
        self.shim("py", 'if not "%~1"=="-3" exit /b 9\nexit /b 42')
        self.shim("python", "echo 0")
        self.shim("python3", '"%BF1_TEST_PYTHON%" %*')
        self.env["BF1_TEST_EXIT"] = "29"
        result = self.run_launcher("bat", "--port", "8123")
        self.assertEqual(result.returncode, 29, result.stdout)
        self.assertIn(b"29", result.stdout)
        self.assertEqual(json.loads(self.record.read_text("utf-8"))[1], ["--port", "8123", "--app"])
        self.assertEqual(self.trace.read_text().splitlines(), ["py", "python", "python3"])

    def test_py_launcher_and_active_virtualenv(self):
        self.shim("py", 'if not "%~1"=="-3" exit /b 9\n"%BF1_TEST_PYTHON%" %2 %3 %4')
        for use_venv in (False, True):
            with self.subTest(virtualenv=use_venv):
                if use_venv:
                    self.env["VIRTUAL_ENV"] = str(self.venv)
                result = self.run_launcher("ps", "--no-browser")
                self.assertEqual(result.returncode, 0, result.stdout)
                python, args = json.loads(self.record.read_text("utf-8"))
                expected = self.venv / "Scripts/python.exe" if use_venv else Path(sys.executable)
                self.assertEqual(Path(python), expected)
                self.assertEqual(args, ["--no-browser"])
        self.assertEqual(self.trace.read_text().splitlines(), ["py"])

    def test_missing_python_keeps_actionable_error_before_pause(self):
        aliases = self.root / "local" / "Microsoft" / "WindowsApps"
        aliases.mkdir(parents=True)
        (aliases / "python.exe").touch()
        self.env.update(LOCALAPPDATA=str(self.root / "local"), PATH=str(aliases) + ";" + str(self.bin))
        self.shim("py", "exit /b 5")
        # Unmount the tester's registry drives in just this PowerShell process.
        # The real registry and installed Python entries stay available to the host.
        entry = self.gui / "launch_gui.ps1"
        entry.rename(self.gui / "actual.ps1")
        entry.write_text("Remove-PSDrive HKCU,HKLM -Force\n& (Join-Path $PSScriptRoot 'actual.ps1') @args\n"
                         "exit $LASTEXITCODE\n", encoding="utf-8-sig")
        for shell in ("bat", "ps"):
            with self.subTest(shell=shell):
                result = self.run_launcher(shell)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(b"Python 3.10", result.stdout)
                self.assertIn(b"gui\\runtime\\python.exe", result.stdout)
                self.assertIn(b"Add python.exe to PATH", result.stdout)
                if shell == "bat":
                    lines = result.stdout.splitlines()
                    last_hint = next(i for i, line in enumerate(lines) if b"Add python.exe to PATH" in line)
                    self.assertTrue(any(line.strip() for line in lines[last_hint + 1:]), "missing pause prompt")
                self.assertFalse(self.record.exists())

    def test_batch_serves_one_real_http_request(self):
        self.install_runtime()
        # Exit after one request so a failed assertion cannot leave a listener.
        self.script.write_text(
            "import os, sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, os.environ['BF1_TEST_REPO'])\nfrom gui import server\n"
            "def once(http):\n    http.timeout = 10\n    http.daemon_threads = False\n"
            "    ready = Path(os.environ['BF1_TEST_RECORD'])\n    pending = ready.with_suffix('.tmp')\n"
            "    pending.write_text(http.authority)\n    pending.replace(ready)\n    http.handle_request()\n"
            "server.LocalServer.serve_forever = once\nserver.main()\n", encoding="utf-8")
        self.env["BF1_TEST_REPO"] = str(ROOT)
        with subprocess.Popen(self.command("bat", "--port", "0", "--no-browser"), cwd=self.gui, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
            deadline = time.monotonic() + 30
            while not self.record.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if not self.record.exists():
                self.fail(f"launcher did not publish a listening address: {process.communicate(timeout=15)[0]!r}")
            authority = self.record.read_text()
            with contextlib.closing(http.client.HTTPConnection(authority, timeout=5)) as conn:
                conn.request("GET", "/")
                with conn.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    self.assertTrue(response.read())
            output = process.communicate(timeout=15)[0]
            self.assertEqual(process.returncode, 0, output)
            self.assertIn(f"http://{authority}/".encode(), output)


if __name__ == "__main__":
    unittest.main()
