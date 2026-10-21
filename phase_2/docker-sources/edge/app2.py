import os
import requests
from flask import Flask, Response, send_file, send_from_directory
import contextlib
import threading
from disk_cache import DiskCache   # adapt to your module's filename

app = Flask(__name__)

FILES_DIR = "/data"
DEFAULT_IMAGE = "error_default.jpg"
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://1.0.0.1")  
ORIGIN_TIMEOUT = 5  # seconds
CACHE_CAPACITY = int(os.environ.get("CACHE_CAPACITY", 100 * 1024 * 1024))  # bytes
AGING_PERIOD = 60.0  # seconds

cache = DiskCache(FILES_DIR, CACHE_CAPACITY, AGING_PERIOD)
cache.start_aging_thread()

# One lock per key so the same file isn't downloaded several times at once
_inflight = {}                    # key -> [lock, number of threads using it]
_inflight_guard = threading.Lock()


@contextlib.contextmanager
def key_lock(key):
    with _inflight_guard:
        entry = _inflight.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1             # register BEFORE waiting on the lock
    try:
        with entry[0]:
            yield
    finally:
        with _inflight_guard:
            entry[1] -= 1
            if entry[1] == 0:     # last one out removes the entry
                del _inflight[key]


def serve(f, key):
    # Werkzeug closes the file object once the response has been sent
    return send_file(f, download_name=key)


def stream_through(resp):
    """Serve a file straight from the origin without storing it (too big for the cache)."""
    try:
        yield from resp.iter_content(chunk_size=8192)
    finally:
        resp.close()


def fetch_from_origin(key):
    """Returns a Flask response, or None if the origin can't provide the file."""
    try:
        resp = requests.get(f"{ORIGIN_URL}/{key}", timeout=ORIGIN_TIMEOUT, stream=True)
    except requests.RequestException:
        return None

    if resp.status_code != 200:
        resp.close()
        return None

    try:
        size = int(resp.headers["Content-Length"])
    except (KeyError, ValueError):
        resp.close()
        return None

    # 1. Reserve space (evicts LFU entries if needed)
    if not cache.reserve(size):
        # File larger than the whole cache: serve it without storing it
        return Response(stream_through(resp), content_type=resp.headers.get("Content-Type"))

    # 2. Download into a temp file, outside any cache lock
    tmp = cache.tmp_path(key)
    try:
        written = 0
        with open(tmp, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
                written += len(chunk)
        if written != size:                 # truncated or inconsistent download
            raise OSError("size mismatch")
    except (requests.RequestException, OSError):
        cache.release(size)                 # give the reserved space back
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None
    finally:
        resp.close()

    # 3. Atomic rename + register in the cache; returns an open file for this first client
    f = cache.commit(key, tmp, size)
    return serve(f, key) if f else None


@app.route("/<path:filename>")
def get_file(filename):
    f = cache.open(filename)   # <- l'incrementation du hit se fait la si le fichier est trouve          
    if f:
        return serve(f, filename)

    with key_lock(filename):
        f = cache.open(filename)            # re-check: another thread may have fetched it
        if f:
            return serve(f, filename)
        response = fetch_from_origin(filename)
        if response:
            return response

    return send_from_directory(FILES_DIR, DEFAULT_IMAGE), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True, debug=False)