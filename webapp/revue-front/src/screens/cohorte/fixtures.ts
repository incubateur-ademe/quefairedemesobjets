import type { CohorteDetail, Groupe, GroupePage, Ligne, Stats } from "../../api/types"

const NONE = {
  valider: false,
  refuser: false,
  remettre_a_valider: false,
  remettre_groupe_a_valider: false,
  corriger_correction: false,
  corriger_parent: false,
  reporter_correction: false,
  reporter_parent: false,
  restore_correction: false,
  empty_correction: false,
  supprimer_correction: false,
  supprimer_parent: false,
  detacher: false,
}

export function ligne(
  groupeId: number,
  champs: string[],
  patch: Partial<Ligne> = {},
): Ligne {
  return {
    key: `${groupeId}:${champs.join(",")}`,
    champs,
    target: null,
    statut: "AVALIDER",
    decision_par: null,
    decision_le: null,
    acteur: {
      actuel: Object.fromEntries(champs.map((c) => [c, `${c} actuel`])),
      propose: Object.fromEntries(champs.map((c) => [c, `${c} source`])),
      etat: "valeur",
    },
    correction: { actuel: null, propose: null, etat: "pas_de_correction" },
    parent: null,
    capacites: {
      ...NONE,
      valider: true,
      corriger_correction: true,
      reporter_correction: true,
    },
    ...patch,
  }
}

export function groupe(id: number, patch: Partial<Groupe> = {}): Groupe {
  const lignes = [ligne(id, ["nom"]), ligne(id, ["url"])]
  return {
    id,
    statut: "AVALIDER",
    modifie_le: "2026-10-09T10:00:00.000Z",
    decision_par: null,
    decision_le: null,
    acteur: {
      identifiant_unique: `acteur_${id}`,
      identifiant_externe: `ext_${id}`,
      nom: `Acteur ${id}`,
      ville: "Lyon",
      admin_urls: {
        importe: `/admin/qfdmo/acteur/acteur_${id}/change/`,
        affiche: null,
        corrige: null,
        parent: null,
      },
    },
    libelle: null,
    cluster: null,
    is_new: false,
    has_correction: false,
    parent: null,
    lignes,
    lignes_validees: 0,
    lignes_refusees: 0,
    lignes_total: lignes.length,
    capacites: {
      valider: true,
      refuser: true,
      remettre_a_valider: false,
      reporter_correction: true,
      reporter_parent: false,
    },
    ...patch,
  }
}

export const page = (items: Groupe[]): GroupePage => ({
  items,
  total: items.length,
  page: 1,
  page_size: 100,
})

export const COHORTE: CohorteDetail = {
  id: 7,
  identifiant_action: "dag_ecomaison",
  identifiant_execution: "manual__2026-10-01T06:00:00",
  execution_datetime: "01/10/2026 06:00",
  type_action: "SOURCE_MODIFICATION",
  type_action_label: "modification",
  statut: "AVALIDER",
  cree_le: "2026-10-01T06:00:00Z",
  metadata: null,
  total_groupes: 2,
  compteurs: { AVALIDER: 2, ATRAITER: 0, REJETEE: 0, ENCOURS: 0, SUCCES: 0, ERREUR: 0 },
  logs: { ERROR: 0, WARNING: 0, INFO: 0 },
  policy: {
    type_action: "SOURCE_MODIFICATION",
    has_lines: true,
    can_reject_line: false,
    can_reject_group: true,
    editable_models: ["RevisionActeur", "ParentRevisionActeur"],
    shows_parent: true,
    colonne_parent: true,
    shows_acteur_diff: true,
    can_restore: true,
    lignes_by_acteur: false,
    tabs: ["localisation", "annuaire"],
    badge: null,
    colonne_acteur: true,
    cluster: false,
  },
}

/** Cohorte CLUSTERING: 1 groupe per cluster, 1 ligne per acteur and champs. */
export const COHORTE_CLUSTER: CohorteDetail = {
  ...COHORTE,
  id: 8,
  type_action: "CLUSTERING",
  type_action_label: "regroupement/déduplication des acteurs",
  policy: {
    ...COHORTE.policy,
    type_action: "CLUSTERING",
    lignes_by_acteur: true,
    shows_acteur_diff: false,
    can_restore: false,
    tabs: ["localisation"],
    colonne_acteur: false,
    cluster: true,
  },
}

type ClusterRole = NonNullable<NonNullable<Ligne["target"]>["role"]>

const clusterTarget = (
  identifiant: string,
  nom: string,
  code: string,
  label: string,
  section: ClusterRole["section"],
  tag: ClusterRole["tag"],
): NonNullable<Ligne["target"]> => ({
  identifiant_unique: identifiant,
  role: { code, label, ordre: 1, raison: `raison ${identifiant}`, section, tag },
  nom,
  ville: "Laval",
  identifiants: [],
  suggestion_modele: "RevisionActeur",
  admin_urls: { importe: null, affiche: null, corrige: null, parent: null },
})

/** Cluster « c1 » of parent P1: its nom renamed, CHILD to detach, P2 to delete. */
export function clusterGroupe(id = 9): Groupe {
  const lignes: Ligne[] = [
    ligne(id, ["nom"], {
      key: `${id}:P1:nom`,
      target: clusterTarget(
        "P1",
        "Parent",
        "acteur_keep_as_parent",
        "1️⃣ Parent conservé",
        "parent",
        null,
      ),
      acteur: { actuel: null, propose: null, etat: "vide" },
      correction: { actuel: null, propose: null, etat: "pas_de_correction" },
      parent: {
        actuel: { nom: "Parent" },
        propose: { nom: "Parent renommé" },
        etat: "valeur",
      },
      capacites: { ...NONE, valider: true, corriger_parent: true },
    }),
    ligne(id, ["parent_id"], {
      key: `${id}:CHILD:parent_id`,
      target: clusterTarget(
        "CHILD",
        "Enfant",
        "acteur_update_parent_id",
        "🔀 À rattacher au parent",
        "enfants",
        "added",
      ),
      acteur: { actuel: null, propose: null, etat: "vide" },
      correction: {
        actuel: { parent_id: "" },
        propose: { parent_id: "P1" },
        etat: "valeur",
      },
      capacites: { ...NONE, valider: true, corriger_correction: true, detacher: true },
    }),
    ligne(id, [], {
      key: `${id}:P2:`,
      target: clusterTarget(
        "P2",
        "Ancien parent",
        "acteur_delete_as_parent",
        "🔴 Parent à supprimer",
        "suppression",
        "removed",
      ),
      acteur: { actuel: null, propose: null, etat: "vide" },
      correction: { actuel: null, propose: null, etat: "pas_de_correction" },
      parent: { actuel: {}, propose: {}, etat: "valeur" },
      capacites: { ...NONE, valider: true },
    }),
  ]
  return groupe(id, {
    acteur: { ...groupe(id).acteur, identifiant_unique: "P1", nom: "Parent" },
    libelle: "📦 Cluster · c1",
    cluster: {
      title: "📦 Cluster",
      cluster_id: "c1",
      parent_id: "P1",
      exact_match: { code_postal: "53000", ville: "laval" },
      champs_exact: ["code_postal", "ville"],
      champs_fuzzy: ["nom"],
      metadata: { "nombre d'acteurs": 3 },
      fuzzy_details: [{ identifiant_unique: "P1" }],
      distance: 30,
    },
    lignes,
    lignes_total: lignes.length,
    capacites: {
      valider: true,
      refuser: true,
      remettre_a_valider: false,
      reporter_correction: false,
      reporter_parent: false,
    },
  })
}

export const STATS: Stats = {
  compteurs: { AVALIDER: 2, ATRAITER: 0, REJETEE: 0, ENCOURS: 0, SUCCES: 0, ERREUR: 0 },
  totaux_vues: { groupes: 2, lignes: 4 },
  tuples: [
    { champs: ["nom"], count: 2 },
    { champs: ["url"], count: 2 },
  ],
}
