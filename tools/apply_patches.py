#!/usr/bin/env python3
"""Apply RVA byte patches to the unpacked BF1BOT image and rebuild an IDA-loadable PE.
Usage: apply_patches.py <patches.json> [--out-prefix NAME] [--image PATH] [--template PATH] [--out-dir DIR]

Paths default to:
  image    = $BF1BOT_IMAGE    or <repo>/bin/dinput8_unpacked.bin
  template = $BF1BOT_TEMPLATE_PE or <repo>/bin/dinput8_code.pe
  out dir  = $BF1BOT_OUT_DIR  or <repo>/build
Patch entry: {"rva":"0x11CE54","expect":"F3 44 ...","bytes":"F3 44 ...","why":"..."}
'??' wildcards allowed in expect (skip compare) and in bytes (keep original byte).
"""
import argparse, json, os, struct, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMG = os.path.join(BASE, "bin", "dinput8_unpacked.bin")
DEFAULT_TEMPLATE = os.path.join(BASE, "bin", "dinput8_code.pe")
DEFAULT_OUTDIR = os.path.join(BASE, "build")

def parse(s, allow_wild=True):
    out = []
    for tok in s.replace(",", " ").split():
        if tok == "??":
            if not allow_wild:
                raise ValueError("wildcards not allowed")
            out.append(None)
        else:
            out.append(int(tok, 16))
    return out

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Apply RVA byte patches to the unpacked BF1BOT image and rebuild an IDA-loadable PE."
    )
    ap.add_argument("patches_json", help="Path to patches JSON file (e.g. patches/all.json)")
    ap.add_argument("--out-prefix", default="patched", help="Output filename prefix (default: patched)")
    ap.add_argument(
        "--image",
        default=os.environ.get("BF1BOT_IMAGE") or DEFAULT_IMG,
        help="Path to unpacked memory image (env: BF1BOT_IMAGE)",
    )
    ap.add_argument(
        "--template",
        default=os.environ.get("BF1BOT_TEMPLATE_PE") or DEFAULT_TEMPLATE,
        help="Path to template PE (env: BF1BOT_TEMPLATE_PE)",
    )
    ap.add_argument(
        "--out-dir",
        default=os.environ.get("BF1BOT_OUT_DIR") or DEFAULT_OUTDIR,
        help="Output directory (env: BF1BOT_OUT_DIR)",
    )
    args = ap.parse_args(argv)

    for label, path in (("patches", args.patches_json), ("image", args.image), ("template PE", args.template)):
        if not os.path.isfile(path):
            sys.exit(f"error: {label} not found: {path}")

    with open(args.image, "rb") as f:
        img = bytearray(f.read())
    # pad so that scratch RVAs (e.g. 0x71CC000) can be addressed; the enormous
    # zero region of section 3 is committed at runtime, so writing there is valid.
    if len(img) < 0x7200000:
        img.extend(b"\x00" * (0x7200000 - len(img)))
    with open(args.patches_json, encoding="utf-8") as f:
        spec = json.load(f)
    ok = 0; bad = 0
    for p in spec.get("patches", []):
        rva = int(p["rva"], 16)
        exp = parse(p.get("expect", ""))
        new = parse(p.get("bytes", ""))
        if len(exp) != len(new) or not new:
            print(f"BAD LENGTH 0x{rva:X} expect={len(exp)} bytes={len(new)}"); bad += 1; continue
        if rva < 0 or rva + len(new) > len(img):
            print(f"OUT OF RANGE 0x{rva:X} len={len(new)} image={len(img)}"); bad += 1; continue
        cur = bytes(img[rva:rva+len(new)])
        mism = [i for i in range(len(new)) if exp[i] is not None and cur[i] != exp[i]]
        if mism:
            print(f"MISMATCH 0x{rva:X} at {mism[:6]} cur={cur.hex(' ')} ({p.get('why','')})"); bad += 1; continue
        for i, v in enumerate(new):
            if v is not None:
                img[rva+i] = v
        ok += 1
    print(f"applied {ok}, failed {bad}")
    if bad:
        sys.exit(1)
    os.makedirs(args.out_dir, exist_ok=True)
    outimg = os.path.join(args.out_dir, f"{args.out_prefix}_image.bin")
    with open(outimg, "wb") as f:
        f.write(bytes(img))
    # Rebuild the two analysis sections, including the mapped text tail.
    with open(args.template, "rb") as f:
        disk = f.read()
    pe = struct.unpack_from("<I", disk, 0x3c)[0]
    nsec = struct.unpack_from("<H", disk, pe+6)[0]
    optsize = struct.unpack_from("<H", disk, pe+20)[0]
    opt = pe + 24
    hdr = 0x400
    out = bytearray(disk[:hdr])
    secoff = pe + 24 + optsize
    secs = []
    o = secoff
    for i in range(nsec):
        secs.append([disk[o:o+8], *struct.unpack_from("<IIII", disk, o+8), struct.unpack_from("<I", disk, o+36)[0]])
        o += 40
    keep = [s for s in secs if s[2] < 0x305000 and s[1] > 0]
    pos = hdr
    newhdr = []
    for name, vs, va, rs, ra, ch in keep:
        if va == 0x1000:
            vs = 0x228000 - va  # Include the live .text tail (code and float pool).
        raw = bytes(img[va:va+vs])
        rawsize = (len(raw) + 0x1ff) & ~0x1ff
        newhdr.append((name, vs, va, rawsize, pos, ch))
        out += raw + b"\x00" * (rawsize - len(raw))
        pos += rawsize
    struct.pack_into("<H", out, pe+6, len(newhdr))
    struct.pack_into("<I", out, opt+16, 0x1000)
    struct.pack_into("<I", out, opt+56, 0x305000)
    struct.pack_into("<I", out, opt+60, hdr)
    for i in range(16):
        struct.pack_into("<II", out, opt+112+i*8, 0, 0)
    for i, (name, vs, va, rawsize, newoff, ch) in enumerate(newhdr):
        o = secoff + i*40
        out[o:o+8] = name.ljust(8, b"\x00")
        struct.pack_into("<IIII", out, o+8, vs, va, rawsize, newoff)
        struct.pack_into("<I", out, o+36, ch)
    outpe = os.path.join(args.out_dir, f"{args.out_prefix}_code.pe")
    with open(outpe, "wb") as f:
        f.write(bytes(out))
    print("wrote", outpe, len(out), "and", outimg)

if __name__ == "__main__":
    main()
