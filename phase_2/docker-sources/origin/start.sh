#!/bin/sh
set -e

if [ -n "$ORIGIN_toEDGE_IP" ]; then
    ip addr add "$ORIGIN_toEDGE_IP" dev eth0
    ip link set eth0 up
fi

if [ -n "$ORIGIN_toEDGE_GATEWAY" ]; then
    ip route add default via "$ORIGIN_toEDGE_GATEWAY"
fi

mkdir -p /app /data

[ ! -e /app/app.py ] && cp /opt/app-src/app.py /app/app.py

for f in /opt/data-src/*; do
    target="/data/$(basename "$f")"
    [ ! -e "$target" ] && cp "$f" "$target"
done

exec python3 /app/app.py