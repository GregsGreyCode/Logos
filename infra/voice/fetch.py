"""Build-time helper for infra/voice/Dockerfile: fetch a file and refuse it unless its SHA-256 matches
(the same as infra/stt/fetch.py). Never used by the running container."""
import hashlib
import os
import sys
import urllib.request


def fetch(url: str, sha256: str, dest: str) -> None:
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    h = hashlib.sha256()
    with urllib.request.urlopen(url) as r, open(dest, "wb") as f:
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            h.update(block)
            f.write(block)
    if h.hexdigest() != sha256:
        os.remove(dest)
        sys.exit(f"{url.rsplit('/', 1)[-1]}: checksum {h.hexdigest()} is not the pinned {sha256} ({url})")


if __name__ == "__main__":
    if sys.argv[1] == "fetch":
        fetch(sys.argv[2], sys.argv[3], sys.argv[4])
