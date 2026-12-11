# Pare-feu applicatif (WAF)

Protection du site par le WAF mutualisé de l'incubateur ADEME : fonctionnement, règles propres au site et précautions pour les développeurs.

> **Voir aussi** : [Mise en service de la préprod](../../how-to/waf/preprod.md) et [de la prod](../../how-to/waf/prod.md), [Sécurité réseau](network.md), [Architecture applicative](../architecture/README.md), [README de waf-base](https://github.com/incubateur-ademe/waf-base/blob/main/README.md).

## Parcours d'une requête

```mermaid
flowchart LR
    visiteur(("Visiteur")) -->|HTTPS| traefik["VM WAF : Traefik<br/>(terminaison TLS)"]
    traefik --> caddy["Conteneur WAF : Caddy<br/>rate limit, puis Coraza + OWASP CRS"]
    caddy -->|HTTPS| origine["Origine<br/>(hébergeur du site)"]
```

- Les domaines publics du site pointent vers les VM WAF. Traefik y termine le TLS et oriente chaque domaine vers le conteneur WAF du site.
- Pour chaque requête, le conteneur WAF applique une limite par IP, inspecte la requête avec [Coraza](https://github.com/corazawaf/coraza) et l'[OWASP Core Rule Set (CRS)](https://github.com/coreruleset/coreruleset), puis la transmet à l'origine en HTTPS. Le corps des réponses n'est pas inspecté.
- Le WAF transmet à l'origine l'en-tête `Host` du visiteur. Les domaines doivent donc rester déclarés chez l'hébergeur, et les redirections du site (domaines non canoniques, anciennes routes) fonctionnent comme avant. Ce réglage est imposé par le site : le nginx de l'app n'accepte que `BASE_DOMAIN` et redirige tout autre domaine, l'adresse propre de l'hébergeur comprise.
- L'origine reçoit l'IP du visiteur dans `X-Forwarded-For`, et `X-Forwarded-Proto: https`.
- Le WAF retire les en-têtes de réponse `Server` et `X-Powered-By`, ajoute `Strict-Transport-Security` et `X-Content-Type-Options: nosniff` quand le site ne les envoie pas, et compresse les réponses.
- Le WAF ne fait ni cache ni routage par chemin : une seule origine par environnement.

Réponses qui viennent du WAF et non du site :

| Statut | Cause                                                                              |
| ------ | ---------------------------------------------------------------------------------- |
| 403    | Requête bloquée par Coraza (score d'anomalie de la CRS, ou règle du socle)         |
| 429    | Limite par IP dépassée                                                             |
| 400    | Plus de 1000 arguments dans la query string, le corps d'un formulaire ou d'un JSON |
| 413    | Corps de requête de plus de 12,5 Mio : la requête n'atteint pas le site            |
| 421    | Domaine non déclaré pour le site dans l'inventaire du WAF                          |

## Qui contrôle quoi

Le WAF est construit à partir du dépôt public [incubateur-ademe/waf-base](https://github.com/incubateur-ademe/waf-base) et opéré par l'équipe SecOps de l'incubateur.

| Quoi                                                                         | Où                                                                                            | Qui                  |
| ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- | -------------------- |
| Image de base, version de la CRS, règles du socle, bornes des règles du site | Dépôt `waf-base`                                                                              | Mainteneurs du WAF   |
| Domaines, origine, hébergeur, transmission de `Host`                         | `inventaire.yaml` de `waf-base`                                                               | SecOps               |
| Conteneurs WAF et leurs variables                                            | Coolify (généré depuis l'inventaire)                                                          | SecOps               |
| Règles propres au site : rate limit, réglages Coraza, exclusions             | [`waf/`](https://github.com/incubateur-ademe/quefairedemesobjets/tree/main/waf) dans ce dépôt | Cette équipe, par PR |

L'image du WAF est construite à partir du dossier `waf/` de la branche indiquée dans l'inventaire. Coolify reconstruit et redéploie le WAF quand un commit qui touche `waf/` arrive sur cette branche.

## Le dossier `waf/`

| Fichier              | Rôle                                                                          |
| -------------------- | ----------------------------------------------------------------------------- |
| `Dockerfile`         | Deux lignes, identiques dans chaque dépôt qui utilise le WAF. Ne pas modifier |
| `waf.yaml`           | Limites par IP                                                                |
| `coraza/config.conf` | Niveau de paranoïa, seuil d'anomalie, méthodes HTTP admises                   |
| `coraza/before.conf` | Exclusions conditionnées par un chemin ou un en-tête, chargées avant la CRS   |
| `coraza/after.conf`  | Retrait de cibles des règles de la CRS, chargé après la CRS                   |

Les règles s'écrivent en SecLang, limitées aux formes listées dans [`policy/formes.yaml`](https://github.com/incubateur-ademe/waf-base/blob/main/policy/formes.yaml) de `waf-base`. Seules les règles 920000 à 944999 de la CRS sont excluables ([`policy/regles.yaml`](https://github.com/incubateur-ademe/waf-base/blob/main/policy/regles.yaml)). Chaque instruction est précédée d'un commentaire qui en donne la raison. Le build de l'image du WAF refuse tout le reste.

### Réglages actuels et leur raison

| Réglage                                                     | Raison                                                                                                                                                                                        |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Une limite par IP, fixée dans `waf.yaml`                    | Protège des afflux de requêtes venus d'une seule IP. Sa fenêtre laisse passer les rafales d'un chargement de page ou de carte. Elle s'applique dès la première requête.                       |
| Paranoïa 1, seuil 5                                         | Valeurs par défaut de la CRS, écrites explicitement.                                                                                                                                          |
| `PUT` et `DELETE` admis                                     | L'écran de revue des suggestions les envoie sur `/api/suggestions/`. Par défaut, la CRS n'admet que `GET`, `HEAD`, `POST` et `OPTIONS`.                                                       |
| Corps `text/plain` admis sous `/ph/`                        | PostHog est relayé par le domaine du site sous `/ph/` (`servers.conf.erb`). Le SDK PostHog envoie ses événements compressés en `text/plain`, type que la CRS refuse par défaut.               |
| Cookie PostHog (`ph_phc_*`) exclu de l'inspection de la CRS | Le cookie contient `$initial_person_info`, où la règle 942290 de la CRS voit l'opérateur MongoDB `$in`. Sans l'exclusion, chaque requête d'un visiteur qui a accepté les cookies est bloquée. |
| Corps des `POST` sous `/ph/` non inspecté (hors du dépôt, voir ci-dessous) | Le SDK PostHog compresse ses événements en gzip : Coraza bloque ce corps binaire (403). Ce corps est relayé tel quel à PostHog par le nginx de l'app, sans être lu par Django. En-têtes et URL restent inspectés. |

Le dernier réglage ne se pose pas dans `waf/` : la forme qui coupe l'inspection du corps y est refusée. C'est une variable d'équipe Coolify, posée par SecOps : `UNINSPECTED_PATHS_<APP>` = `POST /ph/ 10MiB` (`<APP>` : `QFDMOD_PREPROD`, `QFDMOD`). Le `/` final vaut pour tout ce qui commence par `/ph/`, et le corps y est limité à 10 Mio. `wafgen provision` ne relie l'app à cette variable que si elle existe déjà : la créer avant `provision`, ou relancer `provision --apply` après, puis redéployer l'app.

## Ce que les développeurs doivent avoir en tête

Une évolution du site peut demander une évolution de `waf/`. Sauf mise à jour de `waf/`, le WAF bloque :

- les types de contenu autres que `application/x-www-form-urlencoded`, `multipart/form-data`, JSON et XML, par exemple `text/plain` en dehors de `/ph/` ;
- les méthodes HTTP autres que `GET`, `HEAD`, `POST`, `OPTIONS`, `PUT` et `DELETE`, par exemple `PATCH` ;
- les valeurs légitimes qui ressemblent à une attaque : HTML dans un champ de formulaire, JSON ou texte proche du SQL dans une query string, opérateurs dans un cookie. La CRS leur attribue un score, et un score assez haut bloque la requête.

Limites qui ne se règlent pas depuis ce dépôt :

- corps de requête de plus de 12,5 Mio (voir « Taille des envois de fichiers » ci-dessous) ;
- plus de 1000 arguments par source (query string, corps de formulaire, corps JSON) ;
- chemins qui contiennent un segment `.` ou `..`.

Les appelants autres que les navigateurs (Airflow, réutilisateurs de l'API, supervision, autres services) doivent appeler les domaines publics, comme les navigateurs. L'origine peut être restreinte au seul trafic du WAF : les appels à l'URL propre de l'hébergeur échouent alors. Ces appelants sont eux aussi soumis à la limite par IP. Une requête qui porte l'en-tête `Expect` est bloquée (règle 920450 de la CRS) : `curl` l'ajoute aux gros envois, on le retire avec `-H 'Expect:'`.

Un nouveau service tiers relayé par le domaine du site (comme PostHog sous `/ph/`) est inspecté par le WAF, et peut demander son propre réglage.

### Taille des envois de fichiers

Le WAF refuse toute requête dont le corps dépasse **12,5 Mio** (13 107 200 octets) : il répond `413`, et la requête n'atteint pas le site. Un corps de 12,5 Mio ou moins passe.

Sur le site, cette limite touche les envois de fichiers du back-office : imports CSV, XLSX et XLS de l'admin Django, images et documents du CMS Wagtail. Un fichier plus gros échoue derrière le WAF, même si le site l'accepte.

La limite vient du socle de `waf-base` et ne se règle pas depuis ce dépôt. Pour accepter des fichiers plus gros sur une URL précise, SecOps peut la relever sur cinq chemins au plus, jusqu'au plafond fixé dans l'inventaire. Le corps des requêtes n'est alors plus inspecté sur ces chemins.

## Quand une requête est bloquée

1. Les requêtes bloquées par Coraza (403) sont journalisées par le WAF en JSON, avec les identifiants des règles et les variables en cause. Ces journaux sont à demander à SecOps.
2. Écrire l'exclusion la plus étroite qui laisse passer la requête légitime : dans `coraza/before.conf` pour une condition sur un chemin ou un en-tête, dans `coraza/after.conf` pour retirer une cible (un cookie, un argument) d'une règle. Ajouter un commentaire qui en donne la raison.
3. Un 429 signale un dépassement de la limite par IP : ajuster `waf.yaml`, sous le plafond fixé dans l'inventaire.
4. Vérifier la modification en local (ci-dessous), puis ouvrir une PR.

## Vérifier une modification en local

L'image de base est privée. On la reconstruit depuis son dépôt public, puis on construit le dossier `waf/` par-dessus :

```sh
docker build -t waf-base:local https://github.com/incubateur-ademe/waf-base.git#main
docker build --build-arg WAF_BASE=waf-base:local waf/
```

Le second build lance `wafgen check` : formes admises, rendu de la configuration, `caddy validate`, et une attaque de test qui doit être bloquée. Le build échoue si le dossier `waf/` n'est pas valide.
