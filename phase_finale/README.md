# Projet CDN — Phase finale 5TC
_Eloïne Vatteville-Réveillon, Maxime Vannier et Kathleen Somers_ 

Projet  CDN dans GNS3 avec routage BGP, deux clusters d’edges et un serveur origine.  

## Architecture

- C1 et C2 : deux clients situés dans des AS différents
- User1, User2 et les routeurs Internet : backbone et routage eBGP/iBGP
- SE11 à SE13 : premier cluster de serveurs edge, relié au CDN via `CDN1`, communiquent entre eux sur le sous-réseau 100.0.1.0/24 et avec les clients sur 100.0.10.0/24
- SE21 à SE23 : second cluster de serveurs edge, relié au CDN via `CDN3`, communiquent entre eux sur le sous-réseau 100.0.2.0/24 et avec les clients sur 100.0.20.0/24
- SO : serveur d’origine à l’adresse privée `100.100.100.1`
- CDN1, CDN2, CDN3 : routeurs de bordure du CDN

Adresse **anycast** des serveurs edges : `100.0.0.1` 

![Topologie](Topologie.png)

## Comportement du CDN

Lorsqu’un client demande un fichier, le SE qui reçoit la requête le cherche selon l'ordre ci-dessous, et envoie un code correspondant à là où il l'a trouvé :

1. fichier présent localement dans `/data` : `X-Cache: LOCAL` ;
2. fichier dans le cache disque : `X-Cache: HIT` ;
3. fichier disponible sur un edge voisin du même cluster : `X-Cache: PEER` ;
4. fichier disponible à l’origine `100.100.100.1` : `X-Cache: ORG` ;
Si le fichier est absent partout il enverra une image par défaut avec message d’erreur 404.

Chaque réponse contient `X-Served-By`, avec le nom du serveur edge qui a servi la requête.

## Stratégie de cache

- Cache disque thread-safe limité à **100 Ko** par edge ;
- remplacement LFU sinon LRU pour les égalités de fréquence ;
- vieillissement périodique des fréquences toutes les **60 secondes** ;
- réservation d’espace pendant les téléchargements pour éviter la surcharge ;
- téléchargement vers un fichier temporaire puis commit ;
- verrouillage par clé pour éviter les téléchargements concurrents ;
- les edges du même cluster partagent les clés qu'ils ajoutent ou enlèvent de leur cache;
- resynchronisation complète des peers toutes les **60 secondes** ;

Lorsqu'un fichier est mis à jour à l'origine, le SO envoie un message à tous les SE pour qu'ils le retirent de leur cache (et de leurs tables de clés peers)

## Lancement

1) Faire `.\lancement.sh` pour construire les trois images edge, origin et client. Les configurations réseau des serveurs seronts faites automatiquement lorsqu'ils seront démarrés dans GNS3.

2) (facultatif) Lancer le script `.\portainer.sh` à la racine du projet pour monitorer les conteneurs sur `https://localhost:9443/`et récupérer la clé token en faisant `docker logs portainer`. Permet aussi d'accéder aux consoles et logs des conteneurs depuis l'interface portainer.

3) Importer le fichier projet `.gns3project` et l'image des routeurs Cisco 7200

4) Activer tous les noeuds dans GNS3

## Utilisation 

Ouvrir une console sur C1 ou C2, puis effectuer une requête vers l’adresse anycast :

```bash
curl -i http://100.0.0.1/
curl -i http://100.0.0.1/index.html
curl -i http://100.0.0.1/k50.bin
curl -O http://100.0.0.1/k100.bin
```

- la réponse `ORG`, `PEER` ou `LOCAL`  `HIT`.

Pour suivre précisément les changements, afficher les en-têtes :

```bash
curl -sI http://100.0.0.1/k50.bin
```

## Mettre à jour l’origine

Les fichiers disponibles au démarrage de l’origine sont :

```text
index.html
origin_only.txt
k5.bin (5 ko)
k20.bin
k50.bin
k80.bin
k100.bin
k500.bin
```

Sur le conteneur **SO**, la commande `DB_update` permet de créer ou remplacer un fichier dans `/data`. 

S'il s'agit d'un remplacement de fichier (mise à jour), le SO envoie une notification de purge à tous les surrogates répertoriés dans le plan d’adressage pour qu'ils retirent la clé correspondante de leur cache.

Format :
```text
DB_update <nom_du_fichier> <taille_en_Ko>
```

Exemple :
```bash
DB_update nouveau.bin 128
# La taille doit être un entier strictement positif.
```

## Résumé des endpoints internes

L’application edge expose :

| Endpoint | Description |
| --- | --- |
| `GET /<fichier>` | Lecture depuis le cache, les peers ou l’origine |
| `POST /purge/<fichier>` | Purge demandée par l’origine |
| `POST /_peer/announce/<clé>` | Annonce qu’un edge possède une clé |
| `POST /_peer/withdraw/<clé>` | Annonce du retrait d’une clé après éviction |
| `GET /_peer/keys` | Liste des clés actuellement présentes localement |
| `GET /_peer/get/<clé>` | Récupération uniquement depuis le cache local |

Les annonces de peers sont authentifiées par l’adresse distante et limitées aux adresses `PEERS` calculées par `start.sh`.

