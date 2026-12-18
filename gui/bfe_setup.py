"""BFE-Patch local installer. All mutations require the shared game lock."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sys
import uuid

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gui import compat as c, engine as e, server

PROXY = e.PROXY_FILE
ORIGINAL = "bf1bot.dll"
TEXTS = c.TEXTS
PAYLOAD = {
    PROXY: c.BFE_IMAGE,
    e.PATCH_FILE: "72a68c94defb97eee8bf4a835ab4451c2509218e1ee50fa2815aa02137f96fdb",
    e.SPOT_FILE: "1d348d829a552df4c17c3594cc4f7c386873900adefa71e833ca718f9dc03264",
    e.TWEAK_FILE: "1665c353e1da670ea5c3362f018fdd5714e2db4fb50483f80de345cd061edfc8",
}
SESSION = re.compile(r"\.bfe-patch-([0-9a-f]{32})")
HISTORY = e.BACKUP_ROOT
LOG = e.LOG_FILE
ORIGINAL_COPY = "MSK-original.dll.bak"
RESERVED = (ORIGINAL, *TEXTS, LOG, HISTORY, "bf1bot_patch_version.txt", e.VANILLA_DIR)
LOCAL_RECEIPT = "session.json"
SLOTS = {name + ".pending" for name in PAYLOAD} | {"restore.pending", LOCAL_RECEIPT}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_file(path):
    if not e._safe_entry(path):
        return False
    require(path.stat().st_nlink == 1, f"拒绝操作有额外硬链接的文件 {path.name}")
    return True


def absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False


def write_new(path, data):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def duplicate(source, target, expected):
    require(absent(target), f"目标文件已存在 {target.name}")
    with source.open("rb") as inp, target.open("xb") as out:
        shutil.copyfileobj(inp, out, 1024 * 1024)
        out.flush()
        os.fsync(out.fileno())
    require(c.file_id(target) == expected, f"复制校验失败 {target.name}")
    shutil.copystat(source, target, follow_symlinks=False)


def ensure_dir(path):
    if absent(path):
        path.mkdir()
    require(e._safe_entry(path, directory=True), f"不可用的目录 {path}")


def working_dir(game):
    found = [x for x in game.iterdir() if x.name.casefold().startswith(".bfe-patch-")]
    if not found:
        return None
    require(len(found) == 1 and SESSION.fullmatch(found[0].name)
            and e._safe_entry(found[0], directory=True), "安装记录冲突，停止操作。")
    return found[0]


def verify_payload(payload, build_hash=None):
    require(e._safe_entry(payload, directory=True), "缺少本地 BFE-Patch 文件。")
    for name, expected in PAYLOAD.items():
        if name == PROXY and build_hash:
            expected = build_hash
        require(c.file_id(payload / name) == expected, f"安装源文件缺失或校验失败 {name}")
    require(e._checked_preview(c.read_text_config(payload))["row_count"] == 116, "默认补丁表异常。")


def target_path(game, home):
    game = Path(game).absolute()
    require(e._safe_entry(game, directory=True), "未找到游戏目录。")
    require(game.resolve() == game, "请使用真实游戏目录，不能通过链接访问。")
    home = Path(home).resolve()
    require(not home.is_relative_to(game) and not game.is_relative_to(home),
            "请将独立版存放在游戏目录外。")
    return game


def clean_msk(game):
    for name in RESERVED:
        require(absent(game / name), f"发现已有文件或旧版残留 {name}，未覆盖。")
    require(c.layout(game, deep=True) == "msk", "需要已验证的纯 MSK 环境。")
    require(check_file(game / PROXY), "缺少 MSK 原件。")


def preflight(game, home):
    require(not working_dir(game), "已有安装记录，请先执行卸载还原。")
    verify_payload(home / "payload")
    clean_msk(game)
    require(shutil.disk_usage(home).free > 16 * 1024**2 and
            shutil.disk_usage(game).free > 16 * 1024**2, "安装或备份空间不足。")


def backup(game, home, token):
    vault = home / "Backups"
    ensure_dir(vault)
    folder = vault / token
    folder.mkdir()
    duplicate(game / PROXY, folder / ORIGINAL_COPY, c.MSK_IMAGE)
    receipt = dict(product="BFE-Patch", schema=1, game=str(game), session=token,
                   installed_at=datetime.now().isoformat(timespec="seconds"),
                   original_sha256=c.MSK_IMAGE, files=PAYLOAD)
    write_new(folder / "receipt.json", json.dumps(receipt, ensure_ascii=False, indent=2).encode())
    return folder


def receipt(game, home, stage, *, recovery=False):
    token = SESSION.fullmatch(stage.name)[1]
    vault = home / "Backups"
    folder = vault / token
    # A fresh copy of this installer can restore the original even when the
    # old tool directory is gone. Neither receipt supplies paths for deletion.
    have_external = (e._safe_entry(vault, directory=True) and e._safe_entry(folder, directory=True)
                     and check_file(folder / "receipt.json"))
    if have_external:
        meta = e.read_json(folder / "receipt.json")
    else:
        require(recovery and check_file(stage / LOCAL_RECEIPT), "找不到备份记录，请使用一键卸载或找回原 Backups。")
        meta = e.read_json(stage / LOCAL_RECEIPT)
    require(isinstance(meta, dict) and meta.get("product") == "BFE-Patch" and meta.get("schema") == 1
            and meta.get("session") == token and meta.get("game") == str(game)
            and meta.get("original_sha256") == c.MSK_IMAGE and meta.get("files") == PAYLOAD,
            "安装记录与此游戏或本地构建不匹配。")
    if not have_external:
        require(c.file_id(game / ORIGINAL) == c.MSK_IMAGE or c.file_id(game / PROXY) == c.MSK_IMAGE,
                "缺少外部备份和有效的 MSK 原件，未覆盖。")
        ensure_dir(vault)
        ensure_dir(folder)
        write_new(folder / "receipt.json", (stage / LOCAL_RECEIPT).read_bytes())
    return folder


def status(game, home):
    stage = working_dir(game)
    if stage:
        folder = receipt(game, home, stage)
        require(c.file_id(folder / ORIGINAL_COPY) == c.MSK_IMAGE,
                "外部备份未通过校验。请勿再次安装，可尝试一键还原现场原件。")
        require({path.name for path in stage.iterdir()} == {LOCAL_RECEIPT}
                and check_file(stage / LOCAL_RECEIPT)
                and c.file_id(stage / LOCAL_RECEIPT) == c.file_id(folder / "receipt.json")
                and c.layout(game, deep=True) == "patch"
                and c.file_id(game / PROXY) == c.BFE_IMAGE,
                "发现中断或改变的安装，请使用一键卸载还原。")
        count = e._checked_preview(c.read_text_config(game))["row_count"]
        return f"已安装 BFE-Patch，当前 {count} 条。MSK 原件和备份均已校验。\n备份目录 {folder}"
    preflight(game, home)
    return "当前是纯 MSK。主程序、MSK、导航数据和 116 项安装源均已校验，可以安装。"


def history_files(game):
    # Only the compatibility GUI creates these text snapshots. Never follow
    # links or remove directories recursively, even for interrupted sessions.
    root = game / HISTORY
    if not e._safe_entry(root, directory=True):
        return
    for folder in sorted(root.iterdir()):
        require(e.BACKUP_ID.fullmatch(folder.name) and e._safe_entry(folder, directory=True),
                f"发现不属于 BFE 的备份目录 {folder.name}，已保留。")
        for path in sorted(folder.iterdir()):
            require(path.name in (*TEXTS, "manifest.json", c.STAMP) and check_file(path),
                    f"备份目录中有未知文件 {path.name}，已保留。")
            yield path


def archive_changes(game, folder):
    # Preserve user edits and logs before removing only installer-owned files.
    stage = working_dir(game)
    files = []
    for name in (*TEXTS, LOG):
        path = game / name
        if check_file(path):
            require(absent(stage / (name + ".pending")), f"发生文件冲突，保留未发布的外部文件 {name}")
            files.append(path)
    files.extend(history_files(game))
    archive = folder / ("saved-" + uuid.uuid4().hex)
    snapshots = {}
    if files:
        archive.mkdir()
        for path in files:
            dst = archive / path.relative_to(game)
            dst.parent.mkdir(parents=True, exist_ok=True)
            digest = c.file_id(path)
            duplicate(path, dst, digest)
            snapshots[path] = digest
    return snapshots


def restore_original(game, folder, stage):
    main, original = game / PROXY, game / ORIGINAL
    current, prior = c.file_id(main), c.file_id(original)
    require(current in (None, c.MSK_IMAGE, c.BFE_IMAGE), "检测到其他 dinput8.dll，未覆盖。")
    require(prior in (None, c.MSK_IMAGE), "检测到其他 bf1bot.dll，未覆盖。")
    if current == c.MSK_IMAGE and prior and main.samefile(original):
        require(main.stat().st_nlink == 2, "MSK 文件硬链接数量异常。")
        original.unlink()
        return
    for path in (main, original):
        check_file(path)
    if current != c.MSK_IMAGE:
        if prior == c.MSK_IMAGE:
            # Restore the exact original NTFS file, including its streams.
            os.replace(original, main)
        else:
            src = folder / ORIGINAL_COPY
            require(c.file_id(src) == c.MSK_IMAGE, "原件不可用且外部备份校验失败，未覆盖。")
            temp = stage / "restore.pending"
            if check_file(temp):
                temp.unlink()
            duplicate(src, temp, c.MSK_IMAGE)
            os.replace(temp, main)
    elif prior == c.MSK_IMAGE:
        original.unlink()
    require(c.file_id(main) == c.MSK_IMAGE, "MSK 原件恢复后校验未通过。")


def uninstall(game, home):
    stage = working_dir(game)
    if stage is None:
        clean_msk(game)
        return "已经是纯 MSK，无需卸载。"
    folder = receipt(game, home, stage, recovery=True)
    for path in stage.iterdir():
        require(path.name in SLOTS and check_file(path), "暂存区包含未知文件，未清理。")
    # Recovery also works after an interrupted swap or a missing BFE DLL.
    # An unrelated Steam update must not prevent restoring the MSK file.
    restore_original(game, folder, stage)
    archived = archive_changes(game, folder)
    for path, expected in archived.items():
        require(check_file(path) and c.file_id(path) == expected, f"{path.name} 已变化，请重试卸载。")
        path.unlink()
    history = game / HISTORY
    if e._safe_entry(history, directory=True):
        for sub in history.iterdir():
            require(e.BACKUP_ID.fullmatch(sub.name) and e._safe_entry(sub, directory=True), "备份目录已改变。")
            sub.rmdir()
        history.rmdir()
    for path in sorted(stage.iterdir(), key=lambda p: p.name == LOCAL_RECEIPT):
        require(path.name in SLOTS and check_file(path), "暂存文件发生改变。")
        path.unlink()
    require(c.file_id(game / PROXY) == c.MSK_IMAGE and
            all(absent(game / k) for k in (ORIGINAL, *TEXTS, LOG, HISTORY)), "恢复尚未完成，请重试卸载。")
    stage.rmdir()
    try:
        clean_msk(game)
    except (ValueError, OSError) as exc:
        return f"已恢复原 DLL 并移除 BFE 文件，但其他 MSK 或游戏文件校验异常。{exc}"
    return f"已还原纯 MSK，SHA-256 校验通过。补丁配置与日志已归档。\n备份目录 {folder}"


def install(game, home):
    if working_dir(game):
        return status(game, home)
    preflight(game, home)
    token = uuid.uuid4().hex
    folder = backup(game, home, token)
    stage = game / (".bfe-patch-" + token)
    stage.mkdir()
    try:
        receipt(game, home, stage)
        duplicate(folder / "receipt.json", stage / LOCAL_RECEIPT, c.file_id(folder / "receipt.json"))
        for name, expected in PAYLOAD.items():
            duplicate(home / "payload" / name, stage / (name + ".pending"), expected)
        require(c.file_id(game / PROXY) == c.MSK_IMAGE, "MSK 原件发生变化。")
        # Temporary local link preserves the original, including NTFS metadata.
        # Replacing the entry point last leaves the original reachable at all times.
        os.link(game / PROXY, game / ORIGINAL)
        for name in TEXTS:
            require(absent(game / name), "安装期间目标文件发生变化。")
            os.rename(stage / (name + ".pending"), game / name)
        require((game / PROXY).samefile(game / ORIGINAL) and
                c.file_id(game / ORIGINAL) == c.MSK_IMAGE, "原件与备份不符。")
        os.replace(stage / (PROXY + ".pending"), game / PROXY)
        for name, expected in PAYLOAD.items():
            require(c.file_id(game / name) == expected, f"安装后回读失败 {name}")
        return status(game, home)
    except (Exception, KeyboardInterrupt) as exc:
        try:
            uninstall(game, home)
        except (ValueError, OSError) as undo:
            raise ValueError(f"安装中断，自动还原未完成。请关闭游戏后重试卸载。\n{folder}\n{undo}") from exc
        raise ValueError(f"安装未完成，已撤销本次改动。{exc}") from exc


def run(action, game, home):
    game = target_path(game, home)
    if action == "status":
        return status(game, home)
    require(os.name == "nt", "仅支持 Windows。")
    with server._game_launch_guard(game, writing=True):
        if action == "install":
            return install(game, home)
        if action == "uninstall":
            return uninstall(game, home)
        raise ValueError("未知操作。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status", "install", "uninstall", "launch", "console"))
    args = parser.parse_args()
    home = Path(__file__).resolve().parents[1]
    try:
        path = (home / "game-path.txt").read_text("utf-8-sig").strip().strip('"')
        require(path, "请先用记事本打开独立版的 game-path.txt，填入含 bf1.exe 的游戏目录并保存。")
        require(Path(path).is_absolute(), "请在 game-path.txt 写入游戏目录绝对路径。")
        print("BFE-Patch  |  " + path, flush=True)
        if args.action in ("launch", "console"):
            game = target_path(path, home)
            require(working_dir(game), "请先用本独立版安装 BFE-Patch。纯 MSK 请使用原入口。")
            print(run("status", game, home), flush=True)
            options = ["--launch-game"] if args.action == "launch" else ["--port", "18795", "--app"]
            return server.main(["--local-compat", "--game-dir", str(game), *options])
        print(run(args.action, Path(path), home))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"操作未完成。{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
