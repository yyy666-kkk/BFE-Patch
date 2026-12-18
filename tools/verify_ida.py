"""IDA MCP: original instruction boundaries, installed bytes and continuation routes."""
import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PATCHES = REPO / "patches"
B = 0x180000000


def resolve_tool(name, binutils_dir=None):
    if binutils_dir:
        for suffix in ("", ".exe"):
            cand = Path(binutils_dir) / f"{name}{suffix}"
            if cand.is_file():
                return str(cand)
    found = shutil.which(name)
    if found:
        return found
    for fallback in (Path(r"C:\msys64\ucrt64\bin"), Path(r"C:\msys64\mingw64\bin")):
        cand = fallback / f"{name}.exe"
        if cand.is_file():
            return str(cand)
    sys.exit(f"error: required binutils tool not found on PATH: {name} (pass --binutils-dir)")


def default_pe(original):
    if original:
        if os.environ.get("BF1BOT_TEMPLATE_PE"):
            return Path(os.environ["BF1BOT_TEMPLATE_PE"])
        return REPO / "bin" / "dinput8_code.pe"
    if os.environ.get("BF1BOT_PATCHED_PE"):
        return Path(os.environ["BF1BOT_PATCHED_PE"])
    for cand in (REPO / "build" / "v32_code.pe", REPO / "bin" / "v3_2_code.pe"):
        if cand.is_file():
            return cand
    return REPO / "build" / "v32_code.pe"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Verify original or patched BF1BOT v3.2 PE boundaries in IDA.")
    ap.add_argument("mode", choices=("original", "patched"), help="Which PE image to inspect")
    ap.add_argument("--pe", type=Path, default=None, help="Override PE path to open in IDA")
    ap.add_argument("--patches", type=Path, default=PATCHES / "all.json", help="Path to v3.2 all.json")
    ap.add_argument("--asm", type=Path, default=PATCHES / "v32.s", help="Path to v3.2 assembly source")
    ap.add_argument("--v31-json", type=Path, default=None, help="Optional v3.1 all.json to verify first 79 rows match")
    ap.add_argument(
        "--v31-image",
        type=Path,
        default=Path(os.environ["BF1BOT_V31_IMAGE"]) if os.environ.get("BF1BOT_V31_IMAGE") else REPO / "bin" / "v3_1_image.bin",
        help="Optional v3.1 image for untouched-region byte comparison (env: BF1BOT_V31_IMAGE)",
    )
    ap.add_argument("--binutils-dir", type=Path, default=None, help="Optional directory containing GNU binutils (as, nm)")
    args = ap.parse_args(argv)

    original = args.mode == "original"
    pe = args.pe or default_pe(original)
    if not pe.is_file():
        sys.exit(f"error: target PE not found: {pe} (pass --pe or set BF1BOT_TEMPLATE_PE / BF1BOT_PATCHED_PE)")
    if not args.patches.is_file():
        sys.exit(f"error: patches JSON not found: {args.patches}")
    if not args.asm.is_file():
        sys.exit(f"error: assembly source not found: {args.asm}")

    try:
        import idapro
        from ida_pro_mcp.idalib_server import idb_open
        import ida_bytes as ib
        import ida_ua as ua
        import ida_lines
        import idc
    except ImportError as exc:
        sys.exit(f"error: IDA Python / idalib environment required: {exc}")

    as_bin = resolve_tool("as", args.binutils_dir)
    nm_bin = resolve_tool("nm", args.binutils_dir)

    print(idb_open(str(pe), build_caches=False)["message"])
    try:
        rows = json.loads(args.patches.read_text("utf8"))["patches"]
        if args.v31_json is not None:
            old = json.loads(args.v31_json.read_text("utf8"))["patches"]
            assert rows[:79] == old
        else:
            assert len(rows) == 97
        with tempfile.TemporaryDirectory() as t:
            obj = Path(t) / "v32.o"
            subprocess.run([as_bin, "-o", str(obj), str(args.asm)], check=True)
            syms = subprocess.check_output([nm_bin, "-n", str(obj)], text=True)
        s = {n: int(a, 16) + 0xe0000 for a, n in re.findall(r"^([0-9a-f]+) t (\w+)$", syms, re.M)}

        def read(a, n):
            return ib.get_bytes(B + a, n)

        def ins(a):
            v = ua.insn_t()
            assert ua.decode_insn(v, B + a), hex(a)
            return v

        def listing(v):
            if not ib.is_code(ib.get_full_flags(v.ea)) or ib.get_item_head(v.ea) != v.ea:
                ib.del_items(v.ea, ib.DELIT_SIMPLE, v.size)
                ua.create_insn(v.ea)
            assert ib.is_code(ib.get_full_flags(v.ea)) and ib.get_item_head(v.ea) == v.ea, hex(v.ea)
            return ida_lines.tag_remove(idc.generate_disasm_line(v.ea, 0))

        def walk(a, b):
            pos = a
            while pos < b:
                v = ins(pos)
                print(f"{pos:06X} {read(pos, v.size).hex(' '):<26} {listing(v)}")
                yield v
                pos += v.size
            assert pos == b, (hex(a), hex(pos), hex(b))

        code = [row for row in rows[79:] if int(row["rva"], 16) < 0x22725c]
        for row in (code if original else rows):
            a = int(row["rva"], 16)
            payload = bytes.fromhex(row["expect" if original else "bytes"])
            assert read(a, len(payload)) == payload, hex(a)
        for row in code:
            a = int(row["rva"], 16)
            end = a + len(bytes.fromhex(row["bytes"]))
            print(f"site {a:06X}–{end-1:06X} ({end-a}B) → {end:06X} next {listing(ins(end))}")
            list(walk(a, end))
            assert ins(end).size
        if original:
            # Anchor the original ranges by following the actual native instruction stream.
            for start, end, sites in (
                (0xe4b30, 0xe4c9e, (0xe4b8e, 0xe4b95, 0xe4bde, 0xe4be4, 0xe4c23, 0xe4c29, 0xe4c61)),
                (0xe8a9c, 0xe8b4f, (0xe8b16, 0xe8b22, 0xe8b34, 0xe8b3a, 0xe8b44, 0xe8b48)),
                (0xe9480, 0xe94a4, (0xe9492, 0xe9496)),
                (0xf51bf, 0xf51d7, (0xf51c2, 0xf51c7, 0xf51d2)),
                (0x13dd30, 0x13dd53, (0x13dd3c, 0x13dd44, 0x13dd47, 0x13dd4f)),
            ):
                bounds = set()
                while start < end:
                    bounds.add(start)
                    start += ins(start).size
                assert start == end and all(x in bounds for x in sites)
            print(f"IDA original: {len(code)} whole instruction spans and continuation boundaries")
        else:
            decoded = list(walk(s["front"], s["front_end"])) + list(walk(s["sample"], s["recovery_end"]))
            starts = {x.ea for x in decoded}
            near = {x.ops[0].addr - B for x in decoded if x.ops[0].type == ua.o_near}
            required = {0xe4b95, 0xe4ba7, 0xe4be4, 0xe4c29, 0xe4c61, 0xe4c9e, 0xe8b22, 0xe8b3a, 0xe8b44, 0x40c50, 0x40dd0, 0x40e50, 0xc57e0}
            assert {a for a in near if a < 0x22725c} == required
            for a in near:
                assert B + a in starts or a in required
            hooks = {0xe4b8e: "assignment", 0xe4bde: "index_check", 0xe4c23: "objective", 0xe8b16: "sample", 0xe8b34: "progress"}
            assert all(ins(a).ops[0].addr == B + s[n] for a, n in hooks.items())
            assert s["angles"] % 16 == 0
            values = struct.unpack("<11f", read(s["angles"], 44))
            expected = (1.5707963, -1.5707963, 2.3561945, -2.3561945, .78539816, -.78539816, 3.1415927, 0, .65, .25, 1.8)
            assert all(abs(a - b) < 1e-6 for a, b in zip(values, expected))
            for a, v in ((0xe8b48, s["total_seconds"]), (0x13dd3c, s["angles"]), (0x13dd47, s["angles"] + 16)):
                i = ins(a)
                assert i.ops[1].addr == B + v
            for i in decoded:
                m = ua.print_insn_mnem(i.ea)
                assert m not in ("push", "pop", "ret", "enter", "leave")
                assert not (m in ("mov", "lea", "add", "sub", "and") and idc.print_operand(i.ea, 0) == "rsp")
                if m == "call":
                    assert i.ops[0].addr - B in {0x40c50, 0x40dd0, 0x40e50, 0xc57e0}
            if args.v31_image.is_file():
                with args.v31_image.open("rb") as f:
                    stock = f.read(0x305000)
                for a, b in ((0x227300, 0x2274b6), (0x2274c0, 0x22778e), (0x227800, 0x227900), (0x227900, 0x227be3),
                             (0xf4a90, 0xf51c2), (0xf51c7, 0xf6430), (0x13dc3a, 0x13dd3c), (0xe91da, 0xe9492)):
                    assert read(a, b - a) == stock[a:b], hex(a)
            else:
                print(f"note: skipped v3.1 untouched-range diff (not found: {args.v31_image})")
            print(f"IDA patched: {len(rows)} byte rows; {len(hooks)} hooks; {len(decoded)} cave instructions; floats, reserved ranges and destinations OK")
    finally:
        idapro.close_database(False)


if __name__ == "__main__":
    main()
