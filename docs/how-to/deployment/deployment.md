# DevOps, déploiement, opérations

## Continuous Integration / Continuous Delivery

La documentation du process de CI/CD est disponible dans la section [Référence/Infrastructure/CI-CD](../../reference/infrastructure/ci-cd.md)

## Lancer une commande sur un environnement

Il n'y a pas de shell dans les containers de la webapp. Une commande ponctuelle (commande de gestion Django, shell) se lance depuis la machine avec `scripts/infrastructure/webapp_run.sh` : il exécute la commande dans l'image webapp de la stack, avec les mêmes variables d'environnement que les containers (bases de données, secrets), via `docker run --rm`.

Prérequis : Docker, et les identifiants Scaleway et Terragrunt décrits dans [Provisioning](../../reference/infrastructure/provisioning.md#configuration).

```sh
cd infrastructure/environments/<env>/webapp_container   # preprod ou prod
../../../../scripts/infrastructure/webapp_run.sh python manage.py shell
```

Sans `IMAGE_TAG`, l'image est celle qui tourne. `IMAGE_TAG=<tag>` en choisit une autre, comme pour Terragrunt.

L'intégralité des commandes possibles n'est pas documentée ici, elle l'est dans la [documentation officielle de Django](https://docs.djangoproject.com/en/dev/ref/django-admin/#django-admin-and-manage-py)

En local, sur une copie de la base, les mêmes commandes passent par les cibles de `webapp/Makefile` (`make -C webapp shell`, …).

## Déploiement manuel

Le workflow **🟣 Deploy webapp to Scaleway** (`workflow_dispatch`, environnement `preprod` ou `prod`) construit l'image du commit choisi, lance `bin/post_deploy` puis déploie la webapp et son worker. Voir [CI/CD](../../reference/infrastructure/ci-cd.md#webapp-on-scaleway).

## Rollback: Revenir à une version précédente de l'application déployée

Dans le cas d'une catastrophe en production, il est parfois nécessaire de revenir à la version précédente.
Suivez les étapes ci-dessous pour revenir à la version précédente

### Rollback des interfaces

#### Prérequis

- Prévenir l'équipe du problème de prod et du rollback à venir sur Mattermost
- Voir avec l'administrateur des données (Christian) si des modifications récentes sont à sauvegarder avant la restauration de la base de données
- Tester la procédure de rollback ci-dessous en preprod avant de l'appliquer en production

#### Rollback du code

- Vérifier le tag de version précédente sur la [page des releases github](https://github.com/incubateur-ademe/quefairedemesobjets/releases)
- Lancer le workflow **🟣 Deploy webapp to Scaleway** sur `prod`, en choisissant ce tag dans « Use workflow from »

`bin/post_deploy` ne défait pas les migrations : une migration à annuler se défait à part, avec `python manage.py migrate <app> <migration>` lancé par `webapp_run.sh`.

#### Base de données

Restaurer la base de données avec la sauvegarde souhaitée (généralement, la sauvegarde juste avant l'incident) : voir le scénario 1 du [PRA](../../reference/security/pra.md#scénario-1--corruption--perte-de-la-db-webapp-prod).

#### Vérifier que la restauration est effective

Accéder à la carte et jouer avec : [La carte](https://quefairedemesdechets.ademe.fr/carte)
Accéder au formulaire et joue avec : [Le formulaire](https://quefairedemesdechets.ademe.fr/formulaire)
Accéder à l'administration Django et vérifier les données qui ont été restaurée : [Admin](https://quefairedemesdechets.ademe.fr/admin)
