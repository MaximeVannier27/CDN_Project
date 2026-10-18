import os
import requests
from flask import Flask, send_from_directory
from werkzeug.exceptions import NotFound
from werkzeug.utils import safe_join
import threading

app = Flask(__name__)

FILES_DIR = "/data"
DEFAULT_IMAGE = "error_default.jpg"
ORIGIN_URL = os.environ.get("ORIGIN_URL", "http://1.0.0.1")  # mettre IP de l'origine
ORIGIN_TIMEOUT = 5  # seconds

file_locks = {}
file_locks_guard = threading.Lock()
cache_lock = threading.Lock()

def get_file_lock(filename):
    # creation de locks pour chaque fichier pour eviter qu'un meme fichier soit telechargé plusieurs fois en meme temps
    with file_locks_guard:
        return file_locks.setdefault(filename, threading.Lock())

def clean_the_cache(size): #fonction LFU à completer
    return True

def add_to_cache(filename, size):
    # a completer
    return True

def fetch_from_origin(filename):
    local_path = safe_join(FILES_DIR, filename)
    if local_path is None:
        return False

    try:
        resp = requests.get(f"{ORIGIN_URL}/{filename}", timeout=ORIGIN_TIMEOUT, stream=True)
    except requests.RequestException:
        return False

    # 1. Lecture de la taille du fichier demande
    if resp.status_code != 200: #si l'origine n'a pas renvoye le fichier alors return false et on doit envoyer au client la default image
        resp.close()
        return False

    size = resp.headers.get("Content-Length") # dans les headers de flask il y a normalement la taille du fichier
    if size is None:                  
        resp.close()
        return False
    size = int(size)

    # 2. On fait de la place dans le cache
    with cache_lock: # attention, en faisant ça les clean + dl se font a la suite, a changer pour optimiser plus tard
        if not clean_the_cache(size):
            resp.close()              # si la fonction de clean echoue
            return False

        # 3. On a fait de la place, maintenant on dl
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        tmp_path = f"{local_path}.{os.getpid()}.{id(resp)}.tmp"
        with open(tmp_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        os.replace(tmp_path, local_path) # fichier tmp pendant le dl pour eviter qu'un autre client reçoive un demi fichier
        add_to_cache(filename, size)

    return True

@app.route("/<path:filename>")
def get_file(filename):
    try:
        return send_from_directory(FILES_DIR, filename)              # cache hit
    except NotFound:
        pass

    with get_file_lock(filename):
        try:
            return send_from_directory(FILES_DIR, filename)          # re-check: another thread may have fetched it
        except NotFound:
            if fetch_from_origin(filename):
                return send_from_directory(FILES_DIR, filename)

    return send_from_directory(FILES_DIR, DEFAULT_IMAGE), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True, debug=False)