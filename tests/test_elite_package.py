import hashlib
import io
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from gui.elite_resources import RELEASE_CATEGORY
from tools import pack_release
from tools.elite_deploy.verify_package import verify_pair


AI = "BF1-Bot-Elite-Deploy.fbmod"
PLAYER = "BF1-Player-Elite-Menu.fbmod"
AI_TITLE = b"BF1 Bot Elite Deployment"
PLAYER_TITLE = b"BF1 Player Elite Menu"
DATA = b"example EBX data"


def record(kind=1, index=0, name=b"gameplay/test", data=DATA, fmt=5):
    row = struct.pack("<Bi", kind, index)
    if fmt >= 4 or index != -1:
        row += name + b"\0"
    if index != -1:
        row += hashlib.sha1(data).digest() + struct.pack("<qBi", len(data), 0, 0)
        if fmt >= 3:
            row += b"\0"  # User data.
        if fmt <= 3:
            row += struct.pack("<ii", 1, 87)  # Existing bundle IDs.
    if fmt >= 4 or index != -1:
        row += struct.pack("<ii", 1, -48)  # Added bundle IDs.
    if kind == 2:
        row += struct.pack("<IQi", 4, 255, 2) + b"\x01\x02"
    elif kind == 3:
        row += bytes(24)
    elif kind == 4:
        row += name + b"\0" + bytes(4)
    return row


def fbmod(title, *, version=b"1.2.0", category=b"Gameplay", head=156695147, profile=b"bf1", fmt=5, rows=None, blobs=(DATA,)):
    details = [title, b"BF1 Bot Patch", category, version, b"Description"]
    if fmt >= 5:
        details.append(b"")  # Mod page link.
    rows = [record(fmt=fmt)] if rows is None else rows
    metadata = bytes([len(profile)]) + profile + struct.pack("<i", head) + b"\0".join(details) + b"\0"
    metadata += struct.pack("<i", len(rows)) + b"".join(rows)
    manifest = bytearray()
    offset = 0
    for blob in blobs:
        manifest.extend(struct.pack("<qq", offset, len(blob)))
        offset += len(blob)
    header = struct.pack("<8sIqi", b"FROSTY\0\x01", fmt, 24 + len(metadata), len(blobs))
    return header + metadata + manifest + b"".join(blobs)


class ElitePackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ai, self.player = self.root / AI, self.root / PLAYER
        self.ai.write_bytes(fbmod(AI_TITLE))
        self.player.write_bytes(fbmod(PLAYER_TITLE))

    def test_valid_pair_preserves_sdk_record_layouts_and_optional_bundle_only_resources(self):
        for fmt in range(1, 6):
            with self.subTest(fmt=fmt):
                rows = [record(kind=kind, index=-1, fmt=fmt) for kind in range(5)]
                rows.append(record(fmt=fmt))
                self.ai.write_bytes(fbmod(AI_TITLE, version=b"2.10", fmt=fmt, profile=b"BF1", rows=rows))
                self.player.write_bytes(fbmod(PLAYER_TITLE, version=b"2.10.0.0"))
                verify_pair(self.root)

    def test_roles_versions_and_game_patch_must_match(self):
        invalid = [
            (fbmod(PLAYER_TITLE), "title"),
            (fbmod(AI_TITLE, version=b"1.0"), "older"),
            (fbmod(AI_TITLE, version=b"1.1.0"), "older"),
            (fbmod(AI_TITLE, version=b"1.1.0-beta"), "invalid elite"),
            (fbmod(AI_TITLE, version=b"1.10.0"), "different exporter versions"),
            (fbmod(AI_TITLE, head=0), "different BF1 game heads"),
            (fbmod(AI_TITLE, profile=b"bfv"), "profile"),
        ]
        for data, error in invalid:
            with self.subTest(error=error):
                self.ai.write_bytes(data)
                with self.assertRaisesRegex(ValueError, error):
                    verify_pair(self.root)
        self.ai.write_bytes(fbmod(AI_TITLE))
        self.player.write_bytes(fbmod(AI_TITLE))
        with self.assertRaisesRegex(ValueError, "title"):
            verify_pair(self.root)

    def test_project_resource_pair_uses_exact_release_identity(self):
        category = RELEASE_CATEGORY.encode("ascii")
        for version in (b"0.3.0-beta.1", b"1.0.0", b"1.2.0", b"2.0.1-rc.10+sdk.4"):
            with self.subTest(version=version):
                self.ai.write_bytes(fbmod(AI_TITLE, category=category, version=version))
                self.player.write_bytes(fbmod(PLAYER_TITLE, category=category, version=version))
                verify_pair(self.root, expected_release=version.decode("ascii"))
                with self.assertRaisesRegex(ValueError, "expected elite mods from project release"):
                    verify_pair(self.root, expected_release="1.3.0")
        for ai_version, player_version in ((b"1.2.0", b"1.2.0+rebuild"), (b"0.3.0-beta.1", b"0.3.0-beta.2")):
            self.ai.write_bytes(fbmod(AI_TITLE, category=category, version=ai_version))
            self.player.write_bytes(fbmod(PLAYER_TITLE, category=category, version=player_version))
            with self.assertRaisesRegex(ValueError, "different exporter versions"):
                verify_pair(self.root)
        for invalid in (b"1.0", b"01.2.3", b"0.3.0-beta.01", b"v1.2.3", b"1.2.0 "):
            with self.subTest(invalid=invalid):
                self.ai.write_bytes(fbmod(AI_TITLE, category=category, version=invalid))
                with self.assertRaisesRegex(ValueError, "invalid elite project release"):
                    verify_pair(self.root)
        self.ai.write_bytes(fbmod(AI_TITLE, version=b"1.2"))
        self.player.write_bytes(fbmod(PLAYER_TITLE, category=category))
        with self.assertRaisesRegex(ValueError, "different exporter versions"):
            verify_pair(self.root)
        self.player.write_bytes(fbmod(PLAYER_TITLE))
        verify_pair(self.root)
        with self.assertRaisesRegex(ValueError, "expected elite mods from project release"):
            verify_pair(self.root, expected_release="1.2.0")
        self.ai.write_bytes(fbmod(AI_TITLE, category=b""))
        verify_pair(self.root)
        self.ai.write_bytes(fbmod(AI_TITLE, category=b"Other"))
        with self.assertRaisesRegex(ValueError, "unknown elite mod category"):
            verify_pair(self.root)

    def test_truncated_metadata_manifest_and_resources_fail_before_use(self):
        good = self.ai.read_bytes()
        manifest = struct.unpack_from("<q", good, 12)[0]
        def change(pos, raw):
            return good[:pos] + raw + good[pos + len(raw):]

        malformed = {
            "empty": b"", "short header": good[:24], "magic": change(0, b"X"),
            "unsupported format": change(8, struct.pack("<I", 6)),
            "escaped record boundary": change(12, struct.pack("<q", 26)),
            "negative manifest count": change(20, struct.pack("<i", -1)),
            "empty resource list": fbmod(AI_TITLE, rows=[]),
            "bad index": fbmod(AI_TITLE, rows=[record(index=1)]),
            "negative index": fbmod(AI_TITLE, rows=[record(index=-2)]),
            "unknown kind": fbmod(AI_TITLE, rows=[record(kind=9)]),
            "truncated record": fbmod(AI_TITLE, rows=[record()[:-2]]),
            "unterminated resource name": fbmod(AI_TITLE, rows=[struct.pack("<Bi", 1, 0) + b"name"]),
            "truncated manifest": good[:manifest + 8], "truncated payload": good[:-1],
            "negative span": change(manifest, struct.pack("<q", -1)),
            "oversized span": change(manifest + 8, struct.pack("<q", len(good))),
            "zero-size EBX": change(manifest + 8, bytes(8)),
            "wrong checksum": good[:-1] + bytes([good[-1] ^ 1]),
            "only icon data": fbmod(AI_TITLE, rows=[record(kind=0)]),
            "only stock references": fbmod(AI_TITLE, rows=[record(index=-1)]),
        }
        for case, raw in malformed.items():
            with self.subTest(case=case):
                self.ai.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, AI):
                    verify_pair(self.root)

    def test_large_valid_payload(self):
        large = b"x" * (5 * 1024 * 1024 + 1)
        self.player.write_bytes(fbmod(PLAYER_TITLE, rows=[record(data=large)], blobs=[large]))
        verify_pair(self.root)

    def test_release_preserves_existing_output_and_optional_mods(self):
        folder = pack_release.archive_folder(pack_release.build_info(pack_release.REPO), development=True)
        out = self.root / (folder + ".zip")
        out.write_bytes(b"previous release")
        proxy = self.root / "dinput8.dll"
        proxy.write_bytes(b"test-only proxy")
        self.player.unlink()
        with (patch.object(pack_release, "verify_proxy_pe"), patch.object(pack_release, "verify_patches"),
              patch.object(pack_release, "verify_binary_versions"), patch.object(pack_release, "verify_release_text_files"),
              patch.object(pack_release, "gui_runtime_files", return_value={}) as runtime,
              patch.object(pack_release, "GUI_RUNTIME_CONTENTS", hashlib.sha256(b"").hexdigest()),
              redirect_stdout(io.StringIO())):
            with self.assertRaises(FileExistsError):
                pack_release.build_zip(out, proxy, proxy, elite_mods=self.root, development=True)
            self.assertEqual(out.read_bytes(), b"previous release")
            out.unlink()
            with self.assertRaises(FileNotFoundError):
                pack_release.build_zip(out, proxy, proxy, elite_mods=self.root, development=True)
            self.player.write_bytes(fbmod(PLAYER_TITLE, version=b"1.0"))
            with self.assertRaisesRegex(ValueError, "older"):
                pack_release.build_zip(out, proxy, proxy, elite_mods=self.root, development=True)
            self.assertFalse(out.exists())
            self.assertFalse((self.root / pack_release.CHECKSUM_NAME).exists())
            runtime.assert_not_called()
            pack_release.build_zip(out, proxy, proxy, development=True)
            with ZipFile(out) as archive:
                self.assertFalse(any(name.endswith(".fbmod") for name in archive.namelist()))
            self.player.write_bytes(fbmod(PLAYER_TITLE))
            with_mods = self.root / "with-mods" / out.name
            pack_release.build_zip(with_mods, proxy, proxy, elite_mods=self.root, development=True)
            with ZipFile(with_mods) as archive:
                for path in (self.ai, self.player):
                    self.assertEqual(archive.read(f"{folder}/Frosty/Mods/{path.name}"), path.read_bytes())


if __name__ == "__main__":
    unittest.main()
