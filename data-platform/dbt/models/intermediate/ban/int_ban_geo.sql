-- Adresses BAN avec géométrie (EPSG:4326) indexée en GiST : base de
-- reverse-geocoding par plus proche voisin (KNN) pour les candidats OSM sans
-- adresse.
--
-- Construit directement à partir de base_ban_adresses (sans passer par
-- int_ban_adresses) : l'adresse est calculée nativement via concat_ws (pas
-- d'appel plpgsql par ligne) et la géométrie est un Point geometry(4326) —
-- l'index GiST se construit nettement plus vite que sur geography. La
-- distance en mètres (cap 500 m) est calculée à la volée dans la requête KNN
-- via un cast geography.
SELECT
    nom_commune
        AS ville,
    NULLIF(
        BTRIM(
            CONCAT_WS(
                ' ',
                numero,
                NULLIF(rep, ''),
                nom_voie
            )
        ),
        ''
    )
        AS adresse,
    NULLIF(BTRIM(code_postal::text), '')
        AS code_postal,
    ST_SETSRID(
        ST_MAKEPOINT(lon::double precision, lat::double precision),
        4326
    )
        AS geom
FROM {{ ref('base_ban_adresses') }}
WHERE
    code_postal IS NOT NULL
    AND code_postal != ''
    AND lon IS NOT NULL
    AND lat IS NOT NULL
