import random
from lfu_core import LFUCache

def test_hit_miss():
    print("Attente : Le cache doit gérer correctement les 'Cache miss' (donnée absente) et les 'Cache hit' (donnée présente).")
    c = LFUCache(10)
    assert not c.get("a")
    assert c.put("a", 4) == (True, [])
    assert c.get("a")
    c.check_invariants()

def test_lfu_eviction():
    print("Attente [Politique LFU] : Évincer le contenu qui reçoit le moins de demandes en moyenne[cite: 2].")
    c = LFUCache(3)
    for k in "abc":
        c.put(k, 1)
    for _ in range(2):
        c.get("a")
        c.get("b")
    # 'a' et 'b' ont été demandés plusieurs fois, 'c' est le moins fréquent
    print(" -> Insertion de 'd' : le cache est plein, il doit évincer 'c' car c'est le moins fréquent.")
    ok, ev = c.put("d", 1)          
    assert ok and ev == ["c"]
    assert "c" not in c and {"a", "b", "d"} == set(c.cacheMap)
    c.check_invariants()

def test_tie_breaks_on_least_recent():
    print("Attente [Politique Mixte] : En cas d'égalité de fréquence, on utilise LRU (Least Recently Used) pour départager et évincer le plus ancien.")
    c = LFUCache(3)
    for k in "abc":                 # tous à fréquence 1 ; a est le plus ancien
        c.put(k, 1)
    ok, ev = c.put("d", 1)
    assert ev == ["a"]
    c.get("b")                      # b monte à 2
    ok, ev = c.put("e", 1)          # restent c et d à fréquence 1 : c plus ancien
    assert ev == ["c"]
    c.check_invariants()

def test_big_file_evicts_several():
    print("Attente [Politique Size-aware] : Si un gros objet arrive, il faut potentiellement évincer plusieurs objets pour faire de la place[cite: 2].")
    c = LFUCache(5)
    for k in "abcde":
        c.put(k, 1)
    for k in "abc":
        c.get(k)
    print(" -> Insertion d'un gros fichier (taille 3) dans un cache de taille 5 : éviction multiple attendue.")
    ok, ev = c.put("big", 3)        # d, e (freq 1) puis le moins récent des freq 2 : a
    assert ok and ev == ["d", "e", "a"]
    assert c.used == 5
    c.check_invariants()

def test_minfreq_recomputed_across_buckets():
    print("Attente : Le système doit recalculer la fréquence minimale correctement, même lors d'évictions massives en cascade.")
    c = LFUCache(6)
    c.put("a", 2)                   # freq 1
    c.put("b", 2)
    c.put("c", 2)
    c.get("b"); c.get("b")          # b : 3
    c.get("c")                      # c : 2
    ok, ev = c.put("big", 6)        # doit tout évincer, buckets 1 -> 2 -> 3
    assert ok and ev == ["a", "c", "b"]
    assert len(c) == 1 and c.minFreq == 1
    c.check_invariants()

def test_too_big_is_refused_without_side_effect():
    print("Attente [Politique Size-aware] : Si un fichier est plus gros que la capacité totale du cache, il doit être refusé sans altérer le cache actuel[cite: 2].")
    c = LFUCache(5)
    c.put("a", 2)
    c.put("b", 2)
    before = (c.used, set(c.cacheMap), c.minFreq)
    assert c.put("huge", 6) == (False, [])
    assert (c.used, set(c.cacheMap), c.minFreq) == before
    c.check_invariants()

def test_update_existing_key_new_size():
    print("Attente : La mise à jour d'un objet existant avec une nouvelle taille doit réévaluer l'espace et potentiellement évincer d'autres objets.")
    c = LFUCache(5)
    c.put("a", 2)
    c.put("b", 2)
    c.get("a")                      # a : 2
    ok, ev = c.put("a", 4)          # nouvelle taille : doit évincer b
    assert ok and ev == ["b"]
    assert c.cacheMap["a"].cnt == 3 and c.used == 4
    c.check_invariants()

def test_update_too_big_keeps_old_version():
    print("Attente : Si la mise à jour d'un fichier dépasse la capacité, l'ancienne version est conservée.")
    c = LFUCache(5)
    c.put("a", 2)
    assert c.put("a", 9) == (False, [])
    assert c.cacheMap["a"].size == 2
    c.check_invariants()

def test_remove():
    print("Attente : La suppression explicite d'une clé doit libérer l'espace (utile pour l'invalidation Post-caching[cite: 3]).")
    c = LFUCache(5)
    c.put("a", 2)
    c.put("b", 2)
    assert c.remove("a") and not c.remove("a")
    assert c.used == 2 and "a" not in c
    c.check_invariants()

def test_zero_capacity():
    print("Attente : Un cache de capacité zéro doit tout refuser.")
    c = LFUCache(0)
    assert c.put("a", 1) == (False, [])
    assert len(c) == 0
    c.check_invariants()

def test_random_against_reference_model():
    print("Attente : Le comportement du cache implémenté doit être strictement identique à un modèle LFU de référence.")
    rng = random.Random(42)
    for _ in range(200):
        cap = rng.randint(1, 40)
        c = LFUCache(cap)
        model = {}                  # clé -> [cnt, tick, size]
        tick = 0
        for _ in range(300):
            tick += 1
            key = rng.randint(0, 12)
            if rng.random() < 0.5:
                hit = c.get(key)
                assert hit == (key in model)
                if hit:
                    model[key][0] += 1
                    model[key][1] = tick
            else:
                size = rng.randint(1, cap + 3)
                ok, ev = c.put(key, size)
                if size > cap:
                    assert (ok, ev) == (False, [])
                else:
                    cnt = 1
                    if key in model:
                        cnt = model.pop(key)[0] + 1
                    exp = []
                    while sum(v[2] for v in model.values()) + size > cap:
                        victim = min(model, key=lambda k: (model[k][0], model[k][1]))
                        exp.append(victim)
                        del model[victim]
                    model[key] = [cnt, tick, size]
                    assert ok and ev == exp, (ev, exp)
            assert set(c.cacheMap) == set(model)
            c.check_invariants()


if __name__ == "__main__":
    print("DÉBUT DES TESTS - Validation des stratégies de Cache (Projet CDN)\n" + "="*60)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            print(f"\n--- Exécution de {name} ---")
            fn()
            print(f" SUCCÈS : Les attentes de {name} sont validées.")
