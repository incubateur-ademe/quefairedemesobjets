# Prod derrière le WAF de l'incubateur

Ce document décrit le passage de la **prod** de Que faire de mes objets et déchets (QFDMO) derrière le WAF mutualisé de l'incubateur ADEME : les domaines concernés, ce qui diffère de la préprod, le montage Cloudflare et les étapes.

- Il suit la mise en service de la préprod, décrite dans [`preprod.md`](preprod.md), dont il reprend le WAF et ses réglages. Seules les différences sont détaillées ici.
- La prod passe par Cloudflare (`edge: cloudflare`). Reste à trancher la façon de poser la Transform Rule (section 3), et à reprendre ce que le jour J de la préprod aura appris.
- Aucun secret n'est écrit ici, ni ailleurs dans le dépôt.

## 1. Les domaines de la prod

Relevé du 08/12/2026 :

| Domaine                                                            | Rôle                                                                   | Aujourd'hui                                                     | Derrière le WAF ?               |
| ------------------------------------------------------------------ | ---------------------------------------------------------------------- | --------------------------------------------------------------- | ------------------------------- |
| `quefairedemesdechets.ademe.fr`                                    | domaine principal (`BASE_URL`), celui des iframes chez les partenaires | CNAME vers `osc-fr1.scalingo.io`, TTL 300 s                     | oui                             |
| `lvao.ademe.fr`                                                    | redirigé en 301 par l'app vers le domaine principal                    | CNAME vers `quefairedemesobjets.osc-fr1.scalingo.io`, TTL 300 s | oui                             |
| `quefairedemesobjets.ademe.fr`                                     | redirigé en 301 par l'app vers le domaine principal                    | A vers les IP du routeur Scalingo, TTL 300 s                    | oui                             |
| `www.quefairedemesdechets.ademe.fr`                                | redirigé en 301 par Cloudflare vers le domaine principal               | proxifié par Cloudflare                                         | non : n'atteint pas Scalingo    |
| `quefairedemesdechets.fr`, `quefairedemesobjets.fr` et leurs `www` | redirigés en 301 vers les domaines `.ademe.fr`                         | serveur `ADEME-CLOUD`, zones DNS du ministère                   | non : n'atteignent pas Scalingo |

Les trois domaines concernés sont dans la zone `ademe.fr`, hébergée chez Cloudflare (même zone que `tacct.ademe.fr`). Ils y sont aujourd'hui en DNS seul : Cloudflare ne les proxifie pas.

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

## 2. Ce qui diffère de la préprod

Même WAF et mêmes réglages, même VM waf-1, même `host_header: visitor` (imposé par le nginx de l'app, voir [`preprod.md`](preprod.md)), mode blocage. Les différences :

| Point                      | Préprod                                                   | Prod                                                                |
| -------------------------- | --------------------------------------------------------- | ------------------------------------------------------------------- |
| Entrée d'inventaire        | `qfdmod-preprod`                                          | `qfdmod`                                                            |
| App Coolify                | `waf-qfdmod-preprod-1`                                    | `waf-qfdmod-1`                                                      |
| Variables d'équipe Coolify | `UPSTREAM_QFDMOD_PREPROD`                                 | `UPSTREAM_QFDMOD`, `EDGE_SECRET_QFDMOD`                             |
| Origine                    | `https://quefairedemesobjets-preprod.osc-fr1.scalingo.io` | `https://quefairedemesobjets.osc-fr1.scalingo.io`                   |
| Domaines                   | 2, zone `incubateur.ademe.dev` (OVH)                      | 3, zone `ademe.fr` (Cloudflare)                                     |
| Devant le WAF              | rien                                                      | Cloudflare (`edge: cloudflare`)                                     |
| IP du visiteur pour le WAF | celle que voit Traefik                                    | `CF-Connecting-IP`, prise en compte seulement avec le secret d'edge |
| TTL actuel                 | 60 s                                                      | 300 s : à baisser la veille                                         |
| Branche du dossier `waf/`  | `feat/waf-incubateur`                                     | `main`, après le merge                                              |
| Healthcheck de déploiement | domaine de la préprod                                     | domaines `.fr`, redirigés vers les domaines `.ademe.fr`             |
| Airflow (`WEBAPP_URL`)     | `https://quefairedemesdechets.incubateur.ademe.dev`       | `https://quefairedemesdechets.ademe.fr`                             |

## 3. Le montage Cloudflare

Comme pour `tacct.ademe.fr` :

- **Enregistrements** : les trois domaines en A **proxifié** vers 78.232.54.148, sans AAAA.
- **Zone en SSL Full (strict)** : Cloudflare vérifie le certificat Let's Encrypt que Traefik présente sur waf-1.
- **« Pseudo IPv4 » coupé**, pour que `CF-Connecting-IP` garde l'IPv6 du visiteur.
- **Transform Rule** `waf-edge-qfdmod` (phase `http_request_late_transform`) : elle pose l'en-tête `X-Ademe-Edge` avec la valeur de `EDGE_SECRET_QFDMOD`, sur les seuls hosts de QFDMO, jamais sur toute la zone : les autres origines de la zone recevraient le secret. Expression attendue par waf-base :

  ```text
  (http.host in {"lvao.ademe.fr" "quefairedemesdechets.ademe.fr" "quefairedemesobjets.ademe.fr"})
  ```

- **Secret d'edge** : la variable d'équipe `EDGE_SECRET_QFDMOD`, créée par `provision --apply` si elle manque. Avec ce secret, le WAF prend l'IP du visiteur dans `CF-Connecting-IP` pour la limite par IP, Coraza, les journaux et `X-Forwarded-For`. Sans lui, il prendrait l'IP de Cloudflare : les visiteurs partageraient la limite par IP.
- **Le secret ne doit jamais partir vers Scalingo** : la règle ne s'active qu'une fois les enregistrements tournés vers waf-1.

SSL Full (strict) et « Pseudo IPv4 » sont des réglages de zone, déjà requis par `tacct.ademe.fr` : à vérifier, pas à poser.

### Reste à trancher : qui pose la Transform Rule

- **À la main**, comme pour tacct : les entrées `tacct` et `tacct-preprod` de l'inventaire n'ont pas d'`edge_zones`, leur règle est donc hors de waf-ops.
- **Par `wafgen provision`**, avec `edge_zones: [ademe.fr]` dans l'entrée et un jeton d'API Cloudflare (`CLOUDFLARE_API_TOKEN`) sur la zone. `provision` pose la règle au passage en `live: true`, et waf-ops la contrôle ensuite. Mais `provision` et waf-ops signalent alors « à retirer » toute règle de la zone qui touche `X-Ademe-Edge` sans être attendue par l'inventaire. La règle manuelle de tacct le serait : il faudrait passer aussi tacct sous `edge_zones`.

### Repris du jour J de la préprod

- **Taille des envois et appelants directs**. En prod s'y ajoutent les réutilisateurs de l'API (`/api/v1/`) et les sites partenaires qui intègrent la carte.
- **Verrouillage de l'origine** : non décidé. Sur waf-1, il demande que waf-ops surveille le stage `prod` (section 4 de [`preprod.md`](preprod.md)).

## 4. Dimensionnement

- **Trafic** : environ 2000 req/min au plus fort (≈ 35 req/s), tous visiteurs confondus. Le cache du nginx de l'app est derrière le WAF : le WAF voit toutes les requêtes que Cloudflare ne sert pas depuis son cache, tuiles IGN comprises.
- **Capacité de waf-1** : de l'ordre de 450 à 700 req/s, toutes apps confondues ([tests de charge](https://github.com/incubateur-ademe/waf-base/blob/main/docs/charge/tests-de-charge.md) du 08/12/2026). La marge est large ; la mémoire par défaut (512 Mio) est à surveiller après la bascule.
- **Limite par IP** : 1000 requêtes sur 10 s. Un réutilisateur de l'API qui appelle depuis une seule IP peut l'atteindre : surveiller les 429.
- **Point unique de défaillance** : waf-1 est la seule VM du stage prod. L'[ADR 0001](https://github.com/incubateur-ademe/waf-base/blob/main/docs/adr/0001-repartiteur-de-charge-niveau-1.md) de waf-base prévoit un répartiteur de charge devant plusieurs VM : les enregistrements pointeraient alors vers l'IP du répartiteur.

## 5. Points d'attention

- **Coupure à la bascule.** Entre le passage des enregistrements vers waf-1 et le déploiement en `https://`, Traefik n'a pas encore de certificat pour les domaines : Cloudflare répond 526 (certificat d'origine invalide) pendant quelques minutes. Tout préparer avant (PR, jetons), puis enchaîner sans attendre, à une heure creuse.
- **Cache de Cloudflare.** Il ignore `Vary`, sauf `Accept-Encoding`. Il ne met pas les pages HTML en cache par défaut. Mais une règle de cache de la zone qui le ferait mélangerait les pages servies en iframe et en navigation directe (`Vary: Sec-Fetch-Dest`) : à vérifier.
- **Partenaires.** La carte et le formulaire sont intégrés en iframe sur des sites tiers (`iframe.js`, `carte.js`) : un faux positif du WAF casse ces intégrations. Surveiller les 403 dans les heures qui suivent la bascule.
- **API et Airflow.** Les réutilisateurs de l'API et l'Airflow de prod passent par Cloudflare, puis par le WAF et sa limite par IP. Un appel avec l'en-tête `Expect` est bloqué (`curl` l'ajoute aux gros envois).
- **Surveillance par waf-ops.** Comme la préprod, la prod sur waf-1 n'est surveillée qu'une fois `prod` dans `WAF_OPS_STAGES`, avec les prérequis de la section 4 de [`preprod.md`](preprod.md).

## 6. Retour arrière

1. Désactiver la Transform Rule `waf-edge-qfdmod`, avant tout : sinon le secret partirait vers Scalingo.
2. Remettre les trois enregistrements relevés en section 1, en DNS seul vers Scalingo. Les enregistrements proxifiés ont un TTL fixé par Cloudflare (5 min) : la prod repart en direct sur Scalingo le temps que les caches DNS expirent.

Rien à défaire côté Scalingo. Si la prod reste plusieurs semaines derrière le WAF, vérifier l'échéance des certificats Scalingo des trois domaines (Domains) avant un retour arrière : tant que le trafic passe par waf-1, Scalingo risque de ne plus pouvoir les renouveler.

## 7. Étapes

### Prérequis

- [ ] Préprod derrière le WAF et validée (jour J de la préprod, voir [`preprod.md`](preprod.md)).
- [ ] Branche `feat/waf-incubateur` mergée dans `main`.
- [ ] Pose de la Transform Rule tranchée (section 3).
- [ ] Accès à la zone `ademe.fr` chez Cloudflare : enregistrements et Transform Rules, ou jeton d'API pour `provision`.

### Avant le jour J

1. [ ] **Coolify** (équipe SecOps, Shared Variables, Team wide) : créer `UPSTREAM_QFDMOD` = `https://quefairedemesobjets.osc-fr1.scalingo.io`, sans `/` final.
2. [ ] **Inventaire waf-base**, par une PR sur `incubateur-ademe/waf-base` :

   - ajouter l'entrée `qfdmod`, sans `live` :

     ```yaml
     qfdmod:
       repo: incubateur-ademe/quefairedemesobjets
       platform: scalingo
       hosts:
         [
           quefairedemesdechets.ademe.fr,
           lvao.ademe.fr,
           quefairedemesobjets.ademe.fr,
         ]
       host_header: visitor
       edge: cloudflare
       # edge_zones: [ademe.fr]      # si provision pose la Transform Rule (section 3)
       crs_plugins: []
     ```

   - retirer la ligne `branch: feat/waf-incubateur` de `qfdmod-preprod`, la branche étant mergée.

3. [ ] **`wafgen provision`**, même commande que pour la préprod (jeton d'API Coolify créé pour l'occasion), avec `--app qfdmod`, puis `--app qfdmod-preprod` pour la branche. Avec `edge_zones`, ajouter `-e CLOUDFLARE_API_TOKEN`. Le plan de `qfdmod` doit annoncer :
   - la seule app `waf-qfdmod-1` ;
   - les trois domaines en `http://` ;
   - `WAF_EDGE` et `WAF_EDGE_SECRET={{team.EDGE_SECRET_QFDMOD}}`.

   `--apply` crée `EDGE_SECRET_QFDMOD`.

4. [ ] **Premier déploiement** de `waf-qfdmod-1` dans Coolify (projet `waf`, `production`) : attendre `Running`.
5. [ ] **Supprimer le jeton d'API** Coolify.
6. [ ] **Ouvrir la PR** qui ajoute `live: true` à `qfdmod`, à merger après la bascule.
7. [ ] **Règle posée à la main** : créer la Transform Rule `waf-edge-qfdmod` (section 3), **désactivée**, avec la valeur de `EDGE_SECRET_QFDMOD`.
8. [ ] **Zone `ademe.fr`** : vérifier SSL Full (strict), « Pseudo IPv4 » coupé, et l'absence de règle de cache qui mettrait les pages HTML en cache.
9. [ ] **La veille** : noter les enregistrements des trois domaines et baisser leur TTL à 60 s.
10. [ ] **Liste des tests** du jour J : celle de la préprod, sur le domaine de prod, avec des comptes de test, plus une intégration chez un partenaire.

### Jour J, avec un dev de l'équipe

1. **Bascule DNS** (Cloudflare, zone `ademe.fr`) : remplacer les trois enregistrements par un A **proxifié** vers 78.232.54.148, sans AAAA. Cloudflare répond 526 jusqu'au point 4.
2. **Inventaire** : merger la PR `live: true`, puis attendre que `raw.githubusercontent.com` serve l'inventaire à jour (voir la préprod).
3. **Provision et déploiement** : jeton d'API Coolify (et Cloudflare avec `edge_zones`), `provision --app qfdmod` (plan, puis `--apply`), avec les domaines passés en `https://` et, avec `edge_zones`, la règle `waf-edge-qfdmod` posée. Puis **Deploy** de `waf-qfdmod-1`, attendre `Running`, et supprimer les jetons.
4. **Règle posée à la main** : activer la Transform Rule `waf-edge-qfdmod`.
5. **Vérifier** :
   - chaque domaine répond en HTTPS, sans 526 ; `lvao.ademe.fr` et `quefairedemesobjets.ademe.fr` redirigent vers `https://quefairedemesdechets.ademe.fr/` ;
   - `https://quefairedemesdechets.ademe.fr/__waf/ip` affiche l'IP de la personne qui teste, et non une IP de Cloudflare : preuve que le secret est reconnu ;
   - une attaque simple est bloquée (403), comme pour la préprod.
6. **Tests fonctionnels**, avec des comptes de test.
7. **Surveiller** pendant l'heure qui suit : 403 et 429 dans les journaux de `waf-qfdmod-1` (Coolify, Logs), mémoire du conteneur (Coolify, Metrics), erreurs dans Sentry, requêtes de l'app (Scalingo, Metrics).
8. En cas de problème : retour arrière (section 6).

### Après

- [ ] Exclusions dans `waf/coraza/` selon les blocages constatés.
- [ ] Verrouillage de l'origine Scalingo (non décidé).
- [ ] Prérequis de la surveillance par waf-ops avant l'ajout de `prod` à `WAF_OPS_STAGES` (section 4 de [`preprod.md`](preprod.md)).
