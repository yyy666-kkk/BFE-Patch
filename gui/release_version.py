"""Project SemVer and local build identity, shared by the GUI and Windows builders."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess


UPSTREAM_COMPATIBILITY = "BF1BOT_3779779 Pre-Alpha v0.3"
# The original unnumbered configuration files use this layout.
CONFIG_SCHEMA_VERSION = 1
NUMBER = r"(?:0|[1-9][0-9]*)"
IDENTIFIERS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
SEMVER = re.compile(rf"({NUMBER})\.({NUMBER})\.({NUMBER})(?:-({IDENTIFIERS}))?(?:\+({IDENTIFIERS}))?")
FULL_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int
    prerelease: tuple
    metadata: tuple

    def precedence_key(self):
        """SemVer precedence excludes build metadata and orders numeric identifiers numerically."""
        identifiers = tuple((0, int(i)) if i.isdecimal() else (1, i) for i in self.prerelease)
        return self.major, self.minor, self.patch, not self.prerelease, identifiers


def parse_version(text):
    match = SEMVER.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError(f"Invalid SemVer 2.0.0 version: {text!r}")
    major, minor, patch, prerelease, metadata = match.groups()
    identifiers = tuple(prerelease.split(".")) if prerelease else ()
    if any(i.isdecimal() and len(i) > 1 and i.startswith("0") for i in identifiers):
        raise ValueError(f"Invalid leading zero in SemVer prerelease: {text!r}")
    return Version(int(major), int(minor), int(patch), identifiers, tuple(metadata.split(".")) if metadata else ())


def read_version(root):
    lines = (Path(root) / "VERSION").read_text(encoding="ascii").splitlines()
    if len(lines) != 1:
        raise ValueError("VERSION must contain a single unprefixed SemVer on one line")
    value = lines[0]
    return value, parse_version(value)


def release_fields(value):
    version = parse_version(value)
    if version.prerelease:
        stage = version.prerelease
        if len(stage) != 2 or stage[0] not in ("alpha", "beta", "rc") or not re.fullmatch(r"[1-9][0-9]*", stage[1]):
            raise ValueError("Project prereleases use alpha.N, beta.N or rc.N, starting at 1")
    if max(version.major, version.minor, version.patch) > 65534:
        raise ValueError("Windows .NET AssemblyVersion components must be between 0 and 65534")
    return dict(version=value, tag="v" + value, channel=version.prerelease[0] if version.prerelease else "stable",
                windows_version=f"{version.major}.{version.minor}.{version.patch}.0")


def _git(root, *args):
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", f"safe.directory={root.as_posix()}", "-C", str(root), *args],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode("utf-8", errors="replace").strip() if result.returncode == 0 else None


def _identity(raw, commit, dirty):
    revision = commit[:12] + ("-dirty" if dirty else "") if commit and dirty is not None else "unknown"
    return dict(release_fields(raw), git_commit=commit, dirty=dirty, revision=revision)


def manifest_build_info(raw, manifest):
    if not isinstance(manifest, dict) or manifest.get("version") != raw:
        raise ValueError("Package manifest version does not match VERSION")
    commit, dirty = manifest.get("git_commit"), manifest.get("dirty")
    if commit is not None and (not isinstance(commit, str) or not FULL_SHA.fullmatch(commit)):
        raise ValueError("Invalid Git commit in package manifest")
    if dirty is not None and not isinstance(dirty, bool):
        raise ValueError("Invalid dirty flag in package manifest")
    if not isinstance(manifest.get("development", False), bool):
        raise ValueError("Invalid development flag in package manifest")
    if not manifest.get("development") and (not commit or dirty is not False):
        raise ValueError("Release manifest requires a clean, identified source commit")
    result = _identity(raw, commit, dirty)
    for key in ("tag", "channel", "revision", "windows_version"):
        if key in manifest and manifest[key] != result[key]:
            raise ValueError(f"Package manifest {key} is inconsistent with its version or commit")
    return result


def build_info(root):
    root = Path(root).resolve()
    raw, _ = read_version(root)
    commit = dirty = None
    if (root / ".git").exists():
        value = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if value and FULL_SHA.fullmatch(value):
            commit = value
            status = _git(root, "status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=none")
            dirty = None if status is None else bool(status)
    elif (root / "manifest.json").is_file():
        return manifest_build_info(raw, json.loads((root / "manifest.json").read_text(encoding="utf-8-sig")))
    return _identity(raw, commit, dirty)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build-info",))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    try:
        print(json.dumps(build_info(args.root), ensure_ascii=True))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
