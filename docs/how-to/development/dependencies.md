# Gestion de package

## Dépendances Python

On utilise **uv** avec un **workspace unique** à la racine du repo (un seul `uv.lock`).

Dépendances de production : chaque membre (`webapp/`, `data-platform/`) déclare les siennes dans son propre `pyproject.toml`. Le projet racine dépend du membre webapp : `uv sync` seul installe donc la webapp, sans data-platform.

Dépendances de développement : toutes centralisées dans le `pyproject.toml` racine, réparties en groupes sémantiques :

| Groupe       | Contenu                                                    | Usage                   |
| ------------ | ---------------------------------------------------------- | ----------------------- |
| `lint`       | black, ruff                                                | CI linter, pre-commit   |
| `test`       | pytest*, factory-boy                                       | CI tests                |
| `dev`        | lint + test + djade + pre-commit + detect-secrets          | CI + dev de base        |
| `webapp-dev` | django-browser-reload, debug-toolbar, silk, ptpython, etc. | Développement webapp    |
| `notebook`   | dedupe, ipython                                            | Notebooks data-platform |

Pour installer en local (depuis la racine du repo) :

```sh
uv sync --all-packages --all-groups   # tout installer (webapp + data-platform + groupes)
uv sync --group dev                   # webapp + groupe dev
uv sync --all-packages --group dev    # webapp + data-platform + groupe dev (tests CI)
```

Pour ajouter une dépendance :

```sh
uv add --package webapp-quefairedemesobjetsetdechets <package>
uv add --package data-platform <package>
```

Pour ajouter une dépendance de développement (au workspace root) :

```sh
uv add --group lint <package>
uv add --group dev <package>
```

Cooldown : `exclude-newer = "7 days"` dans le `pyproject.toml` racine empêche uv de choisir une version publiée depuis moins de 7 jours, afin de se prémunir des supply chain attacks. La CI installe avec `uv sync --locked` : un `uv.lock` généré en contournant ce réglage la fait échouer. Pour un correctif de sécurité urgent, ajouter une exception ciblée dans `[tool.uv]` :

```toml
exclude-newer-package = { <package> = false }
```

### Image de production (webapp)

L'image de la webapp est construite depuis la racine du monorepo par [`webapp/Dockerfile`](../../../webapp/Dockerfile) : `uv sync --project webapp --frozen --no-dev` pour Python, `npm ci -w webapp -w webapp/revue-front` puis le build des deux workspaces pour le frontend. Seuls les fichiers dont elle a besoin y sont copiés.

## Dépendances Javascript

On utilise **npm en mode workspace** : le `package.json` racine déclare `webapp/` comme workspace, avec un seul `package-lock.json` à la racine du repo.

Installer les dépendances (depuis la racine du repo) :

```sh
npm ci
```

Pour ajouter une dépendance (depuis la racine du repo) :

```sh
npm install <package> --workspace webapp
```

option `--dev` pour les dépendances de développement

Cooldown : `min-release-age=7` dans le `.npmrc` empêche npm de choisir une version publiée depuis moins de 7 jours (npm 11.10 minimum, ignoré par npm 10). `npm ci` ne vérifie pas l'âge des versions déjà présentes dans le `package-lock.json`.
