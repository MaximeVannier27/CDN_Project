# A faire

## Phase 2
### Surrogate
- thread qui gère les updates : quand il reçoit un message de l'origine qui lui dit qu'u fichier est obsolète et a une nouvelle version, il le supprime de son cache (si il l'a dans son cache et que personne n'est en train de le dl) -> kathleen

### Origin
- faire une méthode une méthode python qui permette de crée un nouveau fichier binaire dans l'origine (nom,taille) et une qui permet de remplacer un fichier existant avec un nouveau binaire et de prévenir les surrogates que leur version est obsolète -> eloine
- gestion de codes d'erreur détaillés et pas juste 404 sur les échanges avec le surrogate -> kathleen

### Autre
- verification correspondance/convention de nommage paramètres clés/fichiers/hash entre les codes (en partie 3)
- clean des commentaires de code

## Phase 3
### Surrogate 

- tables de hachage, définir les clusters et les dicos, on fait la méthode ou il n'y a pas de mémoire partagée et tout le monde stocke les fichiers qu'on lui demande (pas de serveur avec en cache juste une plage de hash ids spécfiques)

## Phase 4
- faire en sorte que les échanges clients - serveur se fassent sur l'adresse unicast une fois que la première connexion anycast a été établie

