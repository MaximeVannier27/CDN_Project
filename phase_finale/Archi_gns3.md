## "Cahier des charges" de la topologie GNS3:

- 2 clients appartenant à des AS différents
- Un backbone représentant Internet avec plusieurs AS (idéalement un fournisseur et plusieurs AS clients/de transit)
- Un AS du CDN contenant l’Origin Server (SO) et les serveurs Edge/Surrogate (SE)
- Les serveurs du CDN ne sont pas tous connectés à Internet via le même fournisseur
- Les serveurs du CDN disposent de deux interfaces IP:
    * Une interface publique pour la connexion à Internet pour les clients qui annonceront tous la même @IP (BGP Anycast)
    * Une interface privée pour la communication avec le SO (@IP différentes)
- iBGP et eBGP seront utilisés pour l'ensemble du routing (AS simulé par un routeur ou exclusivement par des routeurs de bordures)