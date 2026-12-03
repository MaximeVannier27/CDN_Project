import os
import random
import requests
from flask import Flask, Response, send_file, send_from_directory
import contextlib
import threading
from disk_cache import DiskCache
from werkzeug.security import safe_join
import peers                       # NOUVEAU : partage de table entre edges


app = Flask(__name__)

FILES_DIR = "/data"
CACHE_DIR = "/cache"
DEFAULT_IMAGE = "error_default.jpg"
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://100.100.100.1")
ORIGIN_TIMEOUT = (5, 30)           # 5s connexion, 30s par lecture de bloc
PEER_TIMEOUT = (1, 10)             # NOUVEAU : un pair doit répondre vite, sinon origine
CACHE_CAPACITY = int(os.environ.get("CACHE_CAPACITY", 5 * 1024 * 1024))  # bytes
AGING_PERIOD = 60.0                # seconds

cache = DiskCache(CACHE_DIR, CACHE_CAPACITY, AGING_PERIOD)
cache.start_aging_thread()
peers.init(app, cache)             # NOUVEAU : endpoints /_peer/*, threads d'annonce et de resync

_inflight = {}                     # clé -> [lock, nombre de threads en attente]
_inflight_guard = threading.Lock()


class FetchError(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


@contextlib.contextmanager
def key_lock(key):
    with _inflight_guard:
        entry = _inflight.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _inflight_guard:
            entry[1] -= 1
            if entry[1] == 0:
                del _inflight[key]


def serve(f, key):
    return send_file(f, download_name=key)


def tag(resp, state):
    resp.headers["X-Cache"] = state
    return resp


def error_response(status, reason):
    resp = Response(f"{status} | {reason}\n", status=status, mimetype="text/plain")
    resp.headers["X-Error-Reason"] = reason
    return tag(resp, "ERROR")


def fetch_from(base_url, key, timeout):
    """Généralisation de fetch_from_origin : base_url peut être l'origine
    (ORIGIN_URL) ou un pair (http://<pair>/_peer/get).
    Renvoie la réponse à servir, None si absent de cette source,
    ou lève FetchError."""
    try:
        resp = requests.get(f"{base_url}/{key}", timeout=timeout, stream=True)
    except requests.RequestException:
        raise FetchError(502, "Source inaccessible")

    if resp.status_code == 404:
        resp.close()
        return None
    if resp.status_code != 200:
        resp.close()
        raise FetchError(502, f"La source a répondu HTTP {resp.status_code}")
    try:
        size = int(resp.headers["Content-Length"])
    except (KeyError, ValueError):
        resp.close()
        return None

    if size > cache.capacity:
        resp.close()
        raise FetchError(507, "Fichier trop volumineux")

    if not cache.reserve(size):
        resp.close()
        raise FetchError(503, "Cache complet, réessayez plus tard")

    tmp = cache.tmp_path(key)
    try:
        written = 0
        with open(tmp, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
                written += len(chunk)
        if written != size:
            raise OSError("size mismatch")
    except (requests.RequestException, OSError):
        cache.release(size)
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise FetchError(502, "Téléchargement interrompu")
    finally:
        resp.close()

    f = cache.commit(key, tmp, size)
    if f:
        peers.announce("announce", key)    # NOUVEAU : les pairs savent qu'on a ce fichier
    return serve(f, key) if f else None


def fetch_from_peers(key):
    """Essaie les pairs connus pour détenir key. Renvoie la réponse ou None
    (-> l'appelant se rabat sur l'origine)."""
    holders = peers.table.holders(key)
    random.shuffle(holders)                # répartit la charge entre pairs
    for peer in holders:
        try:
            resp = fetch_from(f"http://{peer}/_peer/get", key, PEER_TIMEOUT)
        except FetchError as e:
            if e.status in (503, 507):     # problème LOCAL (cache plein / trop gros)
                raise                      # inutile d'essayer un autre pair
            peers.table.remove(key, peer)  # pair en panne ou entrée périmée
            continue
        if resp is None:                   # le pair n'a plus le fichier
            peers.table.remove(key, peer)
            continue
        return resp
    return None


@app.route("/")
def index():
    return get_file("index.html")


@app.route("/<path:filename>")
def get_file(filename):
    local = safe_join(FILES_DIR, filename)
    if local and os.path.isfile(local):
        return tag(send_from_directory(FILES_DIR, filename), "LOCAL")

    f = cache.open(filename)
    if f:
        return tag(serve(f, filename), "HIT")

    with key_lock(filename):
        f = cache.open(filename)
        if f:
            return tag(serve(f, filename), "HIT")
        try:
            response = fetch_from_peers(filename)          # 1) pairs
            state = "PEER"
            if response is None:                           # 2) origine
                response = fetch_from(ORIGIN_URL, filename, ORIGIN_TIMEOUT)
                state = "MISS"
        except FetchError as e:
            return error_response(e.status, e.reason)
        if response:
            return tag(response, state)

    resp = send_from_directory(FILES_DIR, DEFAULT_IMAGE)
    resp.status_code = 404
    return tag(resp, "DEFAULT")


@app.route("/purge/<path:name>", methods=["POST"])
def purge(name):
    with key_lock(name):
        purged = cache.purge(name)
    peers.table.remove(name)               # NOUVEAU : plus aucun pair n'a la bonne version
    if purged:
        peers.announce("withdraw", name)   # NOUVEAU
    msg = "purged" if purged else "not in cache"
    return Response(f"200 | {msg}\n", status=200, mimetype="text/plain")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True, debug=False, use_reloader=False)
