#!/bin/sh
set -e

HOST=$(hostname)
echo "=== Initialisation de la machine : $HOST ==="

# Emplacement du fichier CSV dans le conteneur
CSV_FILE="/app/plan_adressage.csv"

# Extraction de la liste des peers pour le partaage d'entrée de cache (autres SE du même cluster)
GROUP=${HOST:2:1}
PEERS=$(awk -F, -v host="$HOST" -v g="$GROUP" '
  $1 ~ "^SE" g "[0-9]+$" && $1 != host && $2 == "eth1" { print $3 }
' "$CSV_FILE" | paste -sd, -)
export PEERS

SELF_ADDR=$(grep -E "^${HOST},eth1," "$CSV_FILE" | cut -d, -f3) # adresse eth1 pour le partage de cache
export SELF_ADDR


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

# Désactiver le filtrage strict des paquets (rp_filter)
sysctl -w net.ipv4.conf.all.rp_filter=0 2>/dev/null || true
sysctl -w net.ipv4.conf.eth0.rp_filter=0 2>/dev/null || true
sysctl -w net.ipv4.conf.eth1.rp_filter=0 2>/dev/null || true

# Empêcher les conteneurs de répondre aux requêtes ARP pour l'IP de la loopback
sysctl -w net.ipv4.conf.all.arp_ignore=1 2>/dev/null || true
sysctl -w net.ipv4.conf.all.arp_announce=2 2>/dev/null || true

# Désactivation de l'offloading pour éviter de saturer les files Cisco Dynamips
for iface in eth0 eth1; do
    ethtool -K "$iface" tso off gso off gro off 2>/dev/null || true
done


#CONFIGURATION FRR & ROUTAGE SO
case "$HOST" in
    SE*)
        echo "=== Génération dynamique de la configuration FRR (iBGP AS 100) ==="

        TRANSIT_IP=$(awk -F'[,\t ]+' -v host="$HOST" '$1==host && $2=="eth0" {gsub(/\r/,""); print $3}' "$CSV_FILE")
        BGP_NEIGHBOR=$(awk -F'[,\t ]+' -v host="$HOST" '$1==host && $2=="eth0" {gsub(/\r/,""); print $5}' "$CSV_FILE")
        ETH1_IP=$(awk -F'[,\t ]+' -v host="$HOST" '$1==host && $2=="eth1" {gsub(/\r/,""); print $3}' "$CSV_FILE")

        LOCAL_AS="100"

        if [ -n "$TRANSIT_IP" ] && [ -n "$BGP_NEIGHBOR" ] && [ "$BGP_NEIGHBOR" != "-" ]; then
            echo "Configuration iBGP : AS $LOCAL_AS, Router-ID $TRANSIT_IP, Voisin $BGP_NEIGHBOR"
            mkdir -p /etc/frr
            cat <<EOF > /etc/frr/frr.conf
frr defaults traditional
hostname $HOST
log syslog informational
!
interface lo
 ip address 100.0.0.1/32
!
router bgp $LOCAL_AS
 bgp router-id $TRANSIT_IP
 neighbor $BGP_NEIGHBOR remote-as $LOCAL_AS
 neighbor $BGP_NEIGHBOR description Routeur-CDN
 neighbor $BGP_NEIGHBOR update-source eth0
 timers bgp 10 30
 !
 address-family ipv4 unicast
  network 100.0.0.1/32
 exit-address-family
!
EOF
            chown -R frr:frr /etc/frr
            sed -i 's/bgpd=no/bgpd=yes/g' /etc/frr/daemons
            /usr/lib/frr/frrinit.sh start
        else
            echo "ATTENTION : Impossible d'extraire les informations BGP (IP ou Gateway manquante sur eth0) pour $HOST"
        fi

        # Route dédiée vers le Serveur Origine (SO) via eth1 (interface g2/0 de CDN1 / CDN3)
        #flag ssuivi relancement gns3
        if [ -n "$ETH1_IP" ]; then
            PREFIX=$(echo "$ETH1_IP" | cut -d. -f1-3)
            SO_GW=$(awk -F'[,\t ]+' -v p="$PREFIX." 'tolower($1) ~ /^cdn/ && index($3, p)==1 {gsub(/\r/,""); print $3; exit}' "$CSV_FILE")
            [ -z "$SO_GW" ] && SO_GW="${PREFIX}.2"
            echo "Ajout de la route SO 100.100.100.0/24 via $SO_GW (eth1)"
            ip route replace 100.100.100.0/24 via "$SO_GW" dev eth1
        fi
    ;;
esac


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


exec python3 /app/app.py