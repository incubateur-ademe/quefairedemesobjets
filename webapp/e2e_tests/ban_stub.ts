/**
 * Stand-in for the BAN geocoding API (data.geopf.fr/geocodage) during the e2e
 * tests, started by playwright.config.ts. It answers `/search/` and
 * `/reverse/` with the payloads recorded in `fixtures/ban/`, so the tests
 * neither wait for the BAN nor depend on what it returns today.
 *
 * - `/search/?q=`: the fixture named after the query (`10-rue-de-la-paix.json`
 *   for "10 rue de la paix"), also while the query is still being typed
 *   ("aur" → `auray.json`) or once it goes further ("rue de" → `rue.json`).
 * - `/reverse/?lat=&lon=`: the fixture whose first feature is nearest, within
 *   a few kilometres.
 *
 * Anything else gets an empty FeatureCollection, as the BAN does for an
 * address it does not know.
 */
import { readdirSync, readFileSync } from "node:fs"
import { createServer } from "node:http"
import path from "node:path"

const FIXTURES_DIRECTORY = path.join(import.meta.dirname, "fixtures", "ban")
const PORT = Number(process.env.BAN_STUB_PORT ?? 8887)
const REVERSE_MAX_DEGREES = 0.05

interface Feature {
  geometry: { coordinates: [longitude: number, latitude: number] }
}

interface FeatureCollection {
  type: "FeatureCollection"
  features: Feature[]
}

interface Fixture {
  slug: string
  payload: FeatureCollection
}

function loadFixtures(directory: string): Fixture[] {
  const folder = path.join(FIXTURES_DIRECTORY, directory)
  return readdirSync(folder)
    .filter((file) => file.endsWith(".json"))
    .map((file) => ({
      slug: path.basename(file, ".json"),
      payload: JSON.parse(
        readFileSync(path.join(folder, file), "utf8"),
      ) as FeatureCollection,
    }))
    .sort((a, b) => b.slug.length - a.slug.length)
}

const SEARCH_FIXTURES = loadFixtures("search")
const REVERSE_FIXTURES = loadFixtures("reverse")

function slugify(query: string): string {
  return query
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
}

function search(query: string): FeatureCollection | undefined {
  const slug = slugify(query)
  if (!slug) return undefined
  const fixture =
    SEARCH_FIXTURES.find((candidate) => candidate.slug === slug) ??
    SEARCH_FIXTURES.find((candidate) => candidate.slug.startsWith(slug)) ??
    SEARCH_FIXTURES.find((candidate) => slug.startsWith(candidate.slug))
  return fixture?.payload
}

function reverse(latitude: number, longitude: number): FeatureCollection | undefined {
  const distance = ({ payload }: Fixture): number => {
    const [featureLongitude, featureLatitude] = payload.features[0].geometry.coordinates
    return Math.hypot(featureLatitude - latitude, featureLongitude - longitude)
  }
  const [nearest] = REVERSE_FIXTURES.toSorted((a, b) => distance(a) - distance(b))
  return nearest && distance(nearest) <= REVERSE_MAX_DEGREES
    ? nearest.payload
    : undefined
}

function limited(payload: FeatureCollection, limit: number): FeatureCollection {
  return limit > 0
    ? { ...payload, features: payload.features.slice(0, limit) }
    : payload
}

const server = createServer((request, response) => {
  const url = new URL(request.url ?? "/", `http://${request.headers.host}`)
  const params = url.searchParams
  const endpoint = url.pathname.replace(/\/$/, "")

  let payload: FeatureCollection | undefined
  if (endpoint === "/search") {
    payload = search(params.get("q") ?? "")
  } else if (endpoint === "/reverse") {
    payload = reverse(Number(params.get("lat")), Number(params.get("lon")))
  } else {
    response.writeHead(404).end()
    return
  }

  if (!payload) {
    console.warn(`BAN stub: no fixture for ${url.pathname}${url.search}`)
    payload = { type: "FeatureCollection", features: [] }
  }
  response.writeHead(200, {
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
  })
  response.end(JSON.stringify(limited(payload, Number(params.get("limit")))))
})

server.listen(PORT, () => console.log(`BAN stub listening on port ${PORT}`))
