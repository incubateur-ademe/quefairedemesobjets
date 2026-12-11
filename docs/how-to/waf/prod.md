# Prod derrière le WAF de l'incubateur

Ce document décrit comment la prod de Que faire de mes objets et déchets (QFDMO) passe par le WAF mutualisé de l'incubateur ADEME ([waf-base](https://github.com/incubateur-ademe/waf-base)) : le montage, les réglages et les étapes. Aucune étape n'est faite.

> **Voir aussi** : [préprod derrière le WAF](preprod.md), dont la prod reprend le WAF et ses réglages ; [référence du WAF](../../reference/security/waf.md).

- Cloudflare reste devant les domaines (`edge: cloudflare`). Chaque réglage Cloudflare vise les trois seuls domaines de QFDMO : les autres services des zones ne sont pas touchés.
- Aucun secret n'est écrit ici, ni ailleurs dans le dépôt.

## 1. Le chemin d'une requête

Aujourd'hui :

```text
Visiteur → quefairedemesdechets.ademe.fr → quefairedemesobjets.osc-fr1.scalingo.io
           (DNS seul, vers Scalingo)        (app Scalingo de prod)
```

Après la bascule :

```text
Visiteur → quefairedemesdechets.ademe.fr → Cloudflare → waf-1 (78.232.54.148) → quefairedemesobjets.osc-fr1.scalingo.io
           (proxifié)                       (X-Ademe-Edge) (Traefik, puis WAF)     (app Scalingo de prod)
```

Les domaines (relevé du 10/12/2026) :

| Domaine                                                            | Rôle                                                                   | Aujourd'hui                                           | Change ?                    |
| ------------------------------------------------------------------ | ---------------------------------------------------------------------- | ----------------------------------------------------- | --------------------------- |
| `quefairedemesdechets.ademe.fr`                                    | domaine principal (`BASE_URL`), celui des iframes chez les partenaires | CNAME vers `osc-fr1.scalingo.io`                      | oui : A proxifié vers waf-1 |
| `lvao.ademe.fr`                                                    | redirigé en 301 par l'app vers le domaine principal                    | CNAME vers `quefairedemesobjets.osc-fr1.scalingo.io` | oui : A proxifié vers waf-1 |
| `quefairedemesobjets.ademe.fr`                                     | redirigé en 301 par l'app vers le domaine principal                    | CNAME vers `osc-fr1.scalingo.io` (aplati)             | oui : A proxifié vers waf-1 |
| `www.quefairedemesdechets.ademe.fr`                                | redirigé en 301 par Cloudflare vers le domaine principal               | proxifié par Cloudflare                               | non                         |
| `quefairedemesdechets.fr`, `quefairedemesobjets.fr` et leurs `www` | redirigés vers les domaines `.ademe.fr`                                | serveur `ADEME-CLOUD`, zones DNS du ministère         | non                         |

Les trois premiers sont en DNS seul (non proxifiés), avec un TTL de 300 s, dans deux zones Cloudflare :

- zone `ademe.fr` : `quefairedemesdechets` et `lvao` ;
- zone `quefairedemesobjets.ademe.fr`, propre à QFDMO (mêmes serveurs DNS que `tacct.ademe.fr`) : son apex. Cette zone porte aussi `www`, `airflow`, `airflow.preprod` et `metabase`, auxquels on ne touche pas.

## 2. Les trois maillons

### Cloudflare (zones `ademe.fr` et `quefairedemesobjets.ademe.fr`)

- **Enregistrements** : les trois domaines en A **proxifié** vers 78.232.54.148, sans AAAA.
- **Transform Rule `waf-edge-qfdmod`**, une par zone, posée par `wafgen provision --apply` (`edge_zones: [ademe.fr, quefairedemesobjets.ademe.fr]`), comme celle de tacct. Elle ajoute l'en-tête `X-Ademe-Edge`, avec la valeur de `EDGE_SECRET_QFDMOD`, sur les seuls domaines QFDMO de sa zone :
  - zone `ademe.fr` : `(http.host in {"lvao.ademe.fr" "quefairedemesdechets.ademe.fr"})` ;
  - zone `quefairedemesobjets.ademe.fr` : `(http.host in {"quefairedemesobjets.ademe.fr"})`.

  `provision` ajoute ou modifie sa seule règle, sans réécrire les autres règles de la zone.
- **Avec ce secret**, le WAF prend l'IP du visiteur dans `CF-Connecting-IP`. Sans lui, tous les visiteurs auraient l'IP de Cloudflare et partageraient la limite par IP.
- **Configuration Rule `qfdmo-waf`**, dans chaque zone, sur les mêmes domaines : SSL **Full (strict)**, pour que Cloudflare vérifie le certificat de Traefik. Posée par une règle plutôt que sur la zone, pour ne pas toucher aux autres services.
- **Réglages de chaque zone**, qui s'appliqueront aux domaines QFDMO une fois proxifiés. À relever, sans les changer :
  - Pseudo IPv4 : pas sur « Overwrite headers », sinon `CF-Connecting-IP` perd l'IPv6 du visiteur ;
  - Rocket Loader et Email Address Obfuscation : ils modifient les pages. S'ils sont actifs, les couper pour les domaines QFDMO dans la Configuration Rule `qfdmo-waf` ;
  - Bot Fight Mode : s'il est actif, il défiera aussi les appels qui ne viennent pas d'un navigateur (API, Airflow) ;
  - Cache Rules et Page Rules : aucune ne doit viser ces domaines.
- **Le secret n'atteint jamais Scalingo** : Cloudflare n'applique la règle qu'aux domaines proxifiés, qui ne le sont que vers waf-1.

### WAF (VM waf-1, gérée dans Coolify)

Comme la préprod : Traefik, puis l'app WAF de QFDMO (`waf-qfdmod-1`), construite depuis le même dossier `waf/`, avec les mêmes réglages et en mode blocage. Seule différence : l'IP du visiteur vient de `CF-Connecting-IP`, reconnue grâce au secret.

Mémoire par défaut (512 Mio) : la prod culmine à environ 35 req/s, et waf-1 tient de l'ordre de 450 à 700 req/s toutes apps confondues ([tests de charge](https://github.com/incubateur-ademe/waf-base/blob/main/docs/charge/tests-de-charge.md)).

### App Scalingo (`quefairedemesobjets`, région `osc-fr1`)

Rien ne change sur l'app, pour les mêmes raisons que la préprod (section 2 de [`preprod.md`](preprod.md)) : `host_header: visitor`, les trois domaines restent déclarés sur l'app, et le WAF se connecte à Scalingo avec le certificat `*.osc-fr1.scalingo.io`.

## 3. Les réglages, par endroit

| Endroit                                                                                                 | Réglage                    | Valeur                                                                                       |
| ------------------------------------------------------------------------------------------------------- | -------------------------- | -------------------------------------------------------------------------------------------- |
| Cloudflare, zone `ademe.fr`, DNS                                                                        | `quefairedemesdechets`, `lvao` | jour J : A proxifié vers 78.232.54.148, sans AAAA                                        |
| Cloudflare, zone `quefairedemesobjets.ademe.fr`, DNS                                                    | apex `quefairedemesobjets.ademe.fr` | jour J : A proxifié vers 78.232.54.148, sans AAAA                                   |
| Cloudflare, chacune des deux zones, Rules, Configuration Rules                                          | `qfdmo-waf`                | domaines QFDMO de la zone : SSL Full (strict)                                                |
| Cloudflare, chacune des deux zones, Rules, Transform Rules                                              | `waf-edge-qfdmod`          | posée par `provision --apply`, aucun réglage à la main                                       |
| Cloudflare, My Profile, API Tokens                                                                      | jeton de `provision`       | les deux zones seules : Zone Read et Transform Rules Edit ; supprimé après chaque usage       |
| [`inventaire.yaml`](https://github.com/incubateur-ademe/waf-base/blob/main/inventaire.yaml) de waf-base | entrée `qfdmod`            | voir ci-dessous                                                                              |
| Coolify, équipe SecOps, Shared Variables, Team wide                                                     | `UPSTREAM_QFDMOD`          | `https://quefairedemesobjets.osc-fr1.scalingo.io` (sans `/` final)                           |
| Coolify, équipe SecOps, Shared Variables, Team wide                                                     | `EDGE_SECRET_QFDMOD`       | secret, créé par `provision --apply`                                                         |
| Coolify, équipe SecOps, Shared Variables, Team wide                                                     | `UNINSPECTED_PATHS_QFDMOD` | `POST /ph/ 10MiB` : corps des envois PostHog non inspecté, comme la préprod                  |
| Coolify, projet `waf`, `production`                                                                     | app `waf-qfdmod-1`         | créée par `provision`, aucun réglage à la main                                               |
| App Scalingo `quefairedemesobjets`                                                                      | domaines                   | les trois domaines restent déclarés                                                          |

Entrée de l'inventaire waf-base :

```yaml
qfdmod:
  repo: incubateur-ademe/quefairedemesobjets
  platform: scalingo
  branch: feat/waf-incubateur
  hosts: [quefairedemesdechets.ademe.fr, lvao.ademe.fr, quefairedemesobjets.ademe.fr]
  host_header: visitor
  edge: cloudflare
  edge_zones: [ademe.fr, quefairedemesobjets.ademe.fr]
  crs_plugins: []
  live: true
```

L'entrée arrive en deux PR, comme pour la préprod : d'abord sans `live`, pour créer l'app ; puis `live: true`, mergé avant le jour J. `live: true` n'a d'effet qu'au lancement de `provision --apply` : il passe alors les domaines de l'app en `https://` et pose la Transform Rule. `--apply` se lance donc le jour J, après la bascule DNS : avant, Let's Encrypt ne peut pas valider les domaines.

## 4. Surveillance par waf-ops

Comme la préprod (section 4 de [`preprod.md`](preprod.md)) : waf-ops ne surveille pas waf-1 tant que `prod` n'est pas dans `WAF_OPS_STAGES`.

## 5. Retour arrière

Dans la zone `ademe.fr` : remettre les trois enregistrements de la section 1, **en DNS seul**. Cloudflare n'applique plus la Transform Rule à ces domaines, et le secret ne part donc pas vers Scalingo. Les réponses des enregistrements proxifiés ont un TTL de 300 s : la prod repart en direct sur Scalingo en quelques minutes. Rien à défaire côté Scalingo.

Si le retour arrière dure, retirer `live: true` de l'entrée d'inventaire et relancer `provision --apply`.

Tant que le trafic passe par waf-1, Scalingo risque de ne plus pouvoir renouveler ses propres certificats pour les trois domaines. Après plusieurs semaines derrière le WAF, vérifier leur échéance dans Scalingo (Domains) avant un retour arrière.

## 6. Étapes

### Avant le jour J

1. [ ] **Coolify** (équipe SecOps, Shared Variables, Team wide) : créer `UPSTREAM_QFDMOD`, sans `/` final, et `UNINSPECTED_PATHS_QFDMOD` = `POST /ph/ 10MiB`. Les deux doivent exister avant `provision`, qui ne relie l'app qu'aux variables existantes.
2. [ ] **Inventaire** : PR sur waf-base qui ajoute l'entrée `qfdmod` de la section 3, **sans** `live`. La merger.
3. [ ] **Provision** :

   - créer un jeton d'API Coolify (équipe SecOps, Keys & Tokens, API Tokens : `read`, `write`, `read:sensitive`) et un jeton d'API Cloudflare (zones `ademe.fr` et `quefairedemesobjets.ademe.fr` seules : Zone Read et Transform Rules Edit). `provision` demande le jeton Cloudflare dès que l'entrée a des `edge_zones`, même sans `live` ;
   - lancer le plan, depuis Git Bash sous Windows :

     ```sh
     read -rs COOLIFY_TOKEN && export COOLIFY_TOKEN                 # coller le jeton Coolify, puis Entrée
     read -rs CLOUDFLARE_API_TOKEN && export CLOUDFLARE_API_TOKEN   # coller le jeton Cloudflare, puis Entrée
     MSYS_NO_PATHCONV=1 docker run --rm --entrypoint /usr/bin/wafgen \
       -e COOLIFY_TOKEN \
       -e CLOUDFLARE_API_TOKEN \
       -e COOLIFY_URL=https://ops.incubateur.ademe.fr \
       -e WAF_OPS_PROJECT_UUID=hijtnn4y0ysvkpzg7mqythw1 \
       -e WAF_OPS_ENVIRONMENT=production \
       -e WAF_OPS_GITHUB_APP_UUID=n10a11ablvrs416jcqffjn1i \
       -e WAF_OPS_SERVER_UUID=aqrtj9ikl1gdqsvbcxaga7t1 \
       -e WAF_OPS_DESTINATION_UUID=tvnixtzmoevvmbiwmnlvbwhn \
       -e WAF_OPS_VM=1 \
       -e 'WAF_OPS_BASE_REF={{server.WAF_BASE}}' \
       waf-base:local provision --app qfdmod
     ```

     Le plan doit annoncer la seule app `waf-qfdmod-1`, avec les trois domaines en `http://`, la création de `EDGE_SECRET_QFDMOD`, et aucune règle Cloudflare posée (app pas encore en service) ;

   - relancer la même commande avec `--apply` à la fin.

4. [ ] **Premier déploiement** : dans Coolify, ouvrir `waf-qfdmod-1`, cliquer sur **Deploy** et attendre `Running`. Puis supprimer les deux jetons. L'app ne reçoit aucun trafic tant que le DNS pointe vers Scalingo.
5. [ ] **Inventaire** : PR sur waf-base qui ajoute `live: true` à `qfdmod`. La merger, puis attendre que la commande suivante affiche `live: true` :

   ```sh
   curl -s https://raw.githubusercontent.com/incubateur-ademe/waf-base/main/inventaire.yaml | grep -A10 'qfdmod:'
   ```

6. [ ] **Cloudflare**, dans chacune des deux zones : créer la Configuration Rule `qfdmo-waf` et relever les réglages de la zone (section 2). La règle reste sans effet tant que les domaines sont en DNS seul.

### Jour J, avec un dev de l'équipe

Entre la bascule DNS (point 2) et la fin du déploiement (point 3), Cloudflare répond 526 sur les trois domaines : Traefik n'a pas encore de certificat. Enchaîner les points 2 et 3 sans attendre, à une heure creuse.

1. **Plan de `provision`**, avant de toucher au DNS. Il ne modifie rien. Recréer les deux jetons et lancer la commande du point 3 d'« Avant le jour J », sans `--apply`. Le plan doit annoncer la seule app `waf-qfdmod-1`, avec les trois domaines passés en `https://`, et la règle `waf-edge-qfdmod` à poser dans chacune des deux zones.
2. **Bascule DNS** (Cloudflare). Pour chaque domaine, supprimer d'abord son CNAME (section 1), puis créer un A **proxifié** vers `78.232.54.148`, sans AAAA :
   - zone `ademe.fr` : `quefairedemesdechets` et `lvao`. Ne pas toucher à `www.quefairedemesdechets` ;
   - zone `quefairedemesobjets.ademe.fr` : l'apex. Ne pas toucher à `www`, `airflow`, `airflow.preprod` ni `metabase`.
3. **Apply et déploiement** :

   - relancer la commande du point 1 avec `--apply` à la fin. Attendu : `écritures faites ; idempotence vérifiée : le second calcul ne prévoit aucun changement` ;
   - dans Coolify, ouvrir `waf-qfdmod-1`, cliquer sur **Deploy** et attendre `Running` ;
   - supprimer les deux jetons.

4. **Vérifications** :

   ```sh
   curl -sI https://quefairedemesdechets.ademe.fr | head -1                    # 200, pas de 526
   curl -sI https://lvao.ademe.fr | grep -i '^location'                       # https://quefairedemesdechets.ademe.fr/
   curl -sI https://quefairedemesobjets.ademe.fr | grep -i '^location'        # https://quefairedemesdechets.ademe.fr/
   curl -s https://quefairedemesdechets.ademe.fr/__waf/ip                      # IP de la personne qui teste, pas une IP de Cloudflare
   curl -s -o /dev/null -w '%{http_code}\n' \
     'https://quefairedemesdechets.ademe.fr/?q=%3Cscript%3Ealert(1)%3C/script%3E'   # 403
   ```

5. **Tests fonctionnels** (liste ci-dessous).
6. **Surveiller** pendant l'heure qui suit : 403 et 429 dans les journaux de `waf-qfdmod-1` (Coolify, Logs), mémoire du conteneur (Coolify, Metrics), erreurs dans Sentry, requêtes de l'app (Scalingo, Metrics).
7. En cas de problème : retour arrière (section 5).

### Tests fonctionnels du jour J

Ceux de la préprod (liste dans [`preprod.md`](preprod.md)), sur `https://quefairedemesdechets.ademe.fr`, avec des comptes de test, plus :

1. Une page de partenaire qui intègre la carte ou le formulaire en iframe.
2. L'Airflow de prod : les DAG se chargent sans erreur.
3. Un appel à l'API depuis un serveur, hors navigateur : `curl -H "Accept: text/csv" https://quefairedemesdechets.ademe.fr/api/v1/consignes`.

### Plus tard

- [ ] Exclusions dans `waf/coraza/` selon les blocages constatés.
- [ ] Merger `feat/waf-incubateur` dans `main`, puis retirer `branch:` des entrées `qfdmod` et `qfdmod-preprod` et relancer `provision --apply` pour les deux.
- [ ] Verrouillage de l'origine Scalingo (non décidé ; demande que waf-ops surveille waf-1).
