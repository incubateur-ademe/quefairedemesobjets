"""Configuration models for OSM DAGs (extract & load, source acteurs)."""

from pydantic import AnyUrl, BaseModel, Field, field_validator
from sources.config.models import (
    HIDDEN_FROM_AIRFLOW,
    NormalizationColumnKeep,
    NormalizationRules,
    SourceConfig,
)


class OSMExtractLoadConfig(BaseModel):
    dry_run: bool

    osm_dataset_url: AnyUrl

    # ---------------------------------------
    # Validation
    # ---------------------------------------
    # Champs isolés
    @field_validator("dry_run", mode="before")
    def check_dry_run(cls, v):
        if v is None:
            raise ValueError("dry_run à fournir")
        return v


# Code source OSM utilisé pour les acteurs candidats.
OSM_SOURCE_CODE = "osm"


def _osm_normalization_rules() -> NormalizationRules:
    """Colonnes attendues d'un acteur OSM (scope v1).

    Scope v1 : identifiant, localisation, nom, horaires et passthrough
    d'adresse / contact. Le mapping OSM → gestes / sous-catégories
    (proposition_service_codes) est différé : ces candidats restent INACTIF.
    """
    return [
        NormalizationColumnKeep(keep="identifiant_unique"),
        NormalizationColumnKeep(keep="identifiant_externe"),
        NormalizationColumnKeep(keep="source_code"),
        NormalizationColumnKeep(keep="nom"),
        NormalizationColumnKeep(keep="statut"),
        NormalizationColumnKeep(keep="adresse"),
        NormalizationColumnKeep(keep="code_postal"),
        NormalizationColumnKeep(keep="ville"),
        NormalizationColumnKeep(keep="latitude"),
        NormalizationColumnKeep(keep="longitude"),
        NormalizationColumnKeep(keep="horaires_osm"),
        NormalizationColumnKeep(keep="telephone"),
        NormalizationColumnKeep(keep="email"),
        NormalizationColumnKeep(keep="url"),
    ]


class OSMSourceConfig(SourceConfig):
    """Configuration de la source OSM (candidats acteurs INACTIF).

    Contrairement aux sources classiques (pointsapport / S3), le DAG OSM ne
    normalise pas un fichier téléchargé : ``int_osm_ban`` (dbt) fournit déjà
    les colonnes attendues. ``endpoint`` / ``product_mapping`` ne sont requis
    que par le parent et restent inutilisés ici.
    """

    normalization_rules: NormalizationRules = Field(
        default_factory=_osm_normalization_rules,
        description="Colonnes attendues d'un acteur OSM (scope v1).",
    )
    endpoint: str = Field(
        default="https://download.geofabrik.de/europe/france/france-latest.osm.pbf",
        description=(
            "URL HTTP du dataset OSM France " "(inutilisée pour la normalisation)."
        ),
        json_schema_extra=HIDDEN_FROM_AIRFLOW,
    )
    product_mapping: dict = Field(
        default_factory=dict,
        description="Mapping produits / sous-catégories (inutilisé pour OSM en v1).",
        json_schema_extra=HIDDEN_FROM_AIRFLOW,
    )
    source_code: str | None = Field(
        default=OSM_SOURCE_CODE, json_schema_extra=HIDDEN_FROM_AIRFLOW
    )
