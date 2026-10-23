"""
Surrogate (edge) - phase 2 « Donald » : cache LFU avec vieillissement devant un serveur central.

Ordre de décision pour GET /<chemin> :
  1. fichier présent dans DATA_DIR (contenu local statique)        -> X-Cache: LOCAL
  2. fichier dans le cache                                         -> X-Cache: HIT
  3. sinon on le demande à l'origin :
       - absent / origin injoignable                               -> image par défaut (DEFAULT)
       - trouvé et il y a de la place (éviction LFU si besoin)     -> stocké puis servi (MISS)
       - trouvé mais trop gros pour le cache                       -> servi sans stockage (BYPASS)

L'en-tête X-Cache permet de vérifier le comportement avec « curl -i » sans lire les logs.
Réglages par variables d'environnement (voir start.sh) :
  ORIGIN_URL, CACHE_SIZE (octets), AGING_PERIOD (s), DATA_DIR, CACHE_DIR, DEFAULT_IMAGE, PORT
"""
import logging
import mimetypes
import os
import threading
import zlib
from urllib.parse import quote

import requests
from flask import Flask, Response, send_file, send_from_directory
from werkzeug.exceptions import NotFound
from werkzeug.security import safe_join

from disk_cache import DiskCache

DATA_DIR = os.environ.get("DATA_DIR", "/data")
CACHE_DIR = os.environ.get("CACHE_DIR", "/cache")
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://192.168.10.3").rstrip("/")
CACHE_SIZE = int(os.environ.get("CACHE_SIZE", 5 * 1024 * 1024))
AGING_PERIOD = float(os.environ.get("AGING_PERIOD", 60))
DEFAULT_IMAGE = os.environ.get("DEFAULT_IMAGE", "error_default.jpg")
PORT = int(os.environ.get("PORT", 80))
CHUNK = 64 * 1024

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("surrogate")

app = Flask(__name__)
cache = DiskCache(CACHE_DIR, CACHE_SIZE, AGING_PERIOD)

# Verrous « par paquets » : deux clients qui demandent le même fichier absent ne le
# téléchargent pas deux fois (le second attend, puis trouve le fichier en cache).
_stripes = [threading.Lock() for _ in range(256)]


def key_lock(key):
    return _stripes[zlib.crc32(key.encode()) % len(_stripes)]


def valid_name(name):
    if "\x00" in name or "\\" in name:
        return False
    return all(part not in ("..", ".") for part in name.split("/"))


def tagged(resp, state):
    resp.headers["X-Cache"] = state
    return resp


def default_image():
    try:
        resp = send_from_directory(DATA_DIR, DEFAULT_IMAGE)
    except NotFound:
        resp = Response("Fichier introuvable\n", status=404, mimetype="text/plain")
    return tagged(resp, "DEFAULT")


def send_cached(f, key, state):
    """Envoie un fichier de cache déjà ouvert (le descripteur reste valable même si le
    fichier est évincé pendant l'envoi)."""
    size = os.fstat(f.fileno()).st_size
    mimetype = mimetypes.guess_type(key)[0] or "application/octet-stream"
    resp = send_file(f, mimetype=mimetype, conditional=False, etag=False)
    resp.headers["Content-Length"] = str(size)
    return tagged(resp, state)


def stream_upstream(r):
    try:
        for chunk in r.iter_content(CHUNK):
            if chunk:
                yield chunk
    finally:
        r.close()


def bypass(r, size):
    """Sert la réponse de l'origin au client sans la stocker."""
    resp = Response(stream_upstream(r), status=200,
                    content_type=r.headers.get("Content-Type", "application/octet-stream"))
    if size is not None:
        resp.headers["Content-Length"] = str(size)
    return tagged(resp, "BYPASS")


def fetch_from_origin(key):
    url = f"{ORIGIN_URL}/{quote(key)}"
    try:
        r = requests.get(url, stream=True, timeout=(3, 30))
    except requests.RequestException as exc:
        log.info("ORIGIN-ERROR /%s (%s)", key, exc.__class__.__name__)
        return default_image()

    if r.status_code != 200:
        r.close()
        log.info("ABSENT /%s sur l'origin (HTTP %s) -> image par défaut", key, r.status_code)
        return default_image()

    length = r.headers.get("Content-Length")
    size = int(length) if length and length.isdigit() else None

    if size is None or not cache.reserve(size):
        log.info("BYPASS /%s (%s octets) : non stocké", key, size)
        return bypass(r, size)

    tmp = cache.tmp_path(key)
    try:
        written = 0
        with open(tmp, "wb") as out:
            for chunk in r.iter_content(CHUNK):
                out.write(chunk)
                written += len(chunk)
        if written != size:
            raise IOError(f"reçu {written} octets au lieu de {size}")
    except Exception as exc:                      # téléchargement raté : on rend la place
        log.info("ECHEC /%s (%s)", key, exc)
        cache.release(size)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return default_image()
    finally:
        r.close()

    f = cache.commit(key, tmp, size)
    log.info("MISS  /%s (%d octets) stocké", key, size)
    return send_cached(f, key, "MISS")


@app.route("/", defaults={"filename": "index.html"})
@app.route("/<path:filename>")
def get_file(filename):
    if not valid_name(filename):
        return default_image()

    # 1. contenu local statique
    local = safe_join(DATA_DIR, filename)
    if local and os.path.isfile(local):
        return tagged(send_from_directory(DATA_DIR, filename), "LOCAL")

    # 2. cache
    f = cache.open(filename)
    if f:
        log.info("HIT   /%s", filename)
        return send_cached(f, filename, "HIT")

    # 3. origin (un seul téléchargement à la fois par fichier)
    with key_lock(filename):
        f = cache.open(filename)                  # un autre thread l'a peut-être récupéré
        if f:
            log.info("HIT   /%s (après attente)", filename)
            return send_cached(f, filename, "HIT")
        return fetch_from_origin(filename)


# --- Outils de démonstration (à retirer d'une version finale) -------------------------
@app.route("/__cache")
def show_cache():
    snap = cache.snapshot()
    lines = [f"capacity={snap['capacity']} used={snap['used']} "
             f"reserved={snap['reserved']} files={len(snap['files'])}"]
    lines += [f"{name} size={size} freq={freq}" for name, size, freq in snap["files"]]
    return Response("\n".join(lines) + "\n", mimetype="text/plain")


@app.route("/__age", methods=["POST"])
def force_age():
    purged = cache.age()
    return Response("purged: " + (" ".join(purged) if purged else "-") + "\n",
                    mimetype="text/plain")


if __name__ == "__main__":
    cache.start_aging_thread()
    log.info("Surrogate : cache %d octets, vieillissement toutes les %.0fs, origin %s",
             CACHE_SIZE, AGING_PERIOD, ORIGIN_URL)
    app.run(host="0.0.0.0", port=PORT, threaded=True, debug=False)
