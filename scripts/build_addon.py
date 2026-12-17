"""Build blender_hands_addon.zip from addon/blender_hands/.

    python scripts/build_addon.py            # (re)write the zip at the repo root
    python scripts/build_addon.py --check    # exit 1 if the committed zip is out of date

The zip is deterministic (sorted entries, fixed timestamps, LF line endings in text files
whatever the checkout uses), so --check compares bytes and can run in CI or a pre-commit
hook to stop a stale zip from being committed again.
"""
import argparse
import io
import os
import sys
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "addon", "blender_hands")
OUT = os.path.join(ROOT, "blender_hands_addon.zip")
EPOCH = (2020, 1, 1, 0, 0, 0)
SKIP_DIRS = {"__pycache__"}
SKIP_EXT = {".pyc", ".pyo", ".blend1"}
TEXT_EXT = {".py", ".json", ".md", ".txt", ".toml", ".cfg", ".ini", ".glsl", ".osl"}


def _files():
    for dirpath, dirnames, filenames in os.walk(SRC):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or os.path.splitext(name)[1] in SKIP_EXT:
                continue
            full = os.path.join(dirpath, name)
            yield full, os.path.relpath(full, os.path.dirname(SRC)).replace(os.sep, "/")


def build_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for full, arc in _files():
            info = zipfile.ZipInfo(arc, date_time=EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # Unix (matches the mode above); zipfile defaults to the host OS
            with open(full, "rb") as fh:
                data = fh.read()
            if os.path.splitext(full)[1].lower() in TEXT_EXT:
                data = data.replace(b"\r\n", b"\n")  # git autocrlf checkouts (Windows) use CRLF
            zf.writestr(info, data)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if the zip does not match the sources")
    args = ap.parse_args()
    data = build_bytes()
    if args.check:
        current = open(OUT, "rb").read() if os.path.exists(OUT) else b""
        if current != data:
            print(f"{os.path.relpath(OUT, ROOT)} is out of date: run python scripts/build_addon.py")
            return 1
        print(f"{os.path.relpath(OUT, ROOT)} is up to date")
        return 0
    with open(OUT, "wb") as fh:
        fh.write(data)
    n = len(zipfile.ZipFile(io.BytesIO(data)).namelist())
    print(f"wrote {os.path.relpath(OUT, ROOT)}: {n} files, {len(data)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
