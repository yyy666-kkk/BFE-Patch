"""Privacy-limited local context for the BF1BOT support archive (standard library)."""

import ctypes
from datetime import datetime, timezone
import hashlib
import json
import ntpath
import os
from pathlib import Path
import platform
import re
import stat
import struct
import subprocess
import sys
from xml.etree import ElementTree

try:
    from gui.release_version import CONFIG_SCHEMA_VERSION, UPSTREAM_COMPATIBILITY, manifest_build_info, parse_version
except (ImportError, SyntaxError):
    # A damaged GUI installation must still be diagnosable.
    CONFIG_SCHEMA_VERSION = UPSTREAM_COMPATIBILITY = manifest_build_info = parse_version = None


TEXT_LIMIT = 512 * 1024
HASH_LIMIT = 16 * 1024 * 1024
SCAN_LIMIT = 512
PACKAGE_COMPONENTS = (
    "一键打包日志.bat", "scripts/operation_log.ps1",
    "files/dinput8.dll", "files/bf1bot_patches.txt", "files/bf1bot_spot.ini", "files/bf1bot_tweaks.ini",
    "files/extensions/corridor_roof_guard.json", "files/extensions/vehicle_goal_hysteresis.json",
    "gui/runtime/python.exe", "gui/launch_gui.ps1", "gui/server.py", "gui/engine.py", "gui/release_version.py",
    "scripts/install.ps1", "scripts/uninstall.ps1", "scripts/check_update.ps1", "scripts/update_release.py",
    "scripts/update_local.ps1", "scripts/collect_logs.py", "scripts/diagnostics_context.py", "scripts/prepare_elite.ps1",
    "Frosty/Plugins/BF1ConquestScore.dll", "Frosty/Plugins/BF1EliteDeploy.dll", "Frosty/Tools/BF1ElitePrepare.exe",
    "Frosty/Mods/BF1-Bot-Elite-Deploy.fbmod", "Frosty/Mods/BF1-Player-Elite-Menu.fbmod",
    "Frosty/Mods/BF1-Verdun-Frontline.fbmod",
)
GAME_COMPONENTS = (
    "BF1OFFLINE.exe", "bf1.exe", "dinput8.dll", "bf1bot.dll", "2042LSX.dll", "navigation.bf1pack",
    "bf1bot_patches.txt", "bf1bot_spot.ini", "bf1bot_tweaks.ini", "MapList.txt",
    "bf1bot_patch_version.txt", "Patch/layout.toc", "Data/layout.toc", "Patch/initfs_win32",
)
PROFILES = ("BF1Bot-Elite-AI", "BF1Bot-Elite-Player", "BF1Bot-Elite-Both", "BF1Bot-Elite-AI-PostSpawn",
            "BF1Bot-Elite-AI-PostSpawn-Frontline", "BF1Bot-Frontline")
OPTIONS = {
    "bf1bot": ("enable_auto_spot spot_infantry_range_m spot_vehicle_range_m spot_aa_range_m spot_bot_cooldown_ms "
               "spot_target_cooldown_ms spot_max_per_sec spot_min_interval_ms spot_fail_cooldown_ms spot_mounted_interval_ms"),
    "performance": "prefer_vcache_or_pcores boost_priority disable_power_throttling sample_bot_motion_logs spread_infantry_path_work",
    "aircraft": "aa_acquisition_m fixed_aa_pause_ticks", "elite_kits": "enabled player_enabled max_per_team respawn_cooldown_s classes",
    "mortar": "enabled post_shot_ticks", "teams": "enable_player_team_priority match_player_limit",
    "operations": "enable_ops_frontline_fix defender_reinforcements vehicle_spawn_grace_ms",
    "rules": "random_bot_names ban_assault ban_medic ban_support ban_scout banned_weapons banned_gadgets soldier_damage_percent smoke_sight shotgun_reaction_ms prefer_ammo_crate",
    "vehicles": ("enable_player_seat_priority enable_passenger_approach enable_driver_takeover enable_vehicle_unstuck "
                 "enable_bl9_howitzer driver_takeover_delay_ms driver_retry_ticks unstuck_trigger_ms unstuck_speed_max "
                 "unstuck_min_move_m unstuck_reverse_ms unstuck_forward_ms unstuck_max_attempts"),
    "vehicle_claims": ("heavy_tank landship light_tank assault_tank artillery_truck assault_truck armored_car "
                       "motorcycle ground_transport horse fighter attack_plane bomber heavy_bomber coastal_airship "
                       "torpedo_boat landing_craft destroyer behemoth stationary_mg stationary_aa stationary_gun"),
    "respawn": "enabled seconds apply_to_bots bot_extra_seconds",
    "grenades": "base_cooldown_pct dense_contact_ms",
}
OPTIONS = {section: keys.split() for section, keys in OPTIONS.items()}
VERSION_TEXT = r"(?:v)?[0-9]{1,5}(?:\.[0-9]{1,5}){1,2}(?:-(?:(?:alpha|beta|rc)\.[0-9]{1,6}|r[0-9]{1,4}(?:-preview[0-9]{1,4})?))?"
DATE_TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})?"


def _matched(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _version(value):
    if not isinstance(value, str):
        return None
    # Arbitrary SemVer build identifiers can contain locally chosen names.
    base, separator, metadata = value.partition("+")
    if separator and not _matched(metadata, r"[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*"):
        return None
    return _matched(base, VERSION_TEXT)


def _utc(timestamp):
    try:
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")
    except (OSError, ValueError, OverflowError):
        return None


def _entry(root, relative=""):
    """Check every path component before reading; never traverse a junction or symlink."""
    path = root
    try:
        for component in (*Path(relative).parts, None):
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return "link", None
            if component is None:
                if stat.S_ISREG(info.st_mode):
                    return "file", info
                return ("directory" if stat.S_ISDIR(info.st_mode) else "other"), info
            if not stat.S_ISDIR(info.st_mode):
                return "not_directory", None
            path = path / component
    except FileNotFoundError:
        return "missing", None
    except OSError:
        return "unreadable", None


def _small(root, name, limit=TEXT_LIMIT):
    state, info = _entry(root, name)
    if state != "file":
        return state, None
    if info.st_size > limit:
        return "too_large", None
    try:
        with (root / name).open("rb") as handle:
            data = handle.read(limit + 1)
        return ("read", data) if len(data) <= limit else ("too_large", None)
    except OSError:
        return "unreadable", None


def _text(data):
    return data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", errors="replace")


def _json_object(root, name):
    state, raw = _small(root, name)
    if raw is None:
        return state, {}
    try:
        value = json.loads(raw)
        if isinstance(value, dict):
            return "read", value
    except (ValueError, UnicodeError, RecursionError):
        pass
    return "invalid", {}


def _windows_file_version(path):
    if os.name != "nt":
        return None
    api = ctypes.windll.version
    try:
        size = api.GetFileVersionInfoSizeW(str(path), None)
        if not 0 < size <= TEXT_LIMIT:
            return None
        block = ctypes.create_string_buffer(size)
        pointer = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not api.GetFileVersionInfoW(str(path), 0, size, block) or not api.VerQueryValueW(
                block, "\\", ctypes.byref(pointer), ctypes.byref(length)) or length.value < 16:
            return None
        signature, _, high, low = struct.unpack("<4I", ctypes.string_at(pointer.value, 16))
        if signature == 0xfeef04bd:
            return f"{high >> 16}.{high & 0xffff}.{low >> 16}.{low & 0xffff}"
    except (OSError, ValueError):
        pass
    return None


def _file(root, name, *, digest=False, executable_version=False):
    state, info = _entry(root, name)
    result = {"status": state}
    if state != "file":
        return result
    result.update(bytes=info.st_size, mtime_utc=_utc(info.st_mtime))
    if executable_version:
        # Query the fixed VERSIONINFO resource without hashing the game executable.
        result["file_version"] = _windows_file_version(root / name)
    if digest:
        state, data = _small(root, name, HASH_LIMIT)
        if state == "read":
            result["sha256"] = hashlib.sha256(data).hexdigest()
            if name.lower().endswith((".dll", ".exe")) and data.startswith(b"MZ"):
                result["file_version"] = _windows_file_version(root / name)
        else:
            result["hash_status"] = state
    return result


def _patch_rows(root, name):
    status, data = _small(root, name)
    rows = None if data is None else len(re.findall(r"(?im)^[ \t]*0x[0-9a-f]{1,8}[ \t]*\|", _text(data)))
    return {"read_status": status, "rows": rows}


def _settings(root, name):
    status, data = _small(root, name)
    values = {}
    if data is not None:
        section = ""
        for line in _text(data).splitlines():
            line = line.split(";", 1)[0].split("#", 1)[0].strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
                continue
            key, sep, value = line.partition("=")
            key, value = key.strip().lower(), value.strip()
            if not sep or key not in OPTIONS.get(section, ()):
                continue
            if key in ("banned_weapons", "banned_gadgets", "classes"):
                key += "_count"
                result = sum(1 for word in value.split(",") if word.strip())
            elif key == "prefer_vcache_or_pcores":
                result = value.lower() if value.lower() in ("auto", "all", "force", "off") else "unrecognized"
            else:
                number = _matched(value, r"-?[0-9]{1,8}(?:\.[0-9]{1,6})?")
                result = (float(number) if "." in number else int(number)) if number else "unrecognized"
            values[f"{section}.{key}"] = result
    return {"read_status": status, "explicit_values": values}


def _install_marker(root):
    status, data = _small(root, "bf1bot_patch_version.txt", 8192)
    fields = {}
    if data is not None:
        for line in _text(data).splitlines():
            key, sep, value = line.partition("=")
            if sep:
                fields[key.strip().lower()] = value.strip()
    count = _matched(fields.get("patches"), r"[0-9]{1,6}")
    return {"read_status": status, "version": _version(fields.get("version")),
            "version_scheme": _matched(fields.get("version_scheme"), "semver"),
            "patches": int(count) if count is not None else None,
            "installed_local": _matched(fields.get("installed"), DATE_TIME)}


def _package(root):
    state, version_bytes = _small(root, "VERSION", 200)
    version = None
    if version_bytes is not None:
        try:
            version, = version_bytes.decode("ascii").splitlines()
            if parse_version:
                parse_version(version)
        except (UnicodeError, ValueError):
            state, version = "invalid", None
    mst, manifest = _json_object(root, "manifest.json")
    hashes = manifest.get("files")
    hashes = hashes if isinstance(hashes, dict) else {}
    identity = {"read_status": mst, "version": _version(manifest.get("version")),
                "version_matches_file": manifest.get("version") == version if version and mst == "read" else None,
                "channel": _matched(manifest.get("channel"), "alpha|beta|rc|stable"),
                "windows_version": _matched(manifest.get("windows_version"), r"[0-9]{1,5}(?:\.[0-9]{1,5}){3}"),
                "revision": _matched(manifest.get("revision"), r"(?:[0-9a-f]{12}(?:-dirty)?|unknown)"),
                "project_matches": manifest.get("project") == "BF1BOT AI Patch" if mst == "read" else None,
                "git_commit": _matched(manifest.get("git_commit"), r"[0-9a-f]{40}(?:[0-9a-f]{24})?"),
                "build_time_utc": _matched(manifest.get("build_time_utc"), DATE_TIME),
                "patch_baseline": _matched(manifest.get("patch_baseline"), r"v?[0-9]{1,5}(?:\.[0-9]{1,5}){1,2}"),
                "upstream_matches_supported": (manifest.get("upstream_compatibility") == UPSTREAM_COMPATIBILITY
                                               if mst == "read" and UPSTREAM_COMPATIBILITY else None),
                "file_entry_count": len(hashes), "build_identity_consistent": None}
    for key in ("config_schema", "patch_count", "default_patch_count", "development", "dirty"):
        expected = bool if key in ("dirty", "development") else int
        identity[key] = manifest.get(key) if type(manifest.get(key)) is expected else None
    if mst == "read" and version and manifest_build_info:
        try:
            manifest_build_info(version, manifest)
            identity["build_identity_consistent"] = True
        except (TypeError, ValueError, OverflowError):
            identity["build_identity_consistent"] = False
    components = {}
    for name in PACKAGE_COMPONENTS:
        item = _file(root, name, digest=True)
        recorded = _matched(hashes.get(name), r"[a-fA-F0-9]{64}")
        item["in_manifest"] = name in hashes if mst == "read" else None
        if recorded and "sha256" in item:
            item["matches_manifest_sha256"] = item["sha256"] == recorded.lower()
        components[name] = item
    gst, gui_state = _json_object(root, "gui/.gui_state.json")
    selection = gui_state.get("launch_profile")
    if isinstance(selection, str) and selection.startswith("custom:"):
        selection = "custom"
    return {"layout": "source_checkout" if _entry(root, ".git")[0] in ("file", "directory") else "package_directory",
            "version_file_status": state, "version": _version(version), "supported_config_schema": CONFIG_SCHEMA_VERSION,
            "manifest": identity, "components": components, "patch_table": _patch_rows(root, "files/bf1bot_patches.txt"),
            "gui_state": {"read_status": gst, "launch_profile": _matched(selection, "auto|none|frontline|elite|elite-frontline|custom"),
                          "config_source": _matched(gui_state.get("config_source"), "game|repo"),
                          "package_saved": gui_state.get("package_saved") if type(gui_state.get("package_saved")) is bool else None}}


def _entries(root, name=""):
    state, _ = _entry(root, name)
    if state != "directory":
        return state, []
    try:
        with os.scandir(root / name) as entries:
            names = []
            for entry in entries:
                if len(names) == SCAN_LIMIT:
                    return "scan_limited", names
                names.append(entry.name)
            return "scanned", names
    except OSError:
        return "unreadable", []


def _profiles(root):
    state, names = _entries(root, "ModData")
    found, custom = {}, 0
    known = {name.casefold(): name for name in PROFILES}
    layout_count = mod_lists = 0
    for name in names:
        rel = Path("ModData") / name
        if _entry(root, rel)[0] != "directory":
            continue
        layout = _entry(root, rel / "Patch/layout.toc")[0]
        mods = _entry(root, rel / "Patch/mods.json")[0]
        layout_count += layout == "file"
        mod_lists += mods == "file"
        if name.casefold() in known:
            found[known[name.casefold()]] = {"patch_layout": layout, "mods_json": mods}
        else:
            custom += 1
    return {"read_status": state, "managed_profiles": found, "other_profile_directories": custom,
            "profiles_with_layout": layout_count, "profiles_with_mods_json": mod_lists}


def _dump_files(root, relative="", *, system_directory=False):
    state, names = _entries(root, relative)
    files = []
    for name in names:
        if not name.lower().endswith((".dmp", ".mdmp")):
            continue
        if system_directory and not re.fullmatch(r"bf1(?:offline)?\.exe(?:\.[0-9]+)?\.dmp", name, re.I):
            continue
        status, info = _entry(root, Path(relative) / name)
        if status == "file":
            files.append((info.st_mtime, info.st_size))
    return {"scan_status": state, "count_in_scan": len(files), "latest": [
        {"mtime_utc": _utc(mtime), "bytes": size} for mtime, size in sorted(files, reverse=True)[:12]]}


def _system():
    architecture = (os.environ.get("PROCESSOR_ARCHITEW6432") if os.name == "nt" else None) or platform.machine()
    result = {"os": _matched(platform.system(), "Windows|Linux|Darwin|FreeBSD") or "other",
              "system_architecture": _matched(architecture.lower(), "amd64|x86_64|x86|i[3-6]86|arm64|aarch64|armv[6-9]l") or "unknown",
              "process_bits": 8 * struct.calcsize("P"), "logical_cpu_count": os.cpu_count(),
              "python_version": platform.python_version(), "physical_memory_mib": None}
    if os.name != "nt":
        try:
            result["physical_memory_mib"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // (1024 * 1024)
        except (AttributeError, OSError, ValueError):
            pass
        return result
    import winreg
    win = sys.getwindowsversion()
    result["windows_version"] = f"{win.major}.{win.minor}.{win.build}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            brand = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        if _matched(brand, r"(?:Intel|AMD|Qualcomm|ARM|Microsoft)[a-zA-Z0-9 ().,+\-]{1,120}(?: @ [0-9.]+GHz)?"):
            result["cpu_model"] = brand
    except (OSError, AttributeError):
        pass
    # MEMORYSTATUSEX has two DWORDs followed by seven DWORDLONGs.
    memory = ctypes.create_string_buffer(64)
    struct.pack_into("<I", memory, 0, len(memory))
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(memory):
        result["physical_memory_mib"] = struct.unpack_from("<Q", memory, 8)[0] // (1024 * 1024)
    return result


def _event_rows(data):
    rows = []
    for event in ElementTree.fromstring(data).findall("{*}Event"):
        system = event.find("{*}System")
        if system is None:
            continue
        fields = {item.get("Name"): item.text or "" for item in event.findall("{*}EventData/{*}Data")}
        eid = system.findtext("{*}EventID")
        provider = system.find("{*}Provider")
        source = provider.get("Name") if provider is not None else None
        if (eid, source) == ("1000", "Application Error"):
            app, module, code = (fields.get(k, "") for k in ("AppName", "ModuleName", "ExceptionCode"))
        elif (eid, source) == ("1001", "Windows Error Reporting") and fields.get("EventName", "").upper() == "APPCRASH":
            app, module, code = (fields.get(k, "") for k in ("P1", "P4", "P7"))
        else:
            continue
        app = ntpath.basename(app).lower()
        if app not in ("bf1offline.exe", "bf1.exe"):
            continue
        module = ntpath.basename(module).lower()
        safe_module = _matched(module, r"(?:bf1(?:offline)?\.exe|(?:bf1bot|2042lsx|dinput8|kernelbase|kernel32|ntdll|ucrtbase|dxgi|d3d(?:11|12)|vcruntime[0-9_]+|msvcp[0-9_]+|nvwgf2umx|atidxx64)\.dll)")
        clock = system.find("{*}TimeCreated")
        normalized = _matched(code.lower().removeprefix("0x"), r"[a-f0-9]{8}")
        rows.append({"event_id": int(eid), "process": app, "time_utc": _matched(clock.get("SystemTime"), DATE_TIME) if clock is not None else None,
                     "fault_module": safe_module or "other_or_unknown", "exception_code": "0x" + normalized if normalized else None})
    return rows


def _events():
    result = {"status": "unavailable", "lookback_days": 7, "max_events": 12, "events": []}
    if os.name != "nt":
        return result
    # Limit the log query to these two games, then verify the provider's application field in each match.
    names = ("BF1OFFLINE.exe", "BF1Offline.exe", "bf1offline.exe", "BF1OFFLINE.EXE", "bf1.exe", "BF1.exe", "BF1.EXE")
    targets = " or ".join(f"Data='{name}'" for name in names)
    system = "(Provider[@Name='Application Error'] or Provider[@Name='Windows Error Reporting']) and (EventID=1000 or EventID=1001) and TimeCreated[timediff(@SystemTime) <= 604800000]"
    query = f"*[System[{system}] and EventData[{targets}]]"
    try:
        exe = Path(os.environ["SystemRoot"]) / "System32/wevtutil.exe"
        proc = subprocess.run([str(exe), "qe", "Application", "/q:" + query, "/rd:true", "/c:12", "/f:xml", "/e:Events", "/uni:true"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode == 0:
            result.update(status="queried", events=_event_rows(proc.stdout))
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired, ElementTree.ParseError):
        pass
    return result


def collect_context(game_dir: Path | None, package_dir: Path) -> dict:
    package = _package(Path(package_dir))
    result = {"system": _system(), "package": package, "game": None, "windows_application_events": _events()}
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        result["windows_local_crash_dumps"] = _dump_files(Path(os.environ["LOCALAPPDATA"]), "CrashDumps", system_directory=True)
    if game_dir is not None:
        root = Path(game_dir)
        components = {name: _file(root, name, digest=name in ("dinput8.dll", "bf1bot.dll", "2042LSX.dll"),
                                  executable_version=name in ("BF1OFFLINE.exe", "bf1.exe"))
                      for name in GAME_COMPONENTS}
        actual = components["dinput8.dll"].get("sha256")
        adjacent = components["bf1bot.dll"].get("sha256")
        supplied = package["components"]["files/dinput8.dll"].get("sha256")
        marker = _install_marker(root)
        table = _patch_rows(root, "bf1bot_patches.txt")
        result["game"] = {
            "directory_status": _entry(root)[0], "components": components, "installation_marker": marker,
            "patch_table": table, "installed_proxy_matches_package": actual == supplied if actual and supplied else None,
            "adjacent_dlls_identical": actual == adjacent if actual and adjacent else None,
            "marker_rows_match_table": marker["patches"] == table["rows"] if marker["patches"] is not None and table["rows"] is not None else None,
            "configuration": {name: _settings(root, name) for name in ("bf1bot_tweaks.ini", "bf1bot_spot.ini")},
            "frosty": _profiles(root), "crash_dumps": {"game_root": _dump_files(root), "reports": _dump_files(root, "reports")},
        }
    return result
