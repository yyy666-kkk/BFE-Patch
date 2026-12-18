"""Serve the BF1BOT configurator on IPv4 loopback."""

import argparse
from contextlib import contextmanager
import errno
from functools import cache
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import platform
import re
from string import ascii_uppercase
import subprocess
import sys
from time import perf_counter
from urllib.parse import parse_qs, unquote
import uuid
import webbrowser

# Fail with one readable line instead of an ImportError traceback deeper in the
# package. The shipped release bundles its own runtime; this only affects people
# who run the sources with their own interpreter.
if sys.version_info < (3, 10):
    sys.exit(
        "BFE-Patch 配置台需要 Python 3.10 或更高版本，当前解释器为 "
        f"{platform.python_version()}（{sys.executable}）。\n"
        "请安装新版 Python 后重试；或直接使用发布包，双击包内的「参数控制台.bat」"
        "（自带 Python 运行时，无需安装）。"
    )

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gui import engine, logging_sys as diagnostics

HOST = "127.0.0.1"
DEFAULT_PORT = 18765
COMPAT = None  # Used only by the source compatibility entry points.
STATE_PATH = engine.GUI / ".gui_state.json"
STATIC_ROOT = engine.GUI / "static"
MAX_JSON = 256 * 1024
CLIENT_MAX_JSON = 16 * 1024
CLIENT_FIELDS = ("kind", "message", "source", "line", "col", "stack", "tab", "action", "request_id")
AUDIT_PATHS = frozenset({
    "/", "/api/schema", "/api/state", "/api/presets", "/api/preview", "/api/save-repo", "/api/save", "/api/conquest-target",
    "/api/equipment", "/api/names", "/api/game-dir/vanilla", "/api/game-dir/import-mod", "/api/launch-options",
    "/api/proxy/status", "/api/logs/verify", "/api/logs/client-error", "/api/app-logs", "/api/app-logs/export",
    "/api/game/launch", "/api/game-dir/local-preview", "/api/game-dir/inspect", "/api/game-dir/deploy", "/api/game-dir/load", "/api/game-dir/rollback",
})
AUDIT_METHODS = frozenset({"GET", "HEAD", "POST", "DELETE", "PUT", "PATCH", "OPTIONS", "CONNECT", "TRACE"})


class HTTPError(ValueError):
    def __init__(self, status, message, *, stage="route", category=None, rule=None):
        super().__init__(message)
        self.status = status
        self.stage = stage
        self.rule = rule
        self.error_category = category or ("security_guard" if rule else "not_found" if status == 404 else "client_error")


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR can bind another socket to an occupied port.
    allow_reuse_address = False

    def __init__(self, port, *, static_root, state_path, game_dir, config_source, launch_profile, package_saved, log):
        self.static_root = Path(static_root).resolve()
        self.state_path = Path(state_path)
        self.game_dir = game_dir
        self.config_source = config_source
        self.launch_profile = launch_profile
        self.package_saved = package_saved
        self.diagnostics = log
        self._started = False
        super().__init__((HOST, port), Handler)

    @property
    def authority(self):
        return f"{HOST}:{self.server_address[1]}"

    def remember(self, game_dir=None, config_source=None, *, launch_profile=None):
        with engine.WRITE_LOCK:
            directory = self.game_dir if game_dir is None else game_dir
            source = self.config_source if config_source is None and directory == self.game_dir else config_source
            key = self.launch_profile if launch_profile is None else launch_profile
            if not engine.is_valid_launch_profile_key(key):
                raise engine.ConfigError("未知的启动方案")
            saved = self.package_saved or (engine.PACKAGED and config_source == "repo")
            if ((directory, source, key, saved) == (self.game_dir, self.config_source, self.launch_profile, self.package_saved)
                    and self.state_path.is_file()):
                return
            data = {"game_dir": directory}
            if source:
                data["config_source"] = source
            if key != "auto":
                data["launch_profile"] = key
            if key == "frontline":
                data["frontline"] = True
            if saved:
                data["package_saved"] = True
            engine._atomic_write(self.state_path, engine.json_text(data).encode("utf-8"))
            self.game_dir, self.config_source, self.launch_profile, self.package_saved = directory, source, key, saved

    def launch_options(self):
        with engine.WRITE_LOCK:
            custom = dict(engine.discover_custom_profiles(self.game_dir)) if self.game_dir else {}
            name = engine.custom_profile_name(self.launch_profile)
            if name is not None:
                custom.setdefault(self.launch_profile, name)
            labels = engine.LAUNCH_PROFILE_LABELS | {key: engine.custom_profile_label(name) for key, name in custom.items()}
            profiles = {key: engine.launch_profile_status(self.game_dir, key) for key in labels} if self.game_dir else {}
            return dict(profile_key=self.launch_profile, frontline=self.launch_profile == "frontline",
                        profile=profiles.get(self.launch_profile), profiles=profiles, labels=labels, custom_profiles=list(custom),
                        respawn_args=engine.respawn_launch_args(self.game_dir) if self.game_dir else "")

    def state(self):
        with engine.WRITE_LOCK:
            result = dict(game_dir=self.game_dir, config_dir=engine.PATCHES.name, load_error=None, compat=bool(COMPAT))
            # Older configurators remembered only the directory. Prefer its installed
            # configuration when present, unless the user explicitly saved a package copy.
            if self.game_dir and (self.config_source == "game" or
                                  (self.config_source is None and (Path(self.game_dir) / engine.PATCH_FILE).is_file())):
                try:
                    config = (COMPAT.read_text_config(Path(self.game_dir)) if COMPAT
                              else engine.load_game_config(self.game_dir)["config"])
                    return result | dict(config=config, config_source="game")
                except (ValueError, OSError) as exc:
                    result["load_error"] = "游戏目录配置读取失败。" + self.diagnostics.sanitizer.text(str(exc))
            try:
                config = engine.load_repo_config()
            except (ValueError, OSError) as exc:
                result["load_error"] = (result["load_error"] or "") + "补丁配置读取失败。" + self.diagnostics.sanitizer.text(str(exc))
                return result | dict(config=engine.default_config(), config_source="baseline")
            if (not self.package_saved and self.config_source is None and not result["load_error"]
                    and (COMPAT or engine.pristine_package_table())):
                config["weapon_extensions"] = engine.default_config()["weapon_extensions"]
                return result | dict(config=config, config_source="package_defaults")
            return result | dict(config=config, config_source="repo")

    def diagnostic_report(self):
        game_dir = self.game_dir
        try:
            patch = engine.read_patch_log(Path(game_dir) / engine.LOG_FILE) if game_dir else None
        except (ValueError, OSError):
            patch = None
        versions = engine.version_metadata() | {"runtime_proxy": engine.proxy_identity(patch)}
        return self.diagnostics.export(versions=versions)

    def server_close(self):
        try:
            super().server_close()
        finally:
            if self._started:
                self._started = False
                self.diagnostics.emit("server", "server_stop", "Loopback server closed", stage="shutdown",
                                      port=self.server_address[1])

    def handle_error(self, request, client_address):
        # ThreadingMixIn otherwise prints unsanitized tracebacks to stderr.
        exc = sys.exc_info()[1]
        self.diagnostics.emit("server", "server_error", "Request thread failed", level="ERROR",
                              **self.diagnostics.problem(exc, stage="request_thread", duration_ms=0))


def _stored_state(state_path):
    try:
        data = engine.read_json(Path(state_path))
    except (ValueError, OSError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    key = data.get("launch_profile")
    if not engine.is_valid_launch_profile_key(key):
        key = ("frontline" if data["frontline"] else "none") if type(data.get("frontline")) is bool else "auto"
    source = data.get("config_source") if data.get("config_source") in ("repo", "game") else None
    return dict(game_dir=data.get("game_dir") if isinstance(data.get("game_dir"), str) else None,
                config_source=source, launch_profile=key, package_saved=data.get("package_saved") is True or
                (engine.PACKAGED and source == "repo"))


STEAM_GAME = Path("steamapps/common/Battlefield 1")
COMMON_GAME_DIRS = (
    Path("SteamLibrary") / STEAM_GAME, Path("Steam") / STEAM_GAME,
    Path("Program Files (x86)/Steam") / STEAM_GAME, Path("Program Files/Steam") / STEAM_GAME,
    "Program Files/EA Games/Battlefield 1", "Program Files (x86)/EA Games/Battlefield 1",
    "Program Files (x86)/Origin Games/Battlefield 1", "Program Files/Origin Games/Battlefield 1",
    "Origin Games/Battlefield 1", "EA Games/Battlefield 1", "Games/Battlefield 1", "Games/BF1",
    "Battlefield 1", "BF1",
)


def _registry_game_dirs():
    import winreg

    def value(key, name):
        try:
            data, _ = winreg.QueryValueEx(key, name)
        except OSError:
            return ""
        return os.path.expandvars(data.strip().strip('"')) if isinstance(data, str) else ""

    views = ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
             (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY))
    for hive, view in views:
        for vendor in ("EA Games", "Origin Games"):
            try:
                with winreg.OpenKey(hive, fr"SOFTWARE\{vendor}\Battlefield 1", 0, winreg.KEY_READ | view) as key:
                    for name in ("Install Dir", "InstallDir", "InstallLocation"):
                        if directory := value(key, name):
                            yield Path(directory)
            except OSError:
                continue
    for hive, view in views:
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                                0, winreg.KEY_READ | view) as entries:
                for i in range(winreg.QueryInfoKey(entries)[0]):
                    try:
                        with winreg.OpenKey(entries, winreg.EnumKey(entries, i), 0, winreg.KEY_READ | view) as key:
                            if re.search(r"Battlefield\s*1\b", value(key, "DisplayName"), re.I):
                                if directory := value(key, "InstallLocation"):
                                    yield Path(directory)
                    except OSError:
                        continue
        except OSError:
            continue
    for hive, view in views:
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Valve\Steam", 0, winreg.KEY_READ | view) as key:
                directory = value(key, "SteamPath" if hive == winreg.HKEY_CURRENT_USER else "InstallPath")
        except OSError:
            continue
        if directory:
            root = Path(directory)
            yield root / STEAM_GAME
            try:
                vdf = (root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8-sig")
            except (OSError, ValueError):
                continue
            for path in re.findall(r'"path"\s+"([^"]+)"', vdf, re.I):
                yield Path(path.replace("\\\\", "\\")) / STEAM_GAME


def _fixed_drives():
    from ctypes import windll

    kernel = windll.kernel32
    drives = kernel.GetLogicalDrives()
    for i, letter in enumerate(ascii_uppercase):
        root = f"{letter}:\\"
        if drives & (1 << i) and kernel.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
            yield Path(root)


def _has_game(directory, *, saved=False):
    try:
        if not (directory / "BF1OFFLINE.exe").is_file():
            return False
        # Keep the installer's saved directory available for repair if its upstream DLL was lost.
        return not saved or (directory / "bf1bot.dll").is_file() or engine._installed_semver(directory) is not None
    except (OSError, ValueError):
        return False


def discover_game_dir(saved):
    if saved and _has_game(Path(saved), saved=True):
        return saved
    for directory in (engine.REPO, engine.REPO.parent):
        if _has_game(directory):
            return str(directory)
    if os.name != "nt":
        return None
    try:
        for directory in _registry_game_dirs():
            if directory.is_absolute() and _has_game(directory):
                return str(directory)
    except ImportError:
        pass
    for drive in _fixed_drives():
        for subdir in COMMON_GAME_DIRS:
            if _has_game(drive / subdir):
                return str(drive / subdir)
    return None


def _open_app_window(url):
    """Open the console in a standalone native window via Edge/Chrome --app.

    Falls back to the default browser when neither is installed, so the console
    still opens on a bare Windows install.
    """
    candidates = (
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
    )
    for exe in candidates:
        if exe.is_file():
            try:
                subprocess.Popen([str(exe), f"--app={url}", "--window-size=1380,880"], close_fds=True)
                return True
            except OSError:
                continue
    return webbrowser.open(url)


def create_server(port=DEFAULT_PORT, *, static_root=STATIC_ROOT, state_path=STATE_PATH, game_dir=None, log_dir=None):
    log = diagnostics.DiagnosticLog(log_dir, repo=engine.REPO)
    started_at = perf_counter()
    opts = dict(static_root=static_root, state_path=state_path, **_stored_state(state_path), log=log)
    try:
        server = LocalServer(port, **opts)
    except OSError as exc:
        if not port or (exc.errno not in (errno.EADDRINUSE, 10048) and getattr(exc, "winerror", None) != 10048):
            log.emit("server", "server_start", "Could not bind loopback server", level="ERROR",
                     port=port, **log.problem(exc, stage="bind", duration_ms=diagnostics.elapsed_ms(started_at)))
            raise
        server = LocalServer(0, **opts)
        log.emit("server", "port_fallback", "Requested port was occupied", level="WARNING",
                 requested_port=port, port=server.server_address[1],
                 **log.problem(exc, stage="bind", duration_ms=diagnostics.elapsed_ms(started_at)))
    with diagnostics.bind(log, game_dir=game_dir or server.game_dir):
        if game_dir:
            try:
                resolved = str(Path(game_dir).expanduser().resolve())
                diagnostics.add_game_dir(resolved)
                server.remember(resolved)
            except (ValueError, OSError) as exc:
                log.emit("server", "server_start", "Could not save initial game directory", level="ERROR",
                         **log.problem(exc, stage="state", duration_ms=diagnostics.elapsed_ms(started_at)))
                server.server_close()
                raise
        try:
            config_source = server.state()["config_source"]
        except Exception:
            # The load operation already records unexpected startup probe failures.
            config_source = "baseline"
        try:
            proxy = engine.proxy_status()
            proxy = dict(exists=proxy["dll"]["exists"], needs_recompile=proxy["needs_recompile"])
        except Exception:
            proxy = dict(exists=None, needs_recompile=None)
        log.emit("server", "server_start", "Loopback server ready", stage="startup",
                 duration_ms=diagnostics.elapsed_ms(started_at), app_version=engine.RELEASE_VERSION, **engine.version_metadata(),
                 baseline_rows=len(engine.baseline_rows()),
                 python_version=platform.python_version(), os_platform=sys.platform, machine=platform.machine(),
                 port=server.server_address[1], config_source=config_source, proxy=proxy)
        server._started = True
    return server


class Handler(BaseHTTPRequestHandler):
    server_version = "BF1BOT-GUI/" + engine.BUILD_INFO["version"]

    def handle_one_request(self):
        self.request_id = "req_" + uuid.uuid4().hex[:12]
        self._started_at = perf_counter()
        self._response_status = None
        self._problem = {}
        self._stage = "parse"
        self.command = None
        self.path = ""
        log = self.server.diagnostics
        with diagnostics.bind(log, request_id=self.request_id, game_dir=self.server.game_dir):
            try:
                super().handle_one_request()
            except OSError as exc:
                self.close_connection = True
                self._problem = log.problem(exc, stage="respond", duration_ms=diagnostics.elapsed_ms(self._started_at))
                if self._response_status is None:
                    self._audit()
                else:
                    log.emit("http", "http_transport_error", "Could not deliver HTTP response", level="WARNING",
                             method=self._audit_method(), path=self._audit_path(), status=self._response_status,
                             **self._problem)

    def _audit(self):
        status = self._response_status
        if status is None and not self._problem:
            return
        path = self._audit_path()
        if status == 200 and not path.startswith("/api/") and not self._problem:
            return
        category = self._problem.get("error_category")
        level = "ERROR" if status is not None and status >= 500 or category in {
            "internal_error", "io_error", "subprocess_error",
        } else "WARNING" if category else "INFO"
        details = self._problem | {"duration_ms": diagnostics.elapsed_ms(self._started_at)}
        details.setdefault("stage", self._stage)
        self.server.diagnostics.emit("http", "http_request", "HTTP request completed", level=level,
                                     method=self._audit_method(), path=path, status=status, **details)

    def _audit_method(self):
        return self.command if self.command in AUDIT_METHODS else "<OTHER>"

    def _audit_path(self):
        # Arbitrary URL segments can contain raw secrets. Record known route
        # names and route templates. Exclude all query strings and headers.
        target = self.path.partition("?")[0]
        if target in AUDIT_PATHS:
            return target
        if target.startswith("/api/presets/"):
            return "/api/presets/<PRESET>"
        return "/<PATH>"

    def log_message(self, format, *args):
        pass

    def send_response(self, code, message=None):
        self._response_status = code
        self._audit()
        if self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.0"
        super().send_response(code, message)
        self.send_header("X-Request-Id", self.request_id)

    def send_error(self, code, message=None, explain=None):
        # Parsing and unsupported methods can fail before _dispatch.
        # BaseHTTPRequestHandler's error messages can contain raw request text.
        self.close_connection = True
        message = self.responses.get(code, ("HTTP request rejected", ""))[0]
        self._respond_error(code, HTTPError(code, message, stage="parse"))

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _send(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _json(self, status, body):
        # ASCII escaping also preserves unusual Windows filenames and log encodings.
        payload = json.dumps(body, allow_nan=False).encode("utf-8")
        self._send(status, payload, "application/json; charset=utf-8")

    def _guard(self):
        hosts = self.headers.get_all("Host") or []
        if hosts != [self.server.authority]:
            raise HTTPError(403, "Host must match the loopback server URL", stage="guard", rule="host")
        origins = self.headers.get_all("Origin") or []
        if origins and origins != [f"http://{self.server.authority}"]:
            raise HTTPError(403, "cross-origin request rejected", stage="guard", rule="origin")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise HTTPError(403, "cross-site request rejected", stage="guard", rule="sec_fetch_site")

    def _path(self):
        # self.path may be normalized by BaseHTTPRequestHandler, so use the
        # original request target to detect doubled leading slashes.
        target = self.requestline.split()[1].partition("?")[0]
        if re.search(r"%(?![0-9a-fA-F]{2})", target):
            raise HTTPError(400, "invalid path encoding", stage="parse")
        try:
            path = unquote(target, errors="strict")
        except UnicodeError as exc:
            raise HTTPError(400, "invalid path encoding", stage="parse") from exc
        if (not path.startswith("/") or "//" in path or
                any(part in {".", ".."} or part.endswith((".", " ")) for part in path.split("/")) or
                re.search(r"[\\:\x00-\x1f\x7f]", path)):
            raise HTTPError(403, "unsafe request path", stage="guard", rule="path_traversal")
        return path

    def _body(self, max_size=MAX_JSON):
        if self.headers.get_content_type() != "application/json":
            raise HTTPError(415, "expected application/json", stage="parse")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,9}", length) or self.headers.get("Transfer-Encoding"):
            raise HTTPError(400, "invalid Content-Length", stage="parse")
        size = int(length)
        if size > max_size:
            raise HTTPError(413, "JSON payload too large", stage="parse")
        try:
            payload = json.loads(self.rfile.read(size).decode("utf-8"), parse_constant=_reject_constant)
        except (ValueError, RecursionError) as exc:
            raise HTTPError(400, "invalid JSON request body", stage="parse") from exc
        if not isinstance(payload, dict):
            raise HTTPError(400, "JSON body must be an object", stage="parse")
        return payload

    def _static(self, path):
        root = self.server.static_root
        requested = (root / (path[1:] or "index.html")).resolve()
        if not requested.is_relative_to(root):
            raise HTTPError(403, "static path escapes the static root", stage="guard", rule="path_traversal")
        if not requested.is_file():
            raise HTTPError(404, "static file not found")
        guess_mime = getattr(mimetypes, "guess_file_type", mimetypes.guess_type)
        mime = guess_mime(requested)[0] or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime += "; charset=utf-8"
        return requested.read_bytes(), mime

    def _dispatch(self, method):
        try:
            self._stage = "guard"
            self._guard()
            self._stage = "parse"
            path = self._path()
            self.path = path
            self._stage = "route"
            if path.startswith("/api/"):
                status, value = self._api(method, path)
                self._json(status, value)
            elif method == "GET":
                content, mime = self._static(path)
                self._send(200, content, mime)
            else:
                raise HTTPError(404, "route not found")
        except Exception as exc:
            if self._response_status is not None:
                raise
            if isinstance(exc, HTTPError):
                status = exc.status
            elif isinstance(exc, FileNotFoundError):
                status = 404
            elif isinstance(exc, (ValueError, OSError)):
                status = 400
            else:
                status = 500
            self._respond_error(status, exc)

    def _respond_error(self, status, exc):
        log = self.server.diagnostics
        self._problem = diagnostics.request_failure(exc) or log.problem(
            exc, stage=exc.stage if isinstance(exc, HTTPError) else self._stage,
            duration_ms=diagnostics.elapsed_ms(self._started_at),
        )
        if isinstance(exc, HTTPError) and exc.rule:
            log.emit("http", "security_rejected", "Request failed a security guard", level="WARNING",
                     rule=exc.rule, method=self._audit_method(), path=self._audit_path(), **self._problem)
        errors = ["internal server error"] if status == 500 else (
            exc.errors if isinstance(exc, engine.ConfigError) else [str(exc)]
        )
        errors = log.sanitizer.clean(errors)
        self._json(status, dict(error=log.sanitizer.text("; ".join(errors)), errors=errors,
                                request_id=self.request_id, error_category=self._problem["error_category"]))

    def _api(self, method, path):
        if method == "GET":
            if path == "/api/schema":
                return 200, engine.get_schema()
            if path == "/api/state":
                return 200, self.server.state()
            if path == "/api/equipment":
                return 200, engine.load_equipment_catalog()
            if path == "/api/names":
                return 200, {"names": engine.read_names(engine.GUI / "data" / "multiplayer_names.txt")}
            if path == "/api/launch-options":
                return 200, self.server.launch_options()
            if path == "/api/game-dir/vanilla":
                query = parse_qs(self.requestline.split()[1].partition("?")[2], keep_blank_values=True)
                wanted = (query.get("game_dir") or [""])[0]
                target = wanted or self.server.game_dir
                if not target:
                    raise HTTPError(400, "请先在「部署与备份」中扫描游戏目录。")
                return 200, engine.vanilla_status(target)
            if path == "/api/conquest-target":
                return 200, engine.read_conquest_target()
            if path == "/api/presets":
                return 200, {"presets": engine.list_presets()}
            if path == "/api/app-logs":
                return 200, self.server.diagnostics.query(**self._log_filters())
            if path == "/api/app-logs/export":
                return 200, self.server.diagnostic_report()
        if method == "DELETE" and path.startswith("/api/presets/"):
            ident = path.removeprefix("/api/presets/")
            engine.delete_preset(ident)
            return 200, {"deleted": ident}
        if method == "POST":
            if path == "/api/proxy/status" and self.headers.get("Content-Length") in (None, "0"):
                return 200, engine.proxy_status()
            if path == "/api/logs/client-error":
                return 200, self._client_error(self._body(CLIENT_MAX_JSON))
            return self._post(path, self._body())
        raise HTTPError(404, "API route not found")

    def _log_filters(self):
        try:
            query = parse_qs(self.requestline.split()[1].partition("?")[2], keep_blank_values=True,
                             max_num_fields=16, errors="strict")
        except ValueError as exc:
            raise HTTPError(400, "invalid diagnostic query", stage="validate") from exc
        if any(len(values) != 1 or len(values[0]) > 200 for values in query.values()):
            raise HTTPError(400, "invalid diagnostic query parameter", stage="validate")
        filters = {key: values[0] for key, values in query.items()
                   if key in {"level", "q", "request_id", "limit", "component", "event", "error_category"}}
        level = filters.get("level", "ALL").upper()
        if level not in ("ALL", *diagnostics.LEVELS):
            raise HTTPError(400, "invalid log level", stage="validate")
        if "request_id" in filters and not diagnostics.REQUEST_ID.fullmatch(filters["request_id"]):
            raise HTTPError(400, "invalid request_id filter", stage="validate")
        limit = filters.get("limit", "100")
        if not re.fullmatch(r"[0-9]{1,9}", limit) or not int(limit):
            raise HTTPError(400, "limit must be a positive integer", stage="validate")
        return filters | {"level": level, "limit": min(int(limit), diagnostics.MAX_EVENTS)}

    def _client_error(self, body):
        fields = {key: body[key] for key in CLIENT_FIELDS if body.get(key) is not None}
        if (not isinstance(fields.get("message"), str) or not fields["message"].strip() or
                any(type(value) is not (int if key in ("line", "col") else str) for key, value in fields.items()) or
                any(not 0 <= fields[key] <= 2**31 - 1 for key in ("line", "col") if key in fields)):
            raise HTTPError(400, "invalid client error fields", stage="validate", category="validation_error")
        related = fields.pop("request_id", "")
        if related:
            if not diagnostics.REQUEST_ID.fullmatch(related):
                raise HTTPError(400, "invalid related request_id", stage="validate", category="validation_error")
            fields["related_request_id"] = related
        message = fields.pop("message")
        text = self.server.diagnostics.sanitizer.text
        if "source" in fields:
            fields["source"] = fields["source"].partition("?")[0].partition("#")[0]
        event_id, written = self.server.diagnostics.emit(
            "client", "client_error", message, level="ERROR", stage="client_error",
            duration_ms=diagnostics.elapsed_ms(self._started_at), error_category="client_error",
            root_cause=text(message, limit=256), **fields,
        )
        return dict(logged=written, event_id=event_id, request_id=self.request_id)

    def _post(self, path, body):
        if COMPAT and path in ("/api/save-repo", "/api/save", "/api/game-dir/import-mod", "/api/conquest-target"):
            raise HTTPError(403, "兼容模式不会覆盖安装包、导入 MSK 或修改外部资源。")
        if path == "/api/game/launch":
            regular = body.get("original_resources", False)
            if not isinstance(regular, bool):
                raise HTTPError(400, "original_resources 需要布尔值。")
            with engine.WRITE_LOCK:
                if not self.server.game_dir:
                    raise HTTPError(400, "请先在部署页扫描游戏目录。")
                if body.get("game_dir", self.server.game_dir) != self.server.game_dir:
                    raise HTTPError(409, "配置台当前选择的游戏目录已改变，请重新扫描后再启动。")
                try:
                    profile = launch_offline_game(self.server.game_dir, original_resources=regular,
                                                  launch_profile=self.server.launch_profile)
                except FileNotFoundError as exc:
                    raise HTTPError(404, str(exc)) from exc
                if COMPAT:
                    self.server.diagnostics.emit("server", "game_launch", "Offline launch observation", stage="launch",
                                                 launcher_pid=profile["pid"], child_pid=profile["child"],
                                                 progress=profile["progress"], exit_code=profile["exit_code"])
                    return 200, profile
                self.server.diagnostics.emit("server", "game_launch", "Offline launch request submitted to Windows", stage="launch",
                                             profile=profile, original_resources=regular)
            return 200, {"launched": True, "profile": profile}
        if path == "/api/launch-options":
            key = body.get("profile")
            if key is None and "frontline" in body:
                legacy = body.get("frontline")
                if not isinstance(legacy, bool):
                    raise HTTPError(400, "frontline 必须是布尔值", stage="validate", category="validation_error")
                key = "frontline" if legacy else "none"
            if not engine.is_valid_launch_profile_key(key):
                raise HTTPError(400, "profile 必须是内置启动方案或 custom:<有效的 ModData 文件夹名>。",
                                stage="validate", category="validation_error")
            with engine.WRITE_LOCK:
                self.server.remember(launch_profile=key)
                return 200, self.server.launch_options()
        if path == "/api/conquest-target":
            return 200, engine.save_conquest_target(_required(body, "target"))
        if path == "/api/preview":
            result = engine.preview_config(_required(body, "config"))
            if not result["valid"]:
                errors = self.server.diagnostics.sanitizer.clean(result["errors"])
                self._problem = dict(error_category="validation_error", stage="validate", root_cause=errors[0])
                result.update(errors=errors, error=errors[0], request_id=self.request_id,
                              error_category="validation_error")
            return 200, result
        if path in ("/api/save-repo", "/api/save"):
            with engine.WRITE_LOCK:
                result = engine.save_repo(_required(body, "config"))
                self.server.remember(config_source="repo")
                return 200, result
        if path == "/api/presets":
            return 201, engine.save_preset(_required(body, "name"), body.get("description", ""), _required(body, "config"))
        if path == "/api/proxy/status":
            return 200, engine.proxy_status()
        if path == "/api/logs/verify":
            path_or_dir = body.get("log_path") or _required(body, "game_dir")
            if not isinstance(path_or_dir, str) or not path_or_dir.strip():
                raise HTTPError(400, "log_path or game_dir must be a nonempty string", stage="validate")
            return 200, engine.analyze_runtime_log(path_or_dir, game_dir=body.get("game_dir") or None)
        if path.startswith("/api/game-dir/"):
            return 200, self._game_action(path, body)
        raise HTTPError(404, "API route not found")

    def _game_action(self, path, body):
        # Order related reads, writes and last-used state consistently across requests.
        with engine.WRITE_LOCK:
            game_dir = _required(body, "game_dir")
            if COMPAT:
                game = engine._game_path(game_dir)
                if path == "/api/game-dir/inspect":
                    result = COMPAT.inspect(game)
                elif path == "/api/game-dir/load":
                    result = dict(game_dir=str(game), config=COMPAT.read_text_config(game))
                elif path in ("/api/game-dir/local-preview", "/api/game-dir/deploy", "/api/game-dir/rollback"):
                    if game != Path(self.server.game_dir or "").resolve() or not self.server.game_dir:
                        raise HTTPError(409, "请先扫描目标目录。")
                    if body.get("write_mod_config") or body.get("copy_proxy_dll"):
                        raise HTTPError(400, "兼容模式禁止写入 MSK 配置和 DLL。")
                    if path.endswith("/local-preview"):
                        return COMPAT.plan(game, _required(body, "config"))[0]
                    with _game_launch_guard(game, writing=True):
                        if path.endswith("/rollback"):
                            result = COMPAT.rollback(game, _required(body, "backup_id"))
                        else:
                            result = COMPAT.deploy(game, _required(body, "config"), _required(body, "token"))
                else:
                    raise HTTPError(404, "API route not found")
            elif path == "/api/game-dir/import-mod":
                result = engine.import_offline_mod(_required(body, "zip_path"), game_dir)
            elif path == "/api/game-dir/inspect":
                result = engine.inspect_game_dir(game_dir)
            elif path == "/api/game-dir/deploy":
                options = {key: body[key] for key in ("write_mod_config", "copy_proxy_dll") if key in body}
                result = engine.deploy_to_game_dir(_required(body, "config"), game_dir, options)
            elif path == "/api/game-dir/load":
                result = engine.load_game_config(game_dir)
            elif path == "/api/game-dir/rollback":
                result = engine.rollback_backup(game_dir, _required(body, "backup_id"))
            else:
                raise HTTPError(404, "API route not found")
            self._stage = "state"
            source = None
            if path.endswith(("/deploy", "/load")):
                source = "game"
            elif path.endswith("/rollback"):
                source = "game" if (Path(result["game_dir"]) / engine.PATCH_FILE).is_file() else "repo"
            self.server.remember(result["game_dir"], source)
            return result


def _reject_constant(value):
    raise ValueError("invalid JSON constant")


def _required(body, key):
    if key not in body:
        raise HTTPError(400, f"missing {key}", stage="validate", category="validation_error")
    return body[key]


@cache
def _launch_windows_api():
    # Load on the first Windows launch, including in the portable Python runtime.
    import ctypes
    from ctypes import wintypes as wt

    class ProcessEntry(ctypes.Structure):  # PROCESSENTRY32W from tlhelp32.h
        _fields_ = [
            ("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t),
            ("module", wt.DWORD), ("threads", wt.DWORD), ("parent_pid", wt.DWORD), ("priority", wt.LONG),
            ("flags", wt.DWORD), ("exe", wt.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    kernel.CreateMutexW.argtypes = (wt.LPVOID, wt.BOOL, wt.LPCWSTR)
    kernel.CreateMutexW.restype = wt.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = (wt.DWORD, wt.DWORD)
    kernel.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = (wt.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, wt.LPDWORD)
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    return kernel, ProcessEntry


def _process_image(kernel, pid):
    import ctypes
    from ctypes import wintypes as wt

    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # PID exited after the snapshot (ERROR_INVALID_PARAMETER)
            return None
        raise ctypes.WinError(error)
    try:
        size = wt.DWORD(32768)
        image = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return Path(image.value).resolve()
    finally:
        kernel.CloseHandle(handle)


def _launch_check_warning(message, exc):
    op = diagnostics.Operation("game_launch_check", "launch")
    if op.log is None:
        print(f"{message} {exc}", file=sys.stderr, flush=True)
    else:
        op.emit(message, level="WARNING", error_category="io_error", root_cause=str(exc))


def _running_game(game, *, writing=False):
    import ctypes

    kernel, entry_type = _launch_windows_api()
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = entry_type()
        entry.size = ctypes.sizeof(entry)
        found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.exe.lower() in {"bf1offline.exe", "bf1.exe"}:
                try:
                    image = _process_image(kernel, entry.pid)
                except OSError as exc:
                    if writing:
                        raise
                    _launch_check_warning(f"Windows 无法核对 {entry.exe}（PID {entry.pid}）的安装目录。", exc)
                else:
                    if image == game / entry.exe:
                        return entry.exe, entry.pid
            found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        error = ctypes.get_last_error()
        if error != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(error)
        return None
    finally:
        kernel.CloseHandle(snapshot)


@contextmanager
def _game_launch_guard(game, *, writing=False):
    if os.name != "nt":
        yield
        return
    import ctypes

    kernel, _ = _launch_windows_api()
    key = hashlib.sha256(os.path.normcase(str(game)).encode("utf-16le", "surrogatepass")).hexdigest()
    ctypes.set_last_error(0)
    lock = kernel.CreateMutexW(None, False, "Global\\BF1BOT.GameLaunch." + key)
    error = ctypes.get_last_error()
    if not lock:
        raise HTTPError(503, f"Windows 无法检查此目录的启动请求。请重试。{ctypes.WinError(error)}",
                        stage="launch", category="io_error")
    try:
        # The named object exists exactly while a launcher holds its handle.
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise HTTPError(409, "此游戏目录已有启动请求正在处理。请等待该请求完成。", stage="launch")
        try:
            running = _running_game(game, writing=True) if writing else _running_game(game)
        except OSError as exc:
            if writing:
                raise HTTPError(409, "无法确认游戏已退出，未写入。") from exc
            _launch_check_warning("Windows 无法检查已运行的游戏进程，本次仍会提交启动请求。", exc)
            running = None
        if running:
            name, pid = running
            raise HTTPError(409, f"此游戏目录的 {name} 已在运行（PID {pid}）。请切回游戏，或待它退出后重试。",
                            stage="launch")
        yield
    finally:
        kernel.CloseHandle(lock)


def launch_offline_game(game_dir, *, original_resources=False, launch_profile="auto"):
    game = Path(game_dir).resolve()
    exe = game / "BF1OFFLINE.exe"
    if not exe.is_file():
        raise FileNotFoundError("未找到 BF1OFFLINE.exe，请检查游戏目录。")
    with _game_launch_guard(game):
        if COMPAT:
            return COMPAT.launch(game, "none" if original_resources else launch_profile)
        engine.check_launch_proxy_layout(game)
        profile, args = engine.launch_selection(game, "none" if original_resources else launch_profile)
        os.startfile(str(exe), arguments=args, cwd=str(game))
    return profile


def launch_from_package(game_dir):
    state = _stored_state(STATE_PATH)
    if not game_dir:
        game_dir = state["game_dir"]
        if game_dir and not (Path(game_dir) / "BF1OFFLINE.exe").is_file():
            game_dir = None
    if not game_dir:
        game_dir = discover_game_dir(None)
    if not game_dir:
        raise engine.ConfigError("请先运行发布包内的「一键安装.bat」，或从配置台扫描游戏目录。也可传入 --game-dir 指定目录。")
    return launch_offline_game(game_dir, launch_profile=state["launch_profile"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--app", action="store_true",
                        help="open the console in a standalone desktop window (Edge/Chrome --app)")
    parser.add_argument("--game-dir")
    parser.add_argument("--launch-game", action="store_true", help="使用已部署的设置启动离线游戏")
    parser.add_argument("--proxy-dll", type=Path, help="compiled dinput8.dll to deploy")
    global COMPAT, STATE_PATH
    parser.add_argument("--local-compat", action="store_true", help="启用本机游戏构建检查和受限文本部署")
    parser.add_argument("--check-install", action="store_true", help="只读核对本机 Steam、MSK 和补丁文件")
    args = parser.parse_args(argv)
    if args.check_install:
        from gui import compat
        if not args.game_dir or args.launch_game:
            parser.error("--check-install 需要 --game-dir 且不能同时启动游戏")
        try:
            mode = compat.layout(Path(args.game_dir).resolve(), deep=True)
            labels = {"steam": "正版文件，未检测到 MSK", "msk": "MSK 文件匹配，未安装 AI Patch",
                      "patch": "MSK 和 AI Patch 文件布局匹配"}
            print(f"BFE-Patch · Steam 构建 {compat.GAME_BUILD} 主程序匹配。{labels[mode]}。")
            if mode == "patch":
                dll = Path(args.game_dir).resolve() / engine.PROXY_FILE
                print("原生模块", "BFE-Patch" if compat.file_id(dll) == compat.BFE_IMAGE else "BF1BOT")
                config = compat.read_text_config(Path(args.game_dir).resolve())
                print("当前补丁条目", engine._checked_preview(config)["row_count"])
            print("仅检查文件，未启动游戏。")
            return 0
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    if args.local_compat:
        from gui import compat
        COMPAT = compat
        STATE_PATH = engine.GUI / ".compat_state.json"
        if args.proxy_dll:
            parser.error("兼容模式不接受 DLL 覆盖。")
    if args.launch_game:
        try:
            profile = launch_from_package(args.game_dir)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr, flush=True)
            return 1
        if COMPAT:
            print(f"启动器 PID {profile['pid']}，启动器退出码 {profile['exit_code']}，"
                  f"游戏 PID {profile['child']}。{profile['progress']}。None 表示未取得。", flush=True)
            return 0
        print(f"已向 Windows 提交启动请求，资源方案为 {profile or '原游戏资源'}。", flush=True)
        return 0
    if not 0 <= args.port <= 65535:
        parser.error("--port must be in 0..65535")
    if args.proxy_dll and (args.proxy_dll.name.lower() != engine.PROXY_FILE or not args.proxy_dll.is_file()):
        parser.error("--proxy-dll must point to an existing dinput8.dll")
    engine.PROXY_OVERRIDE = args.proxy_dll.resolve() if args.proxy_dll else None
    # Auto-detect the game directory so "一键部署 / 启动游戏" work without a manual scan.
    detected = args.game_dir or discover_game_dir(_stored_state(STATE_PATH)["game_dir"])
    settings = {"state_path": STATE_PATH} if COMPAT else {}
    with create_server(args.port, game_dir=detected, **settings) as server:
        if detected is None:
            server.game_dir = None
            server.config_source = None
        url = f"http://{server.authority}/"
        print(("BFE-Patch GUI: " if COMPAT else "BF1BOT GUI: ") + url, flush=True)
        print(f"BFE-Patch 配置台 {engine.RELEASE_VERSION} · 修订 {engine.BUILD_INFO['revision']}", flush=True)
        if args.port and args.port != server.server_address[1]:
            print(f"端口 {args.port} 已被占用。请使用上方网址打开本次配置台，已有的浏览器标签仍指向原端口。", flush=True)
        if not args.no_browser:
            try:
                opened = _open_app_window(url) if args.app else webbrowser.open(url)
            except Exception:
                opened = False
            if not opened:
                print(f"请在浏览器中手动打开 {url}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    sys.exit(main())
