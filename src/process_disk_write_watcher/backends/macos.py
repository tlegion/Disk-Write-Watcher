from __future__ import annotations

import ctypes
import platform
import time

from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.models import ProcessIdentity, ProcessSample, ProcessSnapshot

PROC_ALL_PIDS = 1
PROC_PIDPATHINFO_MAXSIZE = 4096
RUSAGE_INFO_V4 = 4


class RUsageInfoV4(ctypes.Structure):
    """Named prefix of Darwin's rusage_info_v4 with padding for later fields."""

    _fields_ = [
        ("ri_uuid", ctypes.c_uint8 * 16),
        ("ri_user_time", ctypes.c_uint64),
        ("ri_system_time", ctypes.c_uint64),
        ("ri_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_interrupt_wkups", ctypes.c_uint64),
        ("ri_pageins", ctypes.c_uint64),
        ("ri_wired_size", ctypes.c_uint64),
        ("ri_resident_size", ctypes.c_uint64),
        ("ri_phys_footprint", ctypes.c_uint64),
        ("ri_proc_start_abstime", ctypes.c_uint64),
        ("ri_proc_exit_abstime", ctypes.c_uint64),
        ("ri_child_user_time", ctypes.c_uint64),
        ("ri_child_system_time", ctypes.c_uint64),
        ("ri_child_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_child_interrupt_wkups", ctypes.c_uint64),
        ("ri_child_pageins", ctypes.c_uint64),
        ("ri_child_elapsed_abstime", ctypes.c_uint64),
        ("ri_diskio_bytesread", ctypes.c_uint64),
        ("ri_diskio_byteswritten", ctypes.c_uint64),
        ("_reserved", ctypes.c_uint8 * 256),
    ]


class MacOSBackend(ProcessIoBackend):
    def __init__(self) -> None:
        if platform.system() != "Darwin":
            raise RuntimeError("MacOSBackend is only available on Darwin")
        self._libproc = ctypes.CDLL("libproc.dylib", use_errno=True)
        self._libproc.proc_listpids.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int]
        self._libproc.proc_listpids.restype = ctypes.c_int
        self._libproc.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        self._libproc.proc_pidpath.restype = ctypes.c_int
        self._libproc.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        self._libproc.proc_name.restype = ctypes.c_int
        self._libproc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        self._libproc.proc_pid_rusage.restype = ctypes.c_int

    def sample(self) -> ProcessSnapshot:
        timestamp = time.time()
        pids = self._list_pids()
        samples: list[ProcessSample] = []
        skipped = 0
        inaccessible = 0

        for pid in pids:
            if pid <= 0:
                continue
            try:
                usage = RUsageInfoV4()
                result = self._libproc.proc_pid_rusage(pid, RUSAGE_INFO_V4, ctypes.byref(usage))
                if result != 0:
                    inaccessible += 1
                    continue
                name = self._process_name(pid) or f"pid-{pid}"
                path = self._process_path(pid)
                # This is Darwin absolute time, not Unix wall-clock create time.
                # It is used only as a stable process-instance key for PID reuse.
                create_time_key = float(usage.ri_proc_start_abstime) if usage.ri_proc_start_abstime else None
                identity = ProcessIdentity(
                    pid=pid,
                    create_time=create_time_key,
                    process_name=name,
                    executable_path=path,
                )
                samples.append(
                    ProcessSample(
                        timestamp=timestamp,
                        platform="macos",
                        identity=identity,
                        read_bytes_total=int(usage.ri_diskio_bytesread),
                        write_bytes_total=int(usage.ri_diskio_byteswritten),
                    )
                )
            except OSError:
                inaccessible += 1
            except Exception:
                skipped += 1

        return ProcessSnapshot(
            timestamp=timestamp,
            platform="macos",
            samples=tuple(samples),
            successful_count=len(samples),
            skipped_count=skipped,
            inaccessible_count=inaccessible,
            metadata={"backend": "libproc"},
        )

    def _list_pids(self) -> list[int]:
        count = self._libproc.proc_listpids(PROC_ALL_PIDS, 0, None, 0)
        if count <= 0:
            return []
        pid_capacity = (count // ctypes.sizeof(ctypes.c_int)) + 1024
        buffer = (ctypes.c_int * pid_capacity)()
        bytes_returned = self._libproc.proc_listpids(
            PROC_ALL_PIDS,
            0,
            buffer,
            ctypes.sizeof(buffer),
        )
        if bytes_returned <= 0:
            return []
        pid_count = bytes_returned // ctypes.sizeof(ctypes.c_int)
        return [int(buffer[i]) for i in range(pid_count) if buffer[i]]

    def _process_name(self, pid: int) -> str | None:
        buffer = ctypes.create_string_buffer(256)
        result = self._libproc.proc_name(pid, buffer, ctypes.sizeof(buffer))
        if result <= 0:
            return None
        return buffer.value.decode("utf-8", errors="replace")

    def _process_path(self, pid: int) -> str | None:
        buffer = ctypes.create_string_buffer(PROC_PIDPATHINFO_MAXSIZE)
        result = self._libproc.proc_pidpath(pid, buffer, ctypes.sizeof(buffer))
        if result <= 0:
            return None
        return buffer.value.decode("utf-8", errors="replace")
