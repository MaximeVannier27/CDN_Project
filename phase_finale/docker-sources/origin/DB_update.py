import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import csv
import requests

CONTENT_DIR = "/data"
PURGE_TIMEOUT = 3  # secondes, délai de réponse d'un surrogate
PLAN = os.environ.get("PLAN_ADRESSAGE", "/app/plan_adressage.csv")

def load_surrogates():
    """récupère les IP eth1 des nœuds SE* du plan d'adressage. (interfaces avec lesquelles l'origine communique)"""
    try:
        with open(PLAN, newline="") as f:
            urls = [
                f"http://{row['IP']}"
                for row in csv.DictReader(f)
                if row["NODE"].startswith("SE") and row["INTERFACE"] == "eth1"
            ]
    except OSError as e:
        sys.exit(f"Erreur : impossible de lire {PLAN} ({e})")

    if not urls:
        sys.exit("Erreur : aucun surrogate trouvé (SURROGATES vide, plan sans SE*/eth1)")
    return urls

def create_file(name, size_ko, content_dir=CONTENT_DIR):
    """Génère (ou remplace) un fichier binaire aléatoire de size_ko Ko.
    Retourne (chemin, existait)."""
    root = os.path.realpath(content_dir)
    path = os.path.realpath(os.path.join(root, name))
    if os.path.commonpath([root, path]) != root:
        raise ValueError(f"nom invalide (hors de {root}) : {name}")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    existed = os.path.exists(path)

    # fichier temporaire pour éviter de lire un fichier incomplet  
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp_")
    try:
        with os.fdopen(fd, "wb") as f:
            remaining = size_ko * 1024
            while remaining > 0:
                n = min(1024 * 1024, remaining)
                f.write(os.urandom(n))
                remaining -= n
        os.chmod(tmp, 0o644)       # mkstemp crée en 0600
        os.replace(tmp, path)      # un téléchargement en cours de l'ancienne version se terminera sans problème
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return path, existed


def purge_one(url, name):
    try:
        r = requests.post(f"{url}/purge/{quote(name)}", timeout=PURGE_TIMEOUT)
        return url, r.status_code
    except requests.RequestException as e:
        return url, f"erreur : {e.__class__.__name__}"


def broadcast_purge(name, surrogates):
    """signale l'obsolescence de `name` à tous les surrogates en parallèle pour qu'ils le purge (16 threads max).
    Retourne {url: status}."""
    with ThreadPoolExecutor(max_workers=min(len(surrogates), 16)) as pool:
        return dict(pool.map(lambda u: purge_one(u, name), surrogates))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"Usage : {sys.argv[0]} <nom_fichier> <taille_en_Ko>")

    name = os.path.normpath(sys.argv[1])   # "./a.bin" et "a.bin" donnent la même clé
    try:
        size_ko = int(sys.argv[2])
    except ValueError:
        sys.exit("La taille doit être un entier (en Ko)")
    if size_ko <= 0:
        sys.exit("La taille doit être strictement positive")

    surrogates = load_surrogates()
    path, existed = create_file(name, size_ko)
    print(f"{'Remplacé' if existed else 'Créé'} : {path} ({size_ko} Ko)")

    if existed:
        results = broadcast_purge(name, surrogates)
        for url, status in results.items():
            print(f"  purge {url} -> {status}")
        if any(status != 200 for status in results.values()):
            print("ATTENTION : certains surrogates n'ont pas confirmé la purge")
            sys.exit(1)