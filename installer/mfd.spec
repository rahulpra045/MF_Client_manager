# PyInstaller recipe for MFD Manager (works on Windows for the real build, and on Linux for testing)
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

root = os.path.abspath(os.path.join(SPECPATH, ".."))
APPS = ["accounts", "agreements", "clients", "comms", "core", "documents", "goals", "imports", "mfdapp", "onboarding", "portal", "portfolio",
        "proposals", "reports", "reviews", "risk", "schemes", "servicereq", "tasks", "unsuitability"]
datas, binaries, hidden = [], [], []
for pkg in ("django", "waitress", "whitenoise", "openpyxl", "et_xmlfile", "reportlab", "dateutil", "dotenv", "PIL", "psycopg", "psycopg_binary"):
    try:
        d, b, h = collect_all(pkg); datas += d; binaries += b; hidden += h
    except Exception:
        pass
for app in APPS:
    hidden += collect_submodules(app)                                   # so PyInstaller also bundles the standard-library modules our code uses
    datas.append((os.path.join(root, app), app))                        # source, templates, static, migrations (migrations are discovered on disk)
for extra in ("templates", "staticfiles", "samples"):
    if os.path.isdir(os.path.join(root, extra)): datas.append((os.path.join(root, extra), extra))
datas.append((os.path.join(root, "VERSION"), "."))
if os.path.exists(os.path.join(root, "app_config.json")): datas.append((os.path.join(root, "app_config.json"), "."))
hidden += ["sqlite3", "smtplib", "tkinter", "mimetypes", "zoneinfo", "csv", "hashlib", "html.parser", "wsgiref.simple_server", "waitress.server"]

EXCLUDES = ["numpy", "scipy", "pandas", "matplotlib", "IPython", "pytest", "sphinx", "notebook", "jupyter", "lxml", "bs4", "tensorflow", "torch"]
a = Analysis([os.path.join(root, "mfd_launcher.py")], pathex=[root], binaries=binaries, datas=datas, hiddenimports=hidden, excludes=EXCLUDES, noarchive=False)
a.datas = [d for d in a.datas if not str(d[0]).lower().endswith((".sqlite3", ".env"))]      # never ship a database or secrets
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MFDManager", console=("--console" in os.environ.get("MFD_SPEC_FLAGS", "")), icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="MFDManager")
