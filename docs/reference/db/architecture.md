# «La Carte» database architecture

## Data model

Each reuse and recycling actor exposes service propositions associated with an action and a list of object categories.

### Administration objects in the database

Some database objects are administration objects that are not meant to be updated regularly. Below are the populations of these objects as of 18 September 2023.

**Direction** (`qfdmo_actiondirection`):

Look for an objects or Try to get rid of an object

**Action** (`qfdmo_action`):

What action do you want to perform, for example: réparer un objet, acheter de seconde main…

**Groupe d'Action** (`qfdmo_groupeaction`):

Way of grouping actions when the direction is not specified.

**Catégorie / Sous-catégorie / Objet** (`qfdmo_categorieobjet`, `qfdmo_souscategorieobjet`)

Classification of objects.

**Type de service** (`qfdmo_acteurservice`)

Type of services provided by the actor, for example: Achat/revente entre particuliers, Location par un professionnel, Pièces détachées…

**Type d'acteur** (`qfdmo_acteurtype`)

For example: commerce, association, acteur digital…

**Source** (`qfdmo_source`)

Partners who contributed to the collection of this actor.

## Simplified database schema

```mermaid
---
title: Simplified schema of actors
---

classDiagram
    class ActeurService {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class ActeurType {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class Source {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class LabelQualite {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class _Acteur {
        - uuid: str
        - identifiant_unique: str
        - nom: str
        …
    }

    class _PropositionService {
        - action: Action
        - acteur: Acteur
    }

    class Action {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class Direction {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class GroupeAction {
        - id: int
        - code: str
        …
    }

    class CategorieObjet {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class SousCategorieObjet {
        - id: int
        - code: str
        - libelle: str
        …
    }

    class Objet {
        - id: int
        - code: str
        - libelle: str
        …
    }

    Direction --> Action
    _Acteur --> _PropositionService
    _Acteur <--> ActeurService
    ActeurType --> _Acteur
    Source --> _Acteur
    Source <--> _Acteur
    LabelQualite <--> _Acteur
    _PropositionService <-- Action
    _PropositionService <--> SousCategorieObjet
    CategorieObjet --> SousCategorieObjet
    SousCategorieObjet --> Objet
    GroupeAction --> Action
```

## Architecture of Actors and their service propositions

Actors are stored in four models (`webapp/qfdmo/models/acteur.py`). Each model has its own related objects (service propositions, labels, services, sources, perimeters at home).

| Model             | Table                   | Written by                           | Content                                                                |
| ----------------- | ----------------------- | ------------------------------------ | ---------------------------------------------------------------------- |
| `Acteur`          | `qfdmo_acteur`          | source imports (Airflow DAGs)        | actors as shared by our partners                                       |
| `RevisionActeur`  | `qfdmo_revisionacteur`  | the team (Django admin, suggestions) | corrections and clusters (parents)                                     |
| `VueActeur`       | `qfdmo_vueacteur`       | `compute_acteurs` (dbt)              | all actors after correction, children and parents included, all status |
| `DisplayedActeur` | `qfdmo_displayedacteur` | `compute_acteurs` (dbt)              | actors displayed on our products, actif only                           |

`VueActeur` and `DisplayedActeur` are computed from `Acteur` and `RevisionActeur`, and must not be edited directly.

### `Acteur`: imported actors

`Acteur` represents the actors as they were shared by our partners, with some normalization. Each `Acteur` belongs to a `Source`. These objects are overwritten by the next import of the source, so they are never corrected by the team.

### `RevisionActeur`: corrections and clustering

`RevisionActeur` stores the team corrections. A `RevisionActeur` shares the `identifiant_unique` of the `Acteur` it corrects. When it is created, the related objects of the `Acteur` are copied to it. The correction logic is a coalesce:

- field by field, if the correction is not null and not empty, the correction is used, otherwise the value of the `Acteur` is used
- `__empty__` keyword is used to erase string fields during the compute of DisplayedActeur and VueActeur
- for related objects (service propositions, services, labels…), the objects of the correction replace those of the `Acteur`

`RevisionActeur` also supports clustering, used when the same actor is shared by several sources (see [clustering and deduplication](../data-platform/clustering-deduplication.md)):

- a **parent** is a `RevisionActeur` without `Acteur` nor `source` (proxy model `RevisionActeurParent`), created to represent the cluster
- a **child** is a `RevisionActeur` whose `parent` field points to the parent (`parent_reason` explains why)
- the related objects are always stored on the children, never on the parent. They are collected from all the children on the parent when `DisplayedActeur` is computed. In `VueActeur`, only sources and perimeters at home are collected on the parent, the other related objects stay on each child
- for the actor fields, the values of the parent are used

### `VueActeur`: exhaustive view of the actors

`VueActeur` is the exhaustive view of all our actors after correction: actors without revision, corrected actors, parents and children. It is the working base of the data warehouse (dbt models, enrichments, stats), and it helps actor administrators understand the state of an actor in the Django admin.

It adds computed, read-only fields:

- `revision_existe`: a `RevisionActeur` exists for this actor
- `est_parent`, `liste_enfants`, `nombre_enfants`: clustering information
- `est_dans_carte`: the actor is in `DisplayedActeur`
- `est_dans_opendata`: the actor is in the [open data](../opendata/README.md) dataset

`VueActeur.objects.get_visible_acteurs()` returns the actors that are either on the map or in the open data dataset.

### `DisplayedActeur`: displayed actors

`DisplayedActeur` contains the actors displayed on our products (map, form, assistant, API). Only active actors are kept, and children of a cluster are not available: their information has been compiled on their parent. `DisplayedActeur` is identified by its `uuid`, used in public URLs.

### Computation

The `compute_acteurs` DAG computes `VueActeur` and `DisplayedActeur` with dbt (`marts_exhaustive_*` and `marts_carte_*` models), then imports them into the webapp database (see [dbt](../data-platform/dbt.md)).

```mermaid
---
title: Computation of VueActeur and DisplayedActeur
---

flowchart TB
    subgraph imported["Acteur (Imported)"]
        A["Acteur"]
        A_rel["PropositionService<br/>LabelQuality, ActeurService<br/>PerimetreADomicile"]
        A --- A_rel
    end

    subgraph corrected["RevisionActeur (Corrected)"]
        RA["RevisionActeur<br/>(orphans, children, parents)"]
        RA_rel["RevisionPropositionService<br/>LabelQuality, ActeurService<br/>RevisionPerimetreADomicile"]
        RA --- RA_rel
        RA -- "parent_id" --> RA
    end

    subgraph merged["Merged actors (int_acteur, int_*)"]
        INT["Actor fields:<br/>FULL JOIN on identifiant_unique<br/>revision value if not null and not empty,<br/>otherwise acteur value<br/>parent_id comes from the revision"]
        INT_rel["Related objects:<br/>if a revision exists, only the revision objects<br/>otherwise the acteur objects<br/>(no merge between both)"]
    end

    subgraph exhaustive["VueActeur"]
        direction LR
        VA["Vue…<br/>Acteur<br/><br/><i>+ extra fields</i>"]
        VA_rel["Vue…<br/>PropositionService,<br/>LabelQuality,<br/>ActeurService,<br/> PerimetreADomicile<br/><br/><i>children ones collected on the parent</i>"]
    end

    subgraph displayed["DisplayedActeur"]
        direction LR
        F["Displayed…<br/>Acteur"]
        DA_rel["Displayed…<br/>PropositionService,<br/>LabelQuality,<br/>ActeurService,<br/> PerimetreADomicile<br/><br/><i>children ones collected on the parent</i>"]
    end

    A --> INT
    RA --> INT
    A_rel --> INT_rel
    RA_rel --> INT_rel

    INT -- "all actors, any statut<br/>orphans, children and parents" --> VA
    INT_rel -- all related objects --> VA_rel
    INT -- filtered by:<br/> PROFESSIONNEL only<br/>A DOMICILE only<br/>only ACTIF<br/> children --> F
    INT_rel -- filtered related --> DA_rel
```
