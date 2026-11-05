#!/usr/bin/env python3


# c un wip


import os
import sys
import requests
from concurrent.futures import ThreadPoolExecutor

CONTENT_DIR = "/data"
SURROGATES = os.environ.get(
    "SURROGATES", "http://@.@.@.@,http://@.@.@.@,etc" # ajouter les adresses des surrogates
).split(",")  
PURGE_TIMEOUT = 3 # à adapter, timeout pour la réponse du surrogate


def create_file(name, size_ko, content_dir=CONTENT_DIR):
    """génère aléatoirement (ou remplace) un fichier binaire. taille en kb. Retourne (chemin, existait)."""
    os.makedirs(content_dir, exist_ok=True)
    path = os.path.join(content_dir, name)
    existed = os.path.exists(path)
    tmp = path + ".tmp"

    remaining = size_ko * 1024
    with open(tmp, "wb") as f:
        while remaining > 0:
            n = min(1024 * 1024, remaining)
            f.write(os.urandom(n))
            remaining -= n

    os.replace(tmp, path)   # ne crée pas de conflit si un téléchargement de l'ancienne version est en cours, il se terminera sans mélimélo
    return path, existed


def purge_one(url, name):
    try:
        r = requests.post(f"{url}/purge/{name}", timeout=PURGE_TIMEOUT)
        return url, r.status_code
    except requests.RequestException as e:
        return url, f"erreur : {e.__class__.__name__}"

def broadcast_purge(name, surrogates=SURROGATES):
    """crée un thread pour chaque surrogate pour purger le fichier, avec au maximum 16 threads en parallèle. Retourne un dictionnaire {url: status}."""
    with ThreadPoolExecutor(max_workers=min(len(surrogates), 16)) as pool:
        return dict(pool.map(lambda u: purge_one(u, name), surrogates))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage : {sys.argv[0]} <nom_fichier> <taille_en_Ko>")
        sys.exit(1)

    name, size_ko = sys.argv[1], int(sys.argv[2])
    path, existed = create_file(name, size_ko)
    print(f"{'Remplacé' if existed else 'Créé'} : {path} ({size_ko} Ko)")

    if existed:
        for url, status in broadcast_purge(name).items():
            print(f"  purge {url} -> {status}")



# à mettre dans le code surrogate
# @app.route("/purge/<name>", methods=["POST"]) # balise de routage flask
# def purge(name): 
#     ...
