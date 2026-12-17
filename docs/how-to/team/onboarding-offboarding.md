# Onboarding & offboarding des membres de l'équipe

Procédure d'**ouverture** (onboarding) et de **clôture** (offboarding) des accès des membres de l'équipe, en fonction de leur rôle.

> **Voir aussi** : [Prestataires](../../reference/security/providers.md), [Inventaire des actifs](../../reference/security/inventory.md), [Gestion des secrets](../../reference/security/secrets.md), [Authentification](../../reference/security/authentication.md), [Revues régulières](../../reference/security/reviews.md) §Comptes Django Admin.

> ⚠️ **Document à compléter** : la matrice ci-dessous est une proposition initiale, à ajuster selon les pratiques réelles de l'équipe.

## Rôles couverts

| Rôle                     | Code court | Description                                                                             |
| ------------------------ | ---------- | --------------------------------------------------------------------------------------- |
| **Data analyst**         | DA         | Exploration et restitution des données (warehouse, dashboards, qualité de la donnée).   |
| **Développeur**          | DEV        | Conception, code, déploiement, infrastructure, exploitation.                            |
| **Product Owner**        | PO         | Pilotage produit, priorisation, animation des rituels, gestion des contenus éditoriaux. |
| **Coach / Intrapreneur** | COACH      | Accompagnement de la startup d'État, posture transverse, sponsor côté ADEME.            |
| **Business Developer**   | BIZ        | Relations partenaires, acquisition d'intégrateurs, communication externe.               |

## Matrice des accès par rôle

Légende :

- **Admin** : droits d'administration (création/suppression de ressources, gestion des autres comptes).
- **Write** : lecture + modification du contenu / des configurations.
- **Read** : lecture seule.
- **—** : pas d'accès par défaut (à ouvrir à la demande si besoin justifié).

| Accès / Service                                                                                       | DA                     | DEV                    | PO                     | COACH  | BIZ    |
| ----------------------------------------------------------------------------------------------------- | ---------------------- | ---------------------- | ---------------------- | ------ | ------ |
| **GitHub** — org `incubateur-ademe`, repo `quefairedemesobjets`                                       | Read                   | Write/Maintain         | Read                   | —      | —      |
| **GitHub** — Environments `preprod` / `prod` (secrets CI)                                             | —                      | Admin                  | —                      | —      | —      |
| **GitHub** — Discussions / Issues                                                                     | Write                  | Write                  | Write                  | Write  | Write  |
| **Scaleway** — projet `longuevieauxobjets` (IAM)                                                      | Read (Warehouse)       | Admin                  | —                      | —      | —      |
| **Django Admin** (`/admin/`)                                                                          | Superuser              | Superuser              | —                      | —      | —      |
| **Wagtail CMS** (`/cms/`)                                                                             | —                      | Superuser              | Editor                 | —      | Editor |
| **Airflow UI** (`webserver`, via la connexion webapp) — groupe Django                                 | `airflow-admin`        | `airflow-admin`        | —                      | —      | —      |
| **Metabase** (via la connexion webapp) — groupe Django                                                | `metabase`             | `metabase`             | `metabase`             | —      | —      |
| **Scaleway Container Registry** `ns-qfdmo`                                                            | —                      | Push/Pull              | —                      | —      | —      |
| **Scaleway Object Storage** (`qfdmo-interface`, `lvao-opendata`…)                                     | Read (opendata)        | Admin                  | —                      | —      | —      |
| **OpenTofu / Terragrunt** (Secret Manager `/terraform`, bucket `lvao-terraform-state`)                | —                      | Admin                  | —                      | —      | —      |
| **Sentry** (beta.gouv — projet `que-faire-de-mes-objets`)                                             | Read                   | Admin                  | Read                   | —      | —      |
| **PostHog EU**                                                                                        | Read                   | Admin                  | Read                   | —      | Read   |
| **Matomo** (`stats.beta.gouv.fr`)                                                                     | Read                   | Read                   | Read                   | Read   | Read   |
| **Scaleway Cockpit (Grafana)**                                                                        | Read                   | Admin                  | —                      | —      | —      |
| **Mattermost** — canal `lvao-tour-de-controle` (alertes deploy)                                       | Membre                 | Membre                 | Membre                 | —      | —      |
| **Mattermost** — canal équipe / produit                                                               | Membre                 | Membre                 | Membre                 | Membre | Membre |
| **Notion** — workspace équipe (specs, formulaire contact)                                             | Membre                 | Membre                 | Admin                  | Membre | Membre |
| **Tally.so** — formulaires hébergés                                                                   | —                      | Admin                  | Editor                 | —      | Editor |
| **Coffre de secrets** (variables sensibles, voir [`secrets.md`](../../reference/security/secrets.md)) | —                      | Accès complet          | —                      | —      | —      |
| **Documentation** (GitHub Pages — publié via CI `publish-docs`)                                       | Write (édition via PR) | Write (édition via PR) | Write (édition via PR) | Read   | Read   |
| **Dashlord ADEME** ([dashlord.incubateur.ademe.fr](https://dashlord.incubateur.ademe.fr/))            | Read                   | Read                   | Read                   | Read   | Read   |

## Procédure d'onboarding

À réaliser par un **administrateur de la plateforme** (rôle DEV avec droits Admin sur les services concernés) **dès l'arrivée** du nouveau membre.

### 1. Identifier le rôle et les accès cibles

- [ ] Identifier le rôle du nouveau membre (DA / DEV / PO / COACH / BIZ).
- [ ] Identifier d'éventuels accès supplémentaires hors profil par défaut (mission spécifique).
- [ ] Récupérer les identifiants nécessaires : email professionnel, identifiant GitHub, identifiant Mattermost.

### 2. Créer les comptes selon la matrice

Pour chaque ligne de la matrice où le rôle a un accès `Read` / `Write` / `Admin` :

- [ ] **GitHub** : inviter l'utilisateur dans l'organisation `incubateur-ademe` et au repo `quefairedemesobjets` avec le niveau approprié.
- [ ] **Scaleway** : créer un compte IAM dans le projet `longuevieauxobjets` avec le rôle adapté.
- [ ] **Django Admin / Wagtail CMS / back-office `/data/`** : créer l'utilisateur via Django Admin (adresse e-mail professionnelle, prénom, nom) et lui assigner les groupes/permissions adaptés.
- [ ] **Airflow et Metabase** (connexion via la webapp, OIDC) : ajouter l'utilisateur aux groupes Django de la matrice — `airflow-admin`, `airflow-op` ou `airflow-viewer` pour le rôle Airflow (Admin, Op, Viewer), `metabase` pour Metabase. Pas de compte à créer côté Airflow / Metabase : il est créé à la première connexion.
- [ ] **Double authentification** : demander au nouveau membre de se connecter **sans attendre** sur `/auth/login/` et d'enrôler une application d'authentification (QR code), puis de ranger ses codes de secours dans son gestionnaire de mots de passe. Tant qu'il ne l'a pas fait, quiconque connaît son mot de passe pourrait enrôler son propre appareil.
- [ ] **Metabase** : si la porte OIDC est active, ajouter l'utilisateur Django du membre au groupe `metabase` (voir [Metabase behind the OIDC gate](../infrastructure/metabase-oidc-gate.md#grant-or-revoke-access)) ; créer son compte Metabase.
- [ ] **Sentry** : inviter dans l'organisation beta.gouv (projet `que-faire-de-mes-objets`).
- [ ] **PostHog EU** : inviter dans le workspace.
- [ ] **Matomo** : ajouter dans `stats.beta.gouv.fr` (procédure beta.gouv).
- [ ] **Cockpit Scaleway (Grafana)** : ajouter au dashboard.
- [ ] **Mattermost** : inviter dans les canaux concernés.
- [ ] **Notion** : inviter dans le workspace, attribuer le rôle adapté.
- [ ] **Tally** : ajouter comme collaborateur si pertinent.
- [ ] **Coffre de secrets** (DEV uniquement) : partager les credentials nécessaires via le canal sécurisé en vigueur.
- [ ] **Dashlord** : pas de gestion individuelle (public).

### Réinitialiser la double authentification

Un membre qui a perdu son téléphone et ses codes de secours : vérifier son identité par un autre canal, puis Django Admin → _Users_ → sélectionner le compte → action « Réinitialiser la double authentification » (ou `python manage.py reset_2fa <username>`). Il enrôle une nouvelle application à sa connexion suivante. Voir [OpenID Connect provider](../infrastructure/oidc-provider.md#second-factor).

### 3. Documenter & accompagner

- [ ] Communiquer le lien vers cette documentation : [docs.incubateur-ademe.github.io/quefairedemesobjets](https://incubateur-ademe.github.io/quefairedemesobjets/README.html).
- [ ] Pour les DEV : guider l'installation locale ([`installation.md`](../development/installation.md)) et la lecture des bonnes pratiques ([`secure_development.md`](../development/secure_development.md)).
- [ ] Présenter les rituels d'équipe et les canaux de communication.
- [ ] Assigner un référent / parrain (pair programming pour les DEV, shadow pour les autres rôles).

### 4. Confirmer

- [ ] Le nouveau membre confirme avoir accès à l'ensemble des services prévus.
- [ ] Tracer l'onboarding dans le registre interne (date, membre, rôle, référent).

## Procédure d'offboarding

À réaliser par un **administrateur de la plateforme** **dans les 48 h** suivant le départ effectif.

> ⚠️ **Priorité** : révoquer en premier les accès aux ressources critiques (GitHub, Scaleway, bases de données, coffre de secrets).

### 1. Inventorier les accès du membre sortant

- [ ] Récupérer la matrice du rôle dans la section ci-dessus pour disposer de la liste exhaustive.
- [ ] Identifier d'éventuels accès supplémentaires ouverts hors profil par défaut.

### 2. Révoquer les comptes

Pour chaque ligne de la matrice où le rôle avait un accès :

- [ ] **GitHub** : retirer de l'organisation `incubateur-ademe`. Vérifier qu'aucune branche / PR ouverte ne dépend exclusivement du membre.
- [ ] **GitHub Environments** : retirer des reviewers / approbateurs `preprod`, `prod`.
- [ ] **Scaleway** : supprimer le compte IAM et révoquer les clés API actives.
- [ ] **Django Admin / Wagtail CMS / `/data/`** : désactiver l'utilisateur (`is_active = False`) — préférer la désactivation à la suppression pour conserver l'historique d'audit. Cela coupe aussi Airflow et Metabase : plus de connexion OIDC, plus de rafraîchissement de jeton (au plus 10 min pour un jeton déjà délivré).
- [ ] Retirer l'utilisateur des groupes `metabase` et `airflow-*`, et réinitialiser sa double authentification (action « Réinitialiser la double authentification » ou `python manage.py reset_2fa <username>`).
- [ ] **Airflow** : désactiver l'utilisateur FAB (créé à sa première connexion).
- [ ] **Metabase** : retirer l'utilisateur Django du groupe `metabase` (ou le désactiver : étape Django ci-dessus), effectif sous 5 minutes ; désactiver son compte Metabase.
- [ ] **Sentry** : retirer du projet.
- [ ] **PostHog** : retirer du workspace.
- [ ] **Matomo** : retirer.
- [ ] **Cockpit Scaleway** : retirer.
- [ ] **Mattermost** : retirer des canaux internes (le canal `lvao-tour-de-controle` doit être nettoyé même si la personne reste sur l'instance).
- [ ] **Notion** : retirer du workspace, transférer la propriété des pages partagées.
- [ ] **Tally** : retirer.
- [ ] **Coffre de secrets** : retirer le membre.

### 3. Faire tourner les secrets exposés

Pour tout secret auquel le membre avait accès :

- [ ] **Rotation immédiate** des secrets qu'il avait pu manipuler en clair (selon procédure de [`secrets.md`](../../reference/security/secrets.md)) :
  - mots de passe des bases (voir [rotation des mots de passe](../infrastructure/rotate_db_passwords.md)), `SECRET_KEY`, `SENTRY_DSN`, clés API Scaleway, tokens Mattermost / Notion / PostHog…
  - Mettre à jour les secrets des stacks dans Scaleway Secret Manager (voir [Provisioning](../../reference/infrastructure/provisioning.md#configuration)) et les GitHub Environments.
  - Redéployer la webapp et les containers Airflow.
- [ ] Vérifier l'absence d'activité suspecte post-départ via Sentry / logs Scaleway / journaux GitHub.

### 4. Transférer les responsabilités

- [ ] Réattribuer les PR ouvertes, issues assignées, pages Notion / Wagtail dont le membre était auteur.
- [ ] Mettre à jour les éventuelles mentions du membre dans la documentation ou les fichiers `CODEOWNERS`.
- [ ] Documenter dans le registre interne (date de départ, accès révoqués, secrets renouvelés, point bloquant éventuel).

### 5. Confirmer

- [ ] Tous les accès listés dans la matrice du rôle sont effectivement révoqués.
- [ ] Les secrets exposés ont été rotés.
- [ ] Le registre interne est à jour.
