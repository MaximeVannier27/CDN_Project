docker build -t cdn-edge:latest ./docker-sources/edge
docker build -t cdn-origin:latest ./docker-sources/origin
docker build -t cdn-client:latest ./docker-sources/client

#sleep 5

#echo "Lancement du projet GNS3"
#gns3 "./phase_finale.gns3"
