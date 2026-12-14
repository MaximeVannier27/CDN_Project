#!/bin/sh
set -e

HOST=$(hostname)
echo "=== Initialisation de la machine : $HOST ==="

CSV_FILE="/app/plan_adressage.csv"

# Conversion d'un masque (ex: 255.255.255.0) en préfixe CIDR (ex: 24)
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
    awk -F',' -v host="$HOST" '
      { gsub(/\r/, "") }
      $1 == host && $2 != "" { print $2 "|" $3 "|" $4 "|" $5 }
    ' "$CSV_FILE" | while IFS='|' read -r IFACE IP MASK GW; do
        CIDR=$(mask2cidr "$MASK")
        echo "Configuration de $IFACE : $IP/$CIDR"

        ip link set "$IFACE" up
        ip addr replace "${IP}/${CIDR}" dev "$IFACE"

        if [ -n "$GW" ] && [ "$GW" != "-" ]; then
            echo "Ajout de la route par défaut via $GW ($IFACE)"
            ip route replace default via "$GW" dev "$IFACE"
        fi
    done
else
    echo "ERREUR : $CSV_FILE introuvable !"
    exit 1
fi

# Paramètres noyau pour Anycast et routage asymétrique
sysctl -w net.ipv4.conf.all.rp_filter=0 2>/dev/null || true
sysctl -w net.ipv4.conf.eth0.rp_filter=0 2>/dev/null || true
sysctl -w net.ipv4.conf.eth1.rp_filter=0 2>/dev/null || true
sysctl -w net.ipv4.conf.all.arp_ignore=1 2>/dev/null || true
sysctl -w net.ipv4.conf.all.arp_announce=2 2>/dev/null || true

# Désactivation de l'offloading pour éviter de saturer les files Cisco Dynamips
for iface in eth0 eth1; do
    ethtool -K "$iface" tso off gso off gro off 2>/dev/null || true
done

# Configuration spécifique aux Surrogate Edges (SE1x et SE2x)
case "$HOST" in
    SE*)
        GROUP=$(printf '%s' "$HOST" | cut -c3)

        PEERS=$(awk -F',' -v host="$HOST" -v g="$GROUP" '
          { gsub(/\r/, "") }
          $1 ~ "^SE" g "[0-9]+$" && $1 != host && $2 == "eth1" { print $3 }
        ' "$CSV_FILE" | paste -sd, -)
        export PEERS

        SELF_ADDR=$(awk -F',' -v host="$HOST" '
          { gsub(/\r/, "") }
          $1 == host && $2 == "eth1" { print $3; exit }
        ' "$CSV_FILE")
        export SELF_ADDR

        TRANSIT_IP=$(awk -F',' -v host="$HOST" '
          { gsub(/\r/, "") }
          $1 == host && $2 == "eth0" { print $3; exit }
        ' "$CSV_FILE")

        BGP_NEIGHBOR=$(awk -F',' -v host="$HOST" '
          { gsub(/\r/, "") }
          $1 == host && $2 == "eth0" { print $5; exit }
        ' "$CSV_FILE")

        echo "=== Génération dynamique de la configuration FRR (iBGP AS 100) ==="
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
            echo "ATTENTION : Impossible d'extraire les informations BGP pour $HOST"
        fi

        # Route dédiée vers le Serveur Origine (SO) via eth1 (100.0.1.2 sur CDN1, 100.0.2.3 sur CDN3)
        if [ -n "$SELF_ADDR" ]; then
            PREFIX=$(printf '%s' "$SELF_ADDR" | cut -d. -f1-3)
            SO_GW=$(awk -F',' -v p="$PREFIX." '
              { gsub(/\r/, "") }
              $1 ~ /^CDN/ && index($3, p) == 1 { print $3; exit }
            ' "$CSV_FILE")

            if [ -n "$SO_GW" ]; then
                echo "Ajout de la route SO 100.100.100.0/24 via $SO_GW (eth1)"
                ip route replace 100.100.100.0/24 via "$SO_GW" dev eth1
            else
                echo "ATTENTION : Passerelle SO introuvable dans $CSV_FILE pour le préfixe $PREFIX."
            fi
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