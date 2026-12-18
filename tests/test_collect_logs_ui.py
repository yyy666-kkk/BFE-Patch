"""Exercise the shipped batch file and the WinForms controls on a non-input Windows desktop."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import venv


ROOT = Path(__file__).resolve().parents[1]
PS_RELATIVE = "System32/WindowsPowerShell/v1.0/powershell.exe"
RECORDER = r'''
import json, sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
args = sys.argv[1:]
if args == ["--detect-game"]:
    print(str(root / "探测 & (游戏)") if not (root / "skip-detection").exists() else "", flush=True)
    raise SystemExit(0)
(root / "observed.json").write_text(json.dumps(args), encoding="utf-8")
print("fixture progress", flush=True)
time.sleep(0.55)
output = Path(args[args.index("--output-dir") + 1]) if "--output-dir" in args else root
if output.name == "unwritable":
    print("fixture destination refused", file=sys.stderr, flush=True)
    raise SystemExit(1)
result = output / "诊断包 (1).zip"
result.write_bytes(b"fixture")
print(f"诊断包已保存到 {result}", flush=True)
print("请手工提供诊断包。", flush=True)
'''

DRIVER = r'''
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
try {
    . (Join-Path $root 'scripts/collect_logs_ui.ps1')
    Add-Type -AssemblyName System.Windows.Forms
    [Windows.Forms.Application]::SetUnhandledExceptionMode('ThrowException')
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class DesktopKey {
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern IntPtr SendMessage(IntPtr h, uint message, IntPtr wparam, IntPtr lparam);
}
"@
    function Check($condition, $label) { if (!$condition) { throw $label } }
    function Until([scriptblock]$predicate) {
        $watch = [Diagnostics.Stopwatch]::StartNew()
        do {
            [Windows.Forms.Application]::DoEvents()
            if (& $predicate) { return }
            Start-Sleep -Milliseconds 15
        } while ($watch.ElapsedMilliseconds -lt 10000)
        throw "Timeout at $stage, status=$($form.Tag.Status.Text)"
    }
    function DialogKey($form, [Windows.Forms.Keys]$key) {
        $method = [Windows.Forms.Form].GetMethod('ProcessDialogKey', [Reflection.BindingFlags]'NonPublic, Instance')
        [void]$method.Invoke($form, @($key))
    }
    $form = New-LogCollectorWindow $root
    $form.Show()
    $state = $form.Tag
    $stage = 'automatic path'
    Until { $null -eq $state.Detector }
    Check ($state.Mode.SelectedIndex -eq 0) 'default mode is not full'
    Check ($state.Game.Text -eq (Join-Path $root '探测 & (游戏)')) 'detected game missing'
    Check ($state.Output.Text -eq $root) 'default output'
    $h = $state.Mode.Handle
    [void][DesktopKey]::SendMessage($h, 0x100, [IntPtr]40, [IntPtr]0)
    Check ($state.Mode.SelectedIndex -eq 1) 'Down did not select compact'
    [void][DesktopKey]::SendMessage($h, 0x100, [IntPtr]38, [IntPtr]0)
    Check ($state.Mode.SelectedIndex -eq 0) 'Up did not select full'
    $point = [IntPtr]((($state.Mode.GetItemRectangle(1).Top + 2) -shl 16) + 4)
    [void][DesktopKey]::SendMessage($h, 0x201, [IntPtr]1, $point)
    $downSelection = $state.Mode.SelectedIndex
    [void][DesktopKey]::SendMessage($h, 0x202, [IntPtr]0, $point)
    Check ($state.Mode.SelectedIndex -eq 1) "mouse selection after down=$downSelection/up=$($state.Mode.SelectedIndex) size=$($state.Mode.ClientSize) item=$($state.Mode.GetItemRectangle(1)) point=$point top=$($state.Mode.TopIndex)"
    $output = Join-Path $root 'ZIP & (结果)'
    $state.Output.Text = $output + '\'
    $stage = 'Enter starts collection'
    DialogKey $form Enter
    Check ($null -ne $state.Worker) 'Enter did not start collection'
    Until { $state.Status.Text -eq 'fixture progress' }
    Check ($state.Progress.Visible -and !$state.Mode.Enabled) 'progress state'
    $form.Close()
    Check ($form.Visible) 'closed with an archive still being written'
    $stage = 'finished'
    Until { $null -eq $state.Worker }
    Check ($state.ExitCode -eq 0) $state.Result.Text
    Check ($state.Result.Text -eq (Join-Path $output '诊断包 (1).zip')) 'final output path'
    [string[]]$record = Get-Content -LiteralPath (Join-Path $root 'observed.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    Check ($record.Count -eq 5 -and $record[0] -eq '--compact' -and $record[2] -eq $state.Game.Text -and $record[4] -eq $state.Output.Text) "quoted argv ($($record.Count)): $($record -join ' | '), expected $($state.Game.Text), $($state.Output.Text)"
    DialogKey $form Escape
    Check (!$form.Visible) 'Escape did not dismiss completed window'
    $form.Dispose()
    [IO.File]::WriteAllText((Join-Path $root 'skip-detection'), '')
    $form = New-LogCollectorWindow $root
    $form.Show()
    $state = $form.Tag
    $stage = 'missing game'
    Until { $null -eq $state.Detector }
    Check (!$state.Game.Text) 'missing detection returned a path'
    $state.Output.Text = Join-Path $root 'unwritable'
    $form.AcceptButton.PerformClick()
    $stage = 'reported failure'
    Until { $null -eq $state.Worker }
    Check ($state.ExitCode -eq 1 -and $state.Result.Text -eq 'fixture destination refused') 'explicit destination failure'
    $state.Output.Text = $root
    $form.AcceptButton.PerformClick()
    $stage = 'default destination'
    Until { $null -eq $state.Worker }
    [string[]]$record = Get-Content -LiteralPath (Join-Path $root 'observed.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    Check ($record.Count -eq 1 -and $record[0] -eq '--full') 'default did not preserve CLI fallback'
    Check ($state.Result.Text -eq (Join-Path $root '诊断包 (1).zip')) 'default ZIP path'
    DialogKey $form Escape
    $form.Dispose()
    [IO.File]::WriteAllText((Join-Path $root 'disposition.txt'), 'passed')
    exit 0
} catch {
    [IO.File]::WriteAllText((Join-Path $root 'disposition.txt'), ($_ | Out-String) + $_.ScriptStackTrace)
    exit 1
}
'''


def private_desktop_process(command, cwd, timeout):
    class StartupInfo(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
                    ("title", wintypes.LPWSTR), *[(k, wintypes.DWORD) for k in (
                        "x", "y", "width", "height", "xchars", "ychars", "fill", "flags")],
                    ("show", wintypes.WORD), ("reserved_bytes", wintypes.WORD), ("buffer", ctypes.c_void_p),
                    ("stdin", wintypes.HANDLE), ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE)]

    class ProcessInfo(ctypes.Structure):
        _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
                    ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]

    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                    wintypes.DWORD, ctypes.c_void_p]
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.CloseDesktop.argtypes = [wintypes.HANDLE]
    kernel.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                                      ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo)]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    name = f"BF1CollectorTest-{os.getpid()}-{cwd.parent.name}"
    desktop = user.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    if not desktop:
        raise unittest.SkipTest(f"private WinForms desktop unavailable (error {ctypes.get_last_error()})")
    info = ProcessInfo()
    try:
        startup = StartupInfo(cb=ctypes.sizeof(StartupInfo), desktop=name)
        if not kernel.CreateProcessW(command[0], ctypes.create_unicode_buffer(subprocess.list2cmdline(command)),
                                     None, None, False, subprocess.CREATE_NO_WINDOW, None, str(cwd),
                                     ctypes.byref(startup), ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if kernel.WaitForSingleObject(info.process, timeout * 1000) != 0:
            kernel.TerminateProcess(info.process, 72)
            kernel.WaitForSingleObject(info.process, 3000)
            raise AssertionError("private desktop UI test timed out")
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(info.process, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value
    finally:
        if info.thread:
            kernel.CloseHandle(info.thread)
        if info.process:
            kernel.CloseHandle(info.process)
        user.CloseDesktop(desktop)


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell 5.1 and WinForms")
class LogCollectorUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shared = tempfile.TemporaryDirectory()
        cls.addClassCleanup(shared.cleanup)
        cls.venv = Path(shared.name) / "venv"
        venv.EnvBuilder(with_pip=False).create(cls.venv)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.package = Path(temp.name) / "收集 & (测试)"
        scripts = self.package / "scripts"
        scripts.mkdir(parents=True)
        runtime = self.package / "gui/runtime"
        runtime.mkdir(parents=True)
        shutil.copy2(self.venv / "Scripts/python.exe", runtime)
        shutil.copy2(self.venv / "pyvenv.cfg", runtime.parent)
        self.bat = shutil.copy2(ROOT / "release/一键打包日志.bat", self.package)
        shutil.copy2(ROOT / "release/scripts/collect_logs_ui.ps1", scripts)
        (scripts / "collect_logs.py").write_text(RECORDER, encoding="utf-8")
        self.game = self.package / "探测 & (游戏)"
        self.output = self.package / "ZIP & (结果)"
        self.game.mkdir()
        self.output.mkdir()

    def test_real_keyboard_mouse_progress_retry_and_actual_destination(self):
        driver = self.package / "driver.ps1"
        driver.write_text(DRIVER, encoding="utf-8-sig")
        ps = Path(os.environ["SystemRoot"]) / PS_RELATIVE
        code = private_desktop_process([str(ps), "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
                                        "-File", str(driver)], self.package, 30)
        details = self.package / "disposition.txt"
        self.assertEqual(code, 0, details.read_text(encoding="utf-8-sig") if details.exists() else "no result")
        self.assertEqual(details.read_text(encoding="utf-8-sig"), "passed")

    def test_batch_redirected_and_explicit_arguments_run_cli(self):
        for args, expected in (([], ["--full"]),
                               (["--compact", "--game-dir", str(self.game), "--output-dir", str(self.output)],
                                ["--compact", "--game-dir", str(self.game), "--output-dir", str(self.output)])):
            with self.subTest(args=args):
                proc = subprocess.run([os.environ["COMSPEC"], "/d", "/c", Path(self.bat).name, *args], cwd=self.package,
                                      input=b"", capture_output=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr).decode("utf-8", "replace"))
                self.assertIn("诊断包已保存到 ", proc.stdout.decode("utf-8"))
                self.assertEqual(json.loads((self.package / "observed.json").read_bytes()), expected)
