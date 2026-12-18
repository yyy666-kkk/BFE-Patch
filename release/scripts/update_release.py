"""Check and install published BF1BOT packages using the current package's embedded Python."""
import argparse
import configparser
from contextlib import nullcontext
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4
from urllib.error import URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if not (PACKAGE_ROOT / "VERSION").exists() and PACKAGE_ROOT.name == "release" and (PACKAGE_ROOT.parent / ".git").exists():
    PACKAGE_ROOT = PACKAGE_ROOT.parent
sys.path.insert(0, str(PACKAGE_ROOT / "gui"))
from release_version import manifest_build_info, parse_version, read_version, release_fields

REPO = "moom1zzziii-glitch/bf1_bot-Optimize"
API = "https://api.github.com/repos/" + REPO + "/releases"
RELEASES = "https://github.com/" + REPO + "/releases"
CHECKSUMS = "SHA256SUMS.txt"
ARCHIVE = re.compile(r"BF1BOT-AI-Patch-v(.+)-win-x64\.zip")
SHA256 = re.compile(r"[0-9a-fA-F]{64}")
LEGACY = re.compile(r"v?(?:3\.5(?:-r[1-9][0-9]*(?:-preview[1-9][0-9]*)?)?|3\.4|(?:3\.6|12\.4)\.(?:0|[1-9][0-9]*))")
CHANNELS = ("alpha", "beta", "rc", "stable")
INSTALLER = "scripts/install.ps1"
CORE_FILES = {"VERSION", "manifest.json", "一键安装.bat", "一键卸载还原.bat", "启动离线游戏.bat", "参数控制台.bat",
              INSTALLER, "scripts/uninstall.ps1", "files/dinput8.dll", "files/bf1bot_patches.txt",
              "files/bf1bot_spot.ini", "files/bf1bot_tweaks.ini", "gui/release_version.py", "gui/runtime/python.exe",
              "gui/server.py", "gui/engine.py", "gui/launch_gui.ps1", "gui/launch_gui.bat", "gui/static/index.html",
              "Frosty/Plugins/BF1ConquestScore.dll", "Frosty/Plugins/BF1EliteDeploy.dll", "Frosty/Tools/BF1ElitePrepare.exe"}
UPDATE_FILES = {"一键检查更新.bat", "一键更新-本地包.bat", "scripts/update_release.py", "scripts/check_update.ps1",
                "scripts/update_local.ps1", "scripts/update_mirrors.txt", "gui/data/class_equipment.json",
                "files/extensions/corridor_roof_guard.json", "files/extensions/vehicle_goal_hysteresis.json"}


def archive_name(version):
    return f"BF1BOT-AI-Patch-v{version}-win-x64.zip"


def archive_version(name):
    match = ARCHIVE.fullmatch(name)
    if not match:
        raise ValueError("请使用官方发行附件 BF1BOT-AI-Patch-v<版本>-win-x64.zip。")
    value = match[1]
    release_fields(value)
    return value


def installed_version(game):
    """Unmarked legacy numbers belonged to a different numbering scheme."""
    marker = game / "bf1bot_patch_version.txt"
    if not marker.exists():
        return None, False
    config = configparser.ConfigParser(interpolation=None)
    config.read_string("[patch]\n" + marker.read_text(encoding="utf-8-sig"))
    record = config["patch"]
    value = record.get("version", "")
    scheme = record.get("version_scheme")
    if scheme is None and LEGACY.fullmatch(value):
        return value, True
    if scheme != "semver" and not (scheme is None and value == "0.3.0-beta.1"):
        raise ValueError("无法识别游戏目录中的版本标记：" + str(marker))
    release_fields(value)
    return value, False


def install_guard(version, game):
    installed, legacy = installed_version(game)
    if legacy:
        print(f"[迁移] 历史版本 {installed} -> v{version}")
    elif installed:
        old_key, new_key = precedence(installed), precedence(version)
        if old_key > new_key or (old_key == new_key and installed != version):
            raise ValueError(f"已安装 v{installed}，拒绝降级或用同优先级的不同构建覆盖。")
        label = "重装" if version == installed else "升级"
        print(f"[{label}] v{installed} -> v{version}")


def precedence(version):
    return parse_version(version).precedence_key()


def allowed(version, channel):
    return CHANNELS.index(release_fields(version)["channel"]) >= CHANNELS.index(channel)


def saved_game(root):
    state = root / "gui/.gui_state.json"
    if state.is_file():
        try:
            value = json.loads(state.read_text(encoding="utf-8-sig")).get("game_dir")
            if isinstance(value, str) and Path(value).is_absolute() and (Path(value) / "BF1OFFLINE.exe").is_file():
                return Path(value)
        except (OSError, ValueError, AttributeError):
            pass
    for path in (root, root.parent):
        if (path / "BF1OFFLINE.exe").is_file():
            return path
    return None


def asset_url(tag, name):
    return RELEASES + "/download/" + quote(tag, safe="") + "/" + quote(name, safe="")


@dataclass(frozen=True)
class Release:
    version: str
    asset: dict


def published_release(record):
    if not isinstance(record, dict) or record.get("draft") is not False:
        return None
    tag = record.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        return None
    version = tag[1:]
    try:
        fields = release_fields(version)
    except ValueError:
        return None
    if record.get("prerelease") is not (fields["channel"] != "stable"):
        return None
    assets = record.get("assets")
    if not isinstance(assets, list):
        return None
    matches = []
    for name in (archive_name(version), CHECKSUMS):
        found = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
        if len(found) != 1 or unquote(str(found[0].get("browser_download_url"))) != unquote(asset_url(tag, name)):
            return None
        matches.append(found[0])
    return Release(version, matches[0])


def select_release(records, current, channel, tag=None):
    if tag:
        if not tag.startswith("v"):
            raise ValueError("请指定完整发行标签，例如 v0.4.0-beta.1。")
        release_fields(tag[1:])
    choices = []
    for record in records:
        release = published_release(record)
        if release and (tag is None or tag == "v" + release.version):
            if allowed(release.version, channel) and precedence(release.version) > precedence(current):
                choices.append(release)
    if tag and not choices:
        raise ValueError("指定标签没有符合当前渠道且高于当前版本的标准发行包。")
    return max(choices, key=lambda r: precedence(r.version), default=None)


def checksum_value(data, filename):
    rows = data.decode("utf-8-sig").splitlines()
    matches = []
    for row in rows:
        item = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", row)
        if item and item[2] == filename:
            matches.append(item[1].lower())
    if len(matches) != 1:
        raise ValueError(f"{CHECKSUMS} 必须恰好包含一项对应 {filename} 的 SHA-256。")
    return matches[0]


def open_url(url, *, official=False, timeout=25):
    request = Request(url, headers={"User-Agent": "BF1BOT-release-updater", "Cache-Control": "no-cache"})
    response = urlopen(request, timeout=timeout)
    final = urlsplit(response.geturl())
    if final.scheme != "https" or (official and not (
        final.hostname in ("api.github.com", "github.com") or
        (final.hostname or "").endswith(".githubusercontent.com")
    )):
        response.close()
        raise ValueError("发行地址重定向到了未知来源。")
    return response


def read_url(url, *, official=False, limit=8 << 20):
    with open_url(url, official=official) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("发行元数据超出大小限制。")
    return data


def mirrors(path, section):
    result = []
    if path.is_file():
        group = None
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                group = line[1:-1]
            elif group == section and line.startswith("https://") and line.count("{url}") == 1:
                result.append(line)
    return result


def read_releases(templates):
    for template in templates:
        official = template == "{url}"
        try:
            records = []
            page = 1
            while True:
                api_page = API + "?per_page=100" + (f"&page={page}" if page > 1 else "")
                url = template.replace("{url}", api_page)
                batch = json.loads(read_url(url, official=official))
                if not isinstance(batch, list):
                    raise ValueError("无效的发行列表。")
                records.extend(batch)
                if len(batch) < 100:
                    return records, official
                page += 1
                if page > 100:
                    raise ValueError("发行列表分页超出范围。")
        except (OSError, ValueError) as exc:
            print(f"读取发行列表失败（{urlsplit(url).hostname}）：{exc}", file=sys.stderr)
    raise OSError("无法获取发行列表。")


def official_digest(release, official_list):
    tag, name = "v" + release.version, archive_name(release.version)
    if not official_list:
        # A mirror may discover a tag, but can never supply its authoritative digest.
        try:
            raw = json.loads(read_url(API + "/tags/" + quote(tag, safe=""), official=True))
        except OSError:
            # The public release download endpoint can still work when the API is rate limited.
            return checksum_value(read_url(asset_url(tag, CHECKSUMS), official=True, limit=65536), name)
        release = published_release(raw)
        if not release or "v" + release.version != tag:
            raise ValueError("GitHub 官方标签与镜像返回的发行信息不符。")
    digest = release.asset.get("digest")
    if isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        return digest[7:].lower()
    return checksum_value(read_url(asset_url(tag, CHECKSUMS), official=True, limit=65536), name)


def unique_json(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("manifest.json 包含重复字段：" + key)
        value[key] = item
    return value


def stream_hash(source, output=None):
    sha = hashlib.sha256()
    for chunk in iter(lambda: source.read(1 << 20), b""):
        sha.update(chunk)
        if output is not None:
            output.write(chunk)
    return sha.hexdigest()


def unsafe_part(part):
    device = part.partition(".")[0].rstrip(" ").upper()
    return (not part or part.endswith((" ", ".")) or re.search(r'[\x00-\x1f<>:"|?*]', part) or
            re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", device))


def verify_archive(path, version, expected, destination=None):
    """Hash the open ZIP, its identity and every file before running the exact installer."""
    if path.name != archive_name(version) or not SHA256.fullmatch(expected):
        raise ValueError("发行包文件名、版本或 SHA-256 无效。")
    with path.open("rb") as source:
        if stream_hash(source) != expected.lower():
            raise ValueError("完整 ZIP 的 SHA-256 不匹配。")
        source.seek(0)
        with ZipFile(source) as archive:
            prefix = path.stem + "/"
            files, folded = {}, set()
            for entry in archive.infolist():
                name = entry.filename
                relative = name[len(prefix):]
                parts = relative.split("/")
                if (not name.startswith(prefix) or entry.orig_filename != name or "\\" in name or
                    any(unsafe_part(part) for part in parts) or
                    stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG) or
                    relative.casefold() in folded):
                    raise ValueError("ZIP 含无效、重复或不安全的 Windows 文件路径。")
                files[relative] = entry
                folded.add(relative.casefold())
            for name in folded:
                parts = name.split("/")
                if any("/".join(parts[:i]) in folded for i in range(1, len(parts))):
                    raise ValueError("ZIP 的文件与目录路径冲突。")
            missing = CORE_FILES - files.keys()
            if missing:
                raise ValueError("发行包缺少必要文件：" + ", ".join(sorted(missing)))
            metadata = ("VERSION", "manifest.json", "files/bf1bot_patches.txt",
                        *(name for name in files if name.startswith("files/extensions/") and name.endswith(".json")))
            if any(files[name].file_size > 500_000 for name in metadata):
                raise ValueError("发行包元数据超过允许大小。")
            if archive.read(files["VERSION"]).decode("ascii").splitlines() != [version]:
                raise ValueError("发行包 VERSION 与选定版本不一致。")
            manifest_data = archive.read(files["manifest.json"])
            manifest = json.loads(manifest_data, object_pairs_hook=unique_json)
            if (not isinstance(manifest, dict) or manifest.get("project") != "BF1BOT AI Patch" or
                manifest.get("development") is not False):
                raise ValueError("未知项目或开发构建，无法作为发行更新安装。")
            identity = manifest_build_info(version, manifest)
            if any(k not in manifest or manifest[k] != v for k, v in identity.items()):
                raise ValueError("manifest 缺少完整的发行身份。")
            rows = archive.read(files["files/bf1bot_patches.txt"]).decode("utf-8-sig").splitlines()
            count = sum(bool(re.match(r"^\s*0[xX][0-9A-Fa-f]+\s*\|", row)) for row in rows)
            if type(manifest.get("patch_count")) is not int or manifest["patch_count"] != count or count == 0:
                raise ValueError("manifest 基线条数与包内补丁表不一致。")
            # The first public SemVer beta predates the updater and extension manifest fields.
            if (version, manifest["git_commit"]) != ("0.3.0-beta.1", "7d7dc6a34add6e20dfb23a94dfceb437fcef4b1a"):
                missing = UPDATE_FILES - files.keys()
                if missing:
                    raise ValueError("发行包缺少更新器或默认资源：" + ", ".join(sorted(missing)))
                default_count = count
                for name, entry in files.items():
                    if name.startswith("files/extensions/") and name.endswith(".json"):
                        spec = json.loads(archive.read(entry))
                        if (not isinstance(spec, dict) or not isinstance(spec.get("patches"), list)
                            or type(spec.get("default", True)) is not bool):
                            raise ValueError("规则包格式无效：" + name)
                        if spec.get("default", True):
                            default_count += len(spec["patches"])
                if type(manifest.get("default_patch_count")) is not int or manifest["default_patch_count"] != default_count:
                    raise ValueError("manifest 默认条数与包内可选规则不一致。")
            hashes = manifest.get("files")
            if not isinstance(hashes, dict) or hashes.keys() != files.keys() - {"manifest.json"}:
                raise ValueError("manifest 必须列出每一项安装文件。")
            staging = tempfile.TemporaryDirectory(dir=destination.parent) if destination is not None else nullcontext()
            with staging as scratch:
                folder = Path(scratch) / path.stem if scratch is not None else None
                for name, expected_file in hashes.items():
                    output = nullcontext()
                    if folder is not None:
                        target = folder / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        output = target.open("xb")
                    with output as sink, archive.open(files[name]) as member:
                        actual = stream_hash(member, sink)
                    if not isinstance(expected_file, str) or expected_file.lower() != actual:
                        raise ValueError("安装文件 SHA-256 不匹配：" + name)
                if folder is not None:
                    (folder / "manifest.json").write_bytes(manifest_data)
                    destination.mkdir(exist_ok=True)
                    folder.rename(destination / path.stem)
    return manifest


def local_archive(path, folders, current, channel):
    if path:
        path = path.absolute()
        version = archive_version(path.name)
        if not allowed(version, channel) or precedence(version) <= precedence(current):
            raise ValueError(f"本地包 v{version} 不符合渠道或未高于当前版本 v{current}。")
        return path, version
    options = []
    for folder in folders:
        for item in sorted(folder.glob("BF1BOT-AI-Patch-v*-win-x64.zip")):
            try:
                _, version = local_archive(item, (), current, channel)
            except ValueError:
                continue
            options.append((item, version))
    if not options:
        raise ValueError("未找到符合渠道的新版本。请将官方 ZIP 和 SHA256SUMS.txt 放到同一目录，可把 ZIP 拖到本地更新 BAT。")
    return max(options, key=lambda pair: precedence(pair[1]))


def download(templates, path, version, digest, expected_size=None):
    url = asset_url("v" + version, path.name)
    print(f"下载并校验 {path.name}……")
    for template in templates:
        try:
            with open_url(template.replace("{url}", url), timeout=900) as response, path.open("wb") as output:
                actual = stream_hash(response, output)
                if type(expected_size) is int and output.tell() != expected_size:
                    raise ValueError("下载大小与发行附件不符。")
                if actual != digest:
                    raise ValueError("与 GitHub 官方 SHA-256 不符。")
            return
        except (OSError, ValueError) as exc:
            print(f"下载失败（{urlsplit(template.replace('{url}', url)).hostname}）：{exc}", file=sys.stderr)
            path.unlink(missing_ok=True)
    raise OSError("所有下载地址均失败。")


def migrate_gui_settings(old, new):
    """Carry only user-owned data into the newly verified GUI."""
    before, after = old / "gui", new / "gui"
    users = before / "presets/user"
    if users.is_dir() and users.resolve().is_relative_to(before.resolve()):
        for preset in users.glob("*.json"):
            if not preset.is_file() or preset.resolve().parent != users.resolve():
                continue
            target = after / "presets/user" / preset.name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copyfile(preset, target)
    previous, target = before / ".gui_state.json", after / ".gui_state.json"
    if previous.is_file() and not target.exists():
        try:
            state = json.loads(previous.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError):
            return
        if isinstance(state, dict):
            profile = {key: state[key] for key in ("launch_profile", "frontline") if key in state}
            if profile:
                target.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")


def stage_package(path, version, expected, parent):
    with tempfile.TemporaryDirectory(prefix=".bf1bot-staging-", dir=parent) as scratch:
        extract = Path(scratch) / "verified"
        verify_archive(path, version, expected, extract)
        package = extract / path.stem
        migrate_gui_settings(PACKAGE_ROOT, package)
        destination = parent / path.stem
        while True:
            if not os.path.lexists(destination):
                try:
                    return package.rename(destination)
                except FileExistsError:
                    pass
            destination = parent / f"{path.stem}-{uuid4().hex[:8]}"


def update(args, version, game):
    if game:
        installed, legacy = installed_version(game)
        if installed and not legacy and precedence(installed) > precedence(version):
            version = installed
    channel = release_fields(version)["channel"] if args.channel == "auto" else args.channel
    print(f"当前版本 v{version}，更新渠道 {channel}。")
    with tempfile.TemporaryDirectory(prefix="bf1bot-download-") as scratch:
        if args.command == "online":
            if args.force_mirror and args.no_mirror:
                raise ValueError("-ForceMirror 与 -NoMirror 不能同时使用。")
            mirror_file = Path(__file__).with_name("update_mirrors.txt")
            def sources(section):
                return ([] if args.force_mirror else ["{url}"]) + ([] if args.no_mirror else mirrors(mirror_file, section))
            records, official = read_releases(sources("api"))
            latest = select_release(records, version, channel, args.tag)
            if latest is None:
                print("当前渠道没有更高的标准发行版本。")
                return 0
            target = latest.version
            expected = official_digest(latest, official)
            print(f"发现新版本 v{target}。")
            if args.check_only:
                return 0
            path = Path(scratch) / archive_name(target)
            download(sources("download"), path, target, expected, latest.asset.get("size"))
        else:
            path, target = local_archive(args.zip, (PACKAGE_ROOT, args.desktop), version, channel)
            expected = checksum_value(path.with_name(CHECKSUMS).read_bytes(), path.name)
        if args.dry_run:
            verify_archive(path, target, expected)
            print(f"[试运行] v{target} 的完整 ZIP、manifest 与安装文件 SHA-256 校验通过。")
            if args.command == "online":
                saved = Path(tempfile.mkdtemp(prefix="bf1bot-verified-"))
                shutil.move(path, saved / path.name)
                (saved / CHECKSUMS).write_text(expected + "  " + path.name + "\n", encoding="ascii")
                print(f"已校验的 ZIP 与 SHA256SUMS.txt 位于 {saved}")
            return 0

        try:
            package = stage_package(path, target, expected, PACKAGE_ROOT.parent)
        except OSError as exc:
            if not isinstance(exc, PermissionError) and exc.errno != errno.EROFS:
                raise
            parent = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local")) / "BF1BOT-AI-Patch/packages"
            parent.mkdir(parents=True, exist_ok=True)
            package = stage_package(path, target, expected, parent)
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [str(ps), "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(package / INSTALLER)]
    if game:
        command.extend(("-GameDir", str(game)))
    if args.non_interactive:
        command.append("-NonInteractive")
    try:
        result = subprocess.run(command, cwd=package, check=False).returncode
    except OSError:
        print(f"未能运行新版安装程序，原补丁包目录保持可用：{PACKAGE_ROOT}", file=sys.stderr)
        raise
    if result:
        print(f"新版安装失败（退出码 {result}），原补丁包目录保持可用：{PACKAGE_ROOT}", file=sys.stderr)
    else:
        print(f"\n[更新成功] 请切换到新版补丁包目录：{package}")
        for entry in ("参数控制台.bat", "启动离线游戏.bat", "一键检查更新.bat"):
            print(f"  {package / entry}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    guard = commands.add_parser("install-check")
    guard.add_argument("--game-dir", type=Path, required=True)
    online = commands.add_parser("online")
    online.add_argument("--check-only", action="store_true")
    online.add_argument("--no-mirror", action="store_true")
    online.add_argument("--force-mirror", action="store_true")
    online.add_argument("--tag")
    local = commands.add_parser("local")
    local.add_argument("--zip", type=Path)
    local.add_argument("--desktop", type=Path, default=Path.home() / "Desktop", help=argparse.SUPPRESS)
    for command in (online, local):
        command.add_argument("--channel", choices=("auto", *CHANNELS), default="auto")
        command.add_argument("--game-dir", type=Path)
        command.add_argument("--dry-run", action="store_true")
        command.add_argument("--non-interactive", action="store_true")
    args = parser.parse_args()
    try:
        version, _ = read_version(PACKAGE_ROOT)
        release_fields(version)
        if args.command == "install-check":
            install_guard(version, args.game_dir)
            return 0
        game = args.game_dir.absolute() if args.game_dir else saved_game(PACKAGE_ROOT)
        return update(args, version, game)
    except (ValueError, OSError, BadZipFile, RuntimeError, configparser.Error) as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        if args.command == "online":
            print(f"可从官方发布页取得 ZIP 和对应的 SHA256SUMS.txt，再运行「一键更新-本地包.bat」。\n{RELEASES}",
                  file=sys.stderr)
            return 3 if isinstance(exc, (URLError, OSError)) else 1
        return 1


if __name__ == "__main__":
    sys.exit(main())
