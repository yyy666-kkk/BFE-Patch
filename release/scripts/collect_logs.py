"""Collect local BF1BOT diagnostic text and installation metadata into a ZIP."""

import argparse
import codecs
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from time import monotonic
from urllib.parse import unquote
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
SOURCE_LAYOUT = ROOT.name == "release" and (ROOT.parent / "tools/pack_release.py").is_file()
if SOURCE_LAYOUT:
    ROOT = ROOT.parent
sys.path[:0] = [str(ROOT), str(SCRIPT_DIR)]  # The embedded runtime runs in isolated mode.
from gui import logging_sys

REPORT = re.compile(r"(startup|runtime)_([0-9]{1,10})\.log", re.I | re.ASCII)
BOT_SNAPSHOT = re.compile(r"bots_([0-9]{1,10})\.json", re.I | re.ASCII)
TEMP_LOG = re.compile(r"BF1BOT-([0-9]{1,10})-patch\.log", re.I | re.ASCII)
GUI_LOG = re.compile(r"bf1bot_gui(?:\.log|_events\.jsonl)(?:\.[0-9]+)?", re.I | re.ASCII)
HISTORIC = re.compile(r"bf1bot_patch_(?:last2|pid_([0-9]{1,10}))\.log", re.I | re.ASCII)
OPERATION = re.compile(r"operation-(?:install|uninstall|update_online|update_local)-[0-9a-f]{32}\.jsonl", re.I | re.ASCII)
CHILD = re.compile(r"\bbootstrap\.child_pid\s*=\s*([0-9]{1,10})\b", re.I | re.ASCII)
PATCH_PID = re.compile(r"^\[[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3} pid=([0-9]{1,10})]")
COMPACT_BYTES = 512 * 1024
CHUNK = 256 * 1024

PRIVATE_FIELD = re.compile(
    r"(?i)(?:account(?:[_-]?(?:id|name|email|token))?|(?:origin|ea|nucleus|persona|steam|user|player)[_-]?id|"
    r"(?:user|player|persona|account|display)[_-]?name|nickname|login(?:[_-]?(?:name|email))?|e?mail|"
    r"user|persona|remid|sid|ticket|csrf|jwt|(?:refresh|access|auth|id|session)[_-]?(?:token|ticket|key|code|id)|"
    r"pass(?:word|wd)|secret|credential|api[_-]?key|token)"
)
PRIVATE_VALUE = re.compile(
    r"""(?i)(?<![\w-])["']?(?P<key>""" + PRIVATE_FIELD.pattern[4:] + r""")["']?\s*[:=]\s*"""
    r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|.*?(?=\s+[A-Za-z_][\w.-]*\s*[:=]|[,;&}\]]|$))"""
)
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
PRIVATE_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
PRIVATE_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)
PRIVATE_HEADER = re.compile(r"(?i)\b(?:cookie|set-cookie|authorization|proxy-authorization|x-api-key)\s*[:=]")
SAFE_STATE = re.compile(r"(?i)\b(credentials_logged|nickname_configured|token_present)=([01])\b")
LOCAL_SESSION = re.compile(r"\b(session(?:_id)?)=(sess_[a-f0-9]{12})(?=[\s,\]]|$)")
SENSITIVE_WORDS = ("token", "passw", "secret", "credential", "cookie", "auth", "ticket", "account", "persona", "steam",
                   "nucleus", "user", "nickname", "login", "remid", "sid=", "session", "mail", "key=", "player_id",
                   "playerid", "ea_id", "eaid", "origin", "host=", "hostname", "computername", "display_name",
                   "displayname", "player_name", "playername", "env=", "environ", "csrf", "jwt")
# Most high-volume rows consist exclusively of numeric game measurements. Keep those
# on a short path; file paths, credentials and free-form strings still pass through the privacy filters.
MEASUREMENT = r"(?:[+-]?[0-9]{1,20}(?:\.[0-9]{1,16})?(?:,[+-]?[0-9]{1,20}(?:\.[0-9]{1,16})?)*|[0-9A-Fa-f]{1,16})"
TELEMETRY = re.compile(
    r"ms=[0-9]+ thread=[0-9]+ [a-z][a-z0-9_]{0,80}(?: [a-z][a-z0-9_]{0,64}=(?:"
    + MEASUREMENT + r"|none|true|false))*", re.ASCII
)


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")


def _error(exc):
    if isinstance(exc, FileNotFoundError):
        return "文件或目录不存在"
    if isinstance(exc, PermissionError):
        return "访问被拒绝"
    code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
    return type(exc).__name__ + (f" ({code})" if code is not None else "")


def game_location(root, supplied):
    if supplied is not None:
        return Path(supplied).expanduser().resolve(), "命令行指定"
    try:
        state = root / "gui/.gui_state.json"
        if state.stat().st_size <= 64 * 1024:
            saved = json.loads(state.read_text(encoding="utf-8-sig")).get("game_dir")
            if isinstance(saved, str) and Path(saved).is_absolute() and Path(saved).is_dir():
                return Path(saved).resolve(), "安装器或配置台保存的目录"
    except (AttributeError, OSError, ValueError):
        pass
    for folder in (root, root.parent):
        if (folder / "BF1OFFLINE.exe").is_file():
            return folder.resolve(), "补丁包所在目录或其上一级"
    try:
        from gui.server import discover_game_dir
        detected = discover_game_dir(None)
        if detected:
            return Path(detected).resolve(), "配置台的自动检测"
    except (ImportError, OSError, ValueError):
        pass
    return None, "未确定游戏目录，可使用 --game-dir 重新采集"


def _regular(path, *, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("链接、重解析点或非常规文件")
    return info


def _sources(game, gui_dir, package_logs, temp_dir, notes):
    files = []

    def add(path, label, kind, pid=None):
        try:
            info = _regular(path)
        except (OSError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else _error(exc)
            notes.append(f"{label} 未收录（{reason}）")
        else:
            files.append((path, label, kind, pid, info))

    def scan(folder, prefix, patterns, *, optional=False):
        before = len(files)
        try:
            _regular(folder, directory=True)
            for path in folder.iterdir():
                for pattern, kind in patterns:
                    match = pattern.fullmatch(path.name)
                    if match:
                        pid_text = match[2] if pattern is REPORT else match[1] if pattern in (BOT_SNAPSHOT, TEMP_LOG, HISTORIC) else None
                        pid = int(pid_text) if pid_text is not None else None
                        add(path, prefix + "/" + path.name, match[1].lower() if pattern is REPORT else kind, pid)
                        break
        except (OSError, ValueError) as exc:
            if not optional or not isinstance(exc, FileNotFoundError):
                notes.append(f"{prefix}/ 无法读取（{_error(exc)}）")
        if len(files) == before and not optional:
            notes.append(f"{prefix}/ 未找到符合名称的诊断日志")

    if game is not None:
        scan(game / "reports", "reports", [(REPORT, ""), (BOT_SNAPSHOT, "bots_snapshot")])
        add(game / "bf1bot_patch.log", "game/bf1bot_patch.log", "patch")
        scan(game, "game/history", [(HISTORIC, "historical_patch_copy")], optional=True)
    else:
        notes.append("未确定游戏目录，无法检查 reports/ 和游戏目录中的 bf1bot_patch.log。")
    scan(gui_dir, "gui", [(GUI_LOG, "gui"), (OPERATION, "operation")])
    if gui_dir != package_logs:
        scan(package_logs, "package/gui", [(GUI_LOG, "gui"), (OPERATION, "operation")], optional=True)
    scan(temp_dir, "temp", [(TEMP_LOG, "temp_patch")])
    scan(temp_dir / "BF1BOT-OperationLogs", "temp/operations", [(OPERATION, "operation")], optional=True)
    return sorted(files, key=lambda item: (-item[4].st_mtime_ns, item[1]))


class Privacy:
    def __init__(self, root, game):
        self.cleaner = logging_sys.Sanitizer(root)
        with logging_sys.bind(None, game_dir=game):
            self.paths = self.cleaner._paths()
        self.in_private_block = self.header = False

    def text(self, line):
        # Redact unquoted values up to the next named field. Preserve diagnostics such
        # as auth_token.absent and session.selected_slot_invalid, which contain no value.
        if "%" in line:
            line = unquote(line, errors="replace")
        if "PRIVATE KEY-----" in line:
            line = PRIVATE_PEM.sub("<REDACTED PRIVATE KEY>", line)
        line = SAFE_STATE.sub(r"<bf1-state.\1.\2>", line)
        line = LOCAL_SESSION.sub(r"<bf1-session.\1.\2>", line)
        line = PRIVATE_VALUE.sub(lambda m: m["key"] + " <REDACTED>", line)
        line = JWT.sub("<REDACTED>", line)
        line = self.cleaner._text(line, self.paths, None, max_input=None)
        if "<bf1-" in line:
            line = re.sub(r"<bf1-state\.(credentials_logged|nickname_configured|token_present)\.([01])>", r"\1=\2", line, flags=re.I)
            line = re.sub(r"<bf1-session\.(session(?:_id)?)\.(sess_[a-f0-9]{12})>", r"\1=\2", line)
        return line

    def _json(self, value):
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                known = logging_sys._BUILD_FIELDS.get(key)
                if isinstance(child, str) and (
                    (known and known.fullmatch(child)) or
                    (key == "session_id" and re.fullmatch(r"sess_[0-9a-f]{12}", child)) or
                    (key == "request_id" and logging_sys.REQUEST_ID.fullmatch(child))
                ):
                    result[key] = child
                elif PRIVATE_FIELD.fullmatch(key) or logging_sys._SENSITIVE_KEY.fullmatch(key):
                    result[key] = "<REDACTED>"
                else:
                    result[self.text(key)] = self._json(child)
            return result
        if isinstance(value, list):
            return [self._json(item) for item in value]
        return self.text(value) if isinstance(value, str) else value

    def record(self, line, json_lines):
        if json_lines:
            if not line.strip():
                return ""
            try:
                return json.dumps(self._json(json.loads(line)), ensure_ascii=False, separators=(",", ":"))
            except (ValueError, RecursionError):
                return None
        if not self.in_private_block and line.startswith("ms=") and TELEMETRY.fullmatch(line):
            lower = line.lower()
            if (not any(word in lower for word in SENSITIVE_WORDS)
                    and not (self.cleaner.users and self.cleaner.users.search(line))
                    and not (self.cleaner.hosts and self.cleaner.hosts.search(line))):
                self.header = False
                return line
        if self.in_private_block or PRIVATE_BLOCK.search(line):
            self.in_private_block = "-----END " not in line
            return "<REDACTED PRIVATE KEY>"
        if self.header and line.startswith((" ", "\t")):
            return "<REDACTED HEADER>"
        self.header = bool(PRIVATE_HEADER.search(line))
        return self.text(line)


def _lines(source, start, size, encoding, middle_start, middle_end, progress):
    try:
        source.seek(start)
    except OSError as exc:
        raise SourceReadError(_error(exc)) from exc
    decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
    remaining, carry, discard = size, [], middle_start
    while remaining:
        try:
            raw = source.read(min(CHUNK, remaining))
        except OSError as exc:
            raise SourceReadError(_error(exc)) from exc
        if not raw:
            raise SourceReadError("采集期间文件缩短")
        remaining -= len(raw)
        progress(len(raw))
        parts = decoder.decode(raw, final=not remaining).split("\n")
        for part in parts[:-1]:
            if discard:
                discard = False
            elif carry:
                carry.append(part)
                yield "".join(carry).rstrip("\r")
                carry.clear()
            else:
                yield part.rstrip("\r")
        if not discard and parts[-1]:
            carry.append(parts[-1])
    if carry and not discard and not middle_end:
        yield "".join(carry).rstrip("\r")


class SourceReadError(Exception):
    pass


class DestinationUnavailable(OSError):
    pass


def _bot_fields(record):
    """Project the upstream bot snapshot onto observed counters, flags and anonymous references."""
    pointers = {}
    omitted = 0

    def fields(source, counters, addresses):
        safe = {key: source[key] for key, maximum in counters.items() if type(source.get(key)) is int
                and -1 <= source[key] <= maximum}
        for key in addresses:
            value = source.get(key)
            if isinstance(value, str) and re.fullmatch(r"(?:0[xX])?[a-fA-F0-9]{1,16}", value):
                addr = int(value, 16)
                safe[key] = pointers.setdefault(addr, f"ref-{len(pointers) + 1}") if addr else None
        return safe

    clocks = {key: 2**64 - 1 for key in ("runtime_started_tick_ms", "os_tick_ms", "ticks", "level_generation")}
    safe = fields(record, clocks | {"pid": 2**32 - 1, "requested": 65535, "owned": 65535}, ("context", "manager"))
    if type(record.get("fault")) is bool:
        safe["fault"] = record["fault"]
    if isinstance(record.get("stage"), str) and record["stage"] in ("idle", "init", "ready", "running", "stopped", "fault"):
        safe["stage"] = record["stage"]
    if isinstance(record.get("players"), list):
        players = []
        for player in record["players"]:
            if not isinstance(player, dict):
                omitted += 1
                continue
            item = fields(player, {"index": 65535, "slot": 65535, "team": 255}, ("pointer", "soldier"))
            if type(player.get("profile")) is bool:
                item["profile"] = player["profile"]
            ready = player.get("ready")
            if isinstance(ready, list) and all(type(v) in (bool, int) and v in (0, 1) for v in ready):
                item["ready"] = ready
            omitted += len(player) - len(item)
            players.append(item)
        safe["players"] = players
    return safe, omitted + len(record) - len(safe)


def _export_bots(source, out, row, compact, encoding, progress):
    reason = None
    if compact and row["source_bytes"] > COMPACT_BYTES:
        reason = "精简模式跳过超过 512 KiB 的结构化快照，请使用 --full"
    else:
        parts = []
        for line in _lines(source, 0, row["source_bytes"], encoding, False, False, progress):
            if "\0" in line:
                row["nul_bytes_removed"] += line.count("\0")
                line = line.replace("\0", "")
            parts.append(line)
        text = "\n".join(parts).lstrip("\ufeff")
        if not text.strip() and row["nul_bytes_removed"]:
            reason = "纯 NUL 填充"
        else:
            try:
                record = json.loads(text)
                if not isinstance(record, dict):
                    raise ValueError("not an object")
            except (ValueError, RecursionError):
                reason = "快照 JSON 无效、非对象或解析器超过嵌套深度"
            else:
                safe, omitted = _bot_fields(record)
                row["status"] = "按快照字段白名单导出"
                row["snapshot_fields_omitted"] = omitted
                if "pid" in safe and safe["pid"] != row["pid"]:
                    row["snapshot_pid_mismatch"] = True
                json.dump(safe, out, ensure_ascii=False, separators=(",", ":"))
    if reason:
        row["status"] = reason
        json.dump({"collection_note": reason}, out, ensure_ascii=False)


def _export(source, out, row, compact, privacy, tell):
    n = row["source_bytes"]
    try:
        head = source.read(128)
    except OSError as exc:
        raise SourceReadError(_error(exc)) from exc
    encoding = "utf-16-le" if head.startswith(codecs.BOM_UTF16_LE) else "utf-16-be" if head.startswith(codecs.BOM_UTF16_BE) else "utf-8-sig"
    if encoding == "utf-8-sig" and len(head) >= 8 and all(c == 0 for c in head[1:8:2]) and all(head[:8:2]):
        encoding = "utf-16-le"
    elif encoding == "utf-8-sig" and len(head) >= 8 and all(c == 0 for c in head[:8:2]) and all(head[1:8:2]):
        encoding = "utf-16-be"
    if head.startswith((b"MDMP", b"PK\x03\x04", b"\x89PNG", b"MZ\x90\x00")):
        row["status"] = "省略非文本内容"
        return
    trimmed = compact and n > COMPACT_BYTES
    ranges = [(0, n)] if not trimmed else [(0, COMPACT_BYTES // 2), (n - COMPACT_BYTES // 2, COMPACT_BYTES // 2)]
    row["status"] = "首尾摘录" if trimmed else "完整"
    row["omitted_lines"] = 0
    row["omission_reasons"] = {}
    row["nul_bytes_removed"] = 0
    patch_pids = set()
    row["read_bytes"] = 0
    next_report = monotonic() + 4

    def progress(amount):
        nonlocal next_report
        row["read_bytes"] += amount
        if monotonic() >= next_report:
            tell(f"  {row['path']}  已读 {row['read_bytes'] / 1048576:.1f} MiB")
            next_report = monotonic() + 4

    if row["kind"] == "bots_snapshot":
        _export_bots(source, out, row, compact, encoding, progress)
        return
    privacy.in_private_block = privacy.header = False
    json_lines = ".jsonl" in row["path"].lower()
    for i, (start, length) in enumerate(ranges):
        if i:
            privacy.header = True
            if encoding.startswith("utf-16") and start % 2:
                start, length = start + 1, length - 1
            notice = "已按 --compact 跳过中段及边界处不完整的行"
            out.write(json.dumps({"collection_note": notice}, ensure_ascii=False) + "\n" if json_lines else "\n[ " + notice + " ]\n")
        for line in _lines(source, start, length, encoding, bool(i), trimmed and not i, progress):
            line = line.lstrip("\ufeff")
            reason = "JSONL 记录无效或解析器超过嵌套深度"
            if "\0" in line:
                row["nul_bytes_removed"] += line.count("\0")
                line = line.replace("\0", "")
                if not line:
                    reason = "纯 NUL 填充"
                    line = None
            if line is not None:
                if row["kind"] == "startup" and (child := CHILD.search(line)):
                    pid = int(child[1])
                    if pid not in row.setdefault("child_pids", []):
                        row["child_pids"].append(pid)
                if row["kind"] in ("patch", "historical_patch_copy") and (patch_pid := PATCH_PID.match(line)):
                    patch_pids.add(int(patch_pid[1]))
                line = privacy.record(line, json_lines)
            if line is None:
                row["omitted_lines"] += 1
                reasons = row["omission_reasons"]
                reasons[reason] = reasons.get(reason, 0) + 1
                line = json.dumps({"collection_note": reason}, ensure_ascii=False) if json_lines else f"[已省略：{reason}]"
            out.write(line + "\n")
    if row["omitted_lines"]:
        row["status"] += "（去除纯 NUL 填充）" if set(row["omission_reasons"]) == {"纯 NUL 填充"} else "（含省略的异常记录）"
    if patch_pids:
        row["patch_pids"] = sorted(patch_pids)


def collect(root, game, output_dir, *, compact=False, temp_dir=None, gui_dir=None, tell=print, location="命令行指定"):
    root, output_dir = Path(root), Path(output_dir)
    temp_dir = Path(temp_dir) if temp_dir else Path(tempfile.gettempdir())
    gui_dir = Path(gui_dir or os.environ.get("BF1BOT_LOG_DIR") or root / "bf1bot_logs")
    notes = []
    sources = _sources(game, gui_dir, root / "bf1bot_logs", temp_dir, notes)
    now = datetime.now(timezone.utc)
    destination = output_dir / f"BF1BOT-logs-{now.astimezone():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}.zip"
    privacy = Privacy(root, game)
    rows = []
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        owned = destination.open("xb")
    except OSError as exc:
        raise DestinationUnavailable(str(exc)) from exc
    with owned:
        try:
            with ZipFile(owned, "w", compression=ZIP_DEFLATED, compresslevel=2) as archive:
                for number, (path, label, kind, pid, info) in enumerate(sources, 1):
                    row = dict(path=label, kind=kind, pid=pid, modified_utc=utc(info.st_mtime), source_bytes=info.st_size)
                    rows.append(row)
                    tell(f"[{number}/{len(sources)}] {label}  {info.st_size / 1048576:.2f} MiB")
                    try:
                        src = path.open("rb")
                    except OSError as exc:
                        row["status"] = "无法打开（" + _error(exc) + "）"
                        continue
                    with src:
                        try:
                            if not os.path.samestat(info, os.fstat(src.fileno())):
                                row["status"] = "采集期间文件被替换，已跳过"
                                continue
                        except OSError as exc:
                            row["status"] = "无法检查文件（" + _error(exc) + "）"
                            continue
                        with archive.open(label, "w", force_zip64=True) as entry:
                            with io.TextIOWrapper(entry, encoding="utf-8", newline="\n") as out:
                                try:
                                    _export(src, out, row, compact, privacy, tell)
                                except SourceReadError as exc:
                                    row["status"] = f"源文件未完整读取（{exc}）"
                                except MemoryError:
                                    row["status"] = "处理此文件时系统内存不足，未完整收录"
                        try:
                            after = os.fstat(src.fileno())
                            if (after.st_size, after.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
                                row["status"] += "（源文件在采集期间发生变化）"
                                row["bytes_after_read"] = after.st_size
                        except OSError:
                            pass
                groups, patch_pids = {}, set()
                for row in rows:
                    patch_pids.update(row.get("patch_pids", []))
                    if row["kind"] in ("startup", "runtime", "bots_snapshot"):
                        group = groups.setdefault(row["pid"], {})
                        group[row["kind"]] = row["path"]
                        group.setdefault("last_modified_utc", row["modified_utc"])
                        if row.get("child_pids"):
                            group["child_pids"] = row["child_pids"]
                        for child in row.get("child_pids", []):
                            groups.setdefault(child, {}).setdefault("bootstrap_pids", []).append(row["pid"])
                for row in rows:
                    if row["kind"] == "temp_patch":
                        row["relation"] = "同 PID" if row["pid"] in groups or row["pid"] in patch_pids else "未与此安装关联"
                for pid, group in groups.items():
                    group["missing"] = [name for name in ("startup", "runtime") if name not in group]
                tell("正在整理安装、组件和系统诊断摘要。")
                try:
                    from diagnostics_context import collect_context
                    context = collect_context(game_dir=game, package_dir=root)
                except (ImportError, OSError, ValueError) as exc:
                    notes.append("部分元数据无法收集（" + _error(exc) + "）")
                    context = {"status": "unavailable", "error": _error(exc)}
                archive.writestr("context.json", json.dumps(context, ensure_ascii=False, indent=2))
                index = dict(collected_utc=now.isoformat(timespec="seconds"), mode="compact" if compact else "full",
                             game_source=location, files=rows, sessions=groups, notes=notes)
                archive.writestr("index.json", json.dumps(index, ensure_ascii=False, indent=2))
                summary = ["BF1BOT 本机诊断日志", "", "采集时间（UTC）  " + index["collected_utc"],
                           "游戏目录来源  " + location, "模式  " + ("精简（每文件最多读取 512 KiB 首尾）" if compact else "完整"),
                           "请对照实际故障发生时间。启动未生成新日志时，最近修改的文件可能属于以前的对局。",
                           "context.json 记录补丁包、安装标记和组件信息。index.json 逐文件列出原始大小、修改时间、完整性、缺失及父子 PID。",
                           "系统临时目录的补丁日志仅按 PID 交叉核对，未关联的记录可能来自其他安装。",
                           "全文使用 UTF-8，按行脱敏。使用 --full 可导出精简模式跳过的中段。",
                           "历史副本位于 game/history/。若某次启动未产生新日志，索引无法确认它的 PID。",
                           "机器人快照仅保留计数、已知状态及槽位等观测字段。同一快照中的内存地址转换为匿名引用。",
                           "正文内的零字节会移除后再脱敏。索引区分纯 NUL 填充、无法解析的 JSONL 和读取期间发生变化的源文件。",
                           "", *notes, "", "进程记录（按日志中的 PID 和明确的 bootstrap.child_pid 对照）"]
                for pid, group in groups.items():
                    children = ", ".join(map(str, group.get("child_pids", []))) or "—"
                    parents = ", ".join(map(str, group.get("bootstrap_pids", []))) or "—"
                    missing = ", ".join(group["missing"]) or "无"
                    summary.append(f"PID {pid}  最近写入 {group.get('last_modified_utc', '未知')}  父 PID {parents}  子 PID {children}  缺少 {missing}")
                summary.extend(("", "文件（按最后写入时间排列）"))
                for r in rows:
                    summary.append(f"{r['modified_utc']}  {r['path']}  {r['source_bytes']} bytes  {r['status']}"
                                   + (f"，替换 {r['omitted_lines']} 条记录，详见 index.json" if r.get("omitted_lines") else ""))
                archive.writestr("INDEX.txt", "\n".join(summary) + "\n")
            owned.flush()
        except BaseException:
            try:
                owned.close()
            finally:
                destination.unlink(missing_ok=True)
            raise
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description="收集本机 BF1BOT 脱敏诊断日志，生成可手工提供给开发者的 ZIP。")
    parser.add_argument("--game-dir", type=Path, help="指定游戏安装目录")
    parser.add_argument("--output-dir", type=Path, help="保存 ZIP 的目录（默认补丁包根目录，不可写时用系统临时目录）")
    parser.add_argument("--detect-game", action="store_true", help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compact", action="store_true", help="大文件只取首尾，每文件最多读取 512 KiB")
    mode.add_argument("--full", action="store_true", help="完整收集白名单文本日志（默认）")
    args = parser.parse_args(argv)
    game, source = game_location(ROOT, args.game_dir)
    if args.detect_game:
        print(str(game) if game else "")
        return 0
    temp_dir = Path(tempfile.gettempdir())
    output = args.output_dir or (temp_dir if SOURCE_LAYOUT else ROOT)
    print("正在整理本机日志，大文件将显示读取进度。", flush=True)
    try:
        options = dict(compact=args.compact, location=source, tell=lambda msg: print(msg, flush=True))
        try:
            result = collect(ROOT, game, output.resolve(), **options)
        except DestinationUnavailable:
            if args.output_dir is not None or output == temp_dir:
                raise
            print("补丁包目录无法创建诊断包，改存到系统临时目录。", flush=True)
            result = collect(ROOT, game, temp_dir, **options)
    except (OSError, ValueError) as exc:
        print("诊断包生成失败。", exc, file=sys.stderr)
        return 1
    print(f"\n诊断包已保存到 {result}\n请手工将此 ZIP 和故障发生时间提供给开发者。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
