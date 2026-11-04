# Import du noyau LFU (tu peux aussi utiliser LFU_aging selon la version que tu testes)
from lfu_core import LFUCache 

def test_lfu_eviction():
    # Initialisation avec une capacité de 100 octets
    cache = LFUCache(100)
    
    print("1. Remplissage initial...")
    cache.put("fichier_A", 40)
    cache.put("fichier_B", 40)
    # Le cache contient 80/100 octets. Les deux fichiers ont une fréquence de 1.
    
    print("2. Simulation d'un 'Hit' sur fichier_A...")
    # Le get() incrémente la fréquence de fichier_A qui passe à 2.
    cache.get("fichier_A") 
    
    print("3. Déclenchement de l'éviction...")
    # On tente d'insérer 30 octets. Total nécessaire : 80 + 30 = 110 octets (dépassement).
    # Le LFU doit évincer fichier_B (fréquence 1), et conserver fichier_A (fréquence 2).
    ok, evicted = cache.put("fichier_C", 30)
    
    print(f"Fichiers évincés : {evicted}")
    
    # Assertions pour confirmer que la logique LFU a fonctionné
    assert "fichier_B" in evicted, "Erreur : fichier_B aurait dû être évincé (fréquence la plus basse)."
    assert "fichier_A" not in evicted, "Erreur : fichier_A a été évincé malgré sa fréquence plus élevée."
    assert "fichier_C" in cache, "Erreur : fichier_C n'a pas été stocké."
    
    # 4. Vérification de l'intégrité de la structure interne
    cache.check_invariants()
    print("Succès : Le noyau LFU fonctionne correctement et la structure est cohérente !")

if __name__ == "__main__":
    test_lfu_eviction()