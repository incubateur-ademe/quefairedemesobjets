# Django

## Applications

- `core` : main access point, handle shared code
- `qfdmo` : handle map and acteur
- `qfdmd` : handle advise about circular economy
- `search` : search engine
- `data` : object used by the backoffice to handle data
- `infotri` : info tri widget
- `stats` : stats api
- `identity` : OpenID Connect provider of Airflow and Metabase (login and second factor are Wagtail's, with wagtail-2fa)
- `dsfr-hacks` : tooling to help about using DSFR

### Django Tips

- Use class-based views when appropriate
- Prefer `LoginRequiredMixin` for protected views
- use Mixin classes to handle shared behaviour
- Use `prefetch_related` and `select_related` to optimize queries

## Tâches asynchrones (django-tasks)

Certaines actions du back-office Django Admin — notamment l'application en masse de suggestions sur les `SuggestionGroupe` — peuvent traiter des milliers d'enregistrements. Pour éviter les timeouts HTTP, ces actions passent par **[django-tasks](https://github.com/RealOrangeOne/django-tasks)** avec un backend PostgreSQL (`django_tasks.backends.database.DatabaseBackend`).

### Architecture

| Composant                           | Rôle                                                                                           |
| ----------------------------------- | ---------------------------------------------------------------------------------------------- |
| **Tâches** (`webapp/data/tasks.py`) | Fonctions décorées avec `@task()` ; exécutées hors requête HTTP.                               |
| **File d'attente**                  | Tables Django créées par `django_tasks.backends.database` dans la DB webapp (`DATABASE_URL`).  |
| **Worker**                          | Processus dédié `python manage.py db_worker` qui consomme la file.                             |
| **Processus web**                   | Gunicorn / `runserver` — enqueue les tâches ou les exécute de façon synchrone selon le volume. |

### Seuil synchrone / asynchrone

Les actions admin `[SOURCE] Appliquer les suggestions au parent` et `[SOURCE] Appliquer les suggestions à la correction de l'acteur` (`webapp/data/admin.py`) choisissent le mode d'exécution selon le nombre de `SuggestionGroupe` sélectionnés :

| Sélection   | Comportement                                                                                                                                         |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| **< 1 000** | Exécution **synchrone** via `task.call(ids)` dans le processus web. L'utilisateur voit le résultat immédiatement.                                    |
| **≥ 1 000** | Exécution **asynchrone** via `task.enqueue(ids)`. L'utilisateur est informé que le traitement est lancé en arrière-plan ; le worker prend le relais. |

Le seuil est défini par la constante `SUGGESTION_TASK_ASYNC_THRESHOLD` dans `webapp/data/admin.py`.

L'écran de revue des cohortes a son propre seuil (`SUGGESTION_TASK_ASYNC_THRESHOLD` dans `webapp/data/revue/masse.py`, 100 éléments). Il s'applique à toutes les actions de masse : validation, refus, remise à valider, reports et restauration. Les éléments sont comptés dans l'unité de la vue (groupes ou lignes). Au-delà du seuil, l'action passe par django-tasks (`decide_task` ou `report_task`) et se suit dans le panneau « Tâches ».

### Développement local

Depuis `webapp/` :

```sh
make runserver
```

La cible `runserver` du Makefile lance **`db_worker` en arrière-plan** puis `runserver`. Sans worker, les actions asynchrones (≥ 1 000 entrées) resteraient en file d'attente.

Pour lancer le worker seul (par exemple après un `runserver` démarré autrement) :

```sh
uv run python manage.py db_worker
```

Les tests utilisent le backend `ImmediateBackend` (`webapp/settings/test.py`) : les tâches s'exécutent inline, sans worker.

### Production (Scaleway)

La stack `webapp_container` déploie la même image dans deux containers : **`lvao-{env}-webapp`** (gunicorn) et **`lvao-{env}-worker`**, lancé avec `CONTAINER_ROLE=worker`, pour lequel `webapp/bin/entrypoint.sh` exécute `python manage.py db_worker`. Les deux partagent la même `DATABASE_URL` : le web enqueue, le worker consomme.

Voir aussi [`infrastructure/provisioning.md`](../infrastructure/provisioning.md) pour le détail du déploiement.

### Ajouter une nouvelle tâche

1. Déclarer la fonction dans le module `tasks.py` de l'app concernée avec `@task()`.
2. Passer des **identifiants sérialisables** (listes d'IDs, pas de queryset) : la tâche peut s'exécuter dans un autre processus et doit re-fetcher les objets.
3. Depuis une vue ou une action admin, appeler `.call(...)` pour une exécution synchrone ou `.enqueue(...)` pour la mettre en file.
4. Tester avec `ImmediateBackend` ; vérifier localement avec `db_worker` si la tâche est destinée à être enqueueée.

## Recherche (autocomplete)

La recherche objet présent dans le header et sur la page d'accueil s'appuie sur
la recherche Fuzzy (par trigrammes) de django-modelsearch, embarquée avec Wagtail.
Chaque résultat porte deux valeurs :

- **Raw** : similarité brute, sans bonus. Décide _si_ le résultat s'affiche.
- **Score** : similarité pondérée (normalisation par longueur du titre, bonus
  de préfixe). Décide _à quelle position_ le résultat apparait dans l'autocomplete.

Les règles appliquées dans `webapp/search/ranking.py` :

- affichage si `raw ≥ SEARCH_RAW_SIMILARITY_SUFFICIENT`, ou si
  `SEARCH_RAW_SIMILARITY_MINIMUM ≤ raw` et `score ≥ SEARCH_SCORE_MINIMUM` ;
- tri par raw décroissant, puis par score décroissant.

Ces trois seuils sont des variables d'environnement, à définir dans la stack
Terragrunt `webapp_container`. Aucune réindexation n'est nécessaire après leur mise à jour :

| Variable                           | Défaut |
| ---------------------------------- | ------ |
| `SEARCH_RAW_SIMILARITY_MINIMUM`    | 0.5    |
| `SEARCH_RAW_SIMILARITY_SUFFICIENT` | 0.75   |
| `SEARCH_SCORE_MINIMUM`             | 1.2    |

Les utilisateurs disposant de la permission `can_see_beta_search` voient le
détail du score et les seuils sous chaque résultat.
