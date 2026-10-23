#!/bin/sh
set -e

echo $NODE_ID

ip addr add $EDGE_toCLIENT_IP dev eth0
ip link set eth0 up

ip addr add $EDGE_toORIGIN_IP dev eth1
ip link set eth1 up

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

exec python3 /app/app.py