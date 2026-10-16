"""
Étape 1 : noyau LFU à buckets (listes doublement chaînées), capacité en OCTETS.

- get / put / remove en O(1), sauf l'éviction (une victime = O(1) la plupart du temps,
  O(nb de fréquences distinctes) quand un bucket se vide et qu'il faut retrouver minFreq).
- À fréquence égale, on évince le MOINS RÉCEMMENT utilisé.
- put() renvoie la liste des clés évincées : la couche disque (étape 5) s'en servira
  pour supprimer les fichiers correspondants.
  provenant du site https://www.geeksforgeeks.org/dsa/least-frequently-used-lfu-cache-implementation/ 
"""


class Node:
    __slots__ = ("key", "size", "cnt", "prev", "next")

    def __init__(self, key, size, cnt=1):
        self.key = key
        self.size = size
        self.cnt = cnt          # fréquence
        self.prev = None # pointeur
        self.next = None # idem


class LFUCache:
    def __init__(self, capacity):
        self.capacity = capacity    # en octets
        self.used = 0               # octets occupés
        self.cacheMap = {}          # clé -> Node
        self.freqMap = {}           # fréquence -> (head, tail)
        self.minFreq = 0            # plus petite fréquence NON VIDE (0 si cache vide)

    # ------------------------------------------------------------ API publique
    def get(self, key):
        """
        Hit : incrémente la fréquence et renvoie True. 
        Miss : renvoie False.
        """
        node = self.cacheMap.get(key)
        if node is None:
            return False
        self._bump(node)
        return True

    def put(self, key, size):
        """
        Insère (ou met à jour) un fichier de `size` octets.
        Renvoie (stocké: bool, évincés: list[clé]).
        - fichier plus grand que la capacité : refusé, rien n'est modifié.
        - sinon on évince en boucle (LFU si même freq on évince le moins récent) jusqu'à avoir la place.
        """
        if size > self.capacity:
            return False, []

        cnt = 1
        old = self.cacheMap.get(key)
        if old is not None:
            # mise à jour : on retire l'ancienne version, elle repart avec cnt + 1
            cnt = old.cnt + 1
            self._unlink(old)

        evicted = []
        while self.used + size > self.capacity:
            victim = self.freqMap[self.minFreq][1].prev   # queue du bucket minFreq
            evicted.append(victim.key)
            self._unlink(victim)

        node = Node(key, size, cnt)
        self.cacheMap[key] = node
        self.used += size
        if not self.freqMap:
            self.minFreq = cnt
        else:
            self.minFreq = min(self.minFreq, cnt)
        self._add(node, cnt)
        return True, evicted

    def remove(self, key):
        """
        Supprime un fichier précis (invalidation / purge). 
        True s'il existait.
        """
        node = self.cacheMap.get(key)
        if node is None:
            return False
        self._unlink(node)
        return True

    def __contains__(self, key):
        return key in self.cacheMap

    def __len__(self):
        return len(self.cacheMap)

    # ------------------------------------------------------------- internes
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
            while n is not tail:
                assert n.cnt == freq, "node dans le mauvais bucket"
                assert n.next.prev is n and n.prev.next is n, "chaînage cassé"
                assert n.key not in seen, "node présent deux fois"
                seen[n.key] = n
                n = n.next
        assert seen == self.cacheMap, "cacheMap et buckets différents"
        assert self.used == sum(n.size for n in seen.values()), "octets mal comptés"
        assert self.used <= self.capacity, "capacité dépassée"
        if self.freqMap:
            assert self.minFreq == min(self.freqMap), "minFreq faux"
        else:
            assert self.minFreq == 0 and not self.cacheMap
