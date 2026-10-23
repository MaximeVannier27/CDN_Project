#!/bin/sh
set -e

ip addr add $EDGE_toCLIENT_IP dev eth0
ip link set eth0 up

ip route add default via $EDGE_toCLIENT_GATEWAY



#copie les fichiers data et app vers un volume accessible depuis l'hôte pour modification (seeding)
mkdir -p /data /app

for f in /opt/app-src/*; do
    target="/app/$(basename "$f")"
    [ ! -e "$target" ] && cp "$f" "$target"
done

for f in /opt/data-src/*; do
    target="/data/$(basename "$f")"
    [ ! -e "$target" ] && cp "$f" "$target"
done
export AGING_PERIOD="${AGING_PERIOD:-3600}"

exec python3 /app/app.py