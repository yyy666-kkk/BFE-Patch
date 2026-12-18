"""Check a verified BFE-Patch built DLL in a disposable host, without MSK or BF1."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from gui import compat

# A data-only stand-in. Large enough to exercise the profile mismatch branch.
STUB = """
__declspec(dllexport) unsigned char bfe_fixture_only[0xf00000];
"""
CHECK = """
import ctypes as ct
from pathlib import Path
p = Path.cwd() / "dinput8.dll"
dll = ct.WinDLL(str(p))
expected = ["DirectInput8Create", "DllCanUnloadNow", "DllGetClassObject",
            "DllRegisterServer", "DllUnregisterServer", "GetdfDIJoystick"]
for ordinal, name in enumerate(expected, 1):
    if ct.cast(dll[ordinal], ct.c_void_p).value != ct.cast(getattr(dll, name), ct.c_void_p).value:
        raise RuntimeError(name)
status = dll.DllCanUnloadNow()
if status not in (0, 1):
    raise RuntimeError(f"unexpected DllCanUnloadNow result {status}")
log = Path("bf1bot_patch.log").read_text(encoding="utf-8", errors="replace")
if "BFE-Patch disabled: MSK binary profile mismatch" not in log:
    raise RuntimeError(log)
if "unpack_ready" in log or "patches: loaded" in log:
    raise RuntimeError("AI setup should have stopped")
print("PASS actual Win64 DLL load, six exports, DirectInput status, unknown MSK rejected for gameplay")
"""


def main(dll):
    data = dll.read_bytes()
    if hashlib.sha256(data).hexdigest() != compat.BFE_IMAGE:
        raise SystemExit("Unrecognized build. Aborting without loading.")
    with tempfile.TemporaryDirectory(prefix="bfe-host-") as tmp:
        base = Path(tmp)
        (base / "fixture.c").write_text(STUB, encoding="ascii")
        gcc = shutil.which("gcc")
        if not gcc:
            raise SystemExit("gcc is required")
        subprocess.run([gcc, "-shared", "-static", "-o", "bf1bot.dll", "fixture.c"],
                       cwd=base, check=True, timeout=40)
        (base / "dinput8.dll").write_bytes(data)
        subprocess.run([sys.executable, "-B", "-I", "-c", CHECK], cwd=base, check=True, timeout=20)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: smoke_binary.py BFE_DLL")
    main(Path(sys.argv[1]))
