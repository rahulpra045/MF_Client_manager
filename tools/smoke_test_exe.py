"""Starts the built program in headless mode and checks that it really answers. Used by the release workflow so a broken
build is never published.   python tools/smoke_test_exe.py path/to/MFDManager.exe [port]"""
import os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

exe = sys.argv[1]; port = int(sys.argv[2]) if len(sys.argv) > 2 else 8199
data = Path(tempfile.mkdtemp(prefix="mfd-data-")); env = {**os.environ, "MFD_DATA_DIR": str(data)}
proc = subprocess.Popen([exe, "--no-gui", "--no-browser", "--port", str(port)], env=env)
ok, last = False, ""
try:
    for _ in range(80):
        time.sleep(3)
        if proc.poll() is not None: last = f"the program stopped with exit code {proc.returncode}"; break
        try:
            html = urllib.request.urlopen(f"http://127.0.0.1:{port}/login/", timeout=15).read().decode("utf-8", "ignore")
            css = urllib.request.urlopen(f"http://127.0.0.1:{port}/static/core/ui.css", timeout=15).status
            if "Welcome to MFD Manager" in html and css == 200: ok = True; break
            last = "the page opened but did not look right"
        except Exception as e: last = str(e)
finally:
    if proc.poll() is None: proc.kill()
if not ok:
    print("SMOKE TEST FAILED:", last)
    log = data / "logs" / "app.log"
    print(log.read_text(errors="ignore")[-4000:] if log.exists() else "(no log file was written)")
    sys.exit(1)
print("SMOKE TEST PASSED: the built program starts, creates its database and serves pages.")
