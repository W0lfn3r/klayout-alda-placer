"""Pins an engine release in engine.lock: tag, sha256 of its tarball, sha256 of the prebuilt
alda_native wheels from the release's SHA256SUMS (none when the release has no wheels).

    python tools/pin_engine.py v2.2.0

Stdlib only; keeps the lock's repo, include and exclude.
"""
import json
import os
import sys
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from alda_placer.engine_fetch import URL, _open, download  # noqa: E402

LOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine.lock")
SUMS = "https://github.com/{repo}/releases/download/{tag}/SHA256SUMS"


def main(tag: str) -> None:
    with open(LOCK, encoding="utf-8") as f:
        lock = json.load(f)
    lock["tag"] = tag
    tmp = LOCK + ".tar.gz.part"
    try:
        lock["sha256"] = download(URL.format(**lock), tmp)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    try:
        with _open(SUMS.format(**lock)) as resp:
            lines = resp.read().decode("utf-8").splitlines()
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        lines = []
    native = {}
    for line in lines:
        sha, name = line.split()
        if name.endswith(".whl"):
            native[name.lstrip("*")] = sha
    lock["native"] = native
    with open(LOCK, "w", encoding="utf-8") as f:
        json.dump(lock, f, indent=1)
        f.write("\n")
    print("engine.lock: %s, tarball %s, %d wheels" % (tag, lock["sha256"], len(native)))


if __name__ == "__main__":
    main(sys.argv[1])
