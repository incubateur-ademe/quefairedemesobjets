WITH carteco_acteur AS (
    SELECT
        ra.parent_id,
        COALESCE(ra.identifiant_unique, a.identifiant_unique)
            AS identifiant_unique
    FROM {{ ref('base_acteur') }} AS a
    FULL JOIN {{ ref('base_revisionacteur') }} AS ra
        ON a.identifiant_unique = ra.identifiant_unique
    INNER JOIN {{ ref('base_source') }} AS src
        ON COALESCE(ra.source_id, a.source_id) = src.id
    WHERE src.code = 'carteco'
),

carteco AS (
    -- Acteurs Carteco et parents d'un acteur Carteco
    SELECT identifiant_unique FROM carteco_acteur
    UNION
    SELECT parent_id FROM carteco_acteur
    WHERE parent_id IS NOT NULL
)

SELECT
    CAST(
        {{ target.schema }}.encode_base57(
            UUID_GENERATE_V5(
                '6ba7b810-9dad-11d1-80b4-00c04fd430c8'::uuid,
                COALESCE(
                    ra.identifiant_unique, a.identifiant_unique
                )::text
            )
        ) AS varchar(22)
    )
        AS uuid, -- noqa: RF04
    {{ coalesce_empty('ra.identifiant_unique', 'a.identifiant_unique') }}
        AS identifiant_unique,
    {{ coalesce_empty('ra.nom', 'a.nom') }}
        AS nom,
    {{ coalesce_empty('ra.description', 'a.description') }}
        AS description,
    COALESCE(ra.acteur_type_id, a.acteur_type_id)
        AS acteur_type_id,
    {{ coalesce_empty('ra.adresse', 'a.adresse') }}
        AS adresse,
    {{ coalesce_empty('ra.adresse_complement', 'a.adresse_complement') }}
        AS adresse_complement,
    {{ coalesce_empty('ra.code_postal', 'a.code_postal') }}
        AS code_postal,
    {{ coalesce_empty('ra.ville', 'a.ville') }}
        AS ville,
    {{ coalesce_empty('ra.url', 'a.url') }}
        AS url,
    {{ coalesce_empty('ra.email', 'a.email') }}
        AS email,
    COALESCE(ra.location, a.location)
        AS location, -- noqa: RF04
    -- Téléphone tel qu'il peut être publié : les numéros mobiles (06/07) et
    -- ceux des acteurs Carteco (ou dont un enfant vient de Carteco) sont
    -- masqués ici, une fois pour toutes les marts (carte, opendata, exhaustive)
    -- et l'API publique.
    CASE
        WHEN {{ coalesce_empty('ra.telephone', 'a.telephone') }} ~ '^0[67]'
            THEN ''
        WHEN carteco.identifiant_unique IS NOT NULL THEN ''
        ELSE {{ coalesce_empty('ra.telephone', 'a.telephone') }}
    END
        AS telephone,
    {{ coalesce_empty('ra.nom_commercial', 'a.nom_commercial') }}
        AS nom_commercial,
    {{ coalesce_empty('ra.nom_officiel', 'a.nom_officiel') }}
        AS nom_officiel,
    {{ coalesce_empty('ra.siren', 'a.siren') }}
        AS siren,
    {{ coalesce_empty('ra.siret', 'a.siret') }}
        AS siret,
    COALESCE(ra.source_id, a.source_id)
        AS source_id,
    {{ coalesce_empty('ra.identifiant_externe', 'a.identifiant_externe') }}
        AS identifiant_externe,
    {{ coalesce_empty('ra.statut', 'a.statut') }}
        AS statut,
    {{ coalesce_empty('ra.naf_principal', 'a.naf_principal') }}
        AS naf_principal,
    {{ coalesce_empty('ra.commentaires', 'a.commentaires') }}
        AS commentaires,
    {{ coalesce_empty('ra.horaires_osm', 'a.horaires_osm') }}
        AS horaires_osm,
    {{ coalesce_empty('ra.horaires_description', 'a.horaires_description') }}
        AS horaires_description,
    {{ coalesce_empty('ra.public_accueilli', 'a.public_accueilli') }}
        AS public_accueilli,
    {{ coalesce_empty('ra.reprise', 'a.reprise') }}
        AS reprise,
    COALESCE(
        ra.exclusivite_de_reprisereparation,
        a.exclusivite_de_reprisereparation,
        FALSE
    )
        AS exclusivite_de_reprisereparation,
    COALESCE(ra.uniquement_sur_rdv, a.uniquement_sur_rdv, FALSE)
        AS uniquement_sur_rdv,
    {{ coalesce_empty('ra.consignes_dacces', 'a.consignes_dacces') }}
        AS consignes_dacces,
    COALESCE(ra.action_principale_id, a.action_principale_id)
        AS action_principale_id,
    COALESCE(ra.lieu_prestation, a.lieu_prestation)
        AS lieu_prestation,
    COALESCE(ra.modifie_le, a.modifie_le)
        AS modifie_le,
    ra.parent_id,
    COALESCE(a.cree_le, ra.cree_le)
        AS cree_le,
    COALESCE(ra.siret_is_closed, a.siret_is_closed)
        AS siret_is_closed,
    -- avec_revision est true si la table revisionacteur existe
    ra.identifiant_unique IS NOT NULL
        AS revision_existe
FROM {{ ref('base_acteur') }} AS a
FULL JOIN {{ ref('base_revisionacteur') }} AS ra
    ON a.identifiant_unique = ra.identifiant_unique
LEFT JOIN carteco
    ON
        COALESCE(ra.identifiant_unique, a.identifiant_unique)
        = carteco.identifiant_unique
