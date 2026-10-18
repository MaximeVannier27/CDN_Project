"""
Noyau LFU à buckets (listes doublement chaînées), capacité en OCTETS.

- Aucun thread, aucun disque : uniquement la logique et les métadonnées.
- get / put / remove en O(1), sauf l'éviction (une victime = O(1) la plupart du temps,
  O(nb de fréquences distinctes) quand un bucket se vide et qu'il faut retrouver minFreq).
- À fréquence égale, on évince le MOINS RÉCEMMENT utilisé.
- put() renvoie la liste des clés évincées : la couche disque (étape 5) s'en servira
  pour supprimer les fichiers correspondants.

Étape 3 : age() = passe de vieillissement périodique (fréquences divisées par 2)
et purge des fichiers restés inactifs. Elle sera appelée par un thread (étape 4).
"""
import heapq


class Node:
    __slots__ = ("key", "size", "cnt", "tick", "prev", "next")

    def __init__(self, key, size, cnt=1, tick=0):
        self.key = key
        self.size = size
        self.cnt = cnt          # fréquence
        self.tick = tick        # « horloge » du dernier usage (plus grand = plus récent)
        self.prev = None
        self.next = None


class LFUCache:
    def __init__(self, capacity):
        self.capacity = capacity    # en octets
        self.used = 0               # octets occupés
        self.cacheMap = {}          # clé -> Node
        self.freqMap = {}           # fréquence -> (head, tail), sentinelles
        self.minFreq = 0            # plus petite fréquence NON VIDE (0 si cache vide)
        self._clock = 0             # incrémenté à chaque get / put

    # ------------------------------------------------------------ API publique
    def get(self, key):
        """Hit : incrémente la fréquence et renvoie True. Miss : renvoie False."""
        node = self.cacheMap.get(key)
        if node is None:
            return False
        self._bump(node) # +1 frequence, change de bucket
        return True

    def put(self, key, size):
        """
        Insère (ou met à jour) un fichier de `size` octets.
        Renvoie (stocké: bool, évincés: list[clé]).
        - fichier plus grand que la capacité : refusé, rien n'est modifié.
        - sinon on évince en boucle (LFU, puis le moins récent) jusqu'à avoir la place.
        """
        if size > self.capacity:
            return False, []

        cnt = 1 #initialisation du hit
        old = self.cacheMap.get(key)
        if old is not None:
            # mise à jour : on retire l'ancienne version, elle repart avec cnt + 1
            cnt = old.cnt + 1
            self._unlink(old) #retirer l'ancien noeud pour la màj

        evicted = self.make_room(size)

        node = Node(key, size, cnt, self._touch())
        self.cacheMap[key] = node #ajout du nouveau fichier
        self.used += size
        if not self.freqMap: #s'il n'y plus de bucket / cache est vide
            self.minFreq = cnt
        else:
            self.minFreq = min(self.minFreq, cnt)
        self._add(node, cnt)
        return True, evicted

    def make_room(self, size, extra=0):
        """
        Évince (LFU, puis le moins récent) jusqu'à ce que used + extra + size <= capacité.
        `extra` = octets déjà promis à des téléchargements en cours (réservations).
        Renvoie la liste des clés évincées, ou None si c'est impossible même en vidant
        tout le cache (dans ce cas RIEN n'est évincé).
        """
        if extra + size > self.capacity:
            return None
        evicted = []
        while self.used + extra + size > self.capacity:
            victim = self.freqMap[self.minFreq][1].prev   # queue du bucket minFreq, 1 pour tail puis prev pour le vrai noeud devant le tail
            evicted.append(victim.key)
            self._unlink(victim)
        return evicted

    def remove(self, key):
        """Supprime un fichier précis (invalidation / purge). True s'il existait.
        est utilise dans disk_cache.py"""
        node = self.cacheMap.get(key)
        if node is None:
            return False
        self._unlink(node)
        return True

    def age(self, purge=True):
        """
        Passe de vieillissement : divise toutes les fréquences par 2 (division entière).

        - purge=True : AVANT de diviser, supprime les fichiers déjà à 0, c'est-à-dire
          ceux qui n'ont reçu aucun hit pendant toute la période écoulée et dont la
          fréquence était déjà tombée à 0. Un fichier demandé une fois puis plus jamais
          est donc purgé à la 2e passe ; un fichier à 1024 hits met ~12 passes.
        - La division par 2 conserve l'ordre LFU (au pire deux fréquences deviennent
          égales) ; les buckets voisins fusionnent, et à l'intérieur d'un bucket fusionné
          l'ordre de récence est reconstruit exactement grâce à `tick`.

        Renvoie la liste des clés purgées (à supprimer du disque par l'appelant).
        Coût : O(n + B log B), B = nombre de fréquences distinctes.
        """
        purged = []
        if purge and 0 in self.freqMap:
            head, tail = self.freqMap[0]
            n = head.next
            while n is not tail:
                nxt = n.next
                purged.append(n.key)
                self._unlink(n)
                n = nxt

        # regroupe les nœuds par nouvelle fréquence, du plus récent au plus ancien
        groups = {}
        for freq in sorted(self.freqMap):
            head, tail = self.freqMap[freq]
            nodes = []
            n = head.next
            while n is not tail:
                nodes.append(n)
                n = n.next
            new = freq // 2
            if new in groups:
                groups[new] = list(heapq.merge(groups[new], nodes,
                                               key=lambda x: x.tick, reverse=True))
            else:
                groups[new] = nodes

        # reconstruit les buckets (on ajoute du plus ancien au plus récent : _add met en tête dans queue)
        self.freqMap = {}
        for new, nodes in groups.items():
            for node in reversed(nodes):
                node.cnt = new
                self._add(node, new)
        self.minFreq = min(self.freqMap) if self.freqMap else 0
        return purged

    def __contains__(self, key):
        return key in self.cacheMap

    def __len__(self):
        return len(self.cacheMap)

    # ------------------------------------------------------------- internes
    def _touch(self):
        self._clock += 1
        return self._clock

    def _add(self, node, freq):
        """Insère le node juste après head dans le bucket `freq` (le plus récent en tête)."""
        if freq not in self.freqMap:
            head, tail = Node(None, 0, 0), Node(None, 0, 0)
            head.next = tail
            tail.prev = head
            self.freqMap[freq] = (head, tail)
        head = self.freqMap[freq][0]
        nxt = head.next
        node.next = nxt
        node.prev = head
        head.next = node
        nxt.prev = node

    def _detach(self, node):
        """Détache le node de sa liste ; supprime le bucket s'il devient vide.
        Renvoie True si le bucket a été supprimé."""
        node.prev.next = node.next
        node.next.prev = node.prev
        head, tail = self.freqMap[node.cnt]
        if head.next is tail:
            del self.freqMap[node.cnt]
            return True
        return False

    def _unlink(self, node):
        """Retire complètement le node du cache (liste, table, octets, minFreq)."""
        freq = node.cnt
        bucket_gone = self._detach(node)
        del self.cacheMap[node.key]
        self.used -= node.size
        if bucket_gone and self.minFreq == freq:
            # le bucket minimal vient de disparaître : on retrouve le suivant
            self.minFreq = min(self.freqMap) if self.freqMap else 0

    def _bump(self, node):
        """Fréquence + 1 : le node change de bucket (en tête = le plus récent)."""
        old = node.cnt
        bucket_gone = self._detach(node)
        node.cnt += 1
        node.tick = self._touch()
        if bucket_gone and self.minFreq == old:
            self.minFreq = node.cnt          # le nouveau bucket est juste au-dessus
        self._add(node, node.cnt)

    # ---------------------------------------------------------- vérification
    def check_invariants(self):
        """Utilisé par les tests : lève AssertionError si la structure est incohérente."""
        seen = {}
        for freq, (head, tail) in self.freqMap.items():
            assert head.next is not tail, f"bucket {freq} vide mais présent"
            n = head.next
            last_tick = None
            while n is not tail:
                assert n.cnt == freq, "node dans le mauvais bucket"
                assert n.next.prev is n and n.prev.next is n, "chaînage cassé"
                assert n.key not in seen, "node présent deux fois"
                if last_tick is not None:
                    assert n.tick < last_tick, "bucket mal ordonné par récence"
                last_tick = n.tick
                seen[n.key] = n
                n = n.next
        assert seen == self.cacheMap, "cacheMap et buckets différents"
        assert self.used == sum(n.size for n in seen.values()), "octets mal comptés"
        assert self.used <= self.capacity, "capacité dépassée"
        if self.freqMap:
            assert self.minFreq == min(self.freqMap), "minFreq faux"
        else:
            assert self.minFreq == 0 and not self.cacheMap
