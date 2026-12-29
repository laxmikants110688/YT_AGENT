"""Launch a Studio worker inside an independently cancellable process tree."""

import os
import signal
import subprocess
import sys
from pathlib import Path


class WindowsJob:
    def __init__(self, process):
        import ctypes
        from ctypes import wintypes

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.AssignProcessToJobObject.restype = wintypes.BOOL
        self.api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.api.TerminateJobObject.restype = wintypes.BOOL
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def terminate(self):
        import ctypes

        if not self.api.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class PosixGroup:
    def __init__(self, process):
        self.pid = process.pid

    def terminate(self):
        os.killpg(self.pid, signal.SIGKILL)

    def close(self):
        pass


def _create_group(process):
    return WindowsJob(process) if os.name == "nt" else PosixGroup(process)


def start(command, *, cwd, env, log):
    launcher = Path(__file__).resolve()
    python = getattr(sys, "_base_executable", sys.executable)
    options = {} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(
        [python, "-u", str(launcher), *command], cwd=cwd, env=env,
        stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, **options,
    )
    group = None
    try:
        group = _create_group(process)
        process.stdin.write(b"start\n")
        process.stdin.close()
        return process, group
    except (OSError, ValueError):
        if group is not None:
            try:
                group.terminate()
            finally:
                group.close()
        else:
            process.kill()
        process.wait()
        raise


if __name__ == "__main__":
    if sys.stdin.buffer.readline() != b"start\n" or len(sys.argv) < 2:
        sys.exit("Studio worker was not authorized to start.")
    sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL))
