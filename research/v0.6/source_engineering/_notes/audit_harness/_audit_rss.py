import ctypes, ctypes.wintypes as wt
class PMC(ctypes.Structure):
    _fields_=[("cb",wt.DWORD),("PageFaultCount",wt.DWORD),
              ("PeakWorkingSetSize",ctypes.c_size_t),("WorkingSetSize",ctypes.c_size_t),
              ("QuotaPeakPagedPoolUsage",ctypes.c_size_t),("QuotaPagedPoolUsage",ctypes.c_size_t),
              ("QuotaPeakNonPagedPoolUsage",ctypes.c_size_t),("QuotaNonPagedPoolUsage",ctypes.c_size_t),
              ("PagefileUsage",ctypes.c_size_t),("PeakPagefileUsage",ctypes.c_size_t)]
k32=ctypes.WinDLL("kernel32", use_last_error=True)
k32.GetCurrentProcess.restype=ctypes.c_void_p
k32.K32GetProcessMemoryInfo.argtypes=[ctypes.c_void_p, ctypes.POINTER(PMC), wt.DWORD]
k32.K32GetProcessMemoryInfo.restype=ctypes.c_int
def rss():
    p=PMC(); p.cb=ctypes.sizeof(PMC)
    ok=k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(p), p.cb)
    return (ok, p.WorkingSetSize/1048576)
print(rss())
b=bytearray(300*1024*1024)
print(rss())
