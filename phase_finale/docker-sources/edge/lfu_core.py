"""
LFU à buckets (listes doublement chaînées), capacité en octets

- un noeud = (key,taille_fichier,cnt (freq), pointeurs suivants/précédents)
- get / put / remove / age / make_room (méthodes publiques)
- À fréquence égale, l'éviction retire le dernier nœud du bucket (tail de la liste), cela revient à un LRU

Stratégie de vieillissement :
- age() divise les fréquences par 2 
- Les nœuds de l'ancienne fréquence la plus élevée passent en premier dans chaque bucket fusionné
    exemple : ancien freq 7 : A -> B, ancien freq 6 : C -> D
              nouveau freq 3 : A -> B -> C -> D
- L'ordre interne de chaque ancien bucket est conservé

"""


class Node:
    __slots__ = ("key", "size", "cnt", "prev", "next")

    def __init__(self, key, size, cnt=1):
        self.key = key #chemin du fichier
        self.size = size
        self.cnt = cnt #nombre de hit
        self.prev = None
        self.next = None


class LFUCache:
    def __init__(self, capacity):
        self.capacity = capacity
        self.used = 0
        self.cacheMap = {}   # dictionnaire clé -> nœud
        self.freqMap = {}    # dictionnaire fréquence -> (head, tail)
        self.minFreq = 0

    # méthodes publiques

    def get(self, key):
        """
        Hit : incrémente la fréquence
        Miss : renvoie False
        """
        node = self.cacheMap.get(key)
        if node is None:
            return False

        self._bump(node)
        return True

    def put(self, key, size):
        """
        Insère (ou met à jour) un fichier de size octets
        Renvoie (stocké: bool, évincés: list[clé])
        - fichier plus grand que le cache : refusé, rien n'est modifié
        - sinon on supprime les fichiers en boucle (LFU, puis le moins récent) jusqu'à avoir la place
        """

        #fichier trop grand
        if size > self.capacity:
            return False, []

        cnt = 1
        # mise à jour : on retire l'ancienne version avec unlink, elle repart avec cnt + 1
        old = self.cacheMap.get(key)
        if old is not None:
            cnt = old.cnt + 1
            self._unlink(old)

        # liste des fichiers évincés 
        evicted = self.make_room(size)

        # insertion du nouveau fichier dans le cache
        node = Node(key, size, cnt)
        self.cacheMap[key] = node
        self.used += size
        # mise à jour de minFreq : si le cache était vide sinon on prend le min
        if not self.freqMap:
            self.minFreq = cnt
        else:
            self.minFreq = min(self.minFreq, cnt)
        self._add(node, cnt)
        return True, evicted
      
    def make_room(self, size, extra=0):
        """
        Évince (LFU, puis le moins récent) jusqu'à ce que used + extra + size <= capacité
        extra = octets déjà promis à des téléchargements en cours (réservations)
        Renvoie la liste des clés évincées, ou None si c'est impossible même en vidant
        tout le cache (dans ce cas RIEN n'est évincé)
        """
        if extra + size > self.capacity:
            return None
        evicted = []
        while self.used + extra + size > self.capacity: # on fait du ménage dans le cache pour nouveau fichier
            victim = self.freqMap[self.minFreq][1].prev   # queue du bucket minFreq
            evicted.append(victim.key)
            self._unlink(victim)
        return evicted

    def remove(self, key):
        """
        Supprime un fichier précis. Renvoie True s'il existait.
        C'est pour permettre à la classe DiskCache de supprimer le fichier correspondant.
           """
        node = self.cacheMap.get(key)
        if node is None:
            return False
        self._unlink(node)
        return True

    def age(self, purge=False):
        """
        Vieillissement périodique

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

        Renvoie les clés purgées pour permettre à la classe DiskCache
        de supprimer les fichiers correspondants.
        Reutilise dans DiskCache dans la méthode du même nom
        """
        purged = []

        # Purge avant la division, comme dans la version initiale.
        if purge and 0 in self.freqMap:
            head, tail = self.freqMap[0] # 1er bucket à freq 0
            node = head.next

            while node is not tail:
                nxt = node.next
                purged.append(node.key)
                self._unlink(node)
                node = nxt

        
        
        groups = {}
        # Parcours des fréquences en ordre décroissant.
        # Pour une même nouvelle fréquence, les anciennes fréquences les plus élevées sont donc ajoutées en premier.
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

    # méthodes internes 

    def _add(self, node, freq):
        """
        Insère le nœud juste après head :
        le premier nœud est celui qui sera évincé en dernier à fréquence
        égale, et le dernier nœud est la prochaine victime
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
            del self.freqMap[node.cnt] #suppr bucket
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

