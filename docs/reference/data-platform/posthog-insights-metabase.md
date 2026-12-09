# PostHog insights: Metabase queries

SQL queries (Metabase _native query_, warehouse database) to rebuild the OKR insights from the tables produced by dbt.

> **See also**: [PostHog insights](posthog-insights.md) for the import and the tables.

## Before you start

- **One table per insight**: `exposure_stats_posthog_<name>`, one row per day (`jour`) and one column per series. The column is named after the series in PostHog (`custom_name` → `site_que_faire`). All series are also available in long format in `exposure_stats_posthog_insight_serie_quotidienne`.
- **Unique visitors** are stored per day. The project runs without cookies, so a visitor counts as a new unique every day: **summing the days is correct** to get a week or a month (0.6 % gap with PostHog).
- **Incomplete data**:
  - `est_complet = false` marks the day of the fetch;
  - the current month is partial;
  - Google Search Console data arrives ~3 days late, so the last days are 0 until the data comes in.
- **Optional filters**: the `[[ … {{date_debut}} ]]` blocks are Metabase variables. Declare `date_debut` / `date_fin` as type _Date_, and `short_id` as type _Text_. Without a value, the block is ignored.
- **Formulas**: PostHog formulas are not stored as results. They are recomputed in SQL, and the constants they contain are read from the catalog (`posthog_insight.query`), so a change in PostHog is picked up on the next run.

## Monthly series of any insight

Generic query: one curve per series, for the insight passed in `{{short_id}}` (e.g. `gpPFRvTu`).

```sql
SELECT
    date_trunc('month', jour)::date AS mois,
    serie_nom,
    SUM(valeur) AS valeur,
    BOOL_AND(est_complet) AND MIN(jour) < date_trunc('month', CURRENT_DATE)::date AS mois_complet
FROM exposure_stats_posthog_insight_serie_quotidienne
WHERE variante = 'raw'
    [[AND short_id = {{short_id}}]]
    [[AND jour >= {{date_debut}}]]
    [[AND jour <= {{date_fin}}]]
GROUP BY 1, 2
ORDER BY 1, 2
```

Visualization: _Line_ or _Bar_, X axis `mois`, series `serie_nom`.

## Oriented visitors per month (`gpPFRvTu`)

```sql
SELECT
    date_trunc('month', jour)::date AS mois,
    SUM(visiteurs_orientes) AS visiteurs_orientes,
    date_trunc('month', jour) < date_trunc('month', CURRENT_DATE) AS mois_complet
FROM exposure_stats_posthog_visiteurs_orientes
WHERE jour >= {{date_debut}}
GROUP BY 1, 3
ORDER BY 1
```

Variants:

- weekly: replace `'month'` with `'week'` (weeks start on Monday);
- "Big number" of the last 180 days, like the PostHog insight:
  ```sql
  SELECT SUM(visiteurs_orientes) AS visiteurs_orientes_180j
  FROM exposure_stats_posthog_visiteurs_orientes
  WHERE jour > CURRENT_DATE - 180 AND est_complet
  ```

## Oriented visitors per tool per month (`rIYEA75B`)

```sql
SELECT
    date_trunc('month', jour)::date AS mois,
    SUM(site_que_faire) AS "Site Que faire",
    SUM(assistant_tri_reparation_reemploi) AS "Assistant tri réparation réemploi",
    SUM(carte) AS "Carte",
    SUM(infotri) AS "Infotri"
FROM exposure_stats_posthog_visiteurs_orientes_par_outil
WHERE jour >= '2026-05-01' [[AND jour >= {{date_debut}}]]
GROUP BY 1
ORDER BY 1
```

Visualization: _Bar_, stacked or side by side.

## Cost per oriented visitor (`ZfhAlHtj`)

PostHog formula: `79167/A` (monthly cost / oriented visitors of the month). The cost is read from the formula.

```sql
WITH cout AS (
    SELECT (regexp_match(f ->> 'formula', '^\s*([0-9.]+)\s*/\s*A\s*$'))[1]::numeric AS cout_mensuel
    FROM posthog_insight,
        jsonb_array_elements(query -> 'source' -> 'trendsFilter' -> 'formulaNodes') AS f
    WHERE short_id = 'ZfhAlHtj'
    LIMIT 1
)

SELECT
    date_trunc('month', v.jour)::date AS mois,
    SUM(v.visiteurs_orientes) AS visiteurs_orientes,
    ROUND(MAX(cout.cout_mensuel) / NULLIF(SUM(v.visiteurs_orientes), 0), 2) AS cout_par_visiteur_oriente
FROM exposure_stats_posthog_cout_par_visiteur_oriente AS v
CROSS JOIN cout
WHERE v.jour >= '2026-01-01'
GROUP BY 1
ORDER BY 1
```

The current month is partial: its cost per visitor is overestimated until the end of the month.

## Google clicks (`PFIwHHTj`, `25YIhWdE`)

Per month:

```sql
SELECT
    date_trunc('month', jour)::date AS mois,
    SUM(clics_google_seo) AS clics_google
FROM exposure_stats_posthog_clics_google_par_mois
WHERE jour >= '2026-01-01'
GROUP BY 1
ORDER BY 1
```

Total since January 1st ("Big number"):

```sql
SELECT SUM(clics_google_seo) AS clics_google_depuis_janvier
FROM exposure_stats_posthog_clics_google_total
WHERE jour >= date_trunc('year', CURRENT_DATE)
```

## Support reports index on closed places (`A4ETBnPN`)

PostHog formulas: `<reports of the month> / <actor views of the month> × 10 000`, with a target of 4.

- Series `A` … `L` = actor views (`acteur_viewed`) filtered on January … December 2026.
- The number of reports for each month is entered in the formula (`40/A*10000`).
- The query reads these constants from the catalog.

```sql
WITH formule AS (
    SELECT
        m[2] AS lettre,
        ascii(m[2]) - ascii('A') + 1 AS serie_index,
        m[1]::numeric AS signalements
    FROM posthog_insight,
        jsonb_array_elements(query -> 'source' -> 'trendsFilter' -> 'formulaNodes') AS f,
        regexp_match(f ->> 'formula', '^\s*([0-9.]+)\s*/\s*([A-Z])\s*\*\s*10000\s*$') AS m
    WHERE short_id = 'A4ETBnPN'
),

vues AS (
    SELECT
        serie_index,
        serie_nom,
        date_trunc('month', jour)::date AS mois,
        SUM(valeur) AS vues_acteurs
    FROM exposure_stats_posthog_insight_serie_quotidienne
    WHERE short_id = 'A4ETBnPN' AND variante = 'raw'
    GROUP BY 1, 2, 3
    HAVING SUM(valeur) > 0
)

SELECT
    vues.mois,
    vues.vues_acteurs,
    formule.signalements,
    ROUND(formule.signalements / vues.vues_acteurs * 10000, 2) AS indice,
    4 AS objectif
FROM vues
INNER JOIN formule ON vues.serie_index = formule.serie_index
ORDER BY vues.mois
```

Visualization: _Line_ (`indice`) with a goal line at 4 (or the `objectif` column as a 2nd series).

```{note}
The `acteur_viewed` event only has data since 2026-04-27: January to March have no index, and April (4 days of views) is overestimated.
```

## Comprehension rate (`7TaNEGXG`, `NTUxXDwu`)

These insights are SQL queries (HogQL) copied as they are on each run. The tables hold the latest result.

New vs old sheets, per month:

```sql
SELECT
    to_date(mois, 'YYYY-MM') AS mois,
    ROUND(pct_oui_nouvelles::numeric, 1) AS "Nouvelles fiches (%)",
    ROUND(pct_oui_anciennes::numeric, 1) AS "Anciennes fiches (%)",
    total_nouvelles,
    total_anciennes
FROM exposure_stats_posthog_taux_comprehension
ORDER BY 1
```

Breakdown Yes / Partly / No:

```sql
SELECT
    month AS mois,
    pct_oui AS "Oui (%)",
    pct_en_partie AS "En partie (%)",
    pct_non AS "Non (%)",
    total_reponses
FROM exposure_stats_posthog_evolution_taux_comprehension
ORDER BY 1
```

Visualization: _Line_ for the first one, _Stacked bar 100 %_ for the second one.

## OKR scores: RGAA, Fruggr, Cyber (`OKR_Scores`)

The 3 "Score" insights (`k6Pf0MZZ`, `YGdYnYBO`, `LLHkxmGH`) only show the latest value against a target. Their raw data is the PostHog table `OKR_Scores` (CSV import), copied into `exposure_stats_posthog_okr_scores`.

Latest known value of each score and progress toward the target:

```sql
WITH score AS (
    SELECT 'RGAA' AS score, 100 AS objectif, score_rgaa AS valeur, libelle_mois, file_row_number
    FROM exposure_stats_posthog_okr_scores
    UNION ALL
    SELECT 'Fruggr', 80, score_fruggr, libelle_mois, file_row_number
    FROM exposure_stats_posthog_okr_scores
    UNION ALL
    SELECT 'Cyber (ANSSI)', 5, indice_cyber_anssi, libelle_mois, file_row_number
    FROM exposure_stats_posthog_okr_scores
)

SELECT DISTINCT ON (score)
    score,
    valeur,
    objectif,
    ROUND(100.0 * valeur::numeric / objectif, 1) AS pct_objectif,
    libelle_mois AS mois
FROM score
WHERE valeur IS NOT NULL
ORDER BY score, file_row_number DESC
```

Visualization: _Progress_ (one card per score, filtered on `score`) or _Gauge_.

History per month:

```sql
SELECT
    file_row_number,
    libelle_mois AS mois,
    score_rgaa,
    score_fruggr,
    indice_cyber_anssi,
    indice_cyber_personnalise
FROM exposure_stats_posthog_okr_scores
ORDER BY file_row_number
```

## Monitoring: freshness of the data

Date of the last fetch per insight: useful as a "last update" card on the dashboard.

```sql
SELECT
    i.name AS insight,
    i.short_id,
    i.query_kind,
    MAX(r.fetched_at) AS derniere_recuperation,
    st.last_complete_date AS dernier_jour_complet
FROM posthog_insight AS i
LEFT JOIN posthog_insight_result_raw AS r ON r.source_key = i.short_id
LEFT JOIN posthog_insight_sync_state AS st
    ON st.short_id = i.short_id AND st.interval = 'day' AND st.variant = 'raw'
WHERE i.is_active
GROUP BY 1, 2, 3, 5
ORDER BY derniere_recuperation
```
