"""Safety guard: fails if data or secrets are about to be (or already are) in the repository.
Run by GitHub on every upload:  python tools/check_no_data.py"""
import subprocess, sys
from pathlib import Path, PurePosixPath

BAD_NAMES = {".env", "db.sqlite3"}
BAD_SUFFIX = {".sqlite3", ".sqlite", ".dump", ".sql", ".bak", ".env"}
BAD_DIRS = {"private_media", "backups", "uploads", "exports", "venv", "staticfiles"}
SHEET_SUFFIX = {".xlsx", ".xls", ".csv", ".pdf", ".docx"}
SHEET_ALLOWED_DIRS = {"samples"}          # fictional sample files only


def tracked():
    try: out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
    except Exception:                                   # not a git folder: scan files, skipping generated build folders
        skip = {".git", "venv", "__pycache__", "dist", "dist-pyi", "build-pyi", "Output", "staticfiles"}
        out = [str(p.relative_to(Path.cwd())) for p in Path.cwd().rglob("*") if p.is_file() and not (skip & set(p.relative_to(Path.cwd()).parts))]
    return [PurePosixPath(x) for x in out if x]


def problems(paths):
    bad = []
    for p in paths:
        parts = p.parts
        if p.name in BAD_NAMES or p.suffix.lower() in BAD_SUFFIX: bad.append((str(p), "data or secret file"))
        elif parts and parts[0] in BAD_DIRS: bad.append((str(p), "data folder"))
        elif p.suffix.lower() in SHEET_SUFFIX and not (parts and parts[0] in SHEET_ALLOWED_DIRS) and "static" not in parts and "templates" not in parts:
            bad.append((str(p), "spreadsheet/document outside samples/ - could hold client data"))
    return bad


if __name__ == "__main__":
    bad = problems(tracked())
    if bad:
        print("STOP - these files must not be uploaded to GitHub:")
        for f, why in bad: print(f"  {f}  ({why})")
        sys.exit(1)
    print("OK - no data or secret files found.")
