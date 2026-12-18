import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gui.frosty_layout import patch_head


# Captured from FrostySdk v1.0.6.3 DbWriter.Write with the bf1 profile.
# The list contains a nested head=47, the string spells "head", and the blob
# contains an encoded head=44. Only the final root property is the version.
SDK_HEADER = bytes.fromhex("00 d1 ce 01") + bytes(0x228)
SDK_OBJECT = bytes.fromhex(
    "82 45"
    " 01 73 75 70 65 72 42 75 6e 64 6c 65 73 00 0e"
    " 82 0b 08 68 65 61 64 00 2f 00 00 00 00 00"
    " 07 6e 6f 74 65 00 05 68 65 61 64 00"
    " 13 62 6c 6f 62 00 0a 08 68 65 61 64 00 2c 00 00 00"
    " 08 68 65 61 64 00 78 56 34 12 00"
)


def encoded_size(value):
    digits = bytearray()
    while value >= 0x80:
        digits.append((value & 0x7f) | 0x80)
        value >>= 7
    digits.append(value)
    return bytes(digits)


def root_object(*fields):
    payload = b"".join(fields) + b"\0"
    return b"\x82" + encoded_size(len(payload)) + payload


class FrostyLayoutTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.layout = Path(directory.name) / "layout.toc"

    def read_layout(self, data):
        self.layout.write_bytes(data)
        return patch_head(self.layout)

    def test_bf1_sdk_writer_and_raw_layout(self):
        for header in (SDK_HEADER, bytes.fromhex("00 d1 ce 03") + bytes(0x228), b""):
            with self.subTest(header=header[:4]):
                self.assertEqual(self.read_layout(header + SDK_OBJECT), 0x12345678)

    def test_only_an_integer_at_the_root_qualifies(self):
        # Remove the final root property, retaining each of the three lookalikes.
        impostors = SDK_OBJECT[2:-11]
        for field in (b"", b"\x07head\x00\x04" + b"123\0", b"\x09head\0" + bytes(8)):
            with self.subTest(field=field):
                self.assertIsNone(self.read_layout(root_object(impostors, field)))
        for value in (0, -23, 2**31 - 1):
            field = b"\x08HeAd\0" + value.to_bytes(4, "little", signed=True)
            self.assertEqual(self.read_layout(root_object(field)), value)

    def test_malformed_layout_never_supplies_a_version(self):
        head = b"\x08head\0\x01\x00\x00\x00"
        bad = {
            "wrong root type": b"\x81" + SDK_OBJECT[1:],
            "unknown container size": b"\x82" + b"\x80" * 10,
            "short header": SDK_HEADER[:20],
            "truncated root": SDK_OBJECT[:-1],
            "premature root terminator": root_object(b"\0", head),
            "unrecognized field after head": root_object(head, b"\x05unknown\0"),
            "field crosses root boundary": root_object(head, b"\x13blob\0\x7f"),
            "duplicate head": root_object(head, head),
            "incomplete integer": root_object(b"\x08head\0\x01"),
        }
        for case, data in bad.items():
            with self.subTest(case=case):
                self.assertIsNone(self.read_layout(data))
        self.assertIsNone(patch_head(self.layout.parent))
        self.assertIsNone(patch_head(self.layout.with_suffix(".missing")))

    def test_large_unrelated_values_are_skipped(self):
        class CountingStream(io.BytesIO):
            bytes_read = 0

            def read(self, count=-1):
                if count < 0 or self.bytes_read + count > 128:
                    raise AssertionError("reader scanned the value payload")
                data = super().read(count)
                self.bytes_read += len(data)
                return data

        blob = bytes(1024 * 1024)
        field = b"\x13payload\0" + encoded_size(len(blob)) + blob
        stream = CountingStream(root_object(field, b"\x08head\0\x2a\x00\x00\x00"))
        with patch("builtins.open", return_value=stream):
            self.assertEqual(patch_head(self.layout), 42)


if __name__ == "__main__":
    unittest.main()
