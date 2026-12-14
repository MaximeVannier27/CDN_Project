#!/bin/bash
set -e

docker build -t cdn-edge:latest ./docker-sources/edge
docker build -t cdn-origin:latest ./docker-sources/origin
docker build -t cdn-client:latest ./docker-sources/client 


echo "Lancement du projet GNS3"
gns3 --quiet phase_finale.gns3project &

#lancement moniteur
clear
echo "=============================================="
echo "=============================================="
read -p "Appuyez sur Entrée une fois que les conteneurs sont lancés..."
echo "=============================================="
echo "=============================================="

bash ./monitor.sh
