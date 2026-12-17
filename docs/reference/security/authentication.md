# Authentification & autorisations

Mécanismes d'authentification et de gestion des autorisations sur les différentes surfaces de la plateforme.

> **Voir aussi** : [Architecture applicative](../architecture/README.md), [Sécurité réseau](network.md), [Gestion des secrets](secrets.md), [Revues régulières](reviews.md).

| Surface                            | Mécanisme                      | Détail                                                                                                                                                      |
| ---------------------------------- | ------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Site public**                    | Aucune                         | Accès anonyme à la carte, à l'assistant et à l'API REST `/api/`.                                                                                            |
| **API REST Django-Ninja**          | Aucune                         | Endpoints publics en lecture (`/api/qfdmo/*`, `/api/stats`).                                                                                                |
| **Django Admin** (`/admin/`)       | `django.contrib.auth` + TOTP   | Connexion unique `/auth/login/` (`LOGIN_URL = "identity:login"`), puis second facteur obligatoire (voir ci-dessous). Helper `core.utils.has_explicit_perm` pour bypasser le « superadmin a toutes les perms ».                    |
| **Wagtail Admin** (`/cms/`)        | `django.contrib.auth` + TOTP   | Même connexion (`WAGTAILADMIN_LOGIN_URL`, `/cms/login/` redirige vers `/auth/login/`). Permission custom `wagtailadmin.can_see_beta_search` (`create_assistant_permissions`), contrôlée par `BetaMiddleware`. |
| **Back-office données** (`/data/`) | `LoginRequiredMixin` + TOTP    | Workflow de validation des suggestions, vues Turbo-Stream. Même connexion, même second facteur ; le configurateur avancé (`/iframe/configurateur`) aussi.                                                                 |
| **Fournisseur OIDC** (`/oidc/`)    | `django-oauth-toolkit`         | La webapp est le fournisseur d'identité d'Airflow et de Metabase : authorization code + PKCE S256, id_token RS256, claim `groups`. Un code n'est délivré qu'à un compte actif ayant passé le second facteur dans la session. |
| **Airflow** (`/`)                  | FAB (`AUTH_DB` ou OIDC via la webapp) | Mot de passe par défaut, admin créé au bootstrap (`_AIRFLOW_WWW_USER_USERNAME/_PASSWORD/_EMAIL`, rôle `Admin`). OpenID Connect (`AUTH_OAUTH`, fournisseur : la webapp Django, avec sa 2FA) quand `AIRFLOW_OIDC_CLIENT_ID/_SECRET/_DISCOVERY_URL` sont définies : rôles synchronisés à chaque connexion depuis les groupes Django `airflow-admin` / `airflow-op` / `airflow-viewer`, connexion refusée sans l'un de ces groupes. Cf. [Airflow](../data-platform/airflow.md#ui-login-through-the-webapp-openid-connect). JWT pour la communication inter-composants. |
| **Metabase**                       | OIDC (webapp) via oauth2-proxy | Accès réservé au groupe `metabase`.                                                                                                                                                                                        |
| **Scaleway**                       | CLI + IAM                      | Provisioning OpenTofu/Terragrunt. Administration via le projet `longuevieauxobjets`.                                                                        |

## Connexion et second facteur

Application `identity` (`webapp/identity/`), sur [django-otp](https://django-otp-official.readthedocs.io/) et [django-oauth-toolkit](https://django-oauth-toolkit.readthedocs.io/).

- **Une seule page de connexion**, `/auth/login/`, pour Django Admin, Wagtail, `/data/` et le fournisseur OIDC. Les pages de connexion de Django Admin et de Wagtail y redirigent.
- **Second facteur obligatoire** à chaque connexion (`OTP_REQUIRED`, vrai par défaut) : code TOTP d'une application d'authentification, ou un des 10 codes de secours à usage unique. Au premier passage sans appareil, enrôlement forcé (QR code) sur `/auth/2fa/setup/`.
- `identity.middleware.TwoFactorMiddleware` exige le second facteur de tout utilisateur connecté sur `/admin/`, `/cms/`, `/data/`, `/iframe/configurateur` et `/oidc/authorize/` (`OTP_PROTECTED_PATH_PREFIXES`). Le site public ne le demande pas.
- Les appareils sont ceux de `wagtail-2fa` (même modèle django-otp) : un utilisateur vérifié en ajoute ou en retire depuis le menu de son compte Wagtail.
- **Réinitialisation** (téléphone et codes perdus) : Django Admin → _Users_ → action « Réinitialiser la double authentification », ou `python manage.py reset_2fa <username>`. L'utilisateur enrôle une nouvelle application à sa connexion suivante.
- `OTP_REQUIRED=False` coupe le second facteur partout, y compris avant le fournisseur OIDC : réservé au développement local (valeur par défaut de `docker-compose.yml`), aux tests e2e et au secours.
- Tests : `settings.test` met `OTP_REQUIRED = False` ; les tests du second facteur l'activent avec la fixture `settings` et marquent la session vérifiée (`integration_tests/identity/conftest.py`).

Fournisseur OIDC (issuer `${BASE_URL}/oidc`, clients, clé de signature, rotation) : voir [OpenID Connect provider](../../how-to/infrastructure/oidc-provider.md). nginx (`servers.conf.erb`) ne met jamais en cache `/auth/` ni `/oidc/`, et ces réponses portent `Cache-Control: no-store`.

## Procédure de revue des comptes Django Admin et Airflow

Réalisée chaque semestre (cf. [`reviews.md`](reviews.md) §Calendrier des revues) sur l'environnement **prod** (et **preprod** si des comptes y sont maintenus hors déploiement automatisé).

Les comptes Django Admin, Wagtail CMS, back-office `/data/`, Airflow et Metabase (via OIDC) partagent le même modèle `User` de `django.contrib.auth` : une revue couvre ces surfaces. Vérifier aussi les membres des groupes `metabase`, `airflow-admin`, `airflow-op` et `airflow-viewer`.

1. **Inventaire** : lister les utilisateurs

- via Django Admin → _Authentication and Authorization_ → _Users_ (`/admin/auth/user/`)
- via Airflow → _Sécurité_ → _Utilisateurs_ (les comptes OIDC s'appellent `django_<id de l'utilisateur Django>` : les identifier par leur e-mail ; leurs droits viennent des groupes Django `airflow-*`, à revoir côté Django Admin)

2. **Recoupement équipe** : comparer la liste avec les membres actifs de l'équipe et la [matrice d'accès](../../how-to/team/onboarding-offboarding.md) (rôles DEV → superuser, PO → droits limités, etc.).
3. **Comptes obsolètes** : désactiver (`is_active = False`) tout compte dont le titulaire a quitté l'équipe — ne pas supprimer pour conserver l'historique d'audit (cf. [offboarding](../../how-to/team/onboarding-offboarding.md)).
4. **Privilèges** : vérifier que `is_superuser` est réservé aux DEV ; retirer les droits superflus (groupes, permissions explicites) des comptes non superuser.
5. **Comptes techniques** : S'assurer que tous les comptes sont reliés à un utilisateur réel (pas de compte technique ou de test).
6. Consigner la revue dans [`reviews.md`](reviews.md) §Comptes Django Admin.
