-- Appairage déchèteries SINOE × OSM : uniquement les identifiants.
--
-- À partir des candidats OSM (int_osm_ban) portant le tag ref:FR:SINOE
-- (id_sinoe) et de type déchèterie, on joint les déchèteries SINOE déjà
-- présentes en base (int_acteur + base_source code 'ademesinoedecheteries',
-- acteur_type_code 'decheterie', statut ACTIF) sur id_sinoe =
-- identifiant_externe (comparaison insensible à la casse, espaces rognés),
-- puis on ne garde que les acteurs OSM déjà intégrés à la base
-- (int_acteur + base_source code 'osm', en Acteur ou RevisionActeur).
--
-- Chaque ligne correspond à 1 paire (déchèterie SINOE × déchèterie OSM)
-- prête à être proposée comme suggestion CLUSTERING. Le modèle ne fournit
-- que les identifiants des paires : les valeurs des acteurs (osm_*/sinoe_*)
-- et l'état de leurs parents sont lus dans la base webapp (source de
-- vérité) au moment de l'écriture des suggestions.

WITH osm_candidats AS (
    SELECT
        identifiant_externe,
        id_sinoe
    FROM {{ ref('int_osm_ban') }}
    WHERE
        id_sinoe IS NOT NULL
        AND acteur_type_code = 'decheterie'
),

sinoe_decheteries AS (
    -- Déchèteries SINOE présentes en base (Acteur ou RevisionActeur)
    SELECT
        acteur.identifiant_unique,
        acteur.identifiant_externe
    FROM {{ ref('int_acteur') }} AS acteur
    INNER JOIN {{ ref('base_acteur_type') }} AS acteur_type
        ON acteur.acteur_type_id = acteur_type.id
    WHERE
        acteur.source_id = 216
        AND {{ acteur_status_is_active() }}
),

osm_acteurs_db AS (
    -- Acteurs OSM déjà intégrés à la base (Acteur ou RevisionActeur)
    SELECT acteur.identifiant_unique
    FROM {{ ref('int_acteur') }} AS acteur
    INNER JOIN {{ ref('base_source') }} AS source
        ON acteur.source_id = source.id
    WHERE source.code = 'osm'
)

SELECT
    osm_candidats.identifiant_externe
        AS osm_identifiant_externe,
    osm_acteurs_db.identifiant_unique
        AS osm_identifiant_unique,
    sinoe_decheteries.identifiant_unique
        AS sinoe_identifiant_unique,
    'osm_sinoe_'
    || osm_candidats.id_sinoe
    || '_'
    || osm_candidats.identifiant_externe
        AS cluster_id
FROM osm_candidats
INNER JOIN sinoe_decheteries
    ON
        LOWER(BTRIM(osm_candidats.id_sinoe))
        = LOWER(BTRIM(sinoe_decheteries.identifiant_externe))
INNER JOIN osm_acteurs_db
    ON
        osm_acteurs_db.identifiant_unique
        = 'osm_' || osm_candidats.identifiant_externe
