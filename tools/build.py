"""Build BF1BOT v3.2 on top of the 79-entry v3.1 manifest."""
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
BASE = 0xe0000
LIMIT = 0x228000
FREE = ((0x22725c, 0x227300), (0x2274b6, 0x2274c0), (0x22778e, 0x227800), (0x227be3, LIMIT))
V31_COUNT = 79
V32_MARKER = "# ---- 前线推进修复"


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
    sys.exit(f"error: required binutils tool not found on PATH: {name} (install MSYS2 ucrt64 or pass --binutils-dir)")


def load_v31_base(base_dir):
    if base_dir is not None:
        old_json = base_dir / "all.json"
        old_txt = base_dir / "bf1bot_patches.txt"
        for p in (old_json, old_txt):
            if not p.is_file():
                sys.exit(f"error: base manifest file not found: {p}")
        old = json.loads(old_json.read_text(encoding="utf8"))["patches"]
        stock_lines = old_txt.read_text(encoding="utf8").splitlines(keepends=True)
        assert len(old) == V31_COUNT, f"expected {V31_COUNT} v3.1 rows, got {len(old)}"
        return old, stock_lines[1:]

    cur_json = PATCHES / "all.json"
    cur_txt = PATCHES / "bf1bot_patches.txt"
    for p in (cur_json, cur_txt):
        if not p.is_file():
            sys.exit(f"error: patch manifest not found: {p}")
    old = json.loads(cur_json.read_text(encoding="utf8"))["patches"][:V31_COUNT]
    assert len(old) == V31_COUNT, f"expected at least {V31_COUNT} rows in {cur_json}"
    all_lines = cur_txt.read_text(encoding="utf8").splitlines(keepends=True)
    cut = next((i for i, line in enumerate(all_lines) if line.startswith(V32_MARKER)), None)
    if cut is None:
        sys.exit(f"error: could not locate v3.2 section marker ({V32_MARKER}) in {cur_txt}")
    # Trim the blank separator line inserted before the v3.2 header so output stays byte-identical.
    while cut > 1 and all_lines[cut - 1].strip() == "":
        cut -= 1
    return old, all_lines[1:cut]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Assemble patches/v32.s and emit v3.2 all.json + bf1bot_patches.txt.")
    ap.add_argument(
        "--image",
        type=Path,
        default=Path(os.environ["BF1BOT_IMAGE"]) if os.environ.get("BF1BOT_IMAGE") else REPO / "bin" / "dinput8_unpacked.bin",
        help="Path to unpacked BF1BOT memory image (env: BF1BOT_IMAGE)",
    )
    ap.add_argument(
        "--asm",
        type=Path,
        default=PATCHES / "v32.s",
        help="Path to v3.2 assembly source (default: patches/v32.s)",
    )
    ap.add_argument(
        "--base-dir",
        type=Path,
        default=None,
        help="Optional directory containing v3.1 all.json and bf1bot_patches.txt (defaults to extracting the first 79 rows from patches/)",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=PATCHES,
        help="Directory to write all.json and bf1bot_patches.txt (default: patches/)",
    )
    ap.add_argument(
        "--binutils-dir",
        type=Path,
        default=None,
        help="Optional directory containing GNU binutils (as, objdump, objcopy, nm)",
    )
    args = ap.parse_args(argv)

    if not args.image.is_file():
        sys.exit(f"error: unpacked image not found: {args.image} (set BF1BOT_IMAGE or pass --image)")
    if not args.asm.is_file():
        sys.exit(f"error: assembly source not found: {args.asm}")

    as_bin = resolve_tool("as", args.binutils_dir)
    objdump_bin = resolve_tool("objdump", args.binutils_dir)
    objcopy_bin = resolve_tool("objcopy", args.binutils_dir)
    nm_bin = resolve_tool("nm", args.binutils_dir)

    image = args.image.read_bytes()
    old, stock_body = load_v31_base(args.base_dir)

    with tempfile.TemporaryDirectory(prefix="bf1-v32-") as tmp:
        obj, raw = (Path(tmp) / n for n in ("v32.o", "v32.raw"))
        subprocess.run([as_bin, "-o", str(obj), str(args.asm)], check=True)
        assert "RELOCATION RECORDS" not in subprocess.check_output([objdump_bin, "-r", str(obj)], text=True)
        subprocess.run([objcopy_bin, "-j", ".text", "-O", "binary", str(obj), str(raw)], check=True)
        nm = subprocess.check_output([nm_bin, "-n", str(obj)], text=True)
        code = raw.read_bytes()
    sym = {name: int(value, 16) + BASE for value, name in re.findall(r"^([0-9a-f]+) t (\w+)$", nm, re.M)}

    def change(a, new, why):
        before = image[a:a+len(new)]
        assert before != new and len(before) == len(new)
        return {"rva": f"0x{a:X}", "expect": before.hex(" ").upper(), "bytes": new.hex(" ").upper(), "why": why}

    def segment(start, end, why):
        a, b = sym[start], sym[end]
        if a >= FREE[0][0]:
            assert any(x <= a < b <= y for x, y in FREE) and not any(image[a:b]), start
        return [change(i, code[i-BASE:min(i+88,b)-BASE], why) for i in range(a, b, 88)]

    def exact(a, before, new, why):
        before, new = map(bytes.fromhex, (before, new))
        assert image[a:a+len(new)] == before, hex(a)
        return change(a, new, why)

    def retarget(a, before, target, offset, why):
        before = bytes.fromhex(before)
        new = before[:offset] + struct.pack("<i", target-a-len(before))
        return exact(a, before.hex(), new.hex(), why)

    front = [
        *segment("assignment_hook", "assignment_hook_end", "Reject stale attack squad assignment only while a valid new front exists"),
        *segment("index_hook", "index_hook_end", "Reset out-of-range cached goal before reading the active sector table"),
        *segment("objective_hook", "objective_hook_end", "Release completed attack route through native task reset"),
        *segment("front", "front_fmt", "Ops capture and active alternative; keep defenders, manual orders and empty transitions"),
        *segment("front_fmt", "front_fmt_end", "Native log of frontline task expiry"),
    ]
    recovery = [
        *segment("sample_hook", "sample_hook_end", "Stall sample 1.00 to 0.65 seconds without changing speed"),
        *segment("progress_hook", "progress_hook_end", "Stall sample minimum approach 0.35 to 0.25 metres"),
        retarget(0xe8b48,"0f2f15b9051400",sym["total_seconds"],3,"Cumulative stall 3.0 to 1.8 seconds"),
        exact(0xe9492,"4883c00f","4883c008","Retry route 8 ticks after native obstruction"),
        exact(0xf51c2,"ba1e000000","ba0c000000","Failed native vault: repath in 12 ticks; keep vault throttle and landing blacklist"),
        retarget(0x13dd3c,"660f6f05bc5c1300",sym["angles"],4,"Prefer tested lateral +-90 then +-135 degrees on repeated stalls"),
        retarget(0x13dd47,"660f6f0d615b1300",sym["angles"]+16,4,"Keep native alternate angles and geometry validation"),
        *segment("sample", "recovery_end", "Isolated stall comparisons; no shared float or native vault changes"),
        *segment("angles", "recovery_data_end", "Aligned recovery angle table and isolated floats"),
    ]
    rows = old + front + recovery
    occupied = set()
    for row in rows:
        a, n = int(row["rva"], 16), len(bytes.fromhex(row["bytes"]))
        span = set(range(a, a+n))
        assert n == len(bytes.fromhex(row["expect"])) <= 96 and not occupied & span, row["rva"]
        occupied.update(span)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "all.json").write_text(
        json.dumps({"area": "all_v3_2", "patches": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf8",
    )
    with (args.out_dir / "bf1bot_patches.txt").open("w", encoding="utf8") as f:
        print(f"# BF1BOT v0.3 / v3.2 / {len(rows)} entries: RVA | EXPECT | BYTES | WHY", file=f)
        f.writelines(stock_body)
        for title, part in (("前线推进修复", front), ("卡死脱困/绕障", recovery)):
            print(f"\n# ---- {title} ({len(part)}) ----", file=f)
            for row in part:
                print(" | ".join(row.values()), file=f)
    for start, end in (("front", "front_fmt_end"), ("sample", "recovery_end"), ("angles", "recovery_data_end")):
        print(start, f"{sym[start]:X}–{sym[end]-1:X}", sym[end]-sym[start])
    print(f"{len(rows)} entries / +{len(front)} frontline, +{len(recovery)} recovery")


if __name__ == "__main__":
    main()
