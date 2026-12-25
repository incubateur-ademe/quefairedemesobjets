import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"

import { Marker } from "../../__mocks__/maplibre"
import type { GroupeDetail } from "../../api/types"
import { fakeApi, renderApp } from "../../test-utils"
import { ClusterSummary, clusterSummary } from "./ClusterSummary"
import { CohorteScreen } from "./CohorteScreen"
import { clusterGroupe, COHORTE_CLUSTER, page, STATS } from "./fixtures"
import { tupleKey, tupleLabel } from "./TuplesBar"

const detail = (): GroupeDetail => ({
  ...clusterGroupe(),
  localisation: {
    ligne: null,
    creer_correction: false,
    points: [],
    cluster_points: [
      {
        identifiant_unique: "CHILD",
        nom: "Enfant",
        kind: "rattache",
        latitude: 48.07,
        longitude: -0.77,
        draggable: false,
      },
      {
        identifiant_unique: "P2",
        nom: "Ancien parent",
        kind: "supprime",
        latitude: 48.08,
        longitude: -0.76,
        draggable: false,
      },
      {
        identifiant_unique: "P1",
        nom: "Parent",
        kind: "parent",
        latitude: 48.075,
        longitude: -0.765,
        draggable: true,
      },
    ],
  },
  annuaire: { siret: [], siren: [] },
})

function setup(url = "/data/revue/cohortes/8") {
  const api = fakeApi((path, _options, method) => {
    if (method !== "GET") return clusterGroupe()
    if (path.endsWith("/stats")) return STATS
    if (path.endsWith("/taches")) return []
    if (path.endsWith("/champs/choix")) return {}
    if (path.endsWith("/revue/filtres")) return { champs: [] }
    if (path.endsWith("/groupes")) return page([clusterGroupe()])
    if (path === "/api/suggestions/groupes/{groupe_id}") return detail()
    return COHORTE_CLUSTER
  })
  renderApp(<CohorteScreen cohorteId={8} />, { api, url })
  return api
}

const putBody = (api: ReturnType<typeof setup>) =>
  expect(api.PUT).toHaveBeenCalledWith(
    "/api/suggestions/groupes/{groupe_id}/propositions",
    expect.anything(),
  )

describe("Cluster", () => {
  beforeEach(() => {
    Marker.instances = []
  })

  it("sums up the cluster in one line, expandable to its details", async () => {
    setup()
    await screen.findByText("📦 Cluster · c1")

    const summary = document.querySelector("details.cluster") as HTMLDetailsElement
    // Next to the button of the localisation
    expect(summary.closest(".gmeta")).toContainElement(screen.getByText("Localisation"))
    expect(within(summary).getByText(clusterSummary(clusterGroupe().cluster!))).toBe(
      summary.querySelector(".cluster__line"),
    )
    expect(summary.querySelector(".cluster__line")).toHaveTextContent(
      "cluster c1 · 🎯 code_postal = 53000, ville = laval · 〰️ nom · 📏 30 m",
    )
    // Details: short values inline, exact match, stats last
    const details = summary.querySelector(".cluster__details > dl")!
    expect(
      [...details.querySelectorAll(".cluster__inline")].map((item) => item.textContent),
    ).toEqual([
      "Clusterc1",
      "🎯 Champs exactscode_postal, ville",
      "〰️ Champs fuzzynom",
      "📏 Distance30 m",
    ])
    expect(
      [...details.querySelectorAll(":scope > dt")].map((dt) => dt.textContent),
    ).toEqual(["🎯 Correspondance exacte", "📊 Statistiques du cluster"])
    expect(within(summary).getByText("nombre d'acteurs")).toBeInTheDocument()
    // Not shown: the parent (header of the groupe), the fuzzy details, the hint
    expect(within(summary).queryByText("Parent")).not.toBeInTheDocument()
    expect(within(summary).queryByText("identifiant_unique")).not.toBeInTheDocument()
    expect(within(summary).queryByText(/détacher/)).not.toBeInTheDocument()
  })

  it("hides the empty fields and the unused distance", () => {
    const cluster = {
      ...clusterGroupe().cluster!,
      champs_exact: [],
      champs_fuzzy: [],
      distance: null,
    }
    render(<ClusterSummary cluster={cluster} />)
    expect(screen.queryByText("🎯 Champs exacts")).not.toBeInTheDocument()
    expect(screen.queryByText("〰️ Champs fuzzy")).not.toBeInTheDocument()
    expect(screen.queryByText("📏 Distance")).not.toBeInTheDocument()
    expect(clusterSummary(cluster)).toBe(
      "cluster c1 · 🎯 code_postal = 53000, ville = laval",
    )
  })

  it("shows the acteurs by role, without the source columns", async () => {
    setup()
    await screen.findByText("📦 Cluster · c1")

    expect(screen.queryByText("Acteur importé")).not.toBeInTheDocument()
    expect(screen.getByText("Parent de l’acteur")).toBeInTheDocument()
    // Lignes grouped by section, the acteurs tagged
    const sections = [...document.querySelectorAll("tr.csec .csec__title")]
    expect(sections.map((title) => title.textContent)).toEqual([
      "Parent du cluster",
      "Acteurs du cluster",
      "Parents supprimés",
    ])
    expect(screen.getByText("add in cluster")).toBeInTheDocument()
    expect(screen.getByText("removed parent")).toBeInTheDocument()
    // The parent is shown on its section row, no line of city and identifiers
    expect(screen.getByText("1️⃣ Parent conservé")).toBeInTheDocument()
    expect(screen.queryByText(/Laval/)).not.toBeInTheDocument()
    expect(screen.getByText("suppression du parent")).toBeInTheDocument()
    expect(
      screen.getByText("supprimé après application du cluster"),
    ).toBeInTheDocument()
    // No report button
    expect(screen.queryByText("▶")).not.toBeInTheDocument()
  })

  it("detaches an acteur from the cluster", async () => {
    const api = setup()
    await screen.findByText("📦 Cluster · c1")

    fireEvent.click(screen.getByText("Détacher du cluster"))

    await waitFor(() => putBody(api))
    expect(api.PUT.mock.calls[0][1].body).toEqual(
      expect.objectContaining({
        suggestion_modele: "RevisionActeur",
        champs: ["parent_id"],
        valeurs: { parent_id: "" },
        cle: "9:CHILD:parent_id",
      }),
    )
  })

  it("edits a field of the parent, designated by the key of its ligne", async () => {
    const api = setup()
    await screen.findByText("📦 Cluster · c1")

    const row = screen.getByText("1️⃣ Parent conservé").closest("tr")!
      .nextElementSibling as HTMLElement
    fireEvent.click(within(row).getByTitle("Corriger la proposition"))
    fireEvent.submit(document.querySelector("form.edit")!)

    await waitFor(() => putBody(api))
    expect(api.PUT.mock.calls[0][1].body).toEqual(
      expect.objectContaining({
        suggestion_modele: "ParentRevisionActeur",
        champs: ["nom"],
        valeurs: { nom: "Parent renommé" },
        cle: "9:P1:nom",
      }),
    )
  })

  it("maps the acteurs by role and saves the dragged parent", async () => {
    const api = setup("/data/revue/cohortes/8?groupe=9&onglet=localisation")
    await screen.findByText("Légende")

    const markers = Marker.instances
    expect(markers.map((m) => m.options.element.dataset.markerKey)).toEqual([
      "rattache:CHILD",
      "supprime:P2",
      "parent:P1",
    ])
    expect(markers.map((m) => Boolean(m.options.draggable))).toEqual([
      false,
      false,
      true,
    ])
    expect(screen.getByText("Parent à supprimer")).toBeInTheDocument()
    // Localisation of the parent in the legend
    expect(screen.getByText(/48\.075000, -0\.765000/)).toBeInTheDocument()

    markers[2].dragTo(48.1, -0.7)

    await waitFor(() => putBody(api))
    expect(api.PUT.mock.calls[0][1].body).toEqual(
      expect.objectContaining({
        suggestion_modele: "ParentRevisionActeur",
        champs: ["latitude", "longitude"],
        valeurs: { latitude: "48.100000", longitude: "-0.700000" },
        cle: "9:P1:latitude,longitude",
      }),
    )
  })
})

describe("tuples without champ", () => {
  it("are sent as « - » and labelled", () => {
    expect(tupleKey([])).toBe("-")
    expect(tupleLabel([])).toBe("aucun champ")
    expect(tupleKey(["latitude", "longitude"])).toBe("latitude,longitude")
  })
})
