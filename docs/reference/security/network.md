# Sécurité réseau

Mesures de sécurité au niveau réseau et flux applicatifs.

> **Voir aussi** : [Architecture applicative](../architecture/README.md), [Authentification](authentication.md), [Provisioning](../infrastructure/provisioning.md).

- **Aucun VPC** : les bases de données et containers Scaleway sont exposés publiquement, l'accès est restreint par `sslmode=require` et l'authentification credentials.
- **Registry privé** (`ns-qfdmo`) avec pull authentifié par les Serverless Containers.
- **CORS** géré par `django-cors-headers` côté webapp (origins configurés par environnement).
- **Embeds iframe** : détection par header `Sec-Fetch-Dest: iframe`, header `Vary: Sec-Fetch-Dest` pour différencier les caches. Backlinks contrôlés via `EmbedSettings` (Wagtail).
- **TLS** : terminé par Scaleway sur les containers (gateway nginx, qui sert la webapp, Airflow et Metabase), ou par le WAF de l'incubateur pour les domaines qui pointent vers lui ; le WAF appelle ensuite le gateway en HTTPS. En local, nginx (`webapp/nginx/`) sert en HTTP sur un domaine `.localhost`, que les navigateurs traitent comme un contexte sécurisé.
