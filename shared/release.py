"""Fingerprint exactly the scripts distributed by desktop and USB releases."""

from pathlib import Path
import hashlib


def scripts(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for directory in ("edge", "shared")
        for p in sorted((Path(root) / directory).glob("*.py"))
    }


def version(files):
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()
