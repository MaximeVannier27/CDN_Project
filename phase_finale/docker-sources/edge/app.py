import os
import logging
import random
import requests
from flask import Flask, Response, send_file, send_from_directory
import contextlib
import threading
from disk_cache import DiskCache
from werkzeug.security import safe_join
import peers 
import hashlib

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("edge")


app = Flask(__name__)

FILES_DIR = "/data"
CACHE_DIR = "/cache" 
DEFAULT_IMAGE = "error_default.jpg"
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://100.100.100.1")  
ORIGIN_TIMEOUT = (5, 30)  # 5s connexion, 30s par lecture de bloc
CACHE_CAPACITY = int(os.environ.get("CACHE_CAPACITY", 100* 1024))  # 100 ko
PEER_TIMEOUT = (5, 30)    # si le voisin répond pas assez vite on va à l'origine
AGING_PERIOD = 60.0  # seconds

cache = DiskCache(CACHE_DIR, CACHE_CAPACITY, AGING_PERIOD)
cache.start_aging_thread()
peers.init(app, cache)


# Un lock par clé pour éviter que plusieurs threads fetch le fichier en même temps
# les clés sont supprimées si aucun thread n'attend pour dl le fichier (au moment où le dernier thread sort du lock)
_inflight = {}                    # clé -> [lock, nombre de threads en attente]
_inflight_guard = threading.Lock()

class FetchError(Exception):
    """Exception levée lorsqu'un téléchargement échoue avec code HTTP."""
    def __init__(self,status,reason):
        super().__init__(reason) 
        self.status = status
        self.reason = reason 

@contextlib.contextmanager
def key_lock(key):
    """Lock qui permet d'empêcher les threads de fetch le même fichier en même temps."""
    with _inflight_guard:
        entry = _inflight.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1             # rejoint la file d'attente avant de prendre le lock
    try:
        with entry[0]:
            yield
    finally:
        with _inflight_guard:
            entry[1] -= 1
            if entry[1] == 0:     # si plus personne n'attendais tu supprimes la clé du dictionnaire
                del _inflight[key]


def serve(f, key):
    return send_file(f, download_name=key)

##################  GESTION D'ERREUR ##################################
def tag(resp, state):
    """ajout d'un en-tête HTTP personnalisé (hit, peer, org, local, default).
    permet d'éviter de consulter les logs pour savoir si le fichier a été trouvé dans le cache ou pas, affiche dans le terminal du serveur"""
    resp.headers["X-Cache"] = state
    resp.headers["X-Served-By"] = os.environ.get("HOSTNAME", "?")
    return resp

def error_response(status, reason):
    "en tête avec code http et message d'erreur"
    resp = Response(f"{status} | {reason}\n",status = status, mimetype = "text/plain") 
    resp.headers["X-Error-Reason"] = reason 
    return tag(resp,"ERROR")

def not_found_response():
    resp = send_from_directory(FILES_DIR, DEFAULT_IMAGE)
    resp.status_code = 404
    resp.headers["X-Error-Reason"] = "File not found"
    return tag(resp, "DEFAULT")

@app.errorhandler(404)
def not_found(e):
    return not_found_response()

def fetch_from(base_url, key, timeout):
    """base_url peut être l'origine (ORIGIN_URL) ou un pair (http://<pair>/_peer/get).
    Renvoie la réponse à servir, None si absent de cette source, ou lève FetchError."""
    try:
        resp = requests.get(f"{base_url}/{key}", timeout=timeout, stream=True)
    except requests.RequestException:
        raise FetchError(502, "Source inaccessible")

    if resp.status_code == 404:  # fichier introuvable à la source
        resp.close()
        return None
    if resp.status_code != 200:  # erreur interne dans serveur
        resp.close()
        raise FetchError(502, f"La source a répondu HTTP {resp.status_code}")

    raw_len = resp.headers.get("Content-Length")
    size = int(raw_len) if raw_len and raw_len.isdigit() else None

    # 1. Réservation anticipée si Content-Length est présent
    if size is not None:
        if size > cache.capacity:
            resp.close()
            raise FetchError(507, "Fichier trop volumineux")
        if not cache.reserve(size):
            resp.close()
            raise FetchError(503, "Cache complet, réessayez plus tard")

    # 2. Téléchargement dans un fichier temporaire
    tmp = cache.tmp_path(key)
    try:
        written = 0
        with open(tmp, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                written += len(chunk)
                if size is None and written > cache.capacity:
                    raise FetchError(507, "Fichier trop volumineux")
                f.write(chunk)
        if size is not None and written != size:
            raise OSError("size mismatch")
    except FetchError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    except (requests.RequestException, OSError):
        if size is not None:
            cache.release(size)
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise FetchError(502, "Téléchargement depuis la source échoué ou interrompu")
    finally:
        resp.close()

    # Réservation a posteriori si la réponse était en mode chunked (sans Content-Length)
    if size is None:
        size = written
        if not cache.reserve(size):
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise FetchError(503, "Cache complet, réessayez plus tard")

    # 3. Mise en cache définitive, annonce aux pairs et envoi au client
    f = cache.commit(key, tmp, size)
    if f:
        peers.announce("announce", key)
    return serve(f, key) if f else None

def fetch_from_peers(key):
    """Cherche un voisin qui détient le fichier. Renvoie la réponse ou None"""
    log.info("fetch_from_peers lancée")
    holders = peers.table.holders(key)
    random.shuffle(holders)                # répartit la charge entre pairs (un peu overkill pour deux voisins)
    for peer in holders:
        try:
            log.info("Demande du fichier %s à %s", key, peer)
            resp = fetch_from(f"http://{peer}/_peer/get", key, PEER_TIMEOUT)
        except FetchError as e:
            if e.status in (503, 507):     # problème LOCAL (cache plein ou fichier trop gros)
                raise                 
            peers.table.remove(key, peer)  # pair non joignable ou entrée périmée?
            continue
        if resp is None:                   # si le pair n'a plus le fichier
            peers.table.remove(key, peer)
            continue
        return resp
    return None


@app.route("/")
def index():
    return get_file("index.html")

@app.route("/<path:filename>")
def get_file(filename):
    """ Renvoie le fichier demandé, soit depuis le cache, soit depuis un voisin ou l'origine.
        Si le fichier n'existe pas, renvoie une image par défaut (404)."""

    #verifie en local si le fichier est present dans \data avant de check le cache (pour index.html et error_default.jpg)
    local = safe_join(FILES_DIR, filename)
    if local and os.path.isfile(local):
        return tag(send_from_directory(FILES_DIR, filename), "LOCAL")
    
    f = cache.open(filename) # l'incrementation du hit se fait lors de cache.open si le fichier est trouve    
    if f:
        return tag(serve(f, filename), "HIT") 

    # double-check locking = on vérifie que personne n'a fetch le fichier pendant qu'on a vu qu'il n'était pas dans le cache
    with key_lock(filename): # le lock permet d'éviter deux téléchargement simultanés si le fichier est absent du cache
        f = cache.open(filename)            # on vérifie aussi que depuis l'attente du lock un autre thread n'a pas déjà fetch le fichier et l'a mis dans le cache
        if f:
            return tag(serve(f, filename), "HIT")
        try:
            # on demande au peers
            response = fetch_from_peers(filename)
            state = "PEER"
            if response is None:
                log.info("Le fichier n'est pas présent chez les voisins, on le demande à l'origine")
                # on demande à l'origine                      
                response = fetch_from(ORIGIN_URL, filename, ORIGIN_TIMEOUT)
                state = "ORG"
        except FetchError as e:
            return error_response(e.status, e.reason)
        if response:
            return tag(response, state)

    return not_found_response()

@app.route("/purge/<path:name>", methods=["POST"])
def purge(name):
    """Appelé par l'origin quand un fichier a été remplacé : retire l'ancienne version du cache."""
    log.info("L'origine a annoncé l'obsolescence de %s", name)
    with key_lock(name): # evite le cas ou le fichier est en cours de telechargement pour suppr après
        purged = cache.purge(name)
    peers.table.remove(name)  # les versions des voisins sont aussi obsolètes.
    msg = "purged" if purged else "not in cache"
    return Response(f"200 | {msg}\n", status=200, mimetype="text/plain")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True, debug=False, use_reloader=False)