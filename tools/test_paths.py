"""Execute v3.2 machine code with synthetic native sector and obstruction state."""
import argparse
import os
import sys
from pathlib import Path
from struct import pack, unpack

REPO = Path(__file__).resolve().parent.parent
B, G, SP = 0x180000000, 0x30000000, 0x30070000
FRAME, BOT = SP + 0x100, G + 0x20000


def default_image():
    if os.environ.get("BF1BOT_V32_IMAGE"):
        return Path(os.environ["BF1BOT_V32_IMAGE"])
    for cand in (REPO / "build" / "v32_image.bin", REPO / "bin" / "v3_2_image.bin"):
        if cand.is_file():
            return cand
    return REPO / "build" / "v32_image.bin"


def fx(v):
    return int.from_bytes(pack("<f", v), "little")


def write(u, a, v, n=4):
    u.mem_write(a, int(v).to_bytes(n, "little"))


def read(u, a, n=4):
    return int.from_bytes(u.mem_read(a, n), "little")


def put(u, pairs):
    for r, v in pairs:
        u.reg_write(r, v)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run Unicorn state-machine self-tests on a patched v3.2 image.")
    ap.add_argument(
        "--image",
        type=Path,
        default=default_image(),
        help="Path to patched v3.2 image binary (env: BF1BOT_V32_IMAGE)",
    )
    args = ap.parse_args(argv)
    if not args.image.is_file():
        sys.exit(f"error: patched v3.2 image not found: {args.image} (generate with tools/apply_patches.py or pass --image)")

    try:
        from unicorn import Uc, UC_ARCH_X86, UC_MODE_64, UC_HOOK_CODE
        from unicorn.x86_const import (
            UC_X86_REG_EFLAGS,
            UC_X86_REG_R12,
            UC_X86_REG_R13,
            UC_X86_REG_R14,
            UC_X86_REG_R15,
            UC_X86_REG_R8D,
            UC_X86_REG_RAX,
            UC_X86_REG_RBP,
            UC_X86_REG_RBX,
            UC_X86_REG_RCX,
            UC_X86_REG_RDI,
            UC_X86_REG_RDX,
            UC_X86_REG_RIP,
            UC_X86_REG_RSI,
            UC_X86_REG_RSP,
            UC_X86_REG_XMM0,
            UC_X86_REG_XMM1,
            UC_X86_REG_XMM2,
            UC_X86_REG_XMM6,
            UC_X86_REG_XMM11,
            UC_X86_REG_XMM12,
            UC_X86_REG_XMM15,
        )
    except ImportError as exc:
        sys.exit(f"error: unicorn package required (pip install unicorn): {exc}")

    with args.image.open("rb") as f:
        image = f.read(0x305000)

    gprs = (
        UC_X86_REG_RBX, UC_X86_REG_RBP, UC_X86_REG_RDI, UC_X86_REG_RSI,
        UC_X86_REG_R12, UC_X86_REG_R13, UC_X86_REG_R14, UC_X86_REG_R15, UC_X86_REG_RSP,
    )
    xmms = tuple(range(UC_X86_REG_XMM6, UC_X86_REG_XMM15 + 1))

    def make():
        u = Uc(UC_ARCH_X86, UC_MODE_64)
        u.mem_map(B, 0xf00000)
        u.mem_map(G, 0x100000)
        u.mem_write(B, image)
        put(u, [(r, 0xB00 + r) for r in (*gprs, *xmms)] + [
            (UC_X86_REG_RSP, SP), (UC_X86_REG_RBP, FRAME), (UC_X86_REG_RDI, BOT),
            (UC_X86_REG_R13, 0), (UC_X86_REG_R15, 17), (UC_X86_REG_EFLAGS, 2)])
        return u

    def run(u, start, stops, calls=None, allowed=()):
        keep = {r: u.reg_read(r) for r in (*gprs, *xmms) if r not in allowed}

        def hook(u, a, n, _):
            rva = a - B
            if rva in stops:
                u.emu_stop()
            elif calls and rva in calls:
                sp = u.reg_read(UC_X86_REG_RSP)
                assert sp == SP - 8 and sp % 16 == 8, hex(rva)
                ret = read(u, sp, 8)
                calls[rva](u)
                put(u, [(UC_X86_REG_RIP, ret), (UC_X86_REG_RSP, sp + 8)])

        h = u.hook_add(UC_HOOK_CODE, hook)
        u.emu_start(B + start, 0, count=4000)
        u.hook_del(h)
        where = u.reg_read(UC_X86_REG_RIP) - B
        assert where in stops, hex(where)
        assert all(u.reg_read(r) == v for r, v in keep.items()), (hex(start), hex(where))
        return where

    def operations(name, site, out, *, count=2, owner=1, capture=100,
                   alt=(2, 100, 0x12), mode=2, ordered=0, defending=0, index=0, assigned=0):
        u = make()
        first, other = G + 0x32000, G + 0x33000
        put(u, [(UC_X86_REG_RBX, first if site == 0xe4c23 else assigned),
                (UC_X86_REG_R12, assigned), (UC_X86_REG_R14, 1), (UC_X86_REG_XMM11, fx(99.9))])
        write(u, B + 0x7edff8, mode); write(u, B + 0x7f3898, count)
        write(u, FRAME - 0x28, 1); write(u, FRAME - 0x7c, ordered, 1); write(u, SP + 0x70, defending, 1)
        write(u, BOT + 0x28, index & 0xffffffff); write(u, SP + 0x78, assigned)
        write(u, B + 0xcb08f8, 900, 8)
        for i, (ptr, own, progress, flags) in enumerate(((first, owner, capture, 0x12), (other, *alt))):
            slot = B + 0x3145a0 + i * 56
            write(u, slot, ptr, 8); write(u, slot + 0x34, 1, 1)
            write(u, ptr + 0x180, own); write(u, ptr + 0x2ec, fx(progress)); write(u, ptr + 0x2fc, flags, 1)
        traces = []

        def arg(v):
            return v.reg_read(UC_X86_REG_RCX)

        def reset(v):
            traces.append((v.reg_read(UC_X86_REG_RCX), v.reg_read(UC_X86_REG_RDX)))
            write(v, BOT + 0x28, 0xffffffff)

        def report(v):
            traces.append(("expired", v.reg_read(UC_X86_REG_RDX), v.reg_read(UC_X86_REG_R8D)))

        mocks = {
            0x40c50: lambda v: put(v, [(UC_X86_REG_RAX, read(v, arg(v), 1))]),
            0x40dd0: lambda v: put(v, [(UC_X86_REG_RAX, read(v, arg(v)))]),
            0x40e50: lambda v: put(v, [(UC_X86_REG_XMM0, read(v, arg(v)))]),
            0x117f70: reset,
            0xc57e0: report,
        }
        end = run(u, site, {0xe4b95, 0xe4ba7, 0xe4be4, 0xe4c29, 0xe4c9e}, mocks, (UC_X86_REG_R12,))
        assert end == out, (name, hex(end), hex(out))
        if end == 0xe4c9e and not ordered:
            assert traces[-1] == (17, 0)
            assert read(u, BOT + 0xf50, 8) == 900
            assert read(u, BOT + 0x28) == 0xffffffff
        if site == 0xe4c23 and out == 0xe4c9e and not ordered:
            assert traces[0] == ("expired", 17, index)
            assert read(u, SP + 0x78) == (0xffffffff if assigned == index else assigned)
        assert u.reg_read(UC_X86_REG_R12) == (
            0xffffffff if site == 0xe4c23 and out == 0xe4c9e and not ordered and assigned == index else assigned)
        if end == 0xe4b95:
            assert read(u, SP + 0x78) == assigned
            assert bool(u.reg_read(UC_X86_REG_EFLAGS) & 64) == (assigned == index)
        if end == 0xe4be4:
            assert bool(u.reg_read(UC_X86_REG_EFLAGS) & 128) == (index < 0)
        print("front", name)

    operations("capture → native replan with live next objective", 0xe4c23, 0xe4c9e)
    operations("contested friendly alternative", 0xe4c23, 0xe4c9e, alt=(1, 70, 0x12))
    operations("different valid assignment kept on expiry", 0xe4c23, 0xe4c9e, assigned=1)
    operations("zero candidates during switch: keep active safe path", 0xe4c23, 0xe4c29, count=0)
    operations("inactive next phase point", 0xe4c23, 0xe4c29, alt=(2, 100, 0x02))
    operations("all candidates fully friendly", 0xe4c23, 0xe4c29, alt=(1, 100, 0x12))
    operations("current capture incomplete", 0xe4c23, 0xe4c29, capture=99.5)
    operations("defender", 0xe4c23, 0xe4c29, defending=1)
    operations("manual order", 0xe4c23, 0xe4c9e, ordered=1)
    operations("other game mode", 0xe4c23, 0xe4c29, mode=1)
    operations("stale native squad assignment cannot reset the new route", 0xe4b8e, 0xe4ba7, index=1)
    operations("legitimate contested squad assignment", 0xe4b8e, 0xe4b95, capture=99.5)
    operations("reloaded table rejects stale index", 0xe4bde, 0xe4c9e, index=9)
    operations("no old objective preserves native flags", 0xe4bde, 0xe4be4, index=-1)

    def sample(u, seconds, before, after):
        put(u, [(UC_X86_REG_XMM2, fx(seconds)), (UC_X86_REG_XMM1, fx(after)),
                (UC_X86_REG_XMM12, 0)])
        write(u, BOT + 0x1008, fx(before))
        end = run(u, 0xe8b16, {0xe8824, 0xe8b7c})
        return end, read(u, FRAME + 0xa1, 1)

    u = make()
    assert sample(u, .60, 10, 10) == (0xe8824, 0)
    assert sample(u, .65, 10, 10) == (0xe8b7c, 0)
    assert sample(u, .65, 10, 10) == (0xe8b7c, 0)
    assert sample(u, .65, 10, 10) == (0xe8b7c, 1)
    assert sample(u, .65, 10, 9.70) == (0xe8b7c, 0)
    assert read(u, BOT + 0xf4c) == 0
    print("recovery sample gate → repeated stalls → genuine approach resets timer")

    for crossed, delay in ((False, 12), (True, 3)):
        u = make()
        put(u, [(UC_X86_REG_RSI, int(crossed)), (UC_X86_REG_R13, 17)])
        seen = []

        def repath(v):
            seen.append((v.reg_read(UC_X86_REG_RCX), v.reg_read(UC_X86_REG_RDX)))

        assert run(u, 0xf51bf, {0xf51d7}, {0xb2f70: repath}) == 0xf51d7 and seen == [(17, delay)]
        print("vault native repath", crossed, delay)

    for failures, expected in ((0, 0x13e32c), (1, 0x13e32c), (2, 0x13dc49)):
        u = make()
        # The calibration branch is evaluated inside its native nav frame.
        at = 0x13dc3a
        u.reg_write(UC_X86_REG_RBX, B); u.reg_write(UC_X86_REG_R15, 0)
        write(u, B + 0x331098, failures)
        dest = run(u, at, {0x13e32c, 0x13dc49})
        assert dest == expected, (failures, hex(dest))
        print("repeat failure threshold", failures, hex(dest))

    for attempt, want in ((0, 1.5707963), (1, -1.5707963), (2, 2.3561945), (3, -2.3561945)):
        u = make()
        put(u, [(UC_X86_REG_RBX, B), (UC_X86_REG_R15, 0), (UC_X86_REG_R12, 1), (UC_X86_REG_RDI, 100)])
        write(u, B + 0x331238, attempt)
        seen = []

        def trig(v):
            seen.append(unpack("<f", v.reg_read(UC_X86_REG_XMM0).to_bytes(16, "little")[:4])[0])

        run(u, 0x13dd3c, {0x13dde9}, {0x1eb560: trig}, (UC_X86_REG_R13, *xmms))
        assert len(seen) == 1 and abs(seen[0] - want) < 1e-6
    print("repeat detour angle order: +90, -90, +135, -135")

    u = make()
    write(u, B + 0xcb08f8, 900, 8)
    write(u, BOT + 0x2c, 1, 8)
    run(u, 0xe9480, {0xe5fa4})
    assert read(u, BOT + 0xf50, 8) == 908 and read(u, BOT + 0x2c, 8) == 0
    print("native obstruction clears old path cursor and schedules tick + 8")


if __name__ == "__main__":
    main()
