"""Version formats of the two BF1 elite resource exports and their applied Frosty profiles."""

import hashlib
import mmap
import re
import struct

from gui.release_version import parse_version


# Frosty 1.0.6.3 persists the category in Patch/mods.json and includes it in
# ModInfo.Equals when reusing ModData. Both exporters set this exact category.
RELEASE_CATEGORY = "BF1BOT Elite Resources"
LEGACY_AI_MINIMUM = (1, 1, 0)
LEGACY_PLAYER_MINIMUM = (1, 2, 0)
_LEGACY_VERSION = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}")


def elite_resource_version(value, category, minimum):
    """Return the exact release string or the normalized legacy numeric tuple for pairing."""
    if category == RELEASE_CATEGORY:
        try:
            parse_version(value)
        except ValueError as exc:
            raise ValueError(f"invalid elite project release version {value!r}") from exc
        return value
    # The original exporters wrote Gameplay. Retain compatibility with legacy
    # manifests that omit the category or leave it empty.
    if category not in (None, "", "Gameplay"):
        raise ValueError(f"unknown elite mod category {category!r}")
    if not isinstance(value, str) or not _LEGACY_VERSION.fullmatch(value):
        raise ValueError(f"invalid elite mod version {value!r}")
    parts = tuple(map(int, value.split(".")))
    normalized = parts + (0,) * (4 - len(parts))
    if normalized < minimum:
        raise ValueError(f"elite mod version {value!r} is older than {'.'.join(map(str, minimum))}")
    return normalized


# BF1BOT-AI 3.6.14 reused the earlier Gameplay/1.0 mod metadata. Frosty compares
# that metadata when deciding whether it may reuse ModData. The private
# bf1bot/elitedeploy/sentry_onowner EBX in the public PostSpawn export identifies
# the new graph in the *applied* catalog, even when the original fbmod moved.
POSTSPAWN_GRAPH = bytes.fromhex("2807e7257648808e8111b81596929ecb0f3e6642"), 2632
POSTSPAWN_FIRST_RELEASE = parse_version("0.4.0-beta.1").precedence_key()


def has_legacy_postspawn_graph(patch):
    digest, size = POSTSPAWN_GRAPH
    for catalog in patch.rglob("cas.cat"):
        try:
            with catalog.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                # Frosty BF1 CatWriter preserves the 0x22C header, then writes
                # magic, resource/patch counts, and 36-byte resource records.
                header = 0 if data[:16] == b"NyanNyanNyanNyan" else 0x22C
                if data[header:header + 16] != b"NyanNyanNyanNyan" or len(data) < header + 24:
                    continue
                start = header + 24
                count = struct.unpack_from("<I", data, header + 16)[0]
                end = start + count * 36
                if end > len(data):
                    continue
                pos = data.rfind(digest, start, end)
                if pos < start or (pos - start) % 36:
                    continue
                offset, length, _, archive = struct.unpack_from("<4I", data, pos + 20)
                if length != size:
                    continue
                with (catalog.parent / f"cas_{archive & 255:02}.cas").open("rb") as cas:
                    cas.seek(offset)
                    if hashlib.sha1(cas.read(size)).digest() == digest:
                        return True
        except (OSError, ValueError):
            continue
    return False
