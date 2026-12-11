# Préprod derrière le WAF de l'incubateur

Ce document décrit comment la préprod de Que faire de mes objets et déchets (QFDMO) passe par le WAF mutualisé de l'incubateur ADEME ([waf-base](https://github.com/incubateur-ademe/waf-base)) : le montage, les réglages, ce qui est déjà fait et ce qui reste à faire.

> **Voir aussi** : [référence du WAF](../../reference/security/waf.md) (fonctionnement, règles du site, blocages), [prod derrière le WAF](prod.md).

- Seule la **préprod** est concernée. La prod continue d'aller directement à Scalingo ; son passage derrière le WAF est décrit dans [`prod.md`](prod.md).
- La préprod est derrière le WAF depuis le **11/12/2026**, en mode blocage, et y reste : elle sert à tester le site dans les conditions de la future prod.
- Ce montage n'a pas de secret d'edge. Le seul secret en jeu, le jeton d'API Coolify de `wafgen provision`, n'est écrit nulle part.

## 1. Le chemin d'une requête

Avant le 11/12/2026 :

```text
Visiteur → quefairedemesdechets.incubateur.ademe.dev → quefairedemesobjets-preprod.osc-fr1.scalingo.io
           (CNAME vers Scalingo)                       (app Scalingo : routeur, nginx, gunicorn)
```

Depuis le 11/12/2026 :

```text
Visiteur → quefairedemesdechets.incubateur.ademe.dev → waf-1 (78.232.54.148) → quefairedemesobjets-preprod.osc-fr1.scalingo.io
           (A vers waf-1)                              (Traefik, puis WAF)      (app Scalingo)
```

| Adresse                                           | Rôle                                                                | Change ?                             |
| ------------------------------------------------- | ------------------------------------------------------------------- | ------------------------------------ |
| `quefairedemesdechets.incubateur.ademe.dev`       | domaine de la préprod (`BASE_URL`)                                  | DNS : vers waf-1 au lieu de Scalingo |
| `lvao.incubateur.ademe.dev`                       | second domaine, que l'app redirige en 301 vers le domaine principal | DNS : vers waf-1 au lieu de Scalingo |
| `quefairedemesobjets-preprod.osc-fr1.scalingo.io` | l'app QFDMO de préprod chez Scalingo (l'« origine »)                | non                                  |

Le seul changement : les deux domaines pointent vers waf-1 au lieu de Scalingo. Le WAF transmet à Scalingo ce qu'il laisse passer.

## 2. Les trois maillons

### DNS (zone `incubateur.ademe.dev`, chez OVH)

- Avant la bascule, les deux domaines étaient des CNAME vers `quefairedemesobjets-preprod.osc-fr1.scalingo.io`, avec un TTL de 60 s.
- Depuis le 11/12/2026 : un enregistrement A vers 78.232.54.148, sans AAAA, TTL 60 s.
- Rien ne se place devant le WAF (pas d'`edge`) : ni Cloudflare, ni proxy, ni secret d'edge.

### WAF (VM waf-1, gérée dans Coolify)

Deux étages, sur la VM `waf-1` (78.232.54.148), partagée avec les autres apps de l'incubateur :

1. **Traefik**, la porte d'entrée de la VM : il présente le certificat Let's Encrypt de chaque domaine, obtenu une fois les domaines de l'app passés en `https://` par `provision --apply`, et aiguille vers l'app WAF de QFDMO d'après le domaine.
2. **L'app WAF de QFDMO** (`waf-qfdmod-preprod-1`, Caddy + Coraza + règles OWASP CRS) : elle inspecte chaque requête, bloque les attaques (403) et limite le débit par IP (429), puis transmet le reste à Scalingo.

Réglages de QFDMO (raisons détaillées dans la [référence du WAF](../../reference/security/waf.md)) :

- **Mode blocage** dès le départ, sans mode détection : le but est de tester la préprod en conditions réelles.
- **Débit** : 1000 requêtes par IP sur 10 s (`waf/waf.yaml`), le plafond de l'inventaire.
- **Sévérité** : niveau de paranoïa 1, seuil d'anomalie 5 (`waf/coraza/config.conf`), les valeurs par défaut écrites explicitement.
- **Réglages du site** : `PUT` et `DELETE` admis (écran de revue des suggestions), corps `text/plain` admis sous `/ph/` (relais PostHog), cookies PostHog exclus de l'inspection, corps des `POST` sous `/ph/` non inspecté (variable d'équipe, section 3).
- **Taille des requêtes** : 12,5 Mio au plus. Le sujet se traite le jour J avec un dev (section 6).

L'image de l'app est construite par Coolify depuis le dossier [`waf/`](https://github.com/incubateur-ademe/quefairedemesobjets/tree/main/waf) de la branche `main`. Un commit qui touche `waf/` sur `main` la reconstruit et la redéploie : vérifier dans Coolify que chaque déploiement va au bout, un build refusé par `wafgen check` laissant l'ancienne version en place.

**Pourquoi waf-1** et pas la VM `preprod` : c'est la VM des préprods de tacct et de Nos Gestes Climat, et la préprod est ainsi testée sur la VM de la future prod. Conséquence : waf-ops ne surveille pas l'app (section 4).

### App Scalingo (`quefairedemesobjets-preprod`, région `osc-fr1`)

Rien ne change sur l'app :

- **Nom annoncé** (`Host`) : le domaine du visiteur (`host_header: visitor`). Les deux domaines restent donc déclarés sur l'app Scalingo : ne pas les retirer.
- **Ce choix est imposé par l'app.** Son nginx ([`servers.conf.erb`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/servers.conf.erb)) n'accepte que `BASE_DOMAIN` et redirige tout autre domaine en 301. Avec `host_header: upstream`, il recevrait `quefairedemesobjets-preprod.osc-fr1.scalingo.io` et la redirection tournerait en boucle.
- **TLS vers Scalingo** : le WAF annonce le nom `quefairedemesobjets-preprod.osc-fr1.scalingo.io` (SNI) et reçoit le certificat de Scalingo pour `*.osc-fr1.scalingo.io`. Il ne dépend donc pas des certificats que Scalingo délivre pour les deux domaines.
- **Schéma** : `X-Forwarded-Proto: https`, que le nginx de l'app transmet à Django (`SECURE_PROXY_SSL_HEADER`).
- **IP du visiteur** : dans `X-Forwarded-For`. Le code de l'app ne s'en sert pas ; le relais PostHog la transmet.

L'origine reste joignable en direct, sans passer par le WAF : son verrouillage n'est pas prévu à ce stade.

## 3. Les réglages, par endroit

| Endroit                                                                                                 | Réglage                            | Valeur                                                                                                          |
| ------------------------------------------------------------------------------------------------------- | ---------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| DNS `incubateur.ademe.dev` (OVH)                                                                        | `quefairedemesdechets` et `lvao`   | A vers 78.232.54.148, sans AAAA (depuis le 11/12/2026)                                                          |
| [`inventaire.yaml`](https://github.com/incubateur-ademe/waf-base/blob/main/inventaire.yaml) de waf-base | entrée `qfdmod-preprod`            | voir ci-dessous                                                                                                 |
| Coolify, équipe SecOps, Shared Variables, Team wide                                                     | `UPSTREAM_QFDMOD_PREPROD`          | `https://quefairedemesobjets-preprod.osc-fr1.scalingo.io` (sans `/` final)                                      |
| Coolify, équipe SecOps, Shared Variables, Team wide                                                     | `UNINSPECTED_PATHS_QFDMOD_PREPROD` | `POST /ph/ 10MiB` : corps des envois PostHog non inspecté ([référence du WAF](../../reference/security/waf.md)) |
| Coolify, projet `waf`, `production`                                                                     | app `waf-qfdmod-preprod-1`         | créée par `wafgen provision`, aucun réglage à la main                                                           |
| App Scalingo `quefairedemesobjets-preprod`                                                              | domaines                           | les deux domaines restent déclarés                                                                              |
| Environnement GitHub `preprod`                                                                          | `HEALTHCHECK_URLS`                 | inchangé : les URL passent par le domaine, donc par le WAF                                                      |
| Airflow de préprod                                                                                      | `WEBAPP_URL`                       | inchangé : `https://quefairedemesdechets.incubateur.ademe.dev`, passe par le WAF                                |

Entrée de l'inventaire waf-base :

```yaml
qfdmod-preprod:
  repo: incubateur-ademe/quefairedemesobjets
  platform: scalingo
  hosts: [quefairedemesdechets.incubateur.ademe.dev, lvao.incubateur.ademe.dev]
  host_header: visitor
  crs_plugins: []
  live: true
```

Sans ligne `stage`, l'app tourne sur waf-1 ; sans ligne `branch`, elle suit `main` ([waf-base#49](https://github.com/incubateur-ademe/waf-base/pull/49), 11/12/2026). `live: true` ([waf-base#36](https://github.com/incubateur-ademe/waf-base/pull/36)) n'a d'effet qu'au lancement de `wafgen provision --apply` : c'est lui qui passe les domaines de l'app de `http://` à `https://`, et Traefik demande alors les certificats. `--apply` se lance donc après la bascule DNS : avant, Let's Encrypt ne peut pas valider les domaines.

`provision` lit l'inventaire sur `raw.githubusercontent.com`, mis en cache quelques minutes après un merge : un plan « conforme » juste après un merge peut venir d'une copie périmée. Relancer le plan quelques minutes plus tard.

## 4. Surveillance par waf-ops

`waf-ops` contrôle les apps WAF des VM listées dans sa variable `WAF_OPS_STAGES`. Elle vaut aujourd'hui `preprod`, c'est-à-dire la seule VM `waf-preprod`. Dans waf-base, le « stage » désigne la VM, pas l'environnement de la startup : `waf-1` est la VM « prod ». La préprod QFDMO n'est donc pas surveillée pour l'instant : ni contrôle du DNS et des certificats, ni verrouillage de l'origine par `LOCK_QFDMOD_PREPROD`.

Quand `prod` entrera dans `WAF_OPS_STAGES`, ces points devront être en place pour que la surveillance reste au vert :

- accès en lecture de waf-ops à l'app Scalingo (blob FGP `osc-fr1`) ;
- dépôt QFDMO ajouté à l'App GitHub `waf-ops-audit` ;
- CODEOWNERS de la branche suivie : `@incubateur-ademe/secops` seul propriétaire de `waf/`, de la CODEOWNERS elle-même, de `.gitmodules`, `.gitattributes`, `.lfsconfig` et des `.dockerignore`. Aujourd'hui, la CODEOWNERS donne tout le dépôt à `@incubateur-ademe/lvao-admin` ;
- équipe `secops` en écriture sur le dépôt, aucun admin hors `secops` (les propriétaires de l'org sont exemptés) ;
- protection classique de la branche suivie : PR obligatoire, revue des code owners, sans contournement, ni suppression ni force push.

## 5. Retour arrière

Dans la zone `incubateur.ademe.dev` : remettre les deux CNAME vers `quefairedemesobjets-preprod.osc-fr1.scalingo.io`. Avec un TTL de 60 s, la préprod repart en direct sur Scalingo en quelques minutes. Rien à défaire côté Scalingo.

Si le retour arrière dure, retirer `live: true` de l'entrée d'inventaire et relancer `provision --apply` : sinon, Traefik échoue à renouveler les certificats des deux domaines.

Tant que le DNS pointe vers waf-1, Scalingo risque de ne plus pouvoir renouveler ses propres certificats pour les deux domaines. Après plusieurs semaines derrière le WAF, vérifier leur échéance dans Scalingo (Domains) avant un retour arrière.

## 6. Étapes

### Faites

- [x] Dossier `waf/` : limite par IP, paranoïa et seuil, `PUT` et `DELETE`, PostHog. Documenté dans la [référence du WAF](../../reference/security/waf.md).
- [x] Choix arrêtés (08/12/2026) : VM waf-1, entrée `qfdmod-preprod`, pas d'edge, `host_header: visitor`, mode blocage, aucun contact dans `waf.yaml`.
- [x] Entrée `qfdmod-preprod` ajoutée à l'inventaire de waf-base, sans `live` ([waf-base#35](https://github.com/incubateur-ademe/waf-base/pull/35), 07/12/2026).
- [x] Variable d'équipe `UPSTREAM_QFDMOD_PREPROD` créée dans Coolify.
- [x] `wafgen provision` : app `waf-qfdmod-preprod-1` créée.
- [x] Premier déploiement : app `Running`, domaines en `http://`. Elle ne reçoit aucun trafic tant que le DNS pointe vers Scalingo.
- [x] `live: true` dans l'inventaire ([waf-base#36](https://github.com/incubateur-ademe/waf-base/pull/36), mergée le 10/12/2026). Sans effet tant que `provision --apply` n'est pas lancé.
- [x] Retrait de `contacts` dans `waf/waf.yaml` (08/12/2026).
- [x] App en waf-base v2.2.0 (10/12/2026).
- [x] **Jour J, le 11/12/2026** : bascule DNS, `provision --apply`, déploiement, vérifications du point 4 au vert. Coupure mesurée : **7 min 25 s** (de 10:17:38 à 10:25:01), dont 1 min sans résolution DNS (entre la suppression des CNAME et la création des A) et 6 min de certificat invalide, surtout dues à un premier Deploy qui n'avait pas pris la nouvelle configuration.
- [x] Script de test du WAF ([`scripts/test-waf-preprod.sh`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/scripts/test-waf-preprod.sh)) : tous les tests au vert, limite par IP comprise (20 réponses 429 sur 1020 requêtes ; les 503 de la rafale viennent de l'app saturée).
- [x] PostHog : les événements, compressés en gzip, étaient bloqués (403). Variable d'équipe `UNINSPECTED_PATHS_QFDMOD_PREPROD` = `POST /ph/ 10MiB`, puis `provision --apply` et Redeploy (11/12/2026).
- [x] Dossier `waf/` sur `main` ([#3837](https://github.com/incubateur-ademe/quefairedemesobjets/pull/3837)), ligne `branch:` retirée de l'inventaire ([waf-base#49](https://github.com/incubateur-ademe/waf-base/pull/49)), `provision --apply` et Redeploy : l'app suit `main` (11/12/2026).

### Jour J (fait le 11/12/2026)

Entre la bascule DNS (point 2) et la fin du déploiement (point 3), la préprod sert en HTTPS un certificat invalide : Traefik n'a pas encore de certificat pour les domaines. Enchaîner les points 2 et 3 sans attendre, et créer les A juste après avoir supprimé les CNAME.

1. **Plan de `provision`**, avant de toucher au DNS. Il ne modifie rien.
   - créer un jeton d'API Coolify (équipe SecOps, Keys & Tokens, API Tokens : `read`, `write`, `read:sensitive`) ; le jeton de `waf-ops` ne suffit pas, il ne fait que lire ;
   - lancer le plan, depuis Git Bash sous Windows :

     ```sh
     read -rs COOLIFY_TOKEN && export COOLIFY_TOKEN   # coller le jeton, puis Entrée
     MSYS_NO_PATHCONV=1 docker run --rm --entrypoint /usr/bin/wafgen \
       -e COOLIFY_TOKEN \
       -e COOLIFY_URL=https://ops.incubateur.ademe.fr \
       -e WAF_OPS_PROJECT_UUID=hijtnn4y0ysvkpzg7mqythw1 \
       -e WAF_OPS_ENVIRONMENT=production \
       -e WAF_OPS_GITHUB_APP_UUID=n10a11ablvrs416jcqffjn1i \
       -e WAF_OPS_SERVER_UUID=aqrtj9ikl1gdqsvbcxaga7t1 \
       -e WAF_OPS_DESTINATION_UUID=tvnixtzmoevvmbiwmnlvbwhn \
       -e WAF_OPS_VM=1 \
       -e 'WAF_OPS_BASE_REF={{server.WAF_BASE}}' \
       waf-base:local provision --app qfdmod-preprod
     ```

     Le plan doit annoncer la seule app `waf-qfdmod-preprod-1`, avec les deux domaines passés en `https://`.

2. **Bascule DNS** (OVH, zone `incubateur.ademe.dev`). Supprimer d'abord les deux CNAME (OVH refuse un A sur un nom qui porte un CNAME) :

   ```text
   lvao                  IN CNAME  quefairedemesobjets-preprod.osc-fr1.scalingo.io.
   quefairedemesdechets  IN CNAME  quefairedemesobjets-preprod.osc-fr1.scalingo.io.
   ```

   puis créer, sans AAAA :

   ```text
   lvao                  60 IN A  78.232.54.148
   quefairedemesdechets  60 IN A  78.232.54.148
   ```

   Ne pas toucher à `*.quefairedemesobjets` ni à `_acme-challenge.quefairedemesobjets` (gateway Scaleway). Vérifier :

   ```sh
   nslookup quefairedemesdechets.incubateur.ademe.dev 8.8.8.8   # 78.232.54.148
   nslookup lvao.incubateur.ademe.dev 8.8.8.8                   # 78.232.54.148
   ```

3. **Apply et déploiement** :
   - relancer la commande du point 1 avec `--apply` à la fin. Attendu : `écritures faites ; idempotence vérifiée : le second calcul ne prévoit aucun changement` ;
   - dans Coolify, ouvrir `waf-qfdmod-preprod-1`, cliquer sur **Redeploy** et attendre `Running`. Si HTTPS sert encore le certificat par défaut de Traefik (page « Site not available » de Coolify), le conteneur tourne avec l'ancienne configuration : relancer **Redeploy** sur l'app, jamais un redémarrage du proxy, qui couperait les autres apps de waf-1 ;
   - supprimer le jeton d'API.

4. **Vérifications** :

   ```sh
   curl -sI https://quefairedemesdechets.incubateur.ademe.dev | head -1          # 200, certificat valide
   curl -sI https://lvao.incubateur.ademe.dev | grep -i '^location'             # https://quefairedemesdechets.incubateur.ademe.dev/
   curl -s https://quefairedemesdechets.incubateur.ademe.dev/__waf/ip            # IP de la personne qui teste
   curl -s -o /dev/null -w '%{http_code}\n' \
     'https://quefairedemesdechets.incubateur.ademe.dev/?q=%3Cscript%3Ealert(1)%3C/script%3E'   # 403
   ```

5. **Tests fonctionnels** (liste ci-dessous).
6. **Deux sujets à voir avec le dev** :
   - **taille des envois** : un import de l'admin Django ou un document Wagtail peut-il dépasser 12,5 Mio ? Si oui, SecOps ajoute à la variable d'équipe `UNINSPECTED_PATHS_QFDMOD_PREPROD` les seuls chemins authentifiés concernés, séparés par des virgules, 5 chemins au plus (par exemple `POST /ph/ 10MiB, POST /admin/qfdmo/revisionacteur/import/ 50MiB`), puis redéploie l'app. Coraza n'inspecte plus le corps des requêtes sur ces chemins ;
   - **appelants directs** : lister ce qui appelle `quefairedemesobjets-preprod.osc-fr1.scalingo.io` sans passer par les domaines (supervision, scripts, partenaires). Rien ne casse aujourd'hui, mais tout cela cassera au verrouillage de l'origine. Dans le dépôt, Airflow (`WEBAPP_URL`) et le healthcheck de déploiement (`HEALTHCHECK_URLS`) passent déjà par le domaine.
7. **Suivre les blocages** dans les journaux de `waf-qfdmod-preprod-1` (Coolify, Logs). Chaque 403 sur une requête légitime donne une exclusion dans `waf/coraza/` (voir « Quand une requête est bloquée » dans la [référence du WAF](../../reference/security/waf.md)).
8. En cas de problème : retour arrière (section 5).

### Tests fonctionnels du jour J

À faire avec le dev, sur `https://quefairedemesdechets.incubateur.ademe.dev` :

1. Page d'accueil, recherche d'un déchet, fiches déchets et pages de contenu.
2. Carte (`/carte`) : recherche d'une adresse, acteurs affichés, tuiles du plan IGN (`/tuiles/plan-ign/`), filtres, fiche d'un acteur.
3. Formulaire (`/formulaire`), dont l'URL du healthcheck avec `direction=jai`.
4. Carte et formulaire intégrés en iframe sur une page de test (`iframe.js`, `carte.js`), et configurateur `/infotri/`.
5. Connexion à l'admin Django (`/admin/`), puis enregistrement d'un objet dont un champ contient du HTML (une fiche produit, par exemple) : la famille XSS de la CRS (941) peut le bloquer.
6. Wagtail (`/cms/`) : modifier et publier une page avec du texte riche et un lien, envoyer une image et un document.
7. Import de l'admin (révisions d'acteurs, objets, produits, synonymes) avec un vrai fichier, le plus gros attendu.
8. Écran de revue des suggestions (`/data/revue/`) : une action qui envoie `PUT` ou `DELETE` sur `/api/suggestions/`.
9. PostHog : accepter les cookies et vérifier que les événements arrivent dans le projet de préprod (relais `/ph/`), puis revenir sur le site avec les cookies déjà posés (cas de la règle 942290).
10. API : `curl -H "Accept: text/csv" https://quefairedemesdechets.incubateur.ademe.dev/api/v1/consignes`.
11. Airflow de préprod : les DAG se chargent sans erreur (ils lisent `/api/qfdmo/…` au chargement).
12. Healthcheck de déploiement : le prochain déploiement de la préprod le passe.
