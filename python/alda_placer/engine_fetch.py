"""Downloads the pinned engine tag, checks its sha256 and extracts the listed paths (stdlib only).

Run as a script, so the wizard shows its output and can cancel it:
    python engine_fetch.py <engine.lock> <engines folder>
    python engine_fetch.py --wheel <engine.lock> <wheel file name> <folder>
Result: <engines folder>/<tag>/ (nothing is downloaded when it exists), or <folder>/<wheel>: a
prebuilt alda_native wheel from the tag's release, checked against the sha256 the lock pins.
Lines on stdout: progress and the outcome; exit 1 with a message on a failed download, a wrong
sha256 or a bad archive.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import shutil
import ssl
import sys
import tarfile
import urllib.error
import urllib.request

URL = "https://codeload.github.com/{repo}/tar.gz/refs/tags/{tag}"
WHEEL_URL = "https://github.com/{repo}/releases/download/{tag}/{name}"
_CHUNK = 1 << 16
_REPORT_EVERY = 1 << 20


def matches(path: str, patterns) -> bool:
    """'dir/' = everything below dir; else a glob whose '*' does not cross a '/'."""
    for pat in patterns:
        if pat.endswith("/"):
            if path.startswith(pat):
                return True
        elif fnmatch.fnmatchcase(path, pat) and path.count("/") == pat.count("/"):
            return True
    return False


def _open(url: str):
    try:
        return urllib.request.urlopen(url, timeout=60)
    except urllib.error.URLError as e:
        if not isinstance(e.reason, ssl.SSLCertVerificationError):
            raise
    # Python without system CA certificates (python.org macOS builds): pip's bundled ones.
    from pip._vendor import certifi
    return urllib.request.urlopen(url, timeout=60,
                                  context=ssl.create_default_context(cafile=certifi.where()))


def download(url: str, path: str) -> str:
    """Writes url to path; its sha256."""
    digest = hashlib.sha256()
    done = next_report = 0
    with _open(url) as resp, open(path, "wb") as f:
        while True:
            chunk = resp.read(_CHUNK)
            if not chunk:
                break
            f.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if done >= next_report:
                print("downloaded %.1f MB" % (done / 1e6), flush=True)
                next_report += _REPORT_EVERY
    print("downloaded %.1f MB, done" % (done / 1e6), flush=True)
    return digest.hexdigest()


def extract(archive: str, dest: str, include, exclude) -> int:
    """Regular files under the archive's top folder that the patterns select; their count."""
    count = 0
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            parts = member.name.split("/", 1)
            if not member.isfile() or len(parts) < 2:
                continue
            rel = parts[1]
            if rel.startswith("/") or ".." in rel.split("/"):
                raise ValueError("unsafe path in the archive: %s" % member.name)
            if not matches(rel, include) or matches(rel, exclude):
                continue
            target = os.path.join(dest, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with tar.extractfile(member) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    return count


def fetch(lock_path: str, engines: str) -> str:
    with open(lock_path, encoding="utf-8") as f:
        lock = json.load(f)
    final = os.path.join(engines, lock["tag"])
    if os.path.isdir(final):
        print("engine %s already there: %s" % (lock["tag"], final), flush=True)
        return final
    os.makedirs(engines, exist_ok=True)
    url = URL.format(**lock)
    archive = final + ".tar.gz.part"
    tmp = final + ".part"
    print("downloading %s" % url, flush=True)
    try:
        sha = download(url, archive)
        if sha != lock["sha256"]:
            raise ValueError("sha256 mismatch: got %s, engine.lock pins %s" % (sha, lock["sha256"]))
        print("sha256 ok", flush=True)
        shutil.rmtree(tmp, ignore_errors=True)
        n = extract(archive, tmp, lock["include"], lock["exclude"])
        os.replace(tmp, final)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(archive):
            os.remove(archive)
    print("extracted %d files to %s" % (n, final), flush=True)
    return final


def fetch_wheel(lock_path: str, name: str, folder: str) -> str:
    with open(lock_path, encoding="utf-8") as f:
        lock = json.load(f)
    expected = lock.get("native", {}).get(name)
    if expected is None:
        raise ValueError("engine.lock pins no wheel %s" % name)
    final = os.path.join(folder, name)
    os.makedirs(folder, exist_ok=True)
    url = WHEEL_URL.format(name=name, **lock)
    print("downloading %s" % url, flush=True)
    part = final + ".part"
    try:
        sha = download(url, part)
        if sha != expected:
            raise ValueError("sha256 mismatch: got %s, engine.lock pins %s" % (sha, expected))
        print("sha256 ok", flush=True)
        os.replace(part, final)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return final


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--wheel":
            fetch_wheel(sys.argv[2], sys.argv[3], sys.argv[4])
        else:
            fetch(sys.argv[1], sys.argv[2])
    except Exception as e:      # one readable line for the wizard's log instead of a traceback
        print("ERROR: %s: %s" % (type(e).__name__, e), flush=True)
        sys.exit(1)
