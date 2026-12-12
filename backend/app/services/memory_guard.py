from __future__ import annotations

"""
Render 512 MB Memory Guard & Live RSS Telemetry
-----------------------------------------------
Prevents memory leaks and glibc arena RSS creep on constrained Linux containers
(e.g., Render Free/Starter 512 MB instances):
  - Reports live process RSS & Peak RSS (VmRSS / VmHWM from /proc/self/status)
  - Auto-unloads heavy RapidOCR ONNX models after download/batch/publish jobs
  - Clears transient perceptual hash caches, runs gc.collect(), and calls Linux
    glibc `malloc_trim(0)` so freed memory pages return to the OS immediately.
"""

import ctypes
import gc
import logging
import os
import sys
from pathlib import Path
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


def _read_linux_proc_memory_mb() -> tuple[float, float]:
    """Reads VmRSS and VmHWM (peak RSS) in MiB from /proc/self/status on Linux."""
    status_path = Path("/proc/self/status")
    if not status_path.exists():
        return 0.0, 0.0
    rss_kb = 0.0
    hwm_kb = 0.0
    try:
        for line in status_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2:
                    rss_kb = float(parts[1])
            elif line.startswith("VmHWM:"):
                parts = line.split()
                if len(parts) >= 2:
                    hwm_kb = float(parts[1])
    except Exception:
        return 0.0, 0.0
    return round(rss_kb / 1024.0, 1), round(hwm_kb / 1024.0, 1)


def _read_windows_memory_mb() -> tuple[float, float]:
    """Best-effort Working Set MiB on Windows via ctypes GetProcessMemoryInfo."""
    try:
        import ctypes.wintypes as wt

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wt.DWORD),
                ("PageFaultCount", wt.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        hproc = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(hproc, ctypes.byref(counters), counters.cb):
            return (
                round(counters.WorkingSetSize / (1024 * 1024), 1),
                round(counters.PeakWorkingSetSize / (1024 * 1024), 1),
            )
    except Exception:
        pass
    return 0.0, 0.0


def get_memory_stats() -> dict[str, Any]:
    if sys.platform == "linux":
        rss_mb, peak_mb = _read_linux_proc_memory_mb()
    elif sys.platform == "win32":
        rss_mb, peak_mb = _read_windows_memory_mb()
    else:
        rss_mb, peak_mb = 0.0, 0.0

    try:
        from app.services.watermark_guard import is_ocr_loaded

        ocr_loaded = is_ocr_loaded()
    except Exception:
        ocr_loaded = False

    return {
        "rss_mb": rss_mb,
        "peak_rss_mb": peak_mb,
        "low_memory_mode": bool(settings.low_memory_mode),
        "ocr_loaded": ocr_loaded,
        "pid": os.getpid(),
    }


def _linux_malloc_trim() -> None:
    if sys.platform != "linux":
        return
    try:
        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:
        pass


def reclaim_memory(reason: str = "", *, release_ocr: bool = False) -> dict[str, Any]:
    """
    Aggressively releases transient caches, optionally unloads RapidOCR ONNX models,
    runs full Python GC, and trims Linux glibc heap arenas back to the OS.
    """
    if release_ocr:
        try:
            from app.services.watermark_guard import release_ocr_engine

            release_ocr_engine()
        except Exception:
            pass

    try:
        from app.services.dedupe import clear_hash_cache

        clear_hash_cache()
    except Exception:
        pass

    gc.collect()
    _linux_malloc_trim()
    stats = get_memory_stats()
    if reason:
        logger.info(
            "Memory reclaimed (%s): rss=%.1f MiB, peak=%.1f MiB, ocr_loaded=%s",
            reason,
            stats["rss_mb"],
            stats["peak_rss_mb"],
            stats["ocr_loaded"],
        )
    return stats
