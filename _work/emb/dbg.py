# -*- coding: utf-8 -*-
"""调试 RSS 读取 + 模型缓存目录大小 + 规则基线为何 top1 偏高"""
import sys, os, ctypes, traceback
sys.stdout.reconfigure(encoding="utf-8")
from pathlib import Path

print("--- 1) ctypes GetProcessMemoryInfo ---")
try:
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    h = k32.GetCurrentProcess()
    ok = psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
    print("via WinDLL ok=", ok, "RSS(MB)=", round(pmc.WorkingSetSize / 1048576, 1), "err=", ctypes.get_last_error())
    # 原始 windll 写法复现
    pmc2 = PMC(); pmc2.cb = ctypes.sizeof(PMC)
    ok2 = ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),
                                                  ctypes.byref(pmc2), pmc2.cb)
    print("via windll ok=", ok2, "RSS(MB)=", round(pmc2.WorkingSetSize / 1048576, 1))
except Exception:
    traceback.print_exc()

print("--- 2) 缓存目录大小拆分 ---")
base = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface")) / "hub" / \
    "models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2"
for sub in ("blobs", "snapshots", "refs"):
    tot = 0; n = 0
    d = base / sub
    if d.is_dir():
        for p in d.rglob("*"):
            if p.is_file():
                tot += p.stat().st_size; n += 1
    print("  %-10s files=%-4d MB=%.1f" % (sub, n, tot / 1048576))
tot = sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
print("  total(含 .no_exist 等) MB=%.1f" % (tot / 1048576))
for p in sorted((base / "snapshots").rglob("*")):
    if p.is_file():
        print("   ", p.relative_to(base), round(p.stat().st_size / 1048576, 1), "MB")
