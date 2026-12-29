"""Run Shorts Studio in a native Windows window instead of a browser tab."""

import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLIENT = ROOT / "web-client"
LOG = ROOT / "output" / "web" / "desktop.log"
ICON = ROOT / "output" / "web" / "shorts_studio.ico"
PORT = 8765
URL = f"http://127.0.0.1:{PORT}"
TITLE = "Shorts Studio"


def message(text, flags=0x10):
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)


def relaunch_with_hidden_console():
    """pythonw has no console, so every ffmpeg/ollama child would flash its own window."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    python = Path(sys.executable).with_name("python.exe")
    with LOG.open("w", encoding="utf-8") as log:
        subprocess.Popen(
            [str(python), "-u", str(Path(__file__).resolve()), *sys.argv[1:]],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


def install_shortcuts():
    from PIL import Image, ImageDraw, ImageFont

    ICON.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, 248, 248), radius=56, fill="#8ee6cf")
    draw.text((128, 128), "S", font=ImageFont.load_default(size=180), fill="#10202a", anchor="mm")
    image.save(ICON, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])

    def quoted(value):
        return "'" + str(value).replace("'", "''") + "'"

    script = (
        "$shell = New-Object -ComObject WScript.Shell; "
        "foreach ($folder in 'Desktop','Programs') { "
        f"$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath($folder)) '{TITLE}.lnk')); "
        f"$link.TargetPath = {quoted(Path(sys.executable).with_name('pythonw.exe'))}; "
        f"$link.Arguments = {quoted(chr(34) + str(Path(__file__).resolve()) + chr(34))}; "
        f"$link.WorkingDirectory = {quoted(ROOT)}; "
        f"$link.IconLocation = {quoted(ICON)}; "
        "$link.Save() }"
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, timeout=60)
    print(f"Created '{TITLE}' shortcuts on the Desktop and in the Start menu.")


def build_interface():
    """Rebuilds the React interface only when its sources are newer than the last build."""
    built = CLIENT / "dist" / "index.html"
    sources = [CLIENT / "index.html", CLIENT / "package.json", *(CLIENT / "src").rglob("*")]
    if built.is_file() and built.stat().st_mtime >= max(path.stat().st_mtime for path in sources):
        return
    npm = shutil.which("npm.cmd") or str(Path(os.environ.get("ProgramFiles", "")) / "nodejs" / "npm.cmd")
    if not Path(npm).is_file():
        raise RuntimeError("Node.js is required to build the interface. Install it from https://nodejs.org/.")
    environment = {**os.environ, "PATH": f"{Path(npm).parent}{os.pathsep}{os.environ['PATH']}"}
    if not (CLIENT / "node_modules").is_dir():
        subprocess.run([npm, "ci"], cwd=CLIENT, env=environment, check=True, timeout=900)
    subprocess.run([npm, "run", "build"], cwd=CLIENT, env=environment, check=True, timeout=600)


def studio_is_running():
    import requests

    try:
        return 'name="shorts-token"' in requests.get(URL, timeout=2).text
    except requests.RequestException:
        return False


def confirm_close(dashboard):
    jobs, uploading = dashboard.active_work()
    if not jobs and not uploading:
        return True
    lines = []
    if jobs:
        lines.append(f"{jobs} running job(s) will be cancelled. Queued jobs resume next time.")
    if uploading:
        lines.append("An upload is in progress and may be left unconfirmed.")
    # Yes/No, warning icon, "No" preselected; 6 means Yes.
    if message("\n".join(lines) + "\n\nClose Shorts Studio?", 0x04 | 0x30 | 0x100) != 6:
        return False
    if not dashboard.stop_running_jobs():
        message("Some workers did not stop in time. Check them when you reopen the Studio.", 0x30)
    return True


def run():
    import webview

    build_interface()
    server = dashboard = None
    # A Studio started from the .bat file already owns the queue; only show it.
    if not studio_is_running():
        import web_app

        server = web_app.DashboardServer(("127.0.0.1", PORT), None)
        dashboard = server.dashboard = web_app.Dashboard()
        threading.Thread(target=server.serve_forever, daemon=True).start()

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(TITLE, URL, width=1320, height=880, min_size=(720, 560))

    if dashboard is not None:
        def pick_source_file():
            selected = window.create_file_dialog(
                webview.FileDialog.OPEN,
                file_types=("Video files (*.mp4;*.mkv;*.mov;*.webm)", "All files (*.*)"),
            )
            return {"path": str(Path(selected[0]).resolve()) if selected else ""}

        dashboard.pick_source_file = pick_source_file
        window.events.closing += lambda: confirm_close(dashboard)

    try:
        webview.start(private_mode=False, storage_path=str(LOG.parent / "webview"))
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
            dashboard.close()


def main():
    if "--install-shortcut" in sys.argv:
        install_shortcuts()
        return
    if sys.stdout is None:
        relaunch_with_hidden_console()
        return
    os.chdir(ROOT)
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\ShortsStudioDesktop")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        message("Shorts Studio is already open.", 0x40)
        return
    started = time.monotonic()
    try:
        run()
    except Exception as exc:
        import traceback

        traceback.print_exc()
        message(f"Shorts Studio could not start or stopped unexpectedly.\n\n{exc}\n\nDetails: {LOG}")
        sys.exit(1)
    print(f"Desktop window closed after {time.monotonic() - started:.0f}s.")


if __name__ == "__main__":
    main()
