"""
Cache disque thread-safe pour le surrogate : relie le noyau LFU (lfu_core.py) aux fichiers.

- Un SEUL verrou protège le noyau, le compteur de réservations et les opérations sur les
  fichiers du cache. Chaque section critique dure quelques microsecondes : le téléchargement
  depuis l'origin et l'envoi au client se font HORS verrou.
- Les fichiers sont nommés par le SHA-256 de leur chemin : pas de traversée de répertoire,
  pas de souci de caractères spéciaux.
- Cache hit:
    open(key)
    ↓
    LFU trouve la clé
    ↓
    fréquence augmentée
    ↓
    fichier ouvert
- Cache miss reussi:
    open(key) renvoie None
    ↓
    reserve(size)
    ↓
    téléchargement dans un fichier temporaire
    ↓
    commit(key, tmp, size)
    ↓
    fichier déplacé définitivement dans le cache
- Cache miss échoué (fichier trop gros ou téléchargement raté) :
    reserve(size)
    ↓
    téléchargement échoué
    ↓
    release(size)
"""
import hashlib
import logging
import os
import re
import threading
import uuid

from lfu_core import LFUCache

log = logging.getLogger("surrogate.cache")

_OURS = re.compile(r"^[0-9a-f]{64}(\.tmp\.[0-9a-f]+)?$")   # ne prends en compte que les fichiers SHA256 ou tmp qu'on a créé (ne va pas supp index.html etc..)


class DiskCache:
    def __init__(self, cache_dir, capacity, aging_period=60.0):
        self.dir = cache_dir
        self.capacity = capacity
        self.aging_period = aging_period
        self.core = LFUCache(capacity)
        self.lock = threading.Lock() #empeche 2 threads de modifier le cache en même temps
        self.reserved = 0                 # octets promis aux téléchargements en cours
        self._stop = threading.Event()
        self._wipe()

    # ----------------------------------------------------------------- utilitaires
    def _wipe(self):
        """Le noyau est en mémoire : au démarrage, on supprime les fichiers laissés par
        une exécution précédente (uniquement ceux qui portent NOTRE nommage)."""
        os.makedirs(self.dir, exist_ok=True)
        for name in os.listdir(self.dir):
            if _OURS.match(name):
                try:
                    os.remove(os.path.join(self.dir, name))
                except OSError:
                    pass

    def _path(self, key):
        """Traduit nom de fichier logique (ex: "image.jpg") en nom de fichier physique (ex: "cache/3a7bd3e2360a3d80c5f1g7h8i9j0")"""
        return os.path.join(self.dir, hashlib.sha256(key.encode()).hexdigest())

    def _delete(self, keys):
        """Supprime les fichiers de ces clés (verrou déjà tenu)."""
        for k in keys:
            try:
                os.remove(self._path(k))
            except FileNotFoundError:
                pass

    # ------------------------------------------------------------------- lecture
    def open(self, key):
        """Hit : incrémente la fréquence et renvoie un fichier ouvert (à fermer par
        l'appelant). Miss : renvoie None."""
        with self.lock:
            if not self.core.get(key):
                return None
            try:
                return open(self._path(key), "rb")
            except FileNotFoundError:           # incohérence disque/mémoire : on se corrige
                self.core.remove(key)
                return None
    def purge(self, key):
        """Supprime un fichier du cache (noyau + disque). Renvoie True s'il y était."""
        with self.lock:
            if not self.core.remove(key):
                return False
            self._delete([key])
            return True
    # ------------------------------------------------------------------ écriture
    def reserve(self, size):
        """
        Réserve `size` octets en évinçant si nécessaire (LFU). True si la place est
        garantie ; False si c'est impossible (fichier trop gros) : alors rien n'est évincé
        et l'appelant sert le fichier sans le stocker.
        Si True, il FAUT appeler commit() ou release().
        """
        with self.lock:
            evicted = self.core.make_room(size, extra=self.reserved) # extra pour telechargement en cours
            if evicted is None:
                return False
            self._delete(evicted)
            if evicted:
                log.info("EVICT %s", " ".join(evicted))
            self.reserved += size
            return True

    def release(self, size):
        """Annule une réservation (téléchargement échoué)."""
        with self.lock:
            self.reserved -= size

    def tmp_path(self, key):
        """Fichier temporaire où écrire le téléchargement avant commit().
        pour éviter qu'un autre client lise un fichier à moitié écrit. """
        return self._path(key) + ".tmp." + uuid.uuid4().hex[:8]

    def commit(self, key, tmp, size):
        """
        Transforme la réservation en entrée du cache : renommage atomique (personne ne lit
        jamais un fichier à moitié écrit) puis ouverture. Renvoie le fichier ouvert pour le
        premier client, obtenu sous verrou donc à l'abri d'une éviction concurrente.
        """
        with self.lock:
            self.reserved -= size
            ok, evicted = self.core.put(key, size)   # la place est garantie par reserve()
            self._delete(evicted)
            if not ok:                                # ne devrait jamais arriver
                os.remove(tmp)
                return None
            os.replace(tmp, self._path(key))
            return open(self._path(key), "rb")

    # --------------------------------------------------------- vieillissement / purge
    def age(self):
        """Une passe de vieillissement (fréquences / 2) + purge des fichiers inactifs."""
        with self.lock:
            purged = self.core.age()
            self._delete(purged)
        log.info("AGE purged=%s", " ".join(purged) if purged else "-")
        return purged

    def start_aging_thread(self):
        "thread périodique pour vieillir le cache automatiquement"
        def loop():
            while not self._stop.wait(self.aging_period):
                self.age()
        t = threading.Thread(target=loop, name="cache-aging", daemon=True)
        t.start()
        return t

    def stop(self):
        self._stop.set()

    # ----------------------------------------------------------------- observation
    def snapshot(self):
        with self.lock:
            files = sorted(((k, n.size, n.cnt) for k, n in self.core.cacheMap.items()),
                           key=lambda t: (-t[2], t[0]))
            return {"capacity": self.capacity, "used": self.core.used,
                    "reserved": self.reserved, "files": files}
