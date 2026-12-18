"""Build or verify a versioned BF1BOT AI Patch package for Windows x64."""
import argparse
from codecs import BOM_UTF8
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

REPO = Path(__file__).resolve().parent.parent
if not __package__:
    sys.path.insert(0, str(REPO))

from gui.release_version import CONFIG_SCHEMA_VERSION, FULL_SHA, UPSTREAM_COMPATIBILITY, build_info, manifest_build_info
from tools.elite_deploy.verify_package import MOD_TITLES, VERDUN_FILENAME, verify_pair, verify_verdun

PROJECT = "BF1BOT AI Patch"
CHECKSUM_NAME = "SHA256SUMS.txt"
DEFAULT_OBJDUMP = Path(r"C:\msys64\ucrt64\bin\objdump.exe")
BASELINE = "gui/baseline_v35.json"
EQUIPMENT_CATALOG = "gui/data/class_equipment.json"
GUI_FILES = (
    "gui/engine.py", "gui/compat.py", "gui/server.py", "gui/logging_sys.py", "gui/frosty_layout.py", BASELINE, EQUIPMENT_CATALOG,
    "gui/release_version.py", "gui/elite_resources.py", "gui/launch_gui.bat", "gui/launch_gui.ps1",
    "gui/static/index.html", "gui/static/app.js", "gui/static/styles.css", "gui/presets/v34_default.json",
    "gui/presets/no_mortar_infantry.json", "gui/presets/vanilla_conservative.json",
    "gui/presets/intense_battlefield.json", "gui/presets/training_range.json", "gui/presets/stock_gameplay.json",
    "gui/data/multiplayer_names.txt", "tools/verify_runtime_log.py",
)
CONQUEST_PLUGIN = "Frosty/Plugins/BF1ConquestScore.dll"
ELITE_PLUGIN = "Frosty/Plugins/BF1EliteDeploy.dll"
ELITE_PREPARE = "Frosty/Tools/BF1ElitePrepare.exe"
VERDUN_MOD = f"Frosty/Mods/{VERDUN_FILENAME}"
PROXY = "files/dinput8.dll"
ELITE_PREPARE_SCRIPTS = ("准备精英兵资源.bat", "scripts/prepare_elite.ps1")
GAME_LAUNCHER = "启动离线游戏.bat"
GUI_LAUNCHER = "参数控制台.bat"
LOCAL_UPDATE = "一键更新-本地包.bat"
ONLINE_UPDATE = "一键检查更新.bat"
LOG_COLLECTOR_FILES = (
    "一键打包日志.bat", "scripts/collect_logs.py", "scripts/collect_logs_ui.ps1",
    "scripts/diagnostics_context.py", "scripts/operation_log.ps1",
)
RELEASE_FILES = (
    "一键安装.bat", "一键卸载还原.bat", GAME_LAUNCHER, GUI_LAUNCHER, LOCAL_UPDATE, ONLINE_UPDATE,
    "安装与回退说明.txt", "新手请先看.txt", "scripts/install.ps1", "scripts/uninstall.ps1",
    "scripts/check_update.ps1", "scripts/update_local.ps1", "scripts/update_release.py", "scripts/update_mirrors.txt",
)
WINDOWS_TEXT_FILES = tuple(
    name for name in (*GUI_FILES, *RELEASE_FILES, *ELITE_PREPARE_SCRIPTS, *LOG_COLLECTOR_FILES)
    if name.endswith((".bat", ".ps1")) or name in ("安装与回退说明.txt", "新手请先看.txt")
)
EXTENSION_FILES = ("extensions/corridor_roof_guard.json", "extensions/vehicle_goal_hysteresis.json")
PATCH_FILES = ("all.json", "bf1bot_patches.txt", "bf1bot_spot.ini", "bf1bot_tweaks.ini", *EXTENSION_FILES)
MAX_PAYLOAD_SIZE = 500_000  # Project code/data only. The embedded runtime and optional Frosty exports are checked separately.
GUI_RUNTIME_VERSION = "3.14.10"
GUI_RUNTIME_URL = f"https://www.python.org/ftp/python/{GUI_RUNTIME_VERSION}/python-{GUI_RUNTIME_VERSION}-embed-amd64.zip"
GUI_RUNTIME_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
# Digest of the sorted upstream filenames and their individual SHA-256 values.
GUI_RUNTIME_CONTENTS = "72fcc45fee2b74e63579171f9e2b2815c6e392773f6a275dedbeb0d94b295c10"


def gui_runtime_files(local_zip: Path | None) -> dict[str, bytes]:
    if local_zip is None:
        with urlopen(GUI_RUNTIME_URL, timeout=60) as response:
            data = response.read()
    else:
        data = local_zip.read_bytes()
    if hashlib.sha256(data).hexdigest() != GUI_RUNTIME_SHA256:
        raise ValueError(f"配置台运行时校验失败。请使用官方 Windows x64 嵌入包 {GUI_RUNTIME_URL}")
    with ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def verify_proxy_pe(dll_path: Path, objdump_path: Path) -> None:
    if not dll_path.is_file():
        raise FileNotFoundError(f"Missing compiled proxy DLL: {dll_path}")
    if not objdump_path.is_file():
        raise FileNotFoundError(f"Missing objdump tool: {objdump_path}")

    pe_out = subprocess.check_output([str(objdump_path), "-p", str(dll_path)], text=True, encoding="utf-8", errors="replace")
    deps = re.findall(r"DLL Name:\s*(\S+)", pe_out)
    if sorted(deps) != ["KERNEL32.dll", "ucrtbase.dll"]:
        raise AssertionError(f"Unexpected DLL imports in {dll_path}: {deps}")

    expected_exports = (
        "DirectInput8Create",
        "DllCanUnloadNow",
        "DllGetClassObject",
        "DllRegisterServer",
        "DllUnregisterServer",
        "GetdfDIJoystick",
    )
    for ordinal, name in enumerate(expected_exports, 1):
        if not re.search(rf"\+base\[\s*{ordinal}\]\s+\d+\s+{re.escape(name)}$", pe_out, re.M):
            raise AssertionError(f"Missing or mismatched export @{ordinal} {name}")


def verify_patches(patches_path: Path, spot_ini_path: Path, expected_count: int) -> None:
    if not patches_path.is_file():
        raise FileNotFoundError(f"Missing patch table: {patches_path}")
    if not spot_ini_path.is_file():
        raise FileNotFoundError(f"Missing spot ini: {spot_ini_path}")

    text = patches_path.read_text("utf-8")
    if "humanize" in text.lower():
        raise AssertionError("Unexpected obsolete experiment keyword 'humanize' found in bf1bot_patches.txt")

    active_rows = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#") and not line.strip().startswith(";")
    ]
    if len(active_rows) != expected_count:
        raise AssertionError(f"Expected {expected_count} active patches in {patches_path}, got {len(active_rows)}")

    spot_text = spot_ini_path.read_text("utf-8")
    if "enable_auto_spot=1" not in spot_text:
        raise AssertionError(f"Expected enable_auto_spot=1 in {spot_ini_path}")


def verify_windows_text(name: str, data: bytes) -> None:
    if name.endswith(".bat"):
        if not data.isascii():
            raise ValueError(f"{name} must be ASCII without a BOM")
    else:
        if not data.startswith(BOM_UTF8):
            raise ValueError(f"{name} requires a UTF-8 BOM for Windows PowerShell and Notepad")
        try:
            data[len(BOM_UTF8):].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{name} contains invalid UTF-8") from exc
    body = data.replace(b"\r\n", b"")
    if body == data or b"\r" in body or b"\n" in body:
        raise ValueError(f"{name} must use CRLF on every line")


def verify_release_text_files(repo: Path) -> None:
    for name in WINDOWS_TEXT_FILES:
        directory = repo if name.startswith("gui/") else repo / "release"
        verify_windows_text(name, (directory / name).read_bytes())


def archive_folder(info: dict, development: bool = False) -> str:
    suffix = "-development" if development else ""
    return f"BF1BOT-AI-Patch-{info['tag']}-win-x64{suffix}"


def source_info(root: Path, tag: str | None, *, require_tag: bool) -> dict:
    for name in ("VERSION.txt", "gui/VERSION", "gui/VERSION.txt", "release/VERSION", "release/VERSION.txt"):
        if (root / name).exists():
            raise ValueError(f"Remove duplicate version source {name}. Use the root VERSION.")
    info = build_info(root)
    if tag is None:
        if require_tag:
            raise ValueError("A release build requires --tag v<VERSION> pointing at HEAD")
        return info
    if tag != info["tag"]:
        raise ValueError(f"The release tag must match VERSION exactly: {info['tag']}")
    if not (root / ".git").exists() or not FULL_SHA.fullmatch(info["git_commit"] or ""):
        raise ValueError("A release build requires an identified Git checkout at HEAD")
    if info["dirty"] is not False:
        raise ValueError("A release build requires a clean Git working tree")
    result = subprocess.run(
        ["git", "-c", f"safe.directory={root.as_posix()}", "-C", str(root),
         "rev-parse", "--show-toplevel", "--verify", f"refs/tags/{tag}^{{commit}}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    lines = result.stdout.splitlines()
    if result.returncode or len(lines) != 2 or Path(lines[0]).resolve() != root.resolve() or lines[1] != info["git_commit"]:
        raise ValueError(f"Git tag {tag} must exist and point at HEAD ({info['git_commit']})")
    return info


def default_extension_rows(specs) -> int:
    count = 0
    for name, spec in specs:
        if (not isinstance(spec, dict) or spec.get("id") != Path(name).stem or
                type(spec.get("default")) is not bool or not isinstance(spec.get("patches"), list) or not spec["patches"]):
            raise ValueError(f"Invalid shipped patch extension: {name}")
        if spec["default"]:
            count += len(spec["patches"])
    return count


def patch_metadata(root: Path) -> dict:
    snapshot = json.loads((root / BASELINE).read_text("utf-8"))
    table = json.loads((root / "patches/all.json").read_text("utf-8"))
    count = len(snapshot["patches"])
    if table["area"] != snapshot["area"] or len(table["patches"]) != count:
        raise ValueError("Patch table area or count does not match the GUI baseline")
    patches = root / "patches"
    verify_patches(patches / "bf1bot_patches.txt", patches / "bf1bot_spot.ini", count)
    shipped = {path.relative_to(patches).as_posix() for path in (patches / "extensions").glob("*.json")}
    if shipped != set(EXTENSION_FILES):
        raise ValueError(f"Source patch extensions and release file list disagree: {sorted(shipped ^ set(EXTENSION_FILES))}")
    default_rows = default_extension_rows((name, json.loads((patches / name).read_bytes())) for name in EXTENSION_FILES)
    return dict(upstream_compatibility=UPSTREAM_COMPATIBILITY, config_schema=CONFIG_SCHEMA_VERSION,
                patch_baseline=snapshot["version"], patch_count=count, default_patch_count=count + default_rows)


def verify_binary_versions(paths: list[Path], info: dict) -> None:
    # Read version resources without loading project code or resolving Frosty assemblies.
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$paths = ConvertFrom-Json ([Console]::In.ReadToEnd())
$versions = @(foreach ($path in $paths) {
    $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($path)
    [PSCustomObject]@{
        FileVersion = $v.FileVersion
        FixedFileVersion = '{0}.{1}.{2}.{3}' -f $v.FileMajorPart, $v.FileMinorPart, $v.FileBuildPart, $v.FilePrivatePart
        ProductVersion = $v.ProductVersion
        Comments = $v.Comments
    }
})
ConvertTo-Json -InputObject $versions -Compress
"""
    result = subprocess.run([str(ps), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                            input=json.dumps([str(path.resolve()) for path in paths]), capture_output=True,
                            text=True, encoding="utf-8", errors="replace", check=True)
    versions = json.loads(result.stdout)
    expected = dict(FileVersion=info["windows_version"], FixedFileVersion=info["windows_version"],
                    ProductVersion=info["version"],
                    Comments=f"git={info['git_commit'] or 'unknown'} revision={info['revision']}")
    for path, version in zip(paths, versions, strict=True):
        for field, value in expected.items():
            if version.get(field) != value:
                raise ValueError(f"{path.name}: expected {field} {value!r}, found {version.get(field)!r}")


def sha256_stream(stream) -> str:
    digest = hashlib.sha256()
    for data in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(data)
    return digest.hexdigest()


def checksum_line(archive: Path) -> str:
    with archive.open("rb") as source:
        return f"{sha256_stream(source)}  {archive.name}\n"


def package_inputs(staging, info, proxy_dll, objdump_path, conquest_plugin, elite_plugin,
                   elite_prepare, elite_mods, development, verdun_mod=None):
    if not development and (conquest_plugin is None or elite_plugin is None):
        raise ValueError("Release packages require both --conquest-plugin and --elite-plugin, and the elite helper")
    if elite_prepare is not None and elite_plugin is None:
        raise ValueError("BF1ElitePrepare.exe requires BF1EliteDeploy.dll")
    if elite_plugin is not None and elite_prepare is None:
        elite_prepare = elite_plugin.with_name(Path(ELITE_PREPARE).name)

    # Copy external inputs before inspecting them so an overlapping build cannot swap a validated binary.
    binaries = {PROXY: proxy_dll}
    for name, path in ((CONQUEST_PLUGIN, conquest_plugin), (ELITE_PLUGIN, elite_plugin), (ELITE_PREPARE, elite_prepare)):
        if path is not None:
            if path.name != Path(name).name:
                raise ValueError(f"Expected a compiled {Path(name).name}")
            binaries[name] = path
    entries = {}
    for name, path in binaries.items():
        dest = staging / Path(name).name
        shutil.copyfile(path, dest)
        entries[name] = dest
    verify_proxy_pe(entries[PROXY], objdump_path)
    verify_binary_versions(list(entries.values()), info)

    if elite_mods is not None:
        mods_dir = staging / "mods"
        mods_dir.mkdir()
        for name in MOD_TITLES:
            dest = mods_dir / name
            shutil.copyfile(elite_mods / name, dest)
            entries[f"Frosty/Mods/{name}"] = dest
        if development:
            verify_pair(mods_dir)
        else:
            verify_pair(mods_dir, expected_release=info["version"])

    if verdun_mod is not None:
        if verdun_mod.name != VERDUN_FILENAME:
            raise ValueError(f"Expected {VERDUN_FILENAME}")
        dest = staging / VERDUN_FILENAME
        shutil.copyfile(verdun_mod, dest)
        verify_verdun(dest)
        entries[VERDUN_MOD] = dest

    release = REPO / "release"
    entries.update({name: release / name for name in (*RELEASE_FILES, *LOG_COLLECTOR_FILES)})
    if elite_plugin is not None:
        entries.update({name: release / name for name in ELITE_PREPARE_SCRIPTS})
    entries.update({name: REPO / name for name in ("VERSION", *GUI_FILES)})
    entries.update({f"files/{name}": REPO / "patches" / name for name in PATCH_FILES})
    return entries


def verified_manifest(archive: ZipFile, folder: str) -> dict:
    """Validate identity, file layout and every payload digest before callers extract anything."""
    prefix = folder + "/"
    names = archive.namelist()
    if len(names) != len(set(names)) or any(not name.startswith(prefix) for name in names):
        raise ValueError("Archive contains duplicate entries or a root different from its filename")
    contents = {name[len(prefix):] for name in names}
    if not {"manifest.json", "VERSION"} <= contents:
        raise ValueError("Archive requires root VERSION and manifest.json")
    if any(archive.getinfo(prefix + path).file_size > MAX_PAYLOAD_SIZE for path in ("manifest.json", "VERSION")):
        raise ValueError("Oversized package identity file")
    manifest = json.loads(archive.read(f"{folder}/manifest.json"))
    version = archive.read(f"{folder}/VERSION").decode("ascii").splitlines()
    if not isinstance(manifest, dict) or len(version) != 1 or version[0] != manifest.get("version"):
        raise ValueError("Packaged VERSION and manifest disagree")
    if manifest.get("project") != PROJECT or type(manifest.get("development")) is not bool:
        raise ValueError("Invalid project or development flag in manifest")
    info = manifest_build_info(version[0], manifest)
    if any(key not in manifest or manifest[key] != value for key, value in info.items()):
        raise ValueError("Incomplete or inconsistent package identity in manifest")
    if folder != archive_folder(info, manifest["development"]):
        raise ValueError("Archive name, package directory and manifest version must match")

    timestamp = manifest.get("build_time_utc")
    if not isinstance(timestamp, str) or not timestamp.endswith("Z"):
        raise ValueError("Manifest requires a UTC build timestamp")
    datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")

    contents.remove("manifest.json")
    hashes = manifest.get("files")
    if not isinstance(hashes, dict) or hashes.keys() != contents:
        raise ValueError("Manifest file list must contain exactly every payload file")
    required = {"VERSION", *GUI_FILES, *RELEASE_FILES, *(f"files/{name}" for name in PATCH_FILES), PROXY}
    # Older releases predate the collector. New bundles must ship its entry point and both helpers together.
    if contents.intersection(LOG_COLLECTOR_FILES):
        required.update(LOG_COLLECTOR_FILES)
    if not manifest["development"]:
        required.update((CONQUEST_PLUGIN, ELITE_PLUGIN))
    if ELITE_PLUGIN in contents:
        required.update((ELITE_PLUGIN, ELITE_PREPARE, *ELITE_PREPARE_SCRIPTS))
    elite_mods = {f"Frosty/Mods/{name}" for name in MOD_TITLES}
    if contents & elite_mods:
        required.update(elite_mods)
    mods = elite_mods | {VERDUN_MOD}
    optional = {CONQUEST_PLUGIN, VERDUN_MOD}
    for path in contents:
        runtime = path.startswith("gui/runtime/")
        if "\\" in path or ":" in path or any(part in ("", ".", "..") for part in path.split("/")):
            raise ValueError(f"Unsafe archive path: {path}")
        if runtime:
            continue
        if path not in required | optional:
            raise ValueError(f"Unexpected archive member: {path}")
        if path not in mods and archive.getinfo(prefix + path).file_size > MAX_PAYLOAD_SIZE:
            raise ValueError(f"Oversized archive member: {path}")
    if not required <= contents:
        raise ValueError(f"Missing archive members: {sorted(required - contents)}")
    runtime_digest = hashlib.sha256()
    for path, expected in sorted(hashes.items()):
        with archive.open(prefix + path) as source:
            if sha256_stream(source) != expected:
                raise ValueError(f"Payload SHA-256 mismatch: {path}")
        if path in WINDOWS_TEXT_FILES:
            verify_windows_text(path, archive.read(prefix + path))
        if path.startswith("gui/runtime/"):
            runtime_name = path.removeprefix("gui/runtime/")
            runtime_digest.update(runtime_name.encode("ascii") + b"\0" + bytes.fromhex(expected))
    if runtime_digest.hexdigest() != GUI_RUNTIME_CONTENTS:
        raise ValueError("Embedded runtime differs from the pinned Windows x64 distribution")
    if contents & mods:
        with TemporaryDirectory(prefix="bf1bot-verify-mods-") as directory:
            mods_dir = Path(directory)
            for path in sorted(contents & mods):
                with archive.open(prefix + path) as source, (mods_dir / Path(path).name).open("wb") as target:
                    shutil.copyfileobj(source, target)
            if contents & elite_mods:
                verify_pair(mods_dir, expected_release=None if manifest["development"] else manifest["version"])
            if VERDUN_MOD in contents:
                verify_verdun(mods_dir / VERDUN_FILENAME)

    baseline = json.loads(archive.read(prefix + BASELINE))
    table = json.loads(archive.read(prefix + "files/all.json"))
    rows = archive.read(prefix + "files/bf1bot_patches.txt").decode("utf-8").splitlines()
    count = sum(1 for row in rows if row.strip() and not row.lstrip().startswith(("#", ";")))
    default_rows = default_extension_rows(
        (name, json.loads(archive.read(prefix + "files/" + name))) for name in EXTENSION_FILES)
    if (manifest.get("upstream_compatibility") != UPSTREAM_COMPATIBILITY or
            type(manifest.get("config_schema")) is not int or manifest["config_schema"] != CONFIG_SCHEMA_VERSION or
            manifest.get("patch_baseline") != baseline["version"] or table["area"] != baseline["area"] or
            type(manifest.get("patch_count")) is not int or
            not (manifest["patch_count"] == count == len(table["patches"]) == len(baseline["patches"])) or
            type(manifest.get("default_patch_count")) is not int or manifest["default_patch_count"] != count + default_rows):
        raise ValueError("Manifest compatibility, schema, patch baseline or patch counts are inconsistent")
    return manifest


def verify_archive(zip_path: Path) -> dict:
    if zip_path.suffix != ".zip":
        raise ValueError("Expected a versioned .zip archive")
    sums = zip_path.with_name(CHECKSUM_NAME)
    if sums.read_text("ascii") != checksum_line(zip_path):
        raise ValueError(f"{CHECKSUM_NAME} does not match the complete ZIP and its filename")
    with ZipFile(zip_path) as archive:
        if zip_path.name.startswith("BFE-Patch-"):
            return verify_bfe(archive, zip_path.stem)
        return verified_manifest(archive, zip_path.stem)


def publish_file(source, dest):
    # Windows rename and POSIX hard-link creation both fail if the destination exists.
    if os.name == "nt":
        os.rename(source, dest)
    else:
        os.link(source, dest)


def publish_pair(staged_dir: Path, out_path: Path) -> None:
    if not out_path.parent.exists():
        try:
            staged_dir.rename(out_path.parent)
            return
        except OSError:
            if not out_path.parent.is_dir():
                raise
    checksum = out_path.with_name(CHECKSUM_NAME)
    staged_sum = staged_dir / CHECKSUM_NAME
    own_stat = staged_sum.stat()
    publish_file(staged_sum, checksum)
    try:
        publish_file(staged_dir / out_path.name, out_path)
    except BaseException:
        if os.path.samestat(own_stat, checksum.lstat()):
            checksum.unlink()
        raise


def staging_parent(out_path: Path) -> Path:
    parent = out_path.parent
    candidate = parent if parent.is_dir() else parent.parent
    if not parent.is_relative_to(REPO.resolve()):
        return candidate

    def ignored(path):
        result = subprocess.run(["git", "-c", f"safe.directory={REPO.as_posix()}", "-C", str(REPO),
                                 "check-ignore", "--quiet", "--", str(path.relative_to(REPO))], check=False)
        return result.returncode == 0

    # Keep both final files and temporary build data out of Git status.
    scratch = ".bf1bot-pack-staging"
    if not all(ignored(p) for p in (out_path, out_path.with_name(CHECKSUM_NAME), parent / scratch)):
        raise ValueError("Use an output directory outside the checkout or a Git-ignored directory such as out/")
    if candidate != parent and ignored(candidate / scratch):
        return candidate  # A new version directory can be published with a single rename.
    return parent


def build_zip(out_path: Path, objdump_path: Path, proxy_dll: Path, conquest_plugin: Path | None = None,
              elite_plugin: Path | None = None, elite_mods: Path | None = None, gui_runtime: Path | None = None,
              elite_prepare: Path | None = None, *, tag: str | None = None, development: bool = False,
              verdun_mod: Path | None = None) -> None:
    if development and tag is not None:
        raise ValueError("--development and --tag cannot be combined")
    info = source_info(REPO, tag, require_tag=not development)
    folder = archive_folder(info, development)
    out_path = out_path.expanduser().absolute()
    if out_path.name != f"{folder}.zip":
        raise ValueError(f"Expected archive filename {folder}.zip")
    # Keep the final path component intact to protect dangling output symlinks.
    out_path = out_path.parent.resolve() / out_path.name
    for target in (out_path, out_path.with_name(CHECKSUM_NAME)):
        if os.path.lexists(target):
            raise FileExistsError(f"Release output already exists: {target}")

    patches = patch_metadata(REPO)
    verify_release_text_files(REPO)
    parent = staging_parent(out_path)
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bf1bot-pack-", dir=parent) as directory:
        staging = Path(directory)
        staged_pair = staging / "package"
        staged_pair.mkdir()
        staged_zip = staged_pair / out_path.name
        entries = package_inputs(staging, info, proxy_dll, objdump_path, conquest_plugin, elite_plugin,
                                 elite_prepare, elite_mods, development, verdun_mod)
        runtime = gui_runtime_files(gui_runtime)
        with ZipFile(staged_zip, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for path, source in sorted(entries.items()):
                archive.write(source, f"{folder}/{path}")
            for name, data in sorted(runtime.items()):
                archive.writestr(f"{folder}/gui/runtime/{name}", data)
        with ZipFile(staged_zip, "a", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            hashes = {}
            for name in archive.namelist():
                with archive.open(name) as source:
                    hashes[name.removeprefix(folder + "/")] = sha256_stream(source)
            manifest = dict(project=PROJECT, **info, **patches, development=development,
                            build_time_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), files=hashes)
            archive.writestr(f"{folder}/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        (staged_pair / CHECKSUM_NAME).write_text(checksum_line(staged_zip), encoding="ascii", newline="\n")
        verify_archive(staged_zip)
        if source_info(REPO, tag, require_tag=not development) != info:
            raise ValueError("Source version or revision changed while the archive was being built")
        publish_pair(staged_pair, out_path)
    print(f"Created {out_path} and {out_path.with_name(CHECKSUM_NAME)}")



def bfe_sources():
    return [n for n in (*GUI_FILES, "VERSION", "LICENSE", "gui/bfe_setup.py",
                        "release/scripts/diagnostics_context.py", "CREDITS.md")
            if not n.endswith((".bat", ".ps1"))]


def bfe_compat(digest):
    # The native version includes the tag commit, so pin its final bytes at pack time.
    from gui import compat
    blob = (REPO / "gui/compat.py").read_bytes()
    if blob.count(compat.BFE_IMAGE.encode()) != 1:
        raise ValueError("Ambiguous native fingerprint")
    return blob.replace(compat.BFE_IMAGE.encode(), digest.encode())


def verify_bfe(archive, stem):
    from gui import bfe_setup as setup
    prefix = stem + "/"
    if len(archive.infolist()) > 160 or sum(x.file_size for x in archive.infolist()) > 100 * 1024**2:
        raise ValueError("Unexpected archive size")
    def read(name):
        return archive.read(prefix + name)
    info = json.loads(read("manifest.json"))
    if (info.get("project") != "BFE-Patch" or info.get("development") is not False
            or info.get("dirty") is not False or not FULL_SHA.fullmatch(info["git_commit"])
            or info["tag"] != "v" + read("VERSION").decode().strip()
            or stem != "BFE-Patch-" + info["tag"] + "-win-x64"):
        raise ValueError("Invalid BFE release metadata")
    expected = {s.removeprefix("release/") for s in bfe_sources()}
    expected.update("patches/" + s for s in PATCH_FILES)
    expected.update("payload/" + s for s in setup.PAYLOAD)
    expected.update(("使用与还原说明.txt", "00-只读检查.bat", "01-一键安装BFE-Patch.bat",
                     "02-启动离线游戏.bat", "03-参数控制台.bat", "04-一键卸载并还原纯MSK.bat"))
    runtime_hash = hashlib.sha256()
    for name in sorted(info["files"]):
        if re.fullmatch(r"gui/runtime/[a-zA-Z0-9_.-]+", name):
            expected.add(name)
            runtime_hash.update(name.split("/")[-1].encode() + b"\0" + hashlib.sha256(read(name)).digest())
    if runtime_hash.hexdigest() != GUI_RUNTIME_CONTENTS or set(info["files"]) != expected:
        raise ValueError("Unrecognized BFE file set or runtime")
    names = {prefix + s for s in expected | {"manifest.json", "game-path.txt"}}
    if (set(archive.namelist()) != names or len(archive.namelist()) != len(names)
            or read("game-path.txt") or any(x.external_attr >> 28 == 10 for x in archive.infolist())):
        raise ValueError("Unexpected file, link, duplicate or private path")
    for name, digest in info["files"].items():
        if hashlib.sha256(read(name)).hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {name}")
    for name in setup.TEXTS:
        if info["files"]["payload/" + name] != setup.PAYLOAD[name]:
            raise ValueError("Unexpected BFE setting " + name)
    if read("gui/compat.py") != bfe_compat(info["files"]["payload/dinput8.dll"]):
        raise ValueError("Native build identity mismatch")
    return info


def build_bfe(out, tag, proxy, runtime, objdump):
    from gui import bfe_setup as setup, engine
    info = source_info(REPO, tag, require_tag=True) | patch_metadata(REPO)
    if out.name != f"BFE-Patch-{tag}-win-x64.zip" or out.resolve().is_relative_to(REPO):
        raise ValueError("Use an external BFE-Patch-v<VERSION>-win-x64.zip path")
    if out.exists() or out.with_name(CHECKSUM_NAME).exists():
        raise ValueError("Existing release files must not be overwritten")
    verify_binary_versions([proxy], info)
    out.parent.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent.parent, prefix="bfe-build-") as tmp:
        base = Path(tmp)
        pair = base / "pair"
        pair.mkdir()
        payload = base / "payload"
        payload.mkdir()
        shutil.copyfile(proxy, payload / setup.PROXY)
        defaults = engine._checked_preview(engine.default_config())["files"]
        for name in setup.TEXTS:
            data = ((REPO / "patches" / name).read_bytes() if name.endswith(".ini")
                    else defaults[name].encode("utf-8"))
            (payload / name).write_bytes(data)
        root = base / out.stem
        stage_bfe_local(root, payload, runtime, objdump, release_info=info)
        staged = pair / out.name
        with ZipFile(staged, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for file in sorted(root.rglob("*")):
                if file.is_file():
                    archive.write(file, file.relative_to(base).as_posix())
        (pair / CHECKSUM_NAME).write_text(checksum_line(staged), encoding="ascii", newline="\n")
        verify_archive(staged)
        publish_pair(pair, out)
    print("Verified", out.name)


def stage_bfe_local(destination, payload, runtime, objdump, *, release_info=None):
    """Stage a BFE standalone folder using only named inputs."""
    from gui import bfe_setup
    destination = Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(REPO):
        raise ValueError("Choose a new local folder outside the source checkout")
    fingerprint = bfe_setup.c.file_id(payload / "dinput8.dll")
    if release_info:
        verify_binary_versions([payload / "dinput8.dll"], release_info)
    bfe_setup.verify_payload(payload, fingerprint if release_info else None)
    verify_proxy_pe(payload / "dinput8.dll", objdump)
    info = (release_info or (build_info(REPO) | patch_metadata(REPO))) | dict(development=not release_info, project="BFE-Patch")
    runtime_hash = hashlib.sha256()
    runtime_data = {}
    for path in sorted(runtime.iterdir(), key=lambda p: p.name):
        if not path.is_file() or path.is_symlink():
            raise ValueError("Unexpected runtime entry")
        blob = path.read_bytes()
        runtime_hash.update(path.name.encode("ascii") + b"\0" + hashlib.sha256(blob).digest())
        runtime_data[path.name] = blob
    if runtime_hash.hexdigest() != GUI_RUNTIME_CONTENTS:
        raise ValueError("Embedded runtime hash mismatch")
    with TemporaryDirectory(prefix="bfe-stage-", dir=destination.parent) as tmp:
        root = Path(tmp) / "BFE-Patch"
        root.mkdir()
        def put(name, blob):
            target = root / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(blob)
        for name in bfe_sources():
            data = bfe_compat(fingerprint) if name == "gui/compat.py" else (REPO / name).read_bytes()
            put(name.removeprefix("release/"), data)
        for name in PATCH_FILES:
            put("patches/" + name, (REPO / "patches" / name).read_bytes())
        for name in bfe_setup.PAYLOAD:
            put("payload/" + name, (payload / name).read_bytes())
        for name, data in runtime_data.items():
            put("gui/runtime/" + name, data)
        for filename, action in (
            ("00-只读检查", "status"), ("01-一键安装BFE-Patch", "install"),
            ("02-启动离线游戏", "launch"), ("03-参数控制台", "console"),
            ("04-一键卸载并还原纯MSK", "uninstall"),
        ):
            lines = [
                "@echo off", "setlocal EnableExtensions DisableDelayedExpansion",
                "chcp 65001 >nul", "title BFE-Patch",
                r'"%~dp0gui\runtime\python.exe" -I -B -X utf8 "%~dp0gui\bfe_setup.py" ' + action,
                'set "rc=%errorlevel%"', 'if not "%rc%"=="0" pause' if action == "console" else "pause",
                "exit /b %rc%",
            ]
            put(filename + ".bat", ("\r\n".join(lines) + "\r\n").encode("ascii"))
        put("game-path.txt", b"")
        put("使用与还原说明.txt", BOM_UTF8 + (REPO / "docs" / "BFE-Setup.md").read_text(
            encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
        bfe_setup.verify_payload(root / "payload", fingerprint)
        info["files"] = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in root.rglob("*") if p.is_file() and p.name != "game-path.txt"}
        put("manifest.json", json.dumps(info, ensure_ascii=False, indent=2).encode("utf-8"))
        root.rename(destination)
    print(f"Staged BFE-Patch at {destination}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--bfe-release", action="store_true", help="Package a clean tagged BFE standalone release")
    modes.add_argument("--bfe-local", type=Path, help="Stage a standalone local development directory")
    modes.add_argument("--check", action="store_true", help="Check source version and patch metadata without building")
    modes.add_argument("--development", action="store_true", help="Build a distinctly named local development ZIP")
    modes.add_argument("--verify", type=Path, metavar="ZIP", help="Verify an existing ZIP and its adjacent SHA256SUMS.txt")
    parser.add_argument("--tag", help="Exact Git release tag v<VERSION> at a clean HEAD")
    parser.add_argument("--out", type=Path, help="Full output ZIP path in a separate directory for this release")
    parser.add_argument("--objdump", type=Path, default=DEFAULT_OBJDUMP, help="Path to objdump.exe")
    parser.add_argument("--proxy", type=Path, default=REPO / "proxy/dinput8.dll", help="Compiled proxy DLL")
    parser.add_argument("--conquest-plugin", type=Path, help="Compiled BF1ConquestScore.dll")
    parser.add_argument("--elite-plugin", type=Path, help="Compiled BF1EliteDeploy.dll")
    parser.add_argument("--elite-prepare", type=Path, help="Compiled BF1ElitePrepare.exe (defaults to the elite plugin directory)")
    parser.add_argument("--elite-mods", type=Path, help="Optional directory containing both exported elite .fbmod files")
    parser.add_argument("--verdun-mod", type=Path, help=f"Optional standalone {VERDUN_FILENAME} export")
    parser.add_argument("--gui-runtime", type=Path, help="Local official Windows x64 embeddable ZIP for offline packaging")
    args = parser.parse_args(argv)
    try:
        if args.verify:
            if args.tag or args.out:
                parser.error("--verify takes only the archive path")
            manifest = verify_archive(args.verify)
            print(f"Verified {args.verify.name} ({manifest['revision']}, {len(manifest['files'])} payload files)")
        elif args.bfe_release:
            if not args.out or not args.gui_runtime or not args.gui_runtime.is_dir():
                parser.error("--bfe-release requires --out and --gui-runtime DIRECTORY")
            build_bfe(args.out.resolve(), args.tag, args.proxy, args.gui_runtime, args.objdump)
        elif args.bfe_local:
            if args.tag or args.out or not args.gui_runtime or not args.gui_runtime.is_dir():
                parser.error("--bfe-local requires --gui-runtime DIRECTORY and does not publish a release")
            stage_bfe_local(args.bfe_local, args.proxy.parent, args.gui_runtime, args.objdump)
        elif args.check:
            if args.out:
                parser.error("--check does not write an output archive")
            info = source_info(REPO, args.tag, require_tag=False)
            verify_release_text_files(REPO)
            print(json.dumps(info | patch_metadata(REPO), indent=2))
        else:
            if not args.out:
                parser.error("building requires --out with the versioned ZIP filename")
            build_zip(args.out, args.objdump, args.proxy, args.conquest_plugin, args.elite_plugin,
                      args.elite_mods, args.gui_runtime, args.elite_prepare, tag=args.tag,
                      development=args.development, verdun_mod=args.verdun_mod)
    except (OSError, ValueError, KeyError, BadZipFile, subprocess.SubprocessError, AssertionError) as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
