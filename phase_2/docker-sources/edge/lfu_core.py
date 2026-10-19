
"""
Noyau LFU à buckets (listes doublement chaînées), capacité en OCTETS.

- Aucun thread, aucun disque : uniquement la logique et les métadonnées.
- get / put / remove en O(1) en temps moyen, hors recalcul de minFreq
  et évictions.
- À fréquence égale, l'éviction retire le dernier nœud du bucket.
- put() renvoie (stocké, clés évincées).

Vieillissement :
- age() divise les fréquences par 2 (division entière).
- Les nœuds de l'ancienne fréquence la plus élevée passent en premier
  dans chaque bucket fusionné.
- L'ordre interne de chaque ancien bucket est conservé.
- Les nœuds de fréquence 0 peuvent être purgés avant le vieillissement.
"""


class Node:
    __slots__ = ("key", "size", "cnt", "prev", "next")

    def __init__(self, key, size, cnt=1):
        self.key = key
        self.size = size
        self.cnt = cnt
        self.prev = None
        self.next = None


class LFUCache:
    def __init__(self, capacity):
        self.capacity = capacity
        self.used = 0
        self.cacheMap = {}   # clé -> Node
        self.freqMap = {}    # fréquence -> (head, tail)
        self.minFreq = 0

    # ------------------------------------------------------------ API publique

    def get(self, key):
        """Hit : incrémente la fréquence. Miss : renvoie False."""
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
        - sinon on évince en boucle (LFU, puis le moins récent) jusqu'à avoir la place.
        """
        if size > self.capacity:
            return False, []

        cnt = 1
        old = self.cacheMap.get(key)
        if old is not None:
            # mise à jour : on retire l'ancienne version, elle repart avec cnt + 1
            cnt = old.cnt + 1
            self._unlink(old)

        evicted = self.make_room(size)

        node = Node(key, size, cnt)
        self.cacheMap[key] = node
        self.used += size
        if not self.freqMap:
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
            victim = self.freqMap[self.minFreq][1].prev   # queue du bucket minFreq
            evicted.append(victim.key)
            self._unlink(victim)
        return evicted

    def remove(self, key):
        """Supprime un fichier précis. Renvoie True s'il existait."""
        node = self.cacheMap.get(key)
        if node is None:
            return False

        self._unlink(node)
        return True

    def age(self, purge=True):
        """
        Vieillissement périodique.

        1. Si purge=True, supprime les nœuds déjà à fréquence 0.
        2. Divise toutes les fréquences par 2.
        3. Fusionne les buckets.

        Règle de fusion :
        Les anciennes fréquences les plus élevées sont placées en premier.
        L'ordre des nœuds au sein de chaque ancien bucket est conservé.

        Exemple :
            ancien freq 7 : A -> B
            ancien freq 6 : C -> D

            nouveau freq 3 : A -> B -> C -> D

        Renvoie les clés purgées pour permettre à la couche disque
        de supprimer les fichiers correspondants.

        Complexité : O(n + B log B), où B est le nombre de fréquences
        distinctes et n le nombre de nœuds.
        """
        purged = []

        # Purge avant la division, comme dans la version initiale.
        if purge and 0 in self.freqMap:
            head, tail = self.freqMap[0]
            node = head.next

            while node is not tail:
                nxt = node.next
                purged.append(node.key)
                self._unlink(node)
                node = nxt

        # Parcours des fréquences en ordre décroissant.
        # Pour une même nouvelle fréquence, les anciennes fréquences
        # les plus élevées sont donc ajoutées en premier.
        groups = {}

        for freq in sorted(self.freqMap, reverse=True):
            head, tail = self.freqMap[freq]
            nodes = []

            node = head.next
            while node is not tail:
                nodes.append(node)
                node = node.next

            new_freq = freq // 2

            if new_freq not in groups:
                groups[new_freq] = []

            groups[new_freq].extend(nodes)

        # Reconstruction des buckets.
        # _add insère en tête : on parcourt donc chaque groupe à l'envers.
        self.freqMap = {}

        for new_freq, nodes in groups.items():
            for node in reversed(nodes):
                node.cnt = new_freq
                self._add(node, new_freq)

        self.minFreq = min(self.freqMap) if self.freqMap else 0

        return purged

    def __contains__(self, key):
        return key in self.cacheMap

    def __len__(self):
        return len(self.cacheMap)

    # ------------------------------------------------------------- internes

    def _add(self, node, freq):
        """
        Insère le nœud juste après head :
        le premier nœud est celui qui sera évincé en dernier à fréquence
        égale, et le dernier nœud est la prochaine victime.
        """
        if freq not in self.freqMap:
            head = Node(None, 0, 0)
            tail = Node(None, 0, 0)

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
        """Détache le nœud et supprime le bucket s'il devient vide."""
        node.prev.next = node.next
        node.next.prev = node.prev

        head, tail = self.freqMap[node.cnt]

        if head.next is tail:
            del self.freqMap[node.cnt]
            return True

        return False

    def _unlink(self, node):
        """Retire complètement le nœud du cache."""
        freq = node.cnt
        bucket_gone = self._detach(node)

        del self.cacheMap[node.key]
        self.used -= node.size

        if bucket_gone and self.minFreq == freq:
            self.minFreq = min(self.freqMap) if self.freqMap else 0

    def _bump(self, node):
        """Incrémente la fréquence et déplace le nœud vers le nouveau bucket."""
        old_freq = node.cnt
        bucket_gone = self._detach(node)

        node.cnt += 1

        if bucket_gone and self.minFreq == old_freq:
            self.minFreq = node.cnt

        self._add(node, node.cnt)

    # ---------------------------------------------------------- vérification

    def check_invariants(self):
        """Lève AssertionError si la structure du cache est incohérente."""
        seen = {}

        for freq, (head, tail) in self.freqMap.items():
            assert head.next is not tail, (
                f"bucket {freq} vide mais présent"
            )

            node = head.next

            while node is not tail:
                assert node.cnt == freq, "nœud dans le mauvais bucket"
                assert node.next.prev is node and node.prev.next is node, (
                    "chaînage cassé"
                )
                assert node.key not in seen, "nœud présent deux fois"

                seen[node.key] = node
                node = node.next

        assert seen == self.cacheMap, (
            "cacheMap et buckets différents"
        )
        assert self.used == sum(n.size for n in seen.values()), (
            "octets mal comptés"
        )
        assert self.used <= self.capacity, "capacité dépassée"

        if self.freqMap:
            assert self.minFreq == min(self.freqMap), "minFreq faux"
        else:
            assert self.minFreq == 0 and not self.cacheMap
