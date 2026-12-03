import os
import logging
import requests
from flask import Flask, Response, send_file, send_from_directory
import contextlib
import threading
from disk_cache import DiskCache   # adapt to your module's filename
from werkzeug.security import safe_join


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

app = Flask(__name__)

FILES_DIR = "/data"
CACHE_DIR = "/cache" 
DEFAULT_IMAGE = "error_default.jpg"
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://100.100.100.1")  
ORIGIN_TIMEOUT = (5, 30)  # 5s connexion, 30s par lecture de bloc
CACHE_CAPACITY = int(os.environ.get("CACHE_CAPACITY", 100* 1024))  # 100 ko
AGING_PERIOD = 60.0  # seconds

cache = DiskCache(CACHE_DIR, CACHE_CAPACITY, AGING_PERIOD)
cache.start_aging_thread()

# Un lock par clé pour éviter que plusieurs threads fetch le fichier en même temps
# les clés sont supprimées si aucun thread n'attend pour dl le fichier(quand le dernier thread sort du lock)
_inflight = {}                    # clé -> [lock, nombre de threads en attente]
_inflight_guard = threading.Lock()

class FetchError(Exception):
    """Exception levée lorsqu'un téléchargement depuis l'origin échoue avec code HTTP."""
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
    # Werkzeug closes the file object once the response has been sent
    return send_file(f, download_name=key)

# fonction à probablement supprimer car elle transforme le serveur en proxy et c'est pas trop ce qu'on veut
def stream_through(resp):
    """buffering des fichiers envoyés par le serveur origin pou les transmettre sans les ajouter au cache"""
    try:
        yield from resp.iter_content(chunk_size=8192)
    finally:
        resp.close()

##################  GESTION D'ERREUR ##################################
def tag(resp, state):
    """ajout d'un en-tête HTTP personnalisé (hit, miss, local, default).
    permet d'éviter de consulter les logs pour savoir si le fichier a été trouvé dans le cache ou pas, affiche dans le terminal du serveur"""
    resp.headers["X-Cache"] = state
    resp.headers["X-Served-By"] = os.environ.get("HOSTNAME", "?")
    return resp

def error_response(status, reason):
    "en tête avec code http et message d'erreur"
    resp = Response(f"{status} | {reason}\n",status = status, mimetype = "text/plain") 
    resp.headers["X-Error-Reason"] = reason 
    return tag(resp,"ERROR")

def fetch_from_origin(key):
    """récupère un fichier depuis le serveur origin et le met dans le cache,
     sinon renvoie None si le fichier n'existe pas sur le serveur origin (404)
      ou leve FetchError pour gerer les autres cause d'echec"""
    try:
        resp = requests.get(f"{ORIGIN_URL}/{key}", timeout=ORIGIN_TIMEOUT, stream=True)
    except requests.RequestException:
        raise FetchError(502,"Origin server inaccessible")

    if resp.status_code == 404: #pour fichier introuvable de l'origin
       resp.close()
       return None
    if resp.status_code != 200: #erreur interne dans serveur
       resp.close()
       raise FetchError(502, f"L'origin a répondu HTTP {resp.status_code}")
    try:
        size = int(resp.headers["Content-Length"])
    except (KeyError, ValueError):
        resp.close()
        return None

    if size > cache.capacity: # on verifie avant le reserve 
        resp.close()
        raise FetchError(507, "Fichier trop volumineux")

    # 1. Réservation de l'espace dans le cache (purge LFU si nécessaire)
    # à potentiellement changer pour enlever stream_through
    if not cache.reserve(size):
        # si le fichier est trop gros pour le cache, on le transmet directement depuis le buffer sans l'ajouter au cache
        #return Response(stream_through(resp), content_type=resp.headers.get("Content-Type"))
        resp.close()
        raise FetchError(503, "Cache complet, réessayez plus tard")

    # 2. téléchargement du contenu dans un fichier temporaire pour éviter qu'un client ne récupère le fichier incomplet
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
        raise FetchError(502,"Téléchargement depuis l'origin échoué ou interrompu")
    finally:
        resp.close()

    # 3. Renommage du fichier temporaire pour le mettre dans le cache et le renvoyer au client
    f = cache.commit(key, tmp, size)
    return serve(f, key) if f else None




@app.route("/")
def index():
    return get_file("index.html")

@app.route("/<path:filename>")
def get_file(filename):
    """ Renvoie le fichier demandé, soit depuis le cache, soit depuis le serveur origin.
        Si le fichier n'existe pas, renvoie une image par défaut (404)."""

    #verifie en local si le fichier est present avant de demander au serveur origin
    local = safe_join(FILES_DIR, filename)
    if local and os.path.isfile(local):
        return tag(send_from_directory(FILES_DIR, filename), "LOCAL")

    f = cache.open(filename)   # <- l'incrementation du hit se fait la si le fichier est trouve          
    if f:
        return tag(serve(f, filename), "HIT")

    with key_lock(filename): # ce lock permet d'éviter deux téléchargement simultanés
        f = cache.open(filename)            # vérifie que depuis l'attente du lock un autre thread n'a pas déjà fetch le fichier et l'a mis dans le cache
        if f:
            return tag(serve(f, filename), "HIT")
        try:
            response = fetch_from_origin(filename)
        except FetchError as e:
            return error_response(e.status, e.reason)
        if response:
            return tag(response, "MISS")

    resp = send_from_directory(FILES_DIR, DEFAULT_IMAGE)
    resp.status_code = 404
    return tag(resp, "DEFAULT")

@app.route("/purge/<path:name>", methods=["POST"])
def purge(name):
    """Appelé par l'origin quand un fichier a été remplacé : retire l'ancienne version du cache."""
    with key_lock(name): # evite le cas ou le fichier est en cours de telechargement pour suppr après
        purged = cache.purge(name)
    if purged:
        msg = "purged"
    else:
        msg = "not in cache"
    return Response(f"200 | {msg}\n", status=200, mimetype="text/plain")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True, debug=False, use_reloader=False)