"""Builds the release package: dist/mfd_app-vX.Y.Z.zip (+ SHA256SUMS.txt). Contains program files only.
Run by the GitHub release workflow; you can also run it yourself:  python tools/build_release.py"""
import hashlib, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_TOP = {".git", ".github", "venv", "dist", "dist-pyi", "build-pyi", "installer", "staticfiles", "private_media", "backups", "__pycache__", "tools"}
EXCLUDE_NAMES = {".env", "db.sqlite3", ".DS_Store", "Thumbs.db", "app_config.json"}
EXCLUDE_SUFFIX = {".pyc", ".sqlite3", ".dump", ".sql", ".bak", ".env"}


def files():
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if p.is_dir() or rel.parts[0] in EXCLUDE_TOP or "__pycache__" in rel.parts: continue
        if p.name in EXCLUDE_NAMES or p.suffix.lower() in EXCLUDE_SUFFIX: continue
        yield p, rel


def build(version=None):
    version = (version or (ROOT / "VERSION").read_text().strip()).lstrip("v")
    out = ROOT / "dist"; out.mkdir(exist_ok=True)
    name = f"mfd_app-v{version}.zip"; z = out / name
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p, rel in files(): zf.write(p, f"mfd_app/{rel.as_posix()}")
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    (out / "SHA256SUMS.txt").write_text(f"{digest}  {name}\n")
    return z, digest


if __name__ == "__main__":
    z, d = build(sys.argv[1] if len(sys.argv) > 1 else None); print(f"built {z.name}  sha256 {d}")
