"""IDA MCP: original CALL boundaries, retained table, and emitted C relays."""
import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PATCHES = REPO / "patches"
B = 0x180000000
SITES = {
    0xb9c01: (0x66e60, "e8 5a d2 fa ff"),
    0x58dac: (0xc7390, "e8 df e5 06 00"),
    0x58e43: (0x80780, "e8 38 79 02 00"),
}


def default_pe(mode):
    if mode == "stock":
        if os.environ.get("BF1BOT_TEMPLATE_PE"):
            return Path(os.environ["BF1BOT_TEMPLATE_PE"])
        return REPO / "bin" / "dinput8_code.pe"
    if os.environ.get("BF1BOT_PATCHED_PE"):
        return Path(os.environ["BF1BOT_PATCHED_PE"])
    for cand in (REPO / "build" / "v33_code.pe", REPO / "bin" / "v3_3_code.pe", REPO / "build" / "v32_code.pe"):
        if cand.is_file():
            return cand
    return REPO / "build" / "v33_code.pe"


def default_v32_image():
    if os.environ.get("BF1BOT_V32_IMAGE"):
        return Path(os.environ["BF1BOT_V32_IMAGE"])
    for cand in (REPO / "build" / "v32_image.bin", REPO / "bin" / "v3_2_image.bin"):
        if cand.is_file():
            return cand
    return REPO / "build" / "v32_image.bin"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Verify v3.3 ActiveSpot CALL sites and emitted RX relays in IDA.")
    ap.add_argument("mode", choices=("stock", "staged"), help="Inspect stock PE or staged v3.3 PE + relays")
    ap.add_argument("relays", nargs="?", type=Path, default=None, help="Path to spot-relays.txt (required when mode=staged)")
    ap.add_argument("--pe", type=Path, default=None, help="Override PE path to open in IDA")
    ap.add_argument("--patches", type=Path, default=PATCHES / "all.json", help="Path to all.json (default: patches/all.json)")
    ap.add_argument("--prev-json", type=Path, default=None, help="Optional v3.2 all.json to assert exact 97-row equality")
    ap.add_argument("--v32-image", type=Path, default=default_v32_image(), help="Optional v3.2 image for code-cave equality check (env: BF1BOT_V32_IMAGE)")
    args = ap.parse_args(argv)

    if args.mode == "staged":
        if args.relays is None:
            ap.error("relays file path is required when mode is 'staged'")
        if not args.relays.is_file():
            sys.exit(f"error: relays file not found: {args.relays}")
        if not args.patches.is_file():
            sys.exit(f"error: patches JSON not found: {args.patches}")

    pe = args.pe or default_pe(args.mode)
    if not pe.is_file():
        sys.exit(f"error: target PE not found: {pe} (pass --pe or set BF1BOT_TEMPLATE_PE / BF1BOT_PATCHED_PE)")

    try:
        import idapro
        from ida_pro_mcp.idalib_server import idb_open
        import ida_bytes as b
        import ida_ua as u
        import ida_segment as s
        import idc
        import ida_lines
    except ImportError as exc:
        sys.exit(f"error: IDA Python / idalib environment required: {exc}")

    def ins(ea):
        i = u.insn_t()
        assert u.decode_insn(i, ea), hex(ea)
        return i

    def display(i):
        if not b.is_code(b.get_full_flags(i.ea)) or b.get_item_head(i.ea) != i.ea:
            b.del_items(i.ea, b.DELIT_SIMPLE, i.size)
            u.create_insn(i.ea)
        return ida_lines.tag_remove(idc.generate_disasm_line(i.ea, 0))

    print(idb_open(str(pe), build_caches=False)["message"])
    try:
        for address, (target, raw) in SITES.items():
            a = B + address
            i = ins(a)
            next_ = ins(a + i.size)
            assert i.size == 5 and i.ops[0].addr == B + target and b.get_bytes(a, 5) == bytes.fromhex(raw)
            print(f"{address:06X}: {raw} | {display(i)} | {address + i.size:06X}: {display(next_)}")
        if args.mode != "stock":
            rows = json.loads(args.patches.read_text("utf8"))["patches"]
            if args.prev_json is not None:
                prev = json.loads(args.prev_json.read_text("utf8"))["patches"]
                assert rows == prev
            assert len(rows) == 97
            for row in rows:
                v = bytes.fromhex(row["bytes"])
                assert b.get_bytes(B + int(row["rva"], 16), len(v)) == v, row["rva"]
            if args.v32_image.is_file():
                with args.v32_image.open("rb") as f:
                    original = f.read(0x305000)
                assert b.get_bytes(B + 0x227300, 0x227e1c - 0x227300) == original[0x227300:0x227e1c]
            else:
                print(f"note: skipped v3.2 code-cave byte diff (not found: {args.v32_image})")
            relays = args.relays.read_text("utf8").splitlines()
            anchor = 0x182000000
            assert s.add_segm(0, anchor, anchor + 0x300000, "TEST_RELAYS", "CODE")
            assert s.set_segm_addressing(s.getseg(anchor), 2)
            for k, line in enumerate(relays):
                words = line.split()
                rva, at, tramp = map(lambda x: int(x, 16), words[:3])
                src = anchor + k * 0x100000
                dest = src + tramp - at
                machine = bytes.fromhex(" ".join(words[3:8]))
                relay = bytes.fromhex(" ".join(words[8:22]))
                b.put_bytes(src, machine)
                b.put_bytes(dest, relay)
                call, jump = ins(src), ins(dest)
                assert rva in SITES and call.size == 5 and call.ops[0].addr == dest
                assert jump.size == 6 and jump.ops[0].addr == dest + 6 and relay[:6] == b"\xff\x25\0\0\0\0"
                print(f"{rva:06X} installed: {machine.hex(' ')} {display(call)} | relay {relay[:6].hex(' ')} {display(jump)}")
            assert len(relays) == len(SITES)
            print("IDA: 97 retained rows, 3 verified CALL relays, zero mod code-cave writes")
        else:
            print("IDA: 3 whole original CALL instructions/return boundaries match")
    finally:
        idapro.close_database(False)


if __name__ == "__main__":
    main()
