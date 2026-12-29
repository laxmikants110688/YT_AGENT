"""Talk to the local Ollama server, starting it if it is installed but stopped."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import requests

HEALTH_URL = "http://127.0.0.1:11434/api/version"
PS_URL = "http://127.0.0.1:11434/api/ps"
GENERATE_URL = "http://127.0.0.1:11434/api/generate"


def _executable() -> str | None:
    executable = shutil.which("ollama")
    if executable:
        return executable
    installed = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(installed) if installed.is_file() else None


def _responding() -> bool:
    try:
        return requests.get(HEALTH_URL, timeout=2).ok
    except requests.RequestException:
        return False


def loaded_models() -> list[str]:
    """Return currently loaded local Ollama model names, or empty list if unavailable."""
    if not _responding():
        return []
    try:
        resp = requests.get(PS_URL, timeout=3)
        resp.raise_for_status()
        models = resp.json().get("models") or []
        return [str(item["name"]) for item in models if isinstance(item, dict) and item.get("name")]
    except (requests.RequestException, ValueError, KeyError):
        return []


def stop_model(model: str | None = None) -> bool:
    """Release a loaded Ollama model from RAM before Whisper, Kokoro, or image generation."""
    target = (model or os.getenv("OLLAMA_MODEL", "")).strip()
    if not target or not _responding():
        return False
    try:
        resp = requests.post(
            GENERATE_URL,
            json={"model": target, "keep_alive": 0, "prompt": "", "stream": False},
            timeout=(3, 15),
        )
        if resp.ok:
            return True
    except requests.RequestException:
        pass
    executable = _executable()
    if not executable:
        return False
    try:
        subprocess.run(
            [executable, "stop", target],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def unload_all_models() -> list[str]:
    """Unload every currently resident local Ollama model to free RAM on 16GB laptops."""
    unloaded = []
    for name in loaded_models():
        if stop_model(name):
            unloaded.append(name)
    return unloaded


def start(wait_seconds: int = 30) -> bool:
    """Returns True only if a stopped server was started and is now responding."""
    if _responding():
        return False
    executable = _executable()
    if not executable:
        return False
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
