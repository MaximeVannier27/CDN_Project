#!/bin/sh
set -e

echo $NODE_ID

ip addr add $CLIENT_toEDGE_IP dev eth0
ip link set eth0 up

ip route add default via $CLIENT_toEDGE_GATEWAY


exec /bin/sh