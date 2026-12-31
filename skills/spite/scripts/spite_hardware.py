"""Best-effort hardware inventory with no host names or device IDs."""
import csv
import os
import platform
import subprocess


def ram():
    if os.name == "nt":
        import ctypes
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("rest", ctypes.c_uint64 * 6)]
        value = Memory()
        value.length = ctypes.sizeof(value)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
            return value.total // 1048576
    else:
        try:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 1048576
        except (ValueError, AttributeError, OSError):
            pass
    return None


def hardware():
    gpus = []
    try:
        text = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
             "--format=csv,noheader,nounits"], text=True, timeout=4, stderr=subprocess.DEVNULL)
        for name, total, free, driver in csv.reader(text.splitlines(), skipinitialspace=True):
            gpus.append(dict(name=name, total_mib=int(total), free_mib=int(free), driver=driver))
    except (OSError, ValueError, subprocess.SubprocessError, csv.Error):
        pass
    return dict(system=platform.system(), machine=platform.machine(), cpu_count=os.cpu_count(),
                ram_mib=ram(), gpus=gpus)
