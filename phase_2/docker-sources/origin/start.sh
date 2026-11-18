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

mk() {
    [ -f "/data/$1" ] || head -c "$2" /dev/urandom > "/data/$1"
}

# environ 13,10 Mo pour un cache de capacité de 5Mo
mk s1.bin   1048576
mk s2.bin   1048576
mk s3.bin   1048576
mk s4.bin   1048576
mk k500.bin 512000
mk m2.bin   2097152
mk big.bin  6291456 # lui ne devrait pas marcher dans le cache de 5Mo

export DATA_DIR=/data

exec python3 /app/app.py
