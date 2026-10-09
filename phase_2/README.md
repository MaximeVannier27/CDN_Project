# Projet CDN — Phase 0

## 1. Objectif de cette phase

Un serveur (`cdn-edge`) répond aux requêtes HTTP pour des fichiers stockés localement dans son propre système de fichiers : il renvoie le fichier s'il existe, ou une erreur `404 Not Found` s'il est absent. Un client (`cdn-client`) est utilisé pour envoyer les requêtes de test. Le tout est relié via un routeur Cisco 7200, qui fait office de cœur de réseau.

## 2. Prérequis système

- Linux avec GNS3 installé et fonctionnel (testé sur Debian 13)
- `dynamips` et `ubridge` opérationnels (nécessaires pour le routeur)
- `busybox-static` installé : `sudo apt install busybox-static` — requis par GNS3 pour tous les nœuds Docker
- Docker installé, démon actif (`sudo systemctl status docker`), utilisateur ajouté au groupe `docker`
- Une image IOS Cisco 7200

## 3. ⚠️ Ordre de lancement important

**Les images Docker doivent être construites AVANT d'ouvrir le projet dans GNS3.**

## 4. Construire les images Docker

Depuis le dossier `docker-sources/` fourni avec ce projet :

```bash
cd docker-sources/edge
docker build -t cdn-edge:latest .

cd ../client
docker build -t cdn-client:latest .
```


*(Le dossier `docker-sources/origin/` n'est pas utilisé dans la topologie actuelle.)*

## 5. Templates Docker (à recréer si absents après import)

L'export du projet contient les réglages des nœuds déjà créés. Si vous devez néanmoins recréer un template dans `Edit > Preferences > Docker containers`, voici la configuration exacte utilisée :

### Template `cdn-edge`

| Champ | Valeur |
|---|---|
| Image | `cdn-edge:latest` |
| Adaptateurs réseau | 1 |
| Start command | `/start.sh` |
| Console type | telnet |
| Additional directories to make persistent (onglet Advanced) | `/app`<br>`/data` |

### Template `cdn-client`

| Champ | Valeur |
|---|---|
| Image | `cdn-client:latest` |
| Adaptateurs réseau | 1 |
| Start command | `/start.sh` |
| Console type | telnet |

## 6. Topologie et adressage IP

```
[cdn-client] --- [Switch1] --- [Fa0/0  Routeur 7200  Fa1/0] --- [Switch2] --- [cdn-edge]
 192.168.20.2         192.168.20.1        192.168.10.1        192.168.10.2
```

## 7. Démarrage et tests

1. Démarrez tous les nœuds dans GNS3 (routeur, client, edge)
2. Ouvrez la console de `cdn-client`
3. Testez un fichier existant (200 attendu) :

```sh
curl -i http://192.168.10.2/index.html
curl -i http://192.168.10.2/test.txt
```

5. Testez un fichier absent (404 attendu) :

```sh
curl -i http://192.168.10.2/inexistant.txt
```

6. Téléchargez physiquement un fichier depuis le client :

```sh
curl -O http://192.168.20.2/index.html
```
