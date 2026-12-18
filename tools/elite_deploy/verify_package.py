"""Verify optional BF1 exports using Frosty Toolsuite v1.0.6.3's fbmod layout."""

import hashlib
import mmap
import struct
from pathlib import Path

from gui.elite_resources import LEGACY_PLAYER_MINIMUM, elite_resource_version


MOD_TITLES = {
    "BF1-Bot-Elite-Deploy.fbmod": b"BF1 Bot Elite Deployment",
    "BF1-Player-Elite-Menu.fbmod": b"BF1 Player Elite Menu",
}
VERDUN_FILENAME = "BF1-Verdun-Frontline.fbmod"
VERDUN_TITLE = b"BF1 Verdun Frontline Spawns"
VERDUN_EBX = b"Xpack1/Levels/MP_Verdun/Breakthrough0/Layer3_Breakthrough0_Sector3"
HEADER = struct.Struct("<8sIqiB")  # Magic, format version, manifest offset/count, profile length.
SPAN = struct.Struct("<qq")        # Payload offset relative to the end of the manifest, stored size.


class _Records:
    def __init__(self, data, end):
        self.data = data
        self.pos = HEADER.size
        self.end = end

    def skip(self, length):
        if length < 0 or length > self.end - self.pos:
            raise ValueError("truncated or invalid resource records")
        start = self.pos
        self.pos += length
        return start

    def take(self, length):
        start = self.skip(length)
        return self.data[start:self.pos]

    def integer(self):
        return struct.unpack_from("<i", self.data, self.skip(4))[0]

    def string(self):
        end = self.data.find(b"\0", self.pos, self.end)
        if end < 0:
            raise ValueError("unterminated fbmod string")
        start, self.pos = self.pos, end + 1
        return self.data[start:end]


def _resource_digests(records, format_version, data_count, *, sole_ebx=None):
    # FrostyPlugin/Mod/BaseModResource.Read and the type-specific record suffixes.
    count = records.integer()
    if count <= 0 or count > (records.end - records.pos) // 5:
        raise ValueError("invalid resource record count")
    ebx = {}
    for _ in range(count):
        kind = records.take(1)[0]  # Embedded, Ebx, Res, Chunk, Bundle.
        index = records.integer()
        if kind > 4 or index < -1 or index >= data_count:
            raise ValueError("invalid resource type or manifest index")
        if format_version >= 4 or index != -1:
            name = records.string()
        if sole_ebx is not None and kind != 0:
            if kind != 1 or index < 0 or ebx or name.lower() != sole_ebx.lower():
                raise ValueError(f"expected one modified EBX for {sole_ebx.decode('ascii')}")
        if index != -1:
            digest = records.take(20)
            original_size = struct.unpack("<q", records.take(8))[0]
            records.skip(5)  # Flags and handler ID.
            if format_version >= 3:
                records.string()  # User data.
            if kind == 1:
                if not name or original_size <= 0 or ebx.setdefault(index, digest) != digest:
                    raise ValueError("invalid modified EBX resource")
        if format_version <= 3 and index != -1:
            records.skip(4 * records.integer())  # Old modified bundle list.
        if format_version >= 4 or index != -1:
            records.skip(4 * records.integer())  # Added bundle list.
        if kind == 2:
            records.skip(12)  # RES type and resource ID.
            records.skip(records.integer())  # RES metadata.
        elif kind == 3:
            records.skip(24)  # Chunk range, logical range, hash and first mip.
        elif kind == 4:
            records.string()
            records.skip(4)  # Superbundle ID.
    if records.pos != records.end or not ebx:
        raise ValueError("expected complete resource records with modified EBX data")
    return ebx


def _read(data, expected_title, *, sole_ebx=None):
    magic, format_version, manifest, data_count, profile_length = HEADER.unpack_from(data)
    if magic != b"FROSTY\0\x01" or not 1 <= format_version <= 5:
        raise ValueError("unsupported Frosty mod format")
    payload = manifest + SPAN.size * data_count
    if manifest < HEADER.size or data_count <= 0 or payload >= len(data):
        raise ValueError("missing or truncated resource manifest and payload")

    records = _Records(data, manifest)
    if records.take(profile_length).lower() != b"bf1":
        raise ValueError("expected Battlefield 1 profile bf1")
    head = records.integer()
    title, _, category, version, _ = (records.string() for _ in range(5))
    if format_version >= 5:
        records.string()  # Mod page link.
    if title != expected_title:
        raise ValueError(f"expected mod title {expected_title!r}, found {title!r}")
    if sole_ebx is None:
        version = elite_resource_version(version.decode("ascii"), category.decode("utf-8", errors="replace"),
                                         LEGACY_PLAYER_MINIMUM)
    elif (category, version) != (b"Gameplay", b"1.0"):
        raise ValueError("expected the standalone Verdun exporter metadata Gameplay/1.0")
    ebx = _resource_digests(records, format_version, data_count, sole_ebx=sole_ebx)

    for index in range(data_count):
        offset, size = SPAN.unpack_from(data, manifest + index * SPAN.size)
        if offset < 0 or not 0 <= size <= 0x7fffffff or offset + size > len(data) - payload:
            raise ValueError("resource data span outside the file")
        if index in ebx:
            with memoryview(data)[payload + offset:payload + offset + size] as resource:
                if not size or hashlib.sha1(resource).digest() != ebx[index]:
                    raise ValueError("empty or corrupted EBX resource data")
    return head, version


def _verify_file(path: Path, title: bytes, *, sole_ebx=None):
    with path.open("rb") as source:
        try:
            if source.seek(0, 2) < HEADER.size:
                raise ValueError("truncated Frosty header")
            with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
                return _read(data, title, sole_ebx=sole_ebx)
        except ValueError as error:
            raise ValueError(f"{path.name}: {error}") from error


def verify_verdun(path: Path) -> None:
    if path.name != VERDUN_FILENAME:
        raise ValueError(f"Expected {VERDUN_FILENAME}")
    _verify_file(path, VERDUN_TITLE, sole_ebx=VERDUN_EBX)


def verify_pair(directory: Path, *, expected_release=None) -> None:
    """Require matching BF1 game heads and exporter versions before publishing either mod."""
    versions = [_verify_file(directory / name, title) for name, title in MOD_TITLES.items()]
    if versions[0][0] != versions[1][0]:
        raise ValueError("elite mods were exported from different BF1 game heads")
    if versions[0][1] != versions[1][1]:
        raise ValueError("elite mods have different exporter versions")
    if expected_release is not None and versions[0][1] != expected_release:
        raise ValueError(f"expected elite mods from project release {expected_release!r}")
