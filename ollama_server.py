"""Talk to the local Ollama server, starting it if it is installed but stopped."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import requests

HEALTH_URL = "http://127.0.0.1:11434/api/version"


def _responding() -> bool:
    try:
        return requests.get(HEALTH_URL, timeout=2).ok
    except requests.RequestException:
        return False


def start(wait_seconds: int = 30) -> bool:
    """Returns True only if a stopped server was started and is now responding."""
    if _responding():
        return False
    executable = shutil.which("ollama")
    if not executable:
        installed = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        if not installed.is_file():
            return False
        executable = str(installed)
    print("      Ollama is not running; starting it...", flush=True)
    try:
        subprocess.Popen(
            [executable, "serve"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        print(f"      Could not start Ollama: {exc}", flush=True)
        return False
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if _responding():
            return True
        time.sleep(1)
    return False


def post(url: str, **kwargs):
    try:
        return requests.post(url, **kwargs)
    except requests.ConnectionError:
        if not start():
            raise
        return requests.post(url, **kwargs)
