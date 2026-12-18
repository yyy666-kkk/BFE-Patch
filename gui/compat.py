"""BFE-Patch: isolated, opt-in compatibility controller for a verified Steam installation.

Does not install MSK, patch binaries, edit account data, or change client state.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import re

from gui import engine
from gui import logging_sys as diagnostics

TEXTS = (engine.PATCH_FILE, engine.SPOT_FILE, engine.TWEAK_FILE)
GAME_BUILD = "27067632"
NAVIGATION_SIZE = 623726547
NAVIGATION_HASH = "e90889ed4cb59f24456bfaf44ad23acef7b86581940a772ecd27278ba644d417"
GAME_IMAGE = "5fa39cf7c3191af8a8858c364714441ed5b2b3d3590b72b179c82019c06e67be"
MSK = {
    "BF1OFFLINE.exe": "60d78c35b790751205597f717c1a42d6358ee564a859e28ee920f253e63b4383",
    "2042LSX.dll": "08d08e7604d956daf9a33715120a3c3a86460c8ad8736aec63824e3f5c805d7b",
    "dbdata.dll": "80366388cacaa3ae59bcfae36ea47bed8e74dd0c814fb016136d7ceab5bd7fac",
}
MSK_IMAGE = "4516018d57128b9f563f332dd0148bafb064581558170db6907c097c8c10285e"
PATCH_IMAGE = "ed4123b7558d142145dbcc270542092101de53ede180b97a1043061709b53210"
# Explicitly allow only the tested local candidate and upstream release.
BFE_IMAGE = "df87626e29eebc5c4380c7076e3ec9facea4a8766bd830145d8a0b1ea386933c"
STAMP = "local-text-snapshot.json"


def file_id(path):
    if not engine._safe_entry(path):
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def layout(game, *, deep=False):
    """The Steam build label is descriptive. Match the exact executable bytes."""
    if file_id(game / "bf1.exe") != GAME_IMAGE:
        raise engine.ConfigError("游戏主程序与已核验的 Steam 构建不匹配，停止启动和写入。")
    proxy = file_id(game / engine.PROXY_FILE)
    upstream = file_id(game / "bf1bot.dll")
    marker = any(engine._safe_entry(game / k) for k in (*TEXTS, "bf1bot_patch_version.txt"))
    if not (proxy or upstream or marker or any(engine._safe_entry(game / k) for k in MSK)):
        return "steam"
    for name, expected in MSK.items():
        if file_id(game / name) != expected:
            raise engine.ConfigError(f"MSK 文件缺失或版本不同，已停止操作。请核对 {name}。")
    navigation = game / "navigation.bf1pack"
    if (not engine._safe_entry(navigation) or navigation.stat().st_size != NAVIGATION_SIZE
            or (deep and file_id(navigation) != NAVIGATION_HASH)):
        raise engine.ConfigError("MSK 导航数据缺失或与参考包不一致。")
    if proxy == MSK_IMAGE and upstream is None and not marker:
        return "msk"
    if (proxy in (PATCH_IMAGE, BFE_IMAGE) and upstream == MSK_IMAGE and
            all(engine._safe_entry(game / k) for k in TEXTS) and
            engine._installed_semver(game) in (None, engine.RELEASE_VERSION.lstrip("v"))):
        return "patch"
    raise engine.ConfigError("发现混装、缺少文件或版本不符。保留现有文件并停止操作。")


def require_patch(game):
    if layout(game) != "patch":
        raise engine.ConfigError("只有完整匹配的 AI Patch 安装才能部署和回滚。当前目录保持不变。")


def read_text_config(game):
    for name in (*TEXTS, engine.NAME_FILE):
        engine._safe_entry(game / name)
    config, count = engine._parse_config_from_files(game / TEXTS[0], game / TEXTS[1])
    if not count:
        raise engine.ConfigError("当前补丁表为空，停止部署。")
    return config


def _fingerprint(blobs):
    return {key: hashlib.sha256(data).hexdigest() for key, data in blobs.items()}


def _changes(a, b, path=""):
    if a == b:
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            yield from _changes(a.get(k), b.get(k), f"{path}.{k}" if path else k)
    elif type(a) in (int, float, bool) and type(b) in (int, float, bool):
        yield f"{path}  {a} → {b}"
    else:
        yield path


def plan(game, config):
    require_patch(game)
    before = engine._snapshot(game, TEXTS)
    previous = engine._checked_preview(read_text_config(game))
    preview = engine._checked_preview(config)
    if not preview["row_count"]:
        raise engine.ConfigError("不允许部署空补丁表。")
    desired = {}
    for name in TEXTS:
        if previous["files"][name] == preview["files"][name]:
            continue
        data = (engine._ini_update_bytes(before[name], preview["config"], engine.update_tweaks)
                if name == engine.TWEAK_FILE else preview["files"][name].encode("utf-8"))
        if data != before[name]:
            desired[name] = data
    ignored = {"mod_config", "bot_names", "map_list", "operations"}
    changes = [item for key in sorted(set(previous["config"]) - ignored)
               for item in _changes(previous["config"][key], preview["config"][key], key)]
    stamp = [os.path.normcase(str(game)), _fingerprint(before), _fingerprint(desired)]
    token = hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest()
    return dict(token=token, changed=list(desired), keys=changes, previous_rows=previous["row_count"],
                row_count=preview["row_count"]), before, desired


def _commit(game, before, desired):
    if not desired:
        return None, []
    with diagnostics.Operation("game_deploy", "backup", game_dir="<GAME_DIR>") as op:
        saved = engine._create_backup(game, before, desired)
        directory = game / engine.BACKUP_ROOT / saved
        if engine._snapshot(directory, TEXTS) != before:
            raise engine.ConfigError("备份回读不一致，停止部署。")
        engine._atomic_write(directory / STAMP, json.dumps(_fingerprint(before)).encode())
        if engine._snapshot(game, TEXTS) != before:
            raise engine.ConfigError("文件在备份期间已改变，请重新加载。")
        op.stage = "commit"
        return saved, engine._commit(game, desired, before, op, verify=True)


def deploy(game, config, token):
    with engine.WRITE_LOCK:
        summary, before, desired = plan(game, config)
        if not token or token != summary["token"]:
            raise engine.ConfigError("预览已过期，文件或参数已改变。")
        saved, changed = _commit(game, before, desired)
        return dict(game_dir=str(game), backup_id=saved, written=changed, row_count=summary["row_count"])


def rollback(game, backup_id):
    with engine.WRITE_LOCK:
        require_patch(game)
        root = game / engine.BACKUP_ROOT
        if not isinstance(backup_id, str) or not engine.BACKUP_ID.fullmatch(backup_id) or not engine._safe_entry(root, directory=True):
            raise engine.ConfigError("无效备份。")
        folder = root / backup_id
        meta = engine._backup_contents(folder)
        if (set(meta["files"]) != set(TEXTS) or meta["absent"] or meta["config_bak"]
                or not engine._safe_entry(folder / STAMP)):
            raise engine.ConfigError("只允许恢复此版本生成的文本备份。")
        restore = engine._snapshot(folder, TEXTS)
        if _fingerprint(restore) != engine.read_json(folder / STAMP):
            raise engine.ConfigError("备份校验失败。")
        engine._checked_preview(read_text_config(folder))
        before = engine._snapshot(game, TEXTS)
        undo, changed = _commit(game, before, {k: v for k, v in restore.items() if before[k] != v})
        return dict(game_dir=str(game), backup_id=backup_id, undo=undo, restored=changed, removed=[])


def inspect(game):
    info = engine.inspect_game_dir(game)
    info["backups"] = [b for b in info["backups"]
                       if engine._safe_entry(game / engine.BACKUP_ROOT / b["id"] / STAMP)]
    try:
        info["installation"] = layout(game)
        if info["installation"] == "patch":
            info["native_name"] = "BFE-Patch" if file_id(game / engine.PROXY_FILE) == BFE_IMAGE else "BF1BOT"
    except engine.ConfigError as exc:
        info.update(installation="unknown", layout_error=str(exc))
    return info


def launch(game, profile_key):
    mode = layout(game)
    if mode == "steam":
        raise engine.ConfigError("当前仅有正版文件。兼容控制台不会启动正版入口。")
    engine.check_launch_proxy_layout(game)
    if mode == "msk":
        # The only source of extra arguments is a verified installed patch.
        profile, args = None, ""
    else:
        profile, args = engine.launch_selection(game, profile_key)
    exe = str(game / "BF1OFFLINE.exe")
    folder = game / "reports"
    offsets = _log_offsets(folder)
    command = subprocess.list2cmdline([exe]) + (" " + args if args else "")
    process = subprocess.Popen(command, executable=exe, cwd=str(game), shell=False, close_fds=True,
                               creationflags=subprocess.CREATE_NEW_CONSOLE)
    receipt = _receipt(folder, offsets, process, profile)
    receipt.update(installation=mode)
    return receipt


def _log_offsets(folder):
    try:
        if not engine._safe_entry(folder, directory=True):
            return {}
        return {p.name.lower(): p.stat().st_size for p in folder.iterdir()
                if re.fullmatch(r"(startup|runtime)_\d+\.log", p.name, re.I) and engine._safe_entry(p)}
    except (ValueError, OSError):
        return None


def _log_delta(folder, offsets, name):
    if offsets is None:
        return b""
    path = folder / name
    try:
        if not engine._safe_entry(folder, directory=True) or not engine._safe_entry(path):
            return b""
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            offset = offsets.get(name, 0)
            stream.seek(offset if offset <= size else 0)
            return stream.read(512 * 1024)
    except (ValueError, OSError):
        return b""


def _receipt(folder, offsets, process, profile, seconds=20):
    import time
    deadline = time.monotonic() + seconds
    while True:
        text = _log_delta(folder, offsets, f"startup_{process.pid}.log")
        ids = re.findall(rb"(?m)^bootstrap\.child_pid=([1-9][0-9]{0,9})\r?$", text)
        child = int(ids[-1]) if ids else None
        progress = "已创建启动器，未见本次子进程记录"
        if child:
            progress = "已有游戏子进程记录"
            startup = _log_delta(folder, offsets, f"startup_{child}.log")
            runtime = _log_delta(folder, offsets, f"runtime_{child}.log")
            if b"native_hooks_ready" in startup:
                progress = "已完成启动初始化"
            elif b"native_hooks_begin" in startup:
                progress = "已开始初始化，尚未见完成记录"
            if b"frontend_install_verified ready=true" in runtime or b"sparta_level_loaded_ready" in runtime:
                progress = "日志已确认前端或关卡就绪"
                break
        if time.monotonic() >= deadline:
            progress += "（观察期内未确认前端就绪）"
            break
        time.sleep(0.4)
    return dict(pid=process.pid, child=child, profile=profile, exit_code=process.poll(), progress=progress)
