-- OpenStreetMap → acteur-shaped candidates.
--
-- base_osm (from the osm2pgsql ingest DAG osm_extract_load) only contains
-- nodes and ways kept by the whitelist in osm_2_pgsql.lua. This model turns
-- each element into an INACTIF acteur candidate, limited to the v1 scope:
-- identifiant_externe, nom, localisation, horaires_osm, plus le passthrough
-- des tags d'adresse (addr:*) et de contact (contact:*, phone, email, ...).
-- Le mapping tags → QFDMO (acteur_type / actions / sous-categories) est
-- différé à une version ultérieure : ces candidats ne portent pas de
-- proposition_service_codes.
-- Les adresses manquantes sont ensuite complétées par un reverse-geocoding
-- BAN dans un modèle dédié (non inclus ici).
WITH osm_pois AS (
    SELECT
        osm_id,
        tags,
        geom,
        CASE
            WHEN ST_GEOMETRYTYPE(geom) = 'ST_Point' THEN 'node'
            ELSE 'way'
        END
            AS kind
    FROM {{ source('osm', 'base_osm') }}
)

SELECT
    'osm'
        AS source_code,
    osm_id
        AS identifiant_externe,
    CASE
        -- commerçants
        WHEN tags ? 'shop' THEN 4
        WHEN tags ->> 'amenity' = 'bicycle_rental' THEN 4 -- cas particulier des boutiques qui louent des vélos
        -- artisans
        WHEN tags ? 'craft' THEN 3
        -- déchèteries
        WHEN
            tags ->> 'amenity' = 'recycling'
            AND tags ->> 'recycling_type' = 'centre'
            THEN 7
        -- PAV (assumés publics)
        WHEN
            tags ->> 'amenity' = 'recycling'
            AND tags ->> 'recycling_type' = 'container'
            THEN 10
    END
        AS acteur_type,
    CASE
        WHEN
            tags ->> 'amenity' = 'recycling'
            AND
                (tags ->> 'recycling_type' = 'container'
                or tags->> 'recycling_type' is null)
            THEN 'PAV OSM ' || osm_id
        ELSE COALESCE(
            NULLIF(tags ->> 'name', ''),
            'POI OSM ' || osm_id
        )
    END
        AS nom,
    NULLIF(tags ->> 'brand', '')
        AS nom_commercial,
    ST_Y(ST_POINTONSURFACE(geom))
        AS latitude,
    ST_X(ST_POINTONSURFACE(geom))
        AS longitude,
    NULLIF(tags ->> 'opening_hours', '')
        AS horaires_osm,
    NULLIF({{ safe_concat(["tags->>'addr:housenumber'","tags->>'addr:street'"], ' ') }},'')
        AS adresse,
    NULLIF(tags ->> 'addr:postcode', '')
        AS code_postal,
    NULLIF(tags ->> 'addr:city', '')
        AS ville,
    COALESCE(
        NULLIF(tags ->> 'contact:phone', ''),
        NULLIF(tags ->> 'phone', '')
    )
        AS telephone,
    COALESCE(
        NULLIF(tags ->> 'contact:email', ''),
        NULLIF(tags ->> 'email', '')
    )
        AS email,
    COALESCE(
        NULLIF(tags ->> 'contact:website', ''),
        NULLIF(tags ->> 'contact:webpage', ''),
        NULLIF(tags ->> 'website', ''),
        NULLIF(tags ->> 'url', '')
    )
        AS url,
    NULLIF(tags ->> 'ref:fr:SIRET', '')
        AS siret,
    geom
FROM osm_pois
