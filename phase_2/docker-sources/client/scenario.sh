#!/bin/sh
# Scénario de test du cache, à lancer depuis cdn-client :   sh /scenario.sh
# Le surrogate doit être fraîchement démarré (cache vide) et l'origin joignable.
# Variables : BASE (adresse du surrogate), par défaut http://192.168.10.2

BASE=${BASE:-http://10.0.0.1}
ok=0
ko=0

# valeur de l'en-tête X-Cache pour un fichier (HIT, MISS, BYPASS, DEFAULT, LOCAL)
xc() { curl -s -o /dev/null -D - "$BASE/$1" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-cache"{print $2}'; }
in_cache() { curl -s "$BASE/__cache" | grep -q "^$1 "; }

check() {  # description, attendu, obtenu
    if [ "$2" = "$3" ]; then echo "  OK    $1  ($3)"; ok=$((ok+1))
    else echo "  ECHEC $1 : attendu $2, obtenu '$3'"; ko=$((ko+1)); fi
}
present() { if in_cache "$1"; then check "$1 est en cache" oui oui; else check "$1 est en cache" oui non; fi; }
absent()  { if in_cache "$1"; then check "$1 a quitté le cache" oui non; else check "$1 a quitté le cache" oui oui; fi; }

echo "== 1. Miss puis hit"
check "s1.bin, 1re requête" MISS "$(xc s1.bin)"
check "s1.bin, 2e requête"  HIT  "$(xc s1.bin)"

echo "== 2. On remplit le cache (limite 5 Mo)"
for f in s2.bin s3.bin s4.bin k500.bin; do check "$f" MISS "$(xc $f)"; done

echo "== 3. s1 et s2 deviennent populaires"
for i in 1 2 3; do xc s1.bin > /dev/null; done
for i in 1 2;   do xc s2.bin > /dev/null; done

echo "== 4. Un fichier de 2 Mo force des évictions : les moins fréquents partent"
check "m2.bin" MISS "$(xc m2.bin)"
absent s3.bin
absent s4.bin
present s1.bin
present s2.bin
present k500.bin
check "s1.bin toujours servi depuis le cache" HIT "$(xc s1.bin)"

echo "== 5. Fichier de 6 Mo (plus gros que le cache) : servi sans être stocké"
check "big.bin" BYPASS "$(xc big.bin)"
absent big.bin

echo "== 6. Fichier inexistant sur l'origin : image par défaut"
check "inconnu.bin" DEFAULT "$(xc inconnu.bin)"

echo "== 7. Vieillissement (effet « Gangnam Style »)"
echo "   s1 a ~6 hits ; k500 et m2 n'en ont qu'un. On force des passes :"
curl -s -X POST "$BASE/__age"      # passe 1 : toutes les fréquences / 2
curl -s -X POST "$BASE/__age"      # passe 2 : k500 et m2 (déjà à 0) sont purgés
present s1.bin
present s2.bin
absent k500.bin
absent m2.bin
curl -s -X POST "$BASE/__age"      # passe 3 : s2 purgé
absent s2.bin
present s1.bin
curl -s -X POST "$BASE/__age"      # passe 4 : même s1 (le plus populaire) finit purgé
absent s1.bin
check "s1.bin redemandé après purge" MISS "$(xc s1.bin)"

echo
echo "Etat final du cache :"
curl -s "$BASE/__cache"
echo
echo "Résultat : $ok OK, $ko ECHEC"
[ "$ko" -eq 0 ]
