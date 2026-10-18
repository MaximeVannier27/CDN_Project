# Projet CDN — Phase 2

ip origin : 1.0.0.1
ip edge : 10.0.0.1

## Démarrage et tests

1. Démarrez tous les nœuds dans GNS3 (routeur, client, edge)
2. Ouvrez la console de `cdn-client`
3. Testez les fichiers présents sur le cache du edge (200 attendu) :

```sh
curl -i http://10.0.0.1/index.html
curl -i http://10.0.0.1/test.txt
```

4. Testez un fichier uniquement détenu par l'origine (200 attendu) :

```sh
curl -i http://10.0.0.1/origin_only.txt
```

5. Testez un fichier inexistant (404 attendu) :

```sh
curl -i http://10.0.0.1/inexistant.txt
```