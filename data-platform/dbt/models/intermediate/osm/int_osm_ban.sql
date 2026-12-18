-- Reverse-geocoding BAN des candidats OSM.
--
-- Complète les adresses manquantes des candidats int_osm avec l'adresse BAN
-- la plus proche (KNN via l'index GiST d'int_ban_geo), dans un rayon maximum
-- de 500 mètres. Les candidats déjà entièrement adressés (adresse, code_postal
-- et ville renseignés) ne font pas l'objet d'une recherche : leurs valeurs
-- addr:*/contact:* OSM sont conservées telles quelles.

{% set distance_max = 500 %} -- Distance max for geocoding
WITH osm AS (
    SELECT
        source_code,
        identifiant_externe,
        acteur_type_code,
        nom,
        nom_commercial,
        latitude,
        longitude,
        horaires_osm,
        adresse,
        code_postal,
        ville,
        telephone,
        email,
        url,
        siret,
        id_sinoe,
        geom
    FROM {{ ref('int_osm') }}
),

osm_adresse_complete AS (
    SELECT *
    FROM osm
    WHERE adresse IS NOT NULL AND code_postal IS NOT NULL AND ville IS NOT NULL
),

osm_manquant AS (
    SELECT *
    FROM osm
    WHERE adresse IS NULL OR code_postal IS NULL OR ville IS NULL
),

osm_geocode AS (
    SELECT
        osm_manquant.source_code,
        osm_manquant.identifiant_externe,
        osm_manquant.acteur_type_code,
        osm_manquant.nom,
        osm_manquant.nom_commercial,
        osm_manquant.latitude,
        osm_manquant.longitude,
        osm_manquant.horaires_osm,
        COALESCE(
            osm_manquant.adresse,
            CASE WHEN ban.distance_m <= {{ distance_max }} THEN ban.adresse END
        )
            AS adresse,
        COALESCE(
            osm_manquant.code_postal,
            CASE
                WHEN ban.distance_m <= {{ distance_max }} THEN ban.code_postal
            END
        )
            AS code_postal,
        COALESCE(
            osm_manquant.ville,
            CASE WHEN ban.distance_m <= {{ distance_max }} THEN ban.ville END
        )
            AS ville,
        osm_manquant.telephone,
        osm_manquant.email,
        osm_manquant.url,
        osm_manquant.siret,
        osm_manquant.id_sinoe,
        osm_manquant.geom
    FROM osm_manquant
    LEFT JOIN
        LATERAL (
            SELECT
                ban.adresse,
                ban.code_postal,
                ban.ville,
                ST_DISTANCE(
                    ban.geom,
                    osm_manquant.geom
                )
                    AS distance_m
            FROM {{ ref('int_ban_geo') }} AS ban
            ORDER BY
                ban.geom
                <-> osm_manquant.geom
            LIMIT 1
        ) AS ban
        ON TRUE
)

-- Les deux branches énumèrent explicitement les mêmes colonnes (pas de
-- ``SELECT *``) : le nombre de colonnes du UNION est alors statique et le
-- lint SQLFluff ne dépend plus de la résolution des relations en base.
SELECT
    source_code,
    identifiant_externe,
    acteur_type_code,
    nom,
    nom_commercial,
    latitude,
    longitude,
    horaires_osm,
    adresse,
    code_postal,
    ville,
    telephone,
    email,
    url,
    siret,
    id_sinoe,
    geom
FROM osm_adresse_complete

UNION ALL

SELECT
    source_code,
    identifiant_externe,
    acteur_type_code,
    nom,
    nom_commercial,
    latitude,
    longitude,
    horaires_osm,
    adresse,
    code_postal,
    ville,
    telephone,
    email,
    url,
    siret,
    id_sinoe,
    geom
FROM osm_geocode
