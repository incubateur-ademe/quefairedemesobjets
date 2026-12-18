from datetime import date, datetime
from typing import Any, Literal

from ninja import Field, Schema


class UserOut(Schema):
    id: int
    username: str


class ErrorOut(Schema):
    code: str
    detail: str
    errors: dict[str, list[str]] | None = None
    current: dict[str, Any] | None = None


# --- Filters ---


class ChoiceOut(Schema):
    value: str
    label: str


class ChampChoixOut(Schema):
    multiple: bool
    choix: list[ChoiceOut]
    # proposition_service_codes: action of each row (`choix`: its sous-catégories)
    actions: list[ChoiceOut] | None = None


class FilterFieldOut(Schema):
    key: str
    label: str
    famille: Literal["cohorte", "groupe", "ligne"]
    type: Literal["text", "number", "date", "bool", "choice", "user"]
    operateurs: list[str]
    choix: list[ChoiceOut] | None = None


class FilterMetaOut(Schema):
    champs: list[FilterFieldOut]


# --- Cohortes ---


class CompteursOut(Schema):
    AVALIDER: int
    ATRAITER: int
    REJETEE: int
    ENCOURS: int
    SUCCES: int
    ERREUR: int


class LogsCountOut(Schema):
    ERROR: int
    WARNING: int
    INFO: int


class CohorteOut(Schema):
    id: int
    identifiant_action: str
    identifiant_execution: str
    execution_datetime: str
    type_action: str
    type_action_label: str = Field(..., alias="get_type_action_display")
    statut: str
    cree_le: datetime
    metadata: Any = None
    total_groupes: int
    compteurs: CompteursOut
    logs: LogsCountOut


class CohortePageOut(Schema):
    items: list[CohorteOut]
    total: int
    page: int
    page_size: int


class CohortesQuery(Schema):
    filtre: str | None = None
    type_action: list[str] = []
    statut: list[str] = []
    cree_apres: date | None = None
    cree_avant: date | None = None
    tri: str | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


# --- Logs ---


class LogOut(Schema):
    id: int
    niveau: str = Field(..., alias="niveau_de_log")
    message: str
    fonction_de_transformation: str
    identifiant_unique: str
    origine_colonnes: list[str] | None
    origine_valeurs: list[str] | None
    destination_colonnes: list[str] | None
    suggestion_groupe_id: int | None
    cree_le: datetime


class LogPageOut(Schema):
    items: list[LogOut]
    total: int
    page: int
    page_size: int


class LogsQuery(Schema):
    niveau: list[str] = []
    page: int = Field(1, ge=1)
    page_size: int = Field(100, ge=1, le=500)


class LogsExportQuery(Schema):
    niveau: list[str] = []


# --- Review of a cohorte ---


class PolicyOut(Schema):
    type_action: str
    has_lines: bool
    can_reject_line: bool
    can_reject_group: bool
    editable_models: list[str]
    shows_parent: bool
    colonne_parent: bool
    shows_acteur_diff: bool
    can_restore: bool
    lignes_by_acteur: bool
    tabs: list[Literal["localisation", "annuaire"]]
    badge: str | None
    # The comparison table has the source columns (Acteur importé and ▶)
    colonne_acteur: bool
    # CLUSTERING cohorte: 1 groupe per cluster
    cluster: bool


class CohorteDetailOut(CohorteOut):
    policy: PolicyOut


class CellOut(Schema):
    actuel: dict[str, str] | None
    propose: dict[str, str] | None
    etat: Literal["valeur", "vide", "pas_de_correction"]


class LigneCapacitesOut(Schema):
    valider: bool
    refuser: bool
    remettre_a_valider: bool
    remettre_groupe_a_valider: bool
    corriger_correction: bool
    corriger_parent: bool
    reporter_correction: bool
    reporter_parent: bool
    restore_correction: bool
    empty_correction: bool
    supprimer_correction: bool
    supprimer_parent: bool
    # Cluster: take the acteur out of the cluster (empty parent_id)
    detacher: bool


class AdminUrlsOut(Schema):
    importe: str | None
    affiche: str | None
    corrige: str | None
    parent: str | None


class TargetIdentifiantOut(Schema):
    champ: str
    valeur: str


class ClusterRoleOut(Schema):
    """Change applied to an acteur of a cluster."""

    code: str
    label: str
    ordre: int
    raison: str
    # Lignes of the cluster grouped by section, the acteurs tagged
    section: Literal["parent", "enfants", "suppression"]
    tag: Literal["kept", "changing", "added", "removed"] | None


class TargetOut(Schema):
    """Acteur of a ligne, when the groupe gathers several acteurs."""

    identifiant_unique: str
    # Cluster: role of the acteur in the cluster
    role: ClusterRoleOut | None
    nom: str
    ville: str
    # Current identifiers of the acteur useful to the review (ex: its SIREN when
    # a SIRET is proposed)
    identifiants: list[TargetIdentifiantOut]
    suggestion_modele: str
    admin_urls: AdminUrlsOut


class LigneOut(Schema):
    key: str
    champs: list[str]
    target: TargetOut | None
    statut: str
    decision_par: UserOut | None
    decision_le: datetime | None
    acteur: CellOut
    correction: CellOut
    parent: CellOut | None
    capacites: LigneCapacitesOut


class ActeurIdentiteOut(Schema):
    identifiant_unique: str
    identifiant_externe: str
    nom: str
    ville: str
    admin_urls: AdminUrlsOut


class ParentOut(Schema):
    identifiant_unique: str
    nom: str
    nb_enfants: int


class ClusterOut(Schema):
    """Context of a cluster (CLUSTERING cohorte), as written by the DAG."""

    title: str | None
    cluster_id: str | None
    parent_id: str | None
    exact_match: dict[str, Any]
    champs_exact: list[str]
    champs_fuzzy: list[str]
    metadata: Any = None
    fuzzy_details: Any = None
    distance: int | float | None = None


class GroupeCapacitesOut(Schema):
    valider: bool
    refuser: bool
    remettre_a_valider: bool
    reporter_correction: bool
    reporter_parent: bool


class GroupeOut(Schema):
    id: int
    statut: str
    modifie_le: datetime
    decision_par: UserOut | None
    decision_le: datetime | None
    acteur: ActeurIdentiteOut
    # Groupe of several acteurs: its contexte (ex: the suggested value)
    libelle: str | None
    # Cluster: its context (None for the other cohortes)
    cluster: ClusterOut | None
    is_new: bool
    has_correction: bool
    parent: ParentOut | None
    lignes: list[LigneOut]
    lignes_validees: int
    lignes_refusees: int
    lignes_total: int
    capacites: GroupeCapacitesOut


class GroupePageOut(Schema):
    items: list[GroupeOut]
    total: int
    page: int
    page_size: int


class TupleCountOut(Schema):
    champs: list[str]
    count: int


class TotauxVuesOut(Schema):
    groupes: int
    lignes: int


class StatsOut(Schema):
    compteurs: CompteursOut
    totaux_vues: TotauxVuesOut
    tuples: list[TupleCountOut]


class RevueQuery(Schema):
    filtre: str | None = None
    tuples: list[str] = Field(
        [], description="Tuples de champs, chacun écrit « champ,champ »"
    )
    afficher: Literal["avalider", "tout"] = "avalider"


class GroupesQuery(RevueQuery):
    page: int = Field(1, ge=1)
    page_size: int = Field(100, ge=1, le=200)


class StatsQuery(RevueQuery):
    vue: Literal["groupes", "lignes"] = "groupes"


# --- Writes ---


class GroupeDecisionIn(Schema):
    action: Literal["validate", "reject", "resubmit"]
    expected_modifie_le: datetime | None = None


class LignesDecisionIn(Schema):
    # Lignes designated by their key, or by their champs (groupe of one acteur)
    cles: list[str] | None = Field(None, min_length=1)
    champs: list[list[str]] | None = Field(None, min_length=1)
    action: Literal["validate", "reject", "resubmit"]
    expected_modifie_le: datetime | None = None


class PropositionIn(Schema):
    suggestion_modele: Literal["RevisionActeur", "ParentRevisionActeur"]
    champs: list[str] = Field(..., min_length=1)
    valeurs: dict[str, str]
    expected_modifie_le: datetime | None = None
    cle: str | None = Field(
        None,
        description="Clé de la ligne, requise quand le groupe rassemble plusieurs "
        "acteurs (cluster)",
    )


class PropositionDeleteQuery(Schema):
    suggestion_modele: Literal["RevisionActeur", "ParentRevisionActeur"]
    champs: list[str] = Field(..., min_length=1)
    expected_modifie_le: datetime | None = None


class ReportIn(Schema):
    target: Literal["correction", "parent"]
    champs: list[list[str]] | None = Field(
        None, description="Lignes à reporter ; absent = toutes les lignes reportables"
    )
    expected_modifie_le: datetime | None = None


class RestoreIn(Schema):
    champs: list[list[str]] | None = Field(
        None, description="Lignes à corriger ; absent = toutes les lignes possibles"
    )
    expected_modifie_le: datetime | None = None


class EmptyIn(RestoreIn):
    """Lignes whose correction is emptied."""


# --- Detail of a groupe (modal) ---


class PointOut(Schema):
    key: Literal["Origin", "Acteur", "RevisionActeur", "ParentRevisionActeur"]
    latitude: float
    longitude: float
    draggable: bool


class ClusterPointOut(Schema):
    """Acteur of a cluster on the map, by role: parent after the cluster
    (draggable), current localisation of the parent when it moves, acteur to
    attach, acteur already child, parent to delete."""

    identifiant_unique: str
    nom: str
    kind: Literal["parent", "parent_actuel", "rattache", "enfant", "supprime"]
    latitude: float
    longitude: float
    draggable: bool


class LocalisationOut(Schema):
    points: list[PointOut]
    cluster_points: list[ClusterPointOut] | None = Field(
        None, description="Cluster : les acteurs du cluster sur la carte"
    )
    ligne: str | None = Field(
        None, description="Clé de la ligne (latitude, longitude) du groupe"
    )
    creer_correction: bool = Field(
        False,
        description="Pas encore de proposition de localisation sur la correction "
        "(SU latitude/longitude sur RevisionActeur) : en ajouter une",
    )


class IdentifiantOut(Schema):
    source: Literal["corrige", "parent", "correction", "acteur", "target"]
    label: str
    valeur: str
    propose: bool = Field(..., description="Valeur proposée (et non actuelle)")


class AnnuaireOut(Schema):
    siret: list[IdentifiantOut]
    siren: list[IdentifiantOut]


class EntrepriseOut(Schema):
    siren: str
    nom: str
    adresse: str
    activite_code: str
    etat: Literal["actif", "inactif"]


class EtablissementOut(Schema):
    siret: str
    nom: str
    adresse: str
    activite_code: str
    etat: Literal["actif", "ferme"]
    est_siege: bool
    latitude: float | None = None
    longitude: float | None = None


class AnnuaireEntrepriseOut(Schema):
    trouve: bool
    entreprise: EntrepriseOut | None
    etablissement: EtablissementOut | None


class AnnuaireQuery(Schema):
    champ: Literal["siret", "siren"]
    valeur: str


class GroupeDetailOut(GroupeOut):
    localisation: LocalisationOut
    annuaire: AnnuaireOut


# --- View « Lignes » ---


class LigneRefOut(Schema):
    groupe_id: int
    key: str


class LignePageOut(Schema):
    """The lignes of the page are given by reference: each ligne is found in its
    groupe (`groupes`), which is what the writes return and update."""

    items: list[LigneRefOut]
    groupes: list[GroupeOut]
    total: int
    page: int
    page_size: int


class LignesQuery(RevueQuery):
    page: int = Field(1, ge=1)
    page_size: int = Field(500, ge=1, le=1000)


# --- Mass actions ---


class IdsSelectionIn(Schema):
    mode: Literal["ids"]
    ids: list[int | str] = Field(..., max_length=5000)


class FiltreSelectionIn(Schema):
    mode: Literal["filtre"]
    filtre: str | None = None
    tuples: list[str] = []
    afficher: Literal["avalider", "tout"] = "avalider"
    exclus: list[int | str] = Field([], max_length=5000)


class MassSelectionIn(Schema):
    vue: Literal["groupes", "lignes"]
    selection: IdsSelectionIn | FiltreSelectionIn = Field(..., discriminator="mode")


MassAction = Literal[
    "validate",
    "reject",
    "resubmit",
    "report_correction",
    "report_parent",
    "restore_correction",
]


class MassActionIn(MassSelectionIn):
    action: MassAction


class MassPreviewOut(Schema):
    """Number of elements (groupes or lignes) each action would really change."""

    compteurs: dict[MassAction, int]


class MassResultOut(Schema):
    affected: int
    skipped: int


class MassJobOut(Schema):
    job_id: str
    total: int


class TacheOut(Schema):
    id: str
    statut: Literal["pending", "running", "done", "error"]
    action: MassAction
    elements: int
    unite: Literal["groupes", "lignes"]
    affected: int | None
    by: str
    lancee_le: datetime
    debut: datetime | None
    fin: datetime | None
    erreur: str
