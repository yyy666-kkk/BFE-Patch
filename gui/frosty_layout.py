"""Read the BF1 patch version stored in a Frosty layout.toc root object."""

import os


# FrostySdk v1.0.6.3 DbType values. Lists, objects, strings and byte arrays
# carry their byte length, so their contents can be skipped with a seek.
_SIZED = {1, 2, 7, 19}
_INT = 8
_FIXED = {6: 1, _INT: 4, 9: 8, 11: 4, 12: 8, 15: 16, 16: 20}


def _byte(stream, end):
    if stream.tell() >= end:
        raise ValueError("field extends beyond object")
    data = stream.read(1)
    if not data:
        raise ValueError("truncated layout")
    return data[0]


def _size(stream, end):
    size = 0
    for shift in range(0, 63, 7):
        digit = _byte(stream, end)
        size |= (digit & 0x7f) << shift
        if digit < 0x80:
            return size
    raise ValueError("invalid layout field length")


def _name(stream, end):
    name = bytearray()
    for _ in range(256):
        char = _byte(stream, end)
        if char == 0:
            return name.lower()
        name.append(char)
    raise ValueError("unrecognized layout field name")


def patch_head(path):
    """Return the signed Int32 root 'head', or None if it cannot be established."""
    try:
        with open(path, "rb") as stream:
            file_end = stream.seek(0, os.SEEK_END)
            stream.seek(0)
            # BF1's NullDeobfuscator accepts both header magics and raw objects.
            header = stream.read(4)
            stream.seek(0x22c if header in (b"\x00\xd1\xce\x01", b"\x00\xd1\xce\x03") else 0)
            root = _byte(stream, file_end)
            if root & 0x7f != 2:
                return None
            if not root & 0x80:
                _name(stream, file_end)
            size = _size(stream, file_end)
            end = stream.tell() + size
            if end > file_end:
                return None

            head = None
            # A layout has only a handful of root properties. Keep malformed
            # or unfamiliar files from causing a long scan at game launch.
            for _ in range(4096):
                tag = _byte(stream, end)
                if tag == 0:
                    return head if stream.tell() == end else None
                field = b"" if tag & 0x80 else _name(stream, end)
                kind = tag & 0x7f
                length = _size(stream, end) if kind in _SIZED else _FIXED.get(kind)
                if length is None or length > end - stream.tell():
                    return None
                if field == b"head":
                    if kind != _INT or head is not None:
                        return None
                    data = stream.read(4)
                    if len(data) != 4:
                        return None
                    head = int.from_bytes(data, "little", signed=True)
                else:
                    stream.seek(length, os.SEEK_CUR)
    except (OSError, ValueError):
        return None
    return None
