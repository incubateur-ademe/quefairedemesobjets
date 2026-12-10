-- Jointure déchèteries SINOE × OSM.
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
-- prête à être proposée comme suggestion CLUSTERING : le DAG rattache
-- l'acteur OSM au parent SINOE, soit celui qu'il possède déjà
-- (sinoe_parent_id), soit un nouveau parent à créer réunissant les deux.
--
-- is_already_linked signale les paires dont l'acteur OSM a déjà un parent en
-- base : elles sont ignorées par le DAG de suggestions pour rester idempotent
-- d'une exécution à l'autre.

WITH osm_candidats AS (
    SELECT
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
        acteur.identifiant_externe,
        acteur.nom,
        acteur.adresse,
        acteur.code_postal,
        acteur.ville,
        acteur.siret,
        acteur.telephone,
        acteur.public_accueilli,
        acteur.parent_id
    FROM {{ ref('int_acteur') }} AS acteur
    INNER JOIN {{ ref('base_acteur_type') }} AS acteur_type
        ON acteur.acteur_type_id = acteur_type.id
    WHERE
        acteur.source_id = 216
        AND {{ acteur_status_is_active() }}
),

osm_acteurs_db AS (
    -- Acteurs OSM déjà intégrés à la base (Acteur ou RevisionActeur)
    SELECT
        acteur.identifiant_unique,
        acteur.parent_id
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
    osm_candidats.nom
        AS osm_nom,
    osm_candidats.nom_commercial
        AS osm_nom_commercial,
    osm_candidats.telephone
        AS osm_telephone,
    osm_candidats.email
        AS osm_email,
    osm_candidats.url
        AS osm_url,
    osm_candidats.siret
        AS osm_siret,
    osm_candidats.horaires_osm
        AS osm_horaires_osm,
    osm_candidats.adresse
        AS osm_adresse,
    osm_candidats.code_postal
        AS osm_code_postal,
    osm_candidats.ville
        AS osm_ville,
    osm_candidats.latitude
        AS osm_latitude,
    osm_candidats.longitude
        AS osm_longitude,
    sinoe_decheteries.identifiant_unique
        AS sinoe_identifiant_unique,
    sinoe_decheteries.identifiant_externe
        AS sinoe_identifiant_externe,
    sinoe_decheteries.nom
        AS sinoe_nom,
    sinoe_decheteries.adresse
        AS sinoe_adresse,
    sinoe_decheteries.code_postal
        AS sinoe_code_postal,
    sinoe_decheteries.ville
        AS sinoe_ville,
    sinoe_decheteries.siret
        AS sinoe_siret,
    sinoe_decheteries.telephone
        AS sinoe_telephone,
    sinoe_decheteries.public_accueilli
        AS sinoe_public_accueilli,
    sinoe_decheteries.parent_id
        AS sinoe_parent_id,
    osm_acteurs_db.parent_id
        AS osm_parent_id,
    'osm_sinoe_'
    || osm_candidats.id_sinoe
    || '_'
    || osm_candidats.identifiant_externe
        AS cluster_id,
    COALESCE(osm_acteurs_db.parent_id IS NOT NULL, FALSE)
        AS is_already_linked
FROM osm_candidats
INNER JOIN sinoe_decheteries
    ON
        LOWER(BTRIM(osm_candidats.id_sinoe))
        = LOWER(BTRIM(sinoe_decheteries.identifiant_externe))
INNER JOIN osm_acteurs_db
    ON
        osm_acteurs_db.identifiant_unique
        = 'osm_' || osm_candidats.identifiant_externe
