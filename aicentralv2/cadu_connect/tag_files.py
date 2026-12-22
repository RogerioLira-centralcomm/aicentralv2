"""Compressed copies of the public tags, kept in memory and renewed when the file changes."""
import gzip
import hashlib
import os

_packed = {}


def gzip_static(path):
    """(gzip bytes, etag) of the file, or None when it cannot be read."""
    try:
        info = os.stat(path)
        version = (info.st_mtime_ns, info.st_size)
        found = _packed.get(path)
        if not found or found[0] != version:
            with open(path, 'rb') as source:
                body = gzip.compress(source.read(), 9, mtime=0)
            found = _packed[path] = (version, body, hashlib.sha256(body).hexdigest()[:20] + '-gz')
        return found[1], found[2]
    except OSError:
        return None
