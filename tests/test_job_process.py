import ctypes
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import job_process


@unittest.skipUnless(os.name == "nt", "Windows job-object integration test")
class WorkerProcessTests(unittest.TestCase):
    def test_cancellation_stops_worker_and_descendant(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "worker.py"
            pidfile = root / "pids.txt"
            script.write_text(
                "import os, subprocess, sys, time\n"
                "from pathlib import Path\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "Path(sys.argv[1]).write_text(f'{os.getpid()} {child.pid}')\n"
                "time.sleep(60)\n", encoding="utf-8",
            )
            with (root / "log.txt").open("w") as log:
                process, group = job_process.start(
                    [sys.executable, str(script), str(pidfile)], cwd=root, env=os.environ.copy(), log=log
                )
                handles = []
                try:
                    deadline = time.monotonic() + 15
                    while not pidfile.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(pidfile.exists(), "Worker did not start.")
                    api = ctypes.WinDLL("kernel32", use_last_error=True)
                    api.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
                    api.OpenProcess.restype = ctypes.c_void_p
                    api.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
                    api.WaitForSingleObject.restype = ctypes.c_ulong
                    api.CloseHandle.argtypes = [ctypes.c_void_p]
                    for pid in map(int, pidfile.read_text().split()):
                        handle = api.OpenProcess(0x00100000, False, pid)
                        self.assertTrue(handle)
                        handles.append(handle)
                    group.terminate()
                    process.wait(timeout=15)
                    for handle in handles:
                        self.assertEqual(api.WaitForSingleObject(handle, 15000), 0)
                finally:
                    if process.poll() is None:
                        group.terminate()
                        process.wait(timeout=15)
                    group.close()
                    for handle in handles:
                        api.CloseHandle(handle)


if __name__ == "__main__":
    unittest.main()
