#!/bin/sh
set -e

HOST=$(hostname)
echo "=== Initialisation de la machine : $HOST ==="

# Emplacement du fichier CSV dans le conteneur
CSV_FILE="/app/plan_adressage.csv"

# Fonction pour convertir un masque (ex: 255.255.255.0) en notation CIDR (ex: 24)
mask2cidr() {
    nbits=0
    OLDIFS=$IFS
    IFS=.
    for dec in $1; do
        case $dec in
            255) nbits=$((nbits+8));;
            254) nbits=$((nbits+7));;
            252) nbits=$((nbits+6));;
            248) nbits=$((nbits+5));;
            240) nbits=$((nbits+4));;
            224) nbits=$((nbits+3));;
            192) nbits=$((nbits+2));;
            128) nbits=$((nbits+1));;
            0)   nbits=$((nbits+0));;
        esac
    done
    IFS=$OLDIFS
    echo "$nbits"
}

if [ -f "$CSV_FILE" ]; then
    # Recherche toutes les lignes du CSV correspondant au hostname courant
    # Supporte les séparateurs virgule ou tabulation/espace
    grep -E "^${HOST}[,\t ]" "$CSV_FILE" | while IFS=',	 ' read -r NODE IFACE IP MASK GW REST; do
        
        # Ignorer si la ligne est vide ou mal formée
        [ -z "$IFACE" ] && continue

        # Conversion du masque en prefix CIDR
        CIDR=$(mask2cidr "$MASK")

        echo "Configuration de $IFACE : $IP/$CIDR"

        # Activation de l'interface et attribution de l'IP
        ip link set "$IFACE" up
        ip addr add "${IP}/${CIDR}" dev "$IFACE"

        # Ajout de la passerelle par défaut si elle est spécifiée dans le CSV
        if [ -n "$GW" ] && [ "$GW" != "-" ]; then
            echo "Ajout de la route par défaut via $GW"
            ip route add default via "$GW" dev "$IFACE" 2>/dev/null || true
        fi
    done
else
    echo "ERREUR : $CSV_FILE introuvable !"
    exit 1
fi

ethtool -K eth0 tso off gso off gro off 2>/dev/null || true

# Copie des fichiers data et app vers un volume accessible depuis l'hôte
mkdir -p /data /app

for f in /opt/app-src/*; do
    [ -e "$f" ] || continue
    target="/app/$(basename "$f")"
    [ ! -e "$target" ] && cp "$f" "$target"
done

for f in /opt/data-src/*; do
    [ -e "$f" ] || continue
    target="/data/$(basename "$f")"
    [ ! -e "$target" ] && cp "$f" "$target"
done

#creation de fichiers binaires aléatoires pour tester le cache
# environ 13,10 Mo pour un cache de capacité de 5Mo
mk() {
    [ -f "/data/$1" ] || head -c "$2" /dev/urandom > "/data/$1"
}

mk s1.bin   1048576
mk s2.bin   1048576
mk s3.bin   1048576
mk s4.bin   1048576
mk k500.bin 512000
mk m2.bin   2097152
mk big.bin  6291456 # lui ne devrait pas marcher dans le cache de 5Mo

export DATA_DIR=/data

exec python3 /app/app.py