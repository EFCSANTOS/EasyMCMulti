"""Build the release tarball that Homedroid installs: dist/easymcmulti-<version>.tar.gz.

The archive is reproducible: the same files always give the same bytes (sorted entries, fixed
mtime/owner/mode, gzip header without a timestamp), so its SHA-256 can be pinned in Homedroid's
catalog before the file is uploaded. Only what the dashboard needs at runtime is included.
Contents come from the git index (LF line endings, whatever the checkout uses): build right after
committing, so the archive matches the tagged commit.

Usage: python tools/build_release.py <version>
"""
import gzip
import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCLUDE_DIRS = ("core/", "webapp/")
INCLUDE_FILES = ("LICENSE", "README.md", "requirements.txt")
MTIME = 1767225600  # 2026-01-01T00:00:00Z


def runtime_files():
    """(path, blob id) of the indexed files the dashboard needs, sorted by path."""
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-s", "-z"], capture_output=True, check=True).stdout
    files = []
    for entry in out.decode("utf-8").split("\0"):
        if not entry:
            continue
        meta, name = entry.split("\t", 1)
        if name in INCLUDE_FILES or (name.startswith(INCLUDE_DIRS) and "__pycache__" not in name):
            files.append((name, meta.split()[1]))
    return sorted(files)


def blob(object_id):
    return subprocess.run(["git", "-C", ROOT, "cat-file", "blob", object_id], capture_output=True,
                          check=True).stdout


def build(version, dest_dir):
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version):
        raise SystemExit(f"Version must look like 1.4 or 1.4.1, got {version!r}")
    prefix = f"easymcmulti-{version}"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, object_id in runtime_files():
            data = blob(object_id)
            info = tarfile.TarInfo(f"{prefix}/{name}")
            info.size = len(data)
            info.mtime = MTIME
            info.mode = 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, f"{prefix}.tar.gz")
    with open(path, "wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as gz:
        gz.write(raw.getvalue())
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return path, digest


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__.strip().splitlines()[-1])
    built, sha = build(sys.argv[1], os.path.join(ROOT, "dist"))
    print(f"{sha}  {os.path.relpath(built, ROOT)}")
