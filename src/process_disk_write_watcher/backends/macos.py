from __future__ import annotations

import ctypes
import platform
import struct
import time

from process_disk_write_watcher.backends.base import ProcessIoBackend
from process_disk_write_watcher.models import ProcessIdentity, ProcessSample, ProcessSnapshot

PROC_ALL_PIDS = 1
PROC_PIDPATHINFO_MAXSIZE = 4096
RUSAGE_INFO_V4 = 4


RUSAGE_BUFFER_SIZE = 512
RUSAGE_START_ABSTIME_OFFSET = 16 + (8 * 8)
RUSAGE_DISK_READ_OFFSET = 16 + (16 * 8)
RUSAGE_DISK_WRITE_OFFSET = RUSAGE_DISK_READ_OFFSET + 8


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
                usage = ctypes.create_string_buffer(RUSAGE_BUFFER_SIZE)
                result = self._libproc.proc_pid_rusage(pid, RUSAGE_INFO_V4, usage)
                if result != 0:
                    inaccessible += 1
                    continue
                start_abstime = struct.unpack_from("Q", usage.raw, RUSAGE_START_ABSTIME_OFFSET)[0]
                read_bytes = struct.unpack_from("Q", usage.raw, RUSAGE_DISK_READ_OFFSET)[0]
                write_bytes = struct.unpack_from("Q", usage.raw, RUSAGE_DISK_WRITE_OFFSET)[0]
                name = self._process_name(pid) or f"pid-{pid}"
                path = self._process_path(pid)
                identity = ProcessIdentity(
                    pid=pid,
                    create_time=float(start_abstime) if start_abstime else None,
                    process_name=name,
                    executable_path=path,
                )
                samples.append(
                    ProcessSample(
                        timestamp=timestamp,
                        platform="macos",
                        identity=identity,
                        read_bytes_total=int(read_bytes),
                        write_bytes_total=int(write_bytes),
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
