"""MFD Manager launcher: the program the Windows installer puts on the desktop (and the PyInstaller entry point).
Starts the application on port 8100, opens the browser, and shows a small window with the address.
    MFDManager.exe              normal start (window + browser)
    MFDManager.exe --no-gui     console / headless (servers, tests)     --no-browser   do not open the browser
"""
import logging, os, secrets, socket, sys, threading, time, urllib.request
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
PORT = int(os.environ.get("MFD_PORT", "8100"))
log = logging.getLogger("mfd")


def resolve_data_dir():
    """Data (database, documents, settings, backups) lives OUTSIDE the program folder so updates never touch it."""
    if os.environ.get("MFD_DATA_DIR"): return Path(os.environ["MFD_DATA_DIR"])
    if not FROZEN: return BUNDLE                                   # running from the source folder (developers)
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    return (Path(base) if base else Path.home() / ".local" / "share") / "MFDManager"


def ensure_first_run_files(data: Path):
    for sub in ("", "private_media", "backups", "logs"): (data / sub).mkdir(parents=True, exist_ok=True)
    env = data / ".env"
    if not env.exists():
        env.write_text("# MFD Manager settings (kept on this computer; never uploaded)\n"
                       f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}\nDJANGO_DEBUG=0\n"
                       "# MFD_FEATURES=v1,risk,goals     (switch on more screens; v1 = Dashboard, Clients, Administration)\n"
                       "# Use PostgreSQL instead of the built-in database:  DB_NAME=mfd  DB_USER=...  DB_PASSWORD=...  DB_HOST=127.0.0.1\n", encoding="utf-8")
    return env


def local_addresses():
    names = {"localhost", "127.0.0.1"}
    try:
        host = socket.gethostname(); names |= {host, socket.getfqdn()}
        names |= set(socket.gethostbyname_ex(host)[2])
    except Exception: pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); names.add(s.getsockname()[0]); s.close()
    except Exception: pass
    return sorted(n for n in names if n)


def setup_logging(data: Path):
    logf = data / "logs" / "app.log"
    logging.basicConfig(filename=str(logf), level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if sys.stdout is None or sys.stderr is None:                   # a windowed .exe has no console
        sys.stdout = sys.stderr = open(logf, "a", buffering=1, encoding="utf-8")
    return logf


def port_in_use(port):
    with socket.socket() as s: s.settimeout(0.5); return s.connect_ex(("127.0.0.1", port)) == 0


def already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/login/", timeout=3) as r: return r.status in (200, 302)
    except Exception: return False


def prepare(data: Path):
    os.environ["MFD_DATA_DIR"] = str(data)
    os.environ.setdefault("DJANGO_ALLOWED_HOSTS", ",".join(local_addresses()))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mfdapp.settings")
    if str(BUNDLE) not in sys.path: sys.path.insert(0, str(BUNDLE))
    import django
    django.setup()
    from django.core.management import call_command
    call_command("migrate", "--noinput", verbosity=0)                # applies database changes after an update
    call_command("seed_defaults", verbosity=0)
    log.info("database ready")


def make_server(port):
    from waitress.server import create_server
    from mfdapp.wsgi import application
    return create_server(application, host="0.0.0.0", port=port, threads=8)


def version():
    f = BUNDLE / "VERSION"; return f.read_text().strip() if f.exists() else "?"


def wait_until_up(port, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        if port_in_use(port): return True
        time.sleep(0.3)
    return False


def open_browser(port):
    import webbrowser
    webbrowser.open(f"http://localhost:{port}/")


def gui(server, port, data):
    import tkinter as tk
    root = tk.Tk(); root.title("MFD Manager"); root.geometry("430x250"); root.resizable(False, False)
    tk.Label(root, text="MFD Manager is running", font=("Segoe UI", 14, "bold")).pack(pady=(18, 4))
    tk.Label(root, text=f"Version {version()}").pack()
    addr = next((a for a in local_addresses() if a.count(".") == 3 and not a.startswith("127.")), "this-computer")
    tk.Label(root, text=f"This computer:  http://localhost:{port}\nOther computers:  http://{addr}:{port}", justify="left").pack(pady=10)
    row = tk.Frame(root); row.pack(pady=6)
    tk.Button(row, text="Open in browser", command=lambda: open_browser(port), width=16).grid(row=0, column=0, padx=4)
    def open_data():
        try: os.startfile(str(data))
        except Exception: pass
    tk.Button(row, text="Open data folder", command=open_data, width=16).grid(row=0, column=1, padx=4)
    def quit_app():
        try: server.close()
        finally: root.destroy(); os._exit(0)
    tk.Button(root, text="Stop and quit", command=quit_app, width=34).pack(pady=8)
    tk.Label(root, text="Closing this window keeps the application running (it minimizes).", fg="#667085").pack()
    root.protocol("WM_DELETE_WINDOW", root.iconify)
    root.mainloop()


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    data = resolve_data_dir(); ensure_first_run_files(data); setup_logging(data)
    port = int(args[args.index("--port") + 1]) if "--port" in args else PORT
    if port_in_use(port):
        if already_running(port):
            if "--no-browser" not in args: open_browser(port)
            return 0
        print(f"Port {port} is used by another program. Set MFD_PORT to a different number.", file=sys.stderr); return 1
    try:
        prepare(data); server = make_server(port)
    except Exception:
        log.exception("startup failed"); print("MFD Manager could not start. See", data / "logs" / "app.log", file=sys.stderr); raise
    threading.Thread(target=server.run, daemon=True).start()
    if not wait_until_up(port): log.error("server did not come up"); return 1
    log.info("started on port %s", port)
    if "--no-browser" not in args: open_browser(port)
    if "--no-gui" in args:
        try:
            while True: time.sleep(3600)
        except KeyboardInterrupt: server.close(); return 0
    try: gui(server, port, data)
    except Exception:
        log.exception("window failed; running without it")
        while True: time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
