# PostHog insights (OKR)

The `posthog_okr_insights_sync` DAG copies the OKR insights from PostHog into the data warehouse once a day. Data is stored **raw** (PostHog JSON responses), then the dbt models tagged `posthog`, run at the end of the same DAG, build **one table per insight** with the data per day.

> **See also**:
>
> - [Metabase queries](posthog-insights-metabase.md), [Airflow](airflow.md), [dbt](dbt.md).
> - Code: `data-platform/dags/posthog_insights/` (import), `data-platform/dbt/models/*/stats/posthog/` (dbt).

```mermaid
flowchart LR
    A[PostHog<br/>insights tagged okr] --> B[ensure_tables → discover_insights<br/>→ sync_insights / sync_hogql_tables]
    B --> C[(posthog_* raw tables)]
    C --> D[dbt_run_posthog → dbt_test_posthog]
    D --> E[(exposure_stats_posthog_*)]
    E --> F[Metabase]
```

## Which insights are copied

**Every saved insight tagged `okr`** in PostHog (_Product analytics > All insights_, case-insensitive). The tag is the only criterion: the `[OKR]` prefix in the name is not enough.

- **Add an OKR**: tag the insight `okr` in PostHog. It is picked up on the next run, no deployment needed.
- **Remove an OKR**: remove the tag. The insight stays in the catalog with `is_active = false`, and its history is kept.
- **Exceptions**: in [`posthog_insights.yml`](../../../data-platform/dags/posthog_insights/config/posthog_insights.yml):
  - `overrides.<short_id>`: disable an insight, change its start date or its intervals;
  - `extra_insights`: include an insight without the tag;
  - `hogql_tables`: copy a whole PostHog table.

The `short_id` is the identifier in the insight URL: `eu.posthog.com/project/23277/insights/<short_id>`.

How an insight is fetched depends on its type:

| Insight type                             | Fetch                                                                                                                                          | Granularity                |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| **Trends** (graphs, big numbers, tables) | Incremental from 2025-01-01. The last 7 days are fetched again on each run, because the current day is incomplete and GSC arrives ~3 days late | Day (see note below)       |
| **SQL (HogQL)**                          | Full re-run every day (snapshot), because the dates are written in the query itself                                                            | The one the SQL query uses |
| **PostHog table** (`hogql_tables`)       | `SELECT *` every day (snapshot). Today: `OKR_Scores` (RGAA, Fruggr, Cyber scores)                                                              | Rows of the table          |

For trends, the DAG fetches the **raw series**, whatever the insight displays in PostHog:

- the display is forced to a curve, because "big number" and "table" displays return an aggregate;
- formulas are dropped, unless `fetch_displayed: true` is set, in which case the formula result is also fetched as the `displayed` variant;
- period comparison is turned off.

```{note}
Unique visitors are stored **per day only**. The project runs without cookies: a visitor is counted as a new unique every day. So weekly or monthly uniques ≈ the sum of the daily ones (0.6 % gap measured in November 2026). Build week/month aggregates by summing the days.
```

## Where the stats land

### Tables per insight (to use in Metabase)

Built by dbt (`tag:posthog`) at the end of each run of the DAG, in the `public` schema:

| Table                                                      | PostHog insight                                       | Content                                            |
| ---------------------------------------------------------- | ----------------------------------------------------- | -------------------------------------------------- |
| `exposure_stats_posthog_visiteurs_orientes`                | `gpPFRvTu` Visiteurs orientés total                   | Day × `visiteurs_orientes`                         |
| `exposure_stats_posthog_visiteurs_orientes_par_outil`      | `rIYEA75B` Visiteurs orientés par outil               | Day × one column per tool                          |
| `exposure_stats_posthog_cout_par_visiteur_oriente`         | `ZfhAlHtj` Coût par visiteurs orientés                | Day × `visiteurs_orientes` (formula: see Metabase) |
| `exposure_stats_posthog_clics_google_par_mois`             | `PFIwHHTj` Nombre de clics par mois depuis Google     | Day × `clics_google_seo`                           |
| `exposure_stats_posthog_clics_google_total`                | `25YIhWdE` Nombre total de clics depuis Google        | Day × `clics_google_seo`                           |
| `exposure_stats_posthog_indice_retours_lieu_ferme`         | `A4ETBnPN` Indice retours support sur lieu fermé      | Day × actor views per month (`a_janvier` …)        |
| `exposure_stats_posthog_taux_comprehension`                | `7TaNEGXG` Taux de compréhension (HogQL)              | Latest result of the query                         |
| `exposure_stats_posthog_evolution_taux_comprehension`      | `NTUxXDwu` Évolution du taux de compréhension (HogQL) | Latest result of the query                         |
| `exposure_stats_posthog_score_rgaa` / `_fruggr` / `_cyber` | `YGdYnYBO` / `k6Pf0MZZ` / `LLHkxmGH` (HogQL)          | Latest result (achieved / remaining)               |
| `exposure_stats_posthog_okr_scores`                        | PostHog table `OKR_Scores`                            | Rows of the CSV import of the scores               |
| `exposure_stats_posthog_insight_serie_quotidienne`         | All the trends insights                               | Long format: insight × series × day                |

- **Trends tables**:
  - one row per `jour`, one column per series, named after the series in PostHog (`custom_name` → `site_que_faire`);
  - `est_complet = false` for the day of the fetch;
  - a series added in PostHog becomes a column on the next run, without changing the code.
- **HogQL / table tables**: the columns and types of the latest result of the query (ClickHouse types translated to Postgres).

**Adding an insight to the dbt models.** Once the insight is tagged, it is already in the long tables (`*_serie_quotidienne`, `marts_posthog_snapshot_ligne`). For its own table, add a file `models/exposure/stats/posthog/exposure_stats_posthog_<name>.sql` holding one line:

```sql
{{ posthog_trends_daily_table('<short_id>') }}   -- trends insight
{{ posthog_snapshot_table('<short_id>') }}       -- HogQL insight or PostHog table
```

Then describe it in the `schema.yml` of the folder.

dbt layers (all tagged `stats` and `posthog`):

| Layer        | Models                                                                                                                                                   |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| base         | `base_posthog_insight` (active insights), `base_posthog_insight_result_raw`, `base_posthog_insight_sync_state`                                           |
| intermediate | `int_posthog_insight_serie` (series names), `int_posthog_trends_point` (unfolded points), `int_posthog_snapshot_dernier`, `int_posthog_snapshot_colonne` |
| marts        | `marts_posthog_insight_serie_quotidienne` (latest fetch per day), `marts_posthog_snapshot_ligne`                                                         |
| exposure     | `exposure_stats_posthog_*` (one table per insight, built by the macros in `macros/posthog/`)                                                             |

### Raw tables (written by the DAG)

Three tables in the warehouse (`public` schema), declared as the dbt source `posthog` ([`source_posthog.yml`](../../../data-platform/dbt/models/source/source_posthog.yml)):

| Table                        | Content                                                                                                                                                      |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `posthog_insight`            | **Catalog**: one row per insight (`short_id`, `name`, `tags`, full `query` as JSON, `is_active`). Use it to label the series                                 |
| `posthog_insight_result_raw` | **Stats**: one row per PostHog response, in the `response` JSON column. **Append-only**: the same day is present several times, keep the latest `fetched_at` |
| `posthog_insight_sync_state` | Technical: last complete day per insight, used for the incremental fetch and for catching up after an outage                                                 |

Main columns of `posthog_insight_result_raw`:

- `source_type` (`insight` | `table`) and `source_key` (`short_id` or table name);
- `mode` (`trends_incremental` | `snapshot`), `interval`, `variant` (`raw` | `displayed`);
- `date_from` / `date_to`: window fetched (trends only);
- `response`: PostHog JSON response;
- `fetched_at`.

What `response` contains:

- **Trends**: `results[]`, one element per series (same order as the series of the insight), with `label`, `breakdown_value`, `days[]` and `data[]` aligned. Days are in the project timezone (Europe/Paris).
- **Snapshots**: `columns[]`, `types[]` and `results[][]` (rows).

For the raw series, `label` is the event name (`$set`). The readable name comes from the catalog (`query.source.series[i].custom_name`): this is what `int_posthog_insight_serie` does.

## Robustness

- **Missed runs**: if the DAG has not run for several days, the next run fetches everything since the last complete day. There is no need to replay the Airflow runs.
- **Insight changed in PostHog** (series, filters, formulas): its history is fetched again from 2025-01-01. A change of displayed period or display type does not trigger this.
- **Failures**: an insight that fails does not block the others, and is fetched again on the next run. dbt still runs (the other insights stay up to date), but the `syncs_ok` task fails and marks the run as failed.
- **Key**: the DAG uses `POSTHOG_PERSONAL_API_KEY` (rights `insight:read` and `query:read`). Locally, set it in the `.env` file at the repo root, then run `docker compose --profile airflow up -d`.
