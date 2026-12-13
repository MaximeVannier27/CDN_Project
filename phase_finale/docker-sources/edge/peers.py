"""Partage de la table des fichiers entre edges d'un même cluster.

Variables d'environnement :
  SELF_ADDR : adresse de cet edge vue par les pairs (ex. 100.0.1.11)
  PEERS     : adresses des autres edges, séparées par des virgules
              (ex. 100.0.1.12,100.0.1.13)
"""
import os
import queue
import threading
import time
import logging
import requests
from flask import Blueprint, abort, jsonify, request, send_file

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("peers")

SELF_ADDR = os.environ.get("SELF_ADDR", "")
PEERS = [p for p in os.environ.get("PEERS", "").split(",") if p]
log.info("PEERS=%s SELF_ADDR=%s", PEERS, SELF_ADDR)
# ['100.0.1.12', '100.0.1.13']

NOTIFY_TIMEOUT = (1, 2)    # annonces : on ne s'acharne pas
RESYNC_PERIOD = 60.0       # secondes entre deux resynchronisations complètes

_cache = None              # renseigné par init()


class PeerTable:
    """ clé -> ensemble des voisins qui ont a priori le fichier en cache"""

    def __init__(self):
        self._lock = threading.Lock()
        self._holders = {}

    def add(self, key, peer):
        with self._lock:
            self._holders.setdefault(key, set()).add(peer)

    def remove(self, key, peer=None):
        """peer=None : oublie la clé pour tous les pairs (cas d'une purge)"""
        with self._lock:
            if peer is None:
                self._holders.pop(key, None)
                return
            holders = self._holders.get(key)
            if holders:
                holders.discard(peer)
                if not holders:
                    del self._holders[key]

    def holders(self, key):
        with self._lock:
            return list(self._holders.get(key, ()))

    def snapshot(self):
        """pour afficher {clé: [pairs]}"""
        with self._lock:
            return {key: sorted(peers) for key, peers in self._holders.items()}

    def set_peer_keys(self, peer, keys):
        """Remplace ce qu'on sait d'un pair par ce qu'il nous a envoyé lors d'une resynchro"""
        keys = set(keys)
        with self._lock:
            for key in list(self._holders):
                if key not in keys:
                    self._holders[key].discard(peer)
                    if not self._holders[key]:
                        del self._holders[key]
            for key in keys:
                self._holders.setdefault(key, set()).add(peer)


table = PeerTable()

# émission d'annonces vers les pairs
_events = queue.Queue()

def announce(event, key):
    """event = 'announce' (j'ai le fichier) ou 'withdraw' (je ne l'ai plus).
    Ne bloque pas : l'envoi réel est fait par un thread de fond."""
    _events.put((event, key))


def _notify_worker():
    """#file d'attente de requêtes announce ou withdraw à envoyer aux peers"""
    while True:
        event, key = _events.get()
        for peer in PEERS:
            try:
                r = requests.post( 
                    f"http://{peer}/_peer/{event}/{key}",
                    headers={"X-Peer-Addr": SELF_ADDR},
                    timeout=NOTIFY_TIMEOUT,
                )
                r.raise_for_status()
            except requests.RequestException as exc:
                log.warning("Echec %s(%s) vers %s : %s", event, key, peer, exc)


def _resync_once():
    for peer in PEERS:
        try:
            r = requests.get(f"http://{peer}/_peer/keys", timeout=(1, 5))
            r.raise_for_status()
            table.set_peer_keys(peer, r.json())
            log.info("Resynchronisation avec %s : %d clés", peer, len(r.json()))
            log.info("Table des holders : %s", table.snapshot())
        except (requests.RequestException, ValueError):
            pass           # on garde les anciennes infos de ce pair


def _resync_loop():
    while True:
        _resync_once()
        time.sleep(RESYNC_PERIOD)


# réception des annonces
bp = Blueprint("peers", __name__, url_prefix="/_peer")


def _sender():
    peer = request.remote_addr
    claimed = request.headers.get("X-Peer-Addr", "")
    if peer in PEERS:
        return peer
    if claimed in PEERS:
        return claimed
    abort(403)


@bp.route("/announce/<path:key>", methods=["POST"])
def recv_announce(key):
    log.info("Annonce reçue de %s pour ajouter %s", _sender(), key)
    table.add(key, _sender())
    return "", 204


@bp.route("/withdraw/<path:key>", methods=["POST"])
def recv_withdraw(key):
    log.info("Annonce reçue de %s pour retirer %s", _sender(), key)
    table.remove(key, _sender())
    return "", 204


@bp.route("/keys")
def list_keys():
    """Clés actuellement en cache ici (utilisé pour la resynchronisation)."""
    return jsonify(_cache.keys())


@bp.route("/get/<path:key>")
def peer_get(key):
    """Sert un fichier UNIQUEMENT depuis le cache : pas de boucles entre voisins
    et ça ne compte pas dans les stats de hits/misses."""
    f = _cache.open(key, count=False)
    if not f:
        abort(404)
    size = os.fstat(f.fileno()).st_size
    log.info("%s servi au voisin %s (%d octets)", key, request.remote_addr, size)
    resp = send_file(f, download_name=key, conditional=False)
    resp.headers["Content-Length"] = str(size)
    return resp


def init(app, cache):
    global _cache
    _cache = cache
    app.register_blueprint(bp)
    cache.on_evict = lambda key: announce("withdraw", key)   # éviction LFU
    threading.Thread(target=_notify_worker, daemon=True).start()
    threading.Thread(target=_resync_loop, daemon=True).start()
