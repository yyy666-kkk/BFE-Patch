#!/usr/bin/env python3
"""定位模组 corridor_gate 目标坐标的来源（只读内存扫描，不写进程）。

背景：凡尔登行动里进攻方 30 名 AI 挤在约 (-200,80,-224) 的碉堡区，
模组日志中的 corridor_gate target 固定在 (-204.76, 85.23, -233.99)，
比 AI 站位高约 3.3 米，够不到。本脚本判断该坐标来自：
  1) 模组（手动映射，不在模块列表里）的镜像内 -> 给出 RVA，可做成运行期补丁
  2) 进程私有内存/地图运行期数据 -> 来自地图 EBX，需换工具链改

模组镜像基址取自游戏目录 bf1bot_patch.log 里的 "module=XXXXXXXXXXXXXXXX" 行。

用法（游戏运行中）：
    python scan_corridor_gate.py                # 自动读最新 runtime 日志的 gate 目标并扫描
    python scan_corridor_gate.py --wait         # 等 BF1OFFLINE.exe 启动后再扫描
    python scan_corridor_gate.py --deep         # 镜像没命中时再扫私有内存（慢）
    python scan_corridor_gate.py --target -204.76 85.23 -233.99
    python scan_corridor_gate.py --self-test    # 不连游戏，只验证匹配逻辑

只读：仅 PROCESS_VM_READ + PROCESS_QUERY_INFORMATION，绝不写目标进程。
"""

import argparse
import ctypes
import ctypes.wintypes as wintypes
import re
import struct
import sys
import time
from collections import Counter
from pathlib import Path

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
MAX_PATH = 260
MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100
GAME_DIR = Path("F:/SteamLibrary/steamapps/common/Battlefield 1")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * MAX_PATH)]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("GlblcntUsage", wintypes.DWORD),
                ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", wintypes.DWORD), ("hModule", wintypes.HMODULE),
                ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * MAX_PATH)]


class MEMORY_BASIC_INFORMATION64(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_ulonglong), ("AllocationBase", ctypes.c_ulonglong),
                ("AllocationProtect", wintypes.DWORD), ("__alignment1", wintypes.DWORD),
                ("RegionSize", ctypes.c_ulonglong), ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("__alignment2", wintypes.DWORD)]


def _setup():
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
    kernel32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    kernel32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.ReadProcessMemory.restype = wintypes.BOOL
    kernel32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_size_t,
                                           ctypes.POINTER(ctypes.c_size_t)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    kernel32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                        ctypes.POINTER(MEMORY_BASIC_INFORMATION64),
                                        ctypes.c_size_t]


def find_process(name):
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        raise OSError("CreateToolhelp32Snapshot failed")
    try:
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return None
        while True:
            if entry.szExeFile.lower() == name.lower():
                return entry.th32ProcessID
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                return None
    finally:
        kernel32.CloseHandle(snapshot)


def list_modules(pid):
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if snapshot == wintypes.HANDLE(-1).value:
        raise OSError("CreateToolhelp32Snapshot(SNAPMODULE) failed")
    out = []
    try:
        entry = MODULEENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel32.Module32FirstW(snapshot, ctypes.byref(entry)):
            return out
        while True:
            out.append((entry.szModule, int(entry.modBaseAddr or 0), int(entry.modBaseSize)))
            if not kernel32.Module32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)
    return out


def open_for_read(pid):
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        raise OSError("OpenProcess failed (err=%d)。游戏若以管理员启动，请同样以管理员运行本脚本。"
                      % ctypes.get_last_error())
    return handle


def read_mem(handle, address, size):
    buffer = ctypes.create_string_buffer(size)
    read = ctypes.c_size_t(0)
    if not kernel32.ReadProcessMemory(handle, ctypes.c_void_p(address), buffer, size,
                                      ctypes.byref(read)):
        return None
    return buffer.raw[:read.value]


def find_triples(buffer, base, target, tolerance=0.03):
    """4 字节对齐的 float32 三元组搜索（含容差），适合几 MB 的镜像。"""
    count = len(buffer) // 4
    if count < 3:
        return []
    values = struct.unpack("<%df" % count, buffer[:count * 4])
    tx, ty, tz = target
    hits = []
    for i in range(count - 2):
        if (abs(values[i] - tx) < tolerance and abs(values[i + 1] - ty) < tolerance
                and abs(values[i + 2] - tz) < tolerance):
            hits.append((base + i * 4, values[max(0, i - 3):i + 6]))
    return hits


def find_triples_fast(buffer, base, target, tolerance=0.03):
    """先按高 2 字节做 C 级 find 预筛，再校验；用于 GB 级私有内存。"""
    tx, ty, tz = target
    candidates = set()
    for value in (tx - tolerance, tx, tx + tolerance):
        try:
            prefix = struct.pack("<f", value)[2:4]
        except (struct.error, OverflowError):
            continue
        start = 0
        while True:
            index = buffer.find(prefix, start)
            if index < 0:
                break
            for offset in (index - 2, index + 2):
                if offset >= 0 and offset + 12 <= len(buffer):
                    candidates.add(offset)
            start = index + 1
    hits = []
    for offset in sorted(candidates):
        if offset % 4:
            continue
        x, y, z = struct.unpack_from("<fff", buffer, offset)
        if abs(x - tx) < tolerance and abs(y - ty) < tolerance and abs(z - tz) < tolerance:
            hits.append((base + offset, (x, y, z)))
    return hits


def find_triples_wide(buffer, base, target, tolerance=0.03):
    """8 字节对齐的 float64 三元组搜索（部分地图数据用双精度）。"""
    count = len(buffer) // 8
    if count < 3:
        return []
    values = struct.unpack("<%dd" % count, buffer[:count * 8])
    tx, ty, tz = target
    hits = []
    for i in range(count - 2):
        if (abs(values[i] - tx) < tolerance and abs(values[i + 1] - ty) < tolerance
                and abs(values[i + 2] - tz) < tolerance):
            hits.append((base + i * 8, (values[i], values[i + 1], values[i + 2])))
    return hits


def parse_gate_targets(log_path, limit=8):
    pattern = re.compile(r"corridor_gate .*target=([-\d.]+),([-\d.]+),([-\d.]+)")
    counter = Counter()
    with open(log_path, "rb") as handle:
        for line in handle:
            match = pattern.search(line.decode("utf-8", "replace"))
            if match:
                counter[(float(match.group(1)), float(match.group(2)),
                         float(match.group(3)))] += 1
    return [item for item, _ in counter.most_common(limit)]


def newest_runtime_log():
    root = GAME_DIR / "reports"
    if not root.is_dir():
        root = Path.cwd() / "reports"
    logs = sorted(root.glob("runtime_*.log"), key=lambda p: p.stat().st_mtime)
    return logs[-1] if logs else None


def parse_module_base(patch_log, pid=None):
    """取 bf1bot_patch.log 里 module=<base> 的基址（模组为手动映射，不进模块列表）。"""
    pattern = re.compile(r"pid=(\d+)\] module=([0-9A-Fa-f]{16})")
    found = None
    try:
        with open(patch_log, "rb") as handle:
            for line in handle:
                match = pattern.search(line.decode("utf-8", "replace"))
                if match and (pid is None or int(match.group(1)) == pid):
                    found = int(match.group(2), 16)
    except OSError:
        return None
    return found


def read_pe_image_size(handle, base):
    head = read_mem(handle, base, 0x1000)
    if not head or head[:2] != b"MZ":
        return None
    e_lfanew = struct.unpack_from("<I", head, 0x3C)[0]
    if e_lfanew + 0x58 > len(head) or head[e_lfanew:e_lfanew + 4] != b"PE" + b"\0\0":
        return None
    size = struct.unpack_from("<I", head, e_lfanew + 0x18 + 0x38)[0]
    return size if 0x1000 <= size <= 0x10000000 else None


def show_hits(label, hits, base):
    for address, context in hits[:8]:
        if isinstance(context, tuple):
            text = "(%g, %g, %g)" % context
        else:
            text = ", ".join("%.2f" % v for v in context)
        print("       %s RVA=0x%08X  上下文=%s" % (label, address - base, text))


def scan_region(handle, label, base, size, targets, tolerance, fast=False):
    data = read_mem(handle, base, size)
    if data is None:
        print("    [跳过] %s 读取失败" % label)
        return []
    found = []
    for target in targets:
        hits = (find_triples_fast if fast else find_triples)(data, base, target, tolerance)
        if not hits and not fast:
            hits = find_triples_wide(data, base, target, tolerance)
        if hits:
            print("    命中 (%g, %g, %g) 于 %s  %d 处" % (target + (label, len(hits))))
            show_hits("", hits, base)
            found.extend((label, target, hit[0]) for hit in hits)
    return found


def scan_private(handle, targets, tolerance, budget):
    address = 0x10000
    deadline = time.time() + budget
    found = []
    info = MEMORY_BASIC_INFORMATION64()
    scanned = 0
    while address < 0x7FFFFFFFFFFF and time.time() < deadline:
        if kernel32.VirtualQueryEx(handle, ctypes.c_void_p(address), ctypes.byref(info),
                                   ctypes.sizeof(info)) == 0:
            break
        size = int(info.RegionSize)
        if (info.State == MEM_COMMIT and not (info.Protect & (PAGE_NOACCESS | PAGE_GUARD))
                and info.Type == MEM_PRIVATE and 0 < size <= 256 * 1024 * 1024):
            found.extend(scan_region(handle, "私有内存 0x%X" % address, address, size,
                                     targets, tolerance, fast=True))
            scanned += size
        address = int(info.BaseAddress) + size
    print("  私有内存已扫描 %.0f MB（预算 %.0f 秒）" % (scanned / 1048576.0, budget))
    return found


def self_test():
    import array
    target = (-204.76, 85.23, -233.99)
    values = array.array("f", [0.0, 0.0, -204.75999, 85.230004, -233.99001, 1.0, 2.0])
    buffer = values.tobytes()
    hits = find_triples(buffer, 0x10000000, target)
    assert len(hits) == 1, hits
    fast = find_triples_fast(buffer, 0x10000000, target)
    assert len(fast) == 1 and fast[0][0] == hits[0][0], (fast, hits)
    assert not find_triples(bytearray(64), 0x20000000, target)
    print("  self-test: 精确匹配与快速匹配结果一致，RVA=0x%X" % (hits[0][0] - 0x10000000))
    log = GAME_DIR / "bf1bot_patch.log"
    if log.is_file():
        base = parse_module_base(log)
        print("  self-test: 从补丁日志读到模块基址 = %s" % (hex(base) if base else "未找到"))
    print("  self-test: PASS")


def main(argv=None):
    _setup()
    parser = argparse.ArgumentParser(description="只读扫描进程，定位 corridor_gate 坐标来源")
    parser.add_argument("--process", default="BF1OFFLINE.exe")
    parser.add_argument("--module", default="bf1bot.dll")
    parser.add_argument("--module-base", help="手动指定模组镜像基址（十六进制）")
    parser.add_argument("--patch-log", default=str(GAME_DIR / "bf1bot_patch.log"))
    parser.add_argument("--target", nargs=3, type=float, action="append", help="坐标 x y z，可重复")
    parser.add_argument("--log", help="从该 runtime 日志提取 corridor_gate 目标")
    parser.add_argument("--tolerance", type=float, default=0.03)
    parser.add_argument("--deep", action="store_true", help="镜像未命中时扫描私有内存")
    parser.add_argument("--budget", type=float, default=120.0, help="--deep 时间预算（秒）")
    parser.add_argument("--wait", action="store_true", help="等待游戏启动后再扫描")
    parser.add_argument("--wait-seconds", type=float, default=1800.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        self_test()
        return 0

    targets = [tuple(t) for t in (args.target or [])]
    if not targets and args.log:
        targets = parse_gate_targets(args.log)
        print("从 %s 提取 gate 目标 %d 个" % (args.log, len(targets)))
    if not targets:
        log = newest_runtime_log()
        if log:
            targets = parse_gate_targets(log)
            print("自动使用最新日志 %s，提取 gate 目标 %d 个" % (log.name, len(targets)))
    if not targets:
        targets = [(-204.76, 85.23, -233.99)]
        print("没有日志可用，使用已知目标 (-204.76, 85.23, -233.99)")

    pid = find_process(args.process)
    waited = 0.0
    while pid is None and args.wait and waited < args.wait_seconds:
        time.sleep(2.0)
        waited += 2.0
        pid = find_process(args.process)
        if int(waited) % 30 == 0 and waited:
            print("  等待 %s 启动… 已等 %.0f 秒" % (args.process, waited))
    if pid is None:
        print("未找到进程 %s。请先进图，或用 --wait 让它等。" % args.process)
        return 2

    print("已找到 %s (PID %d)" % (args.process, pid))
    handle = open_for_read(pid)
    try:
        modules = list_modules(pid)
        print("模块总数 %d" % len(modules))
        interesting = [(n, b, s) for n, b, s in modules
                       if n.lower() in (args.module.lower(), "2042lsx.dll",
                                        args.process.lower())]
        for name, base, size in interesting:
            print("  %-22s base=0x%X size=0x%X" % (name, base, size))
        has_mod = any(n.lower() == args.module.lower() for n, _, _ in interesting)
        if not has_mod:
            print("  注意：%s 不在模块列表里（模组为手动映射），改用补丁日志里的基址。" % args.module)
        print()
        hits = []
        print("=== 在模组镜像里搜索 gate 坐标 ===")
        mod_base = int(args.module_base, 16) if args.module_base else parse_module_base(
            args.patch_log, pid)
        if mod_base:
            image_size = read_pe_image_size(handle, mod_base) or 0x800000
            print("  模组基址 0x%X，镜像大小 0x%X" % (mod_base, image_size))
            hits.extend(scan_region(handle, "模组镜像", mod_base, image_size, targets,
                                    args.tolerance))
        else:
            print("  无法确定模组基址：补丁日志里没有该 PID 的 module= 行，也没给 --module-base")
        for name, base, size in interesting:
            if name.lower() != args.module.lower():
                hits.extend(scan_region(handle, name, base, size, targets, args.tolerance))
        if not hits:
            print("  未在模组镜像/已加载模块里命中。")
            if args.deep:
                print()
                print("=== 扫描私有内存（预算 %.0f 秒）===" % args.budget)
                hits.extend(scan_private(handle, targets, args.tolerance, args.budget))
            else:
                print("  可加 --deep 扫描私有内存进一步确认；若仍无命中，坐标来自地图 EBX。")
        else:
            print()
            print("  结论：坐标在内存镜像内，可用上面的 RVA 做成运行期补丁。")
        return 0 if hits else 1
    finally:
        kernel32.CloseHandle(handle)


if __name__ == "__main__":
    sys.exit(main())
