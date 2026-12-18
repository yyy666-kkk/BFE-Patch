"""Local diagnostic events, privacy filters, and request correlation."""

from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import getpass
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
from pathlib import Path, PurePath
import re
import socket
import stat
import subprocess
import threading
from time import perf_counter
import traceback
from urllib.parse import unquote
import uuid

from gui.release_version import FULL_SHA

_REPO_ABSOLUTE = Path(__file__).absolute().parent.parent
REPO = Path(__file__).resolve().parent.parent
TEXT_FILE = "bf1bot_gui.log"
EVENT_FILE = "bf1bot_gui_events.jsonl"
LOG_NAMES = (TEXT_FILE, EVENT_FILE)
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_ENVELOPE = frozenset({
    "timestamp", "level", "session_id", "request_id", "event_id", "component", "event", "message",
    "stage", "duration_ms", "error_category", "root_cause", "traceback",
})
REQUEST_ID = re.compile(r"req_[0-9a-f]{12}")
SESSION_ID = "sess_" + uuid.uuid4().hex[:12]
MAX_EVENTS = 500
MAX_TEXT = 1024
MAX_RECORD = 32 * 1024
_FILE_LOCK = threading.RLock()
_logger = ContextVar("diagnostics", default=None)
_request_id = ContextVar("request_id", default=None)
_game_dirs = ContextVar("diagnostic_game_dirs", default=())
_failure = ContextVar("diagnostic_failure", default=None)

_REDACTED = "<REDACTED>"
_OMITTED = "<OMITTED>"
_HEADERS = r"cookie|set[-_ ]cookie|authorization|proxy[-_ ]authorization|x[-_ ]api[-_ ]key|x[-_ ]auth[-_ ]token"
_SECRETS = (
    r"(?:[\w-]*[-_])?(?:api[-_ ]?key|access[-_ ]?key|token|pass(?:word|wd)?|secret|credentials?)"
    r"(?:[-_][\w-]+)?"
)
_ENV = r"env|environ|environment(?:[-_ ]variables?)?"
_SENSITIVE_KEY = re.compile(rf"(?:{_HEADERS}|{_SECRETS}|{_ENV}|session|headers|hostname|computername|username|user_name|sid)", re.I)
_HEADER_VALUE = re.compile(
    rf"""(?im)(?<![\w-])["']?(?:{_HEADERS})["']?\s*[:=][^\r\n]*(?:\r?\n[ \t]+[^\r\n]*)*"""
)
_ASSIGNMENT = re.compile(
    rf"""(?ix)(?<![\w-])["']?(?:{_SECRETS}|session)["']?\s*[:=]\s*"""
    r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\r\n,;&}\]]+)"""
)
_ENV_BLOCK = re.compile(rf"""(?is)(?<![\w-])["']?(?:{_ENV})["']?\s*[:=].*""")
_TOKEN = re.compile(r"(?i)\b(?:bearer\s+[\w./+=~-]+|(?:sk-|ghp_|github_pat_|AIza)[a-z0-9_-]+)")
_EMAIL = re.compile(r"(?<![a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_PRESET_SLUG = re.compile(r"(?<![\w-])user-[a-z0-9-]+-([0-9a-f]{10})(?![\w-])")
_SID = re.compile(r"\bS-\d+(?:-\d+){2,}\b", re.I)
_IP4 = re.compile(r"(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\d.]?\d)")
_IP6 = re.compile(r"(?<![\w:])(?:[a-f0-9.]*:){2,}[a-f0-9:.]*(?:%[\w.-]+)?", re.I)
_UNC = re.compile(r"""(?<![\w:/\\])(?:\\{2,}|//)(?:[?.][\\/]+UNC[\\/]+)?([^\\/<>\s"'?]+)(?=[\\/])""", re.I)
_URL = re.compile(r"""(?i)\b(?P<scheme>https?|wss?|ftp)://(?P<authority>[^/\s<>?#"']+)(?P<path>[^?\s<>#"']*)(?:[?#][^\s<>"']*)?""")
_IDENTITY_ASSIGNMENT = re.compile(
    r"""(?i)\b(?:username|user_name|computername|host(?:name)?|sid)\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;}]+)"""
)
_HOME = re.compile(r"(?P<prefix>[/\\]+(?:users|home)[/\\]+)(?!<USER>)[^/\\<>\r\n]+", re.I)
_HEX_BLOB = re.compile(r"(?i)\b(?:[0-9a-f]{2}[ ,\t]+){23,}[0-9a-f]{2}\b|\b(?:0x)?[0-9a-f]{64,}\b")
_BUILD_FIELDS = {"git_commit": FULL_SHA, "windows_version": re.compile(r"(?:[0-9]{1,5}\.){3}0")}
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")
_URL_ESCAPE = re.compile(r"%[0-9a-fA-F]{2}")


def utc_timestamp():
    # timezone.utc keeps the same output on 3.10; datetime.UTC only exists from 3.11.
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def elapsed_ms(start):
    return round((perf_counter() - start) * 1000, 3)


def _resolve_path(path):
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return path


def _path_variants(path):
    value = os.fspath(path)
    if not 0 < len(value) <= MAX_RECORD:
        return ()
    try:
        absolute = Path(path).expanduser().absolute()
    except (OSError, RuntimeError):
        return (value,)
    return tuple(dict.fromkeys((value, str(absolute), str(_resolve_path(absolute)))))


def _path_prefix(path):
    # Match native paths, forward-slash spellings, and backslashes doubled by repr().
    value = os.fspath(path)
    if len(value) > MAX_RECORD:
        return None
    parts = re.split(r"[/\\]+", value.rstrip("/\\"))
    if len(parts) < 2:
        return None
    pattern = r"[/\\]+".join(map(re.escape, parts))
    return re.compile(rf"(?<![\w/\\]){pattern}(?=$|[/\\\s\"'<>,:;)\]])", re.I if os.name == "nt" else 0)


def _identities(values, *, ignore_case, minimum=3):
    words = sorted({value for value in values if value and len(value) >= minimum}, key=len, reverse=True)
    if words:
        return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I if ignore_case else 0)
    return None


def _url(match):
    authority = match["authority"].rsplit("@", 1)[-1]
    host = authority.partition("]")[0] + "]" if authority.startswith("[") else authority.partition(":")[0]
    port = authority[len(host):]
    try:
        local = ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        local = host.lower() == "localhost"
    origin = (host if local else "<HOST>") + (port if re.fullmatch(r":\d{1,5}", port) else "")
    return f'{match["scheme"]}://{origin}{match["path"]}'


def _ip(match):
    candidate = match[0]
    host = candidate.rstrip(".:")
    # The final colons can be part of a valid compressed IPv6 address.
    try:
        address = ipaddress.ip_address(candidate.rstrip(".").partition("%")[0])
        suffix = candidate[len(candidate.rstrip(".")):]
    except ValueError:
        try:
            address = ipaddress.ip_address(host.partition("%")[0])
            suffix = candidate[len(host):]
        except ValueError:
            return "<IP>" if match.re is _IP4 else candidate
    mapped = getattr(address, "ipv4_mapped", None)
    if address.is_loopback or (mapped is not None and mapped.is_loopback):
        return candidate.partition("%")[0] if "%" in candidate else candidate
    return "<IP>" + suffix


class Sanitizer:
    def __init__(self, repo=REPO):
        repo_paths = _path_variants(repo)
        if Path(repo) == REPO and _REPO_ABSOLUTE != REPO:
            repo_paths += (str(_REPO_ABSOLUTE),)
        self.repo_paths = [(len(path), _path_prefix(path), "<REPO_DIR>") for path in repo_paths]
        try:
            user = getpass.getuser()
        except (OSError, KeyError):
            user = None
        try:
            host = socket.gethostname()
        except OSError:
            host = None
        self.users = _identities((user, os.environ.get("USERNAME"), os.environ.get("USER")), ignore_case=os.name == "nt")
        self.hosts = _identities((host, os.environ.get("COMPUTERNAME"), os.environ.get("HOSTNAME")),
                                 ignore_case=True, minimum=1)
        names = [name for name in os.environ if re.fullmatch(r"[a-zA-Z_]\w*", name)]
        self.env_assignment = re.compile(
            r"""(?<![\w.-])["']?(?:%s)["']?\s*[:=][^\r\n]*""" % "|".join(map(re.escape, names)),
            re.I if os.name == "nt" else 0,
        ) if names else None

    def _paths(self):
        game = [(len(path), _path_prefix(path), "<GAME_DIR>") for path in _game_dirs.get()]
        # Give an explicit game root precedence for overlapping repo and game paths.
        return [(pattern, label) for _, pattern, label in
                sorted(game + self.repo_paths, key=lambda item: item[0], reverse=True) if pattern]

    def _text(self, value, paths, limit, *, max_input=MAX_RECORD):
        if max_input is not None and len(value) > max_input:
            return _OMITTED
        if _URL_ESCAPE.search(value):
            value = unquote(value, errors="replace")
        for pattern, label in paths:
            value = pattern.sub(lambda _: label, value)
        value = _UNC.sub(lambda m: m[0][:m.start(1) - m.start()] + "<HOST>", value)
        value = _HOME.sub(lambda m: m["prefix"] + "<USER>", value)
        value = _HEADER_VALUE.sub(_REDACTED, value)
        value = _URL.sub(_url, value)
        value = _IDENTITY_ASSIGNMENT.sub(_REDACTED, value)
        value = _ENV_BLOCK.sub(_REDACTED, value)
        if self.env_assignment:
            value = self.env_assignment.sub(_REDACTED, value)
        value = _TOKEN.sub(_REDACTED, value)
        value = _ASSIGNMENT.sub(_REDACTED, value)
        value = _EMAIL.sub("<EMAIL>", value)
        value = _PRESET_SLUG.sub(r"user-<PRESET>-\1", value)
        value = _SID.sub("<SID>", value)
        value = _IP6.sub(_ip, value)
        value = _IP4.sub(_ip, value)
        value = _HEX_BLOB.sub("<HEX_DATA>", value)
        if self.users:
            value = self.users.sub("<USER>", value)
        if self.hosts:
            value = self.hosts.sub("<HOST>", value)
        value = _CONTROL.sub(" ", value)
        return value if limit is None or len(value) <= limit else value[:limit] + "…"

    def text(self, value, *, limit=MAX_TEXT):
        return self._text(value, self._paths(), limit)

    def clean(self, value):
        paths = self._paths()
        remaining = 160

        def walk(item, depth=0):
            nonlocal remaining
            remaining -= 1
            if depth > 7 or remaining < 0:
                return _OMITTED
            if isinstance(item, (str, PurePath)):
                return self._text(str(item), paths, MAX_TEXT if depth <= 1 else 512)
            if item is None or type(item) is bool:
                return item
            if isinstance(item, int):
                return int(item) if item.bit_length() <= 128 else _OMITTED
            if isinstance(item, float):
                return item if math.isfinite(item) else None
            if isinstance(item, dict):
                result = {}
                for key, child in item.items():
                    if remaining < 1 or len(result) >= 64:
                        break
                    if not isinstance(key, str) or _SENSITIVE_KEY.fullmatch(key) or (
                            key.isupper() and self.env_assignment and self.env_assignment.fullmatch(key + "=")):
                        continue
                    name = key if depth == 0 and key in _ENVELOPE else self._text(key, paths, 100)
                    # A Git SHA-256 object ID and a dotted Windows resource version
                    # resemble a hex dump and an IPv4 address in unstructured text.
                    if name in _BUILD_FIELDS and isinstance(child, str) and _BUILD_FIELDS[name].fullmatch(child):
                        result[name] = child
                    else:
                        result[name] = child if name == "level" and child in LEVELS else walk(child, depth + 1)
                return result
            if isinstance(item, (list, tuple)):
                return [walk(child, depth + 1) for child in item[:32] if remaining > 0]
            # Bytes and arbitrary object representations can contain entire raw inputs.
            return _OMITTED

        return walk(value)


def error_category(exc, default=None):
    for cause in _causes(exc):
        category = getattr(cause, "error_category", None)
        if category:
            return category
        if isinstance(cause, FileNotFoundError):
            return "not_found"
        if isinstance(cause, subprocess.SubprocessError):
            return "subprocess_error"
        if isinstance(cause, OSError):
            return "io_error"
    if isinstance(exc, (ValueError, UnicodeError)):
        return default or "validation_error"
    return "internal_error"


def _causes(exc):
    seen = set()
    while exc is not None and id(exc) not in seen and len(seen) < 6:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__


def _frames(exc, repo):
    repo = _resolve_path(repo)
    frames = []
    for cause in _causes(exc):
        for frame, lineno in traceback.walk_tb(cause.__traceback__):
            path = Path(frame.f_code.co_filename)
            resolved = _resolve_path(path) if path.is_absolute() else path
            filename = resolved.relative_to(repo).as_posix() if resolved.is_relative_to(repo) else path.name
            frames.append(dict(file=filename, line=lineno, function=frame.f_code.co_name))
    return frames[-24:]


class _QuietRotatingHandler(RotatingFileHandler):
    def handleError(self, record):
        self.failed = True

    def emit(self, record):
        self.failed = False
        try:
            super().emit(record)
        finally:
            # Release the file between writes so another handler in this process
            # can rotate the same logs on Windows.
            if self.stream is not None:
                try:
                    self.stream.close()
                except OSError:
                    self.failed = True
                self.stream = None


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _human(event):
    text = "[{timestamp}] [{level}] [session={session_id}] [req={request_id}] [{component}] [{event}] {message}".format(
        **(event | {"request_id": event.get("request_id") or "-"})
    )
    header = {"timestamp", "level", "session_id", "request_id", "component", "event", "message"}
    return text + " | " + " ".join(f"{key}={_json(value)}" for key, value in event.items() if key not in header)


def _regular_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("diagnostic log location is not a regular file")
    return info


class DiagnosticLog:
    """The only writer and reader for the diagnostic files."""

    def __init__(self, log_dir=None, *, repo=REPO, max_bytes=5 * 1024 * 1024, backup_count=5):
        self.repo = Path(repo)
        directory = log_dir if log_dir is not None else os.environ.get("BF1BOT_LOG_DIR") or self.repo / "bf1bot_logs"
        self.directory = Path(directory).absolute()
        self.session_id = SESSION_ID
        self.sanitizer = Sanitizer(self.repo)
        self.backup_count = backup_count
        self._handlers = []
        with _FILE_LOCK:
            for name in LOG_NAMES:
                try:
                    path = self.directory / name
                    self.directory.mkdir(parents=True, exist_ok=True)
                    if _regular_file(path) is None:
                        with path.open("x", encoding="utf-8"):
                            pass
                    self._handlers.append(_QuietRotatingHandler(
                        path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8", delay=True,
                    ))
                except (OSError, ValueError):
                    pass

    def problem(self, exc, *, stage, duration_ms, category=None):
        category = error_category(exc, category)
        # Sanitize each message before joining so a sensitive header in one cause
        # cannot swallow the entire diagnostic chain.
        chain = [f"{type(cause).__name__}: {self.sanitizer.text(str(cause), limit=256)}" for cause in _causes(exc)]
        result = dict(stage=stage, duration_ms=duration_ms, error_category=category, root_cause=" <- ".join(chain))
        if category == "internal_error":
            result["traceback"] = _frames(exc, self.repo)
        return result

    def emit(self, component, event, message, *, level="INFO", stage=None, duration_ms=0,
             error_category=None, root_cause=None, **fields):
        event_id = "evt_" + uuid.uuid4().hex[:12]
        entry = self.sanitizer.clean(dict(
            timestamp=utc_timestamp(), level=level, session_id=self.session_id, request_id=_request_id.get(),
            event_id=event_id, component=component, event=event, message=message, stage=stage,
            duration_ms=duration_ms, error_category=error_category, root_cause=root_cause, **fields,
        ))
        encoded = _json(entry)
        if len(encoded.encode("utf-8")) >= MAX_RECORD:
            # Keep the envelope and failure context even when optional fields are large.
            entry = {key: value for key, value in entry.items() if key not in fields or key == "traceback"}
            entry["details_omitted"] = True
            encoded = _json(entry)
        written = False
        with _FILE_LOCK:
            for handler in self._handlers:
                try:
                    path = Path(handler.baseFilename)
                    for suffix in ("", *(f".{i}" for i in range(1, self.backup_count + 1))):
                        _regular_file(path.with_name(path.name + suffix))
                    message = encoded if path.name == EVENT_FILE else _human(entry)
                    handler.handle(logging.LogRecord("bf1bot", getattr(logging, level), "", 0, message, (), None))
                    if path.name == EVENT_FILE and not handler.failed:
                        written = True
                except (OSError, ValueError):
                    continue
        return event_id, written

    def _paths(self, name):
        for index in range(self.backup_count, 0, -1):
            yield self.directory / f"{name}.{index}"
        yield self.directory / name

    def query(self, *, level="ALL", request_id=None, q="", component=None, event=None, error_category=None, limit=100):
        counts = dict.fromkeys(("total", *LEVELS), 0)
        files, selected = [], deque(maxlen=min(MAX_EVENTS, max(1, limit)))
        needle = q.casefold()
        filters = dict(request_id=request_id, component=component, event=event, error_category=error_category)
        with _FILE_LOCK:
            for name in LOG_NAMES:
                for path in self._paths(name):
                    try:
                        info = _regular_file(path)
                        if info is None:
                            continue
                        files.append(dict(name=path.name, size=info.st_size, mtime=info.st_mtime))
                        if name != EVENT_FILE:
                            continue
                        for entry in self._read_events(path):
                            counts["total"] += 1
                            counts[entry["level"]] += 1
                            if (level in ("ALL", entry["level"]) and
                                    all(value is None or entry.get(key) == value for key, value in filters.items()) and
                                    (not needle or needle in _json(entry).casefold())):
                                selected.append(entry)
                    except (OSError, ValueError):
                        continue
        return dict(log_dir_name="bf1bot_logs", session_id=self.session_id, files=files,
                    counts=counts, events=list(reversed(selected)))

    def _read_events(self, path):
        with path.open("rb") as stream:
            for line in iter(lambda: stream.readline(MAX_RECORD + 2), b""):
                if len(line) > MAX_RECORD + 1 and line.endswith(b"\n"):
                    continue
                if not line.endswith(b"\n"):
                    while line and not line.endswith(b"\n"):
                        line = stream.readline(MAX_RECORD + 2)
                    continue
                try:
                    entry = json.loads(line)
                    if (isinstance(entry, dict) and entry.get("level") in LEVELS and
                            all(isinstance(entry.get(key), str) for key in
                                ("timestamp", "session_id", "event_id", "component", "event", "message"))):
                        yield self.sanitizer.clean(entry)
                except (ValueError, RecursionError):
                    continue

    def export(self, *, versions=None):
        report = self.query(limit=MAX_EVENTS)
        output = dict(filename="bf1bot_gui_diagnostics.txt", generated_at=utc_timestamp(), session_id=self.session_id,
                      summary=report["counts"] | {"included": len(report["events"])})
        lines = []
        if versions is not None:
            output["versions"] = self.sanitizer.clean(versions)
            lines.append("BF1BOT 版本信息 " + _json(output["versions"]))
        lines.extend(map(_human, reversed(report["events"])))
        return output | {"text": "\n".join(lines)}


@contextmanager
def bind(log, *, request_id=None, game_dir=None):
    game_paths = _path_variants(game_dir) if game_dir else ()
    logger_token = _logger.set(log)
    request_token = _request_id.set(request_id)
    game_token = _game_dirs.set(game_paths)
    failure_token = _failure.set(None)
    try:
        yield
    finally:
        _failure.reset(failure_token)
        _game_dirs.reset(game_token)
        _request_id.reset(request_token)
        _logger.reset(logger_token)


def add_game_dir(path):
    if (_logger.get() is not None and isinstance(path, (str, PurePath)) and
            os.fspath(path) not in _game_dirs.get()):
        _game_dirs.set(tuple(dict.fromkeys((*_game_dirs.get(), *_path_variants(path)))))


def request_failure(exc):
    failure = _failure.get()
    return failure[1] if failure is not None and failure[0] is exc else None


class Operation:
    def __init__(self, event, stage, *, category=None, **fields):
        self.event = event
        self.stage = stage
        self.category = category
        self.fields = fields
        self.log = _logger.get()
        self.start = perf_counter()

    def __enter__(self):
        return self

    def emit(self, message, *, level="INFO", **fields):
        if self.log is not None:
            self.log.emit("engine", self.event, message, level=level, stage=self.stage,
                          duration_ms=elapsed_ms(self.start), **(self.fields | fields))

    def __exit__(self, exc_type, exc, tb):
        if exc is not None and self.log is not None:
            problem = self.log.problem(exc, stage=self.stage, duration_ms=elapsed_ms(self.start), category=self.category)
            _failure.set((exc, problem))
            self.log.emit("engine", self.event, "Operation failed",
                          level="ERROR" if problem["error_category"] in {"internal_error", "io_error", "subprocess_error"}
                          else "WARNING", **(self.fields | problem))
