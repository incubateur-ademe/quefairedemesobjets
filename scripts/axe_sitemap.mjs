// Runs axe on every page of a public sitemap and fails on any violation.
// Usage: node scripts/axe_sitemap.mjs [sitemap-url]
// AXE_LIMIT=20 scans only the first pages, to try the script out.
import { appendFileSync, writeFileSync } from "node:fs"
import { AxeBuilder } from "@axe-core/playwright"
import { chromium } from "@playwright/test"

const SITEMAP = process.argv[2] ?? "https://quefairedemesdechets.ademe.fr/sitemap.xml"
const HOST = new URL(SITEMAP).host
const LIMIT = Number(process.env.AXE_LIMIT) || Infinity
const WORKERS = 4
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
const EXAMPLES_PER_RULE = 5

async function sitemapUrls(url) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`)
  const xml = await response.text()
  const locs = [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) =>
    match[1].replaceAll("&amp;", "&"),
  )
  if (!xml.includes("<sitemapindex")) return locs
  return (await Promise.all(locs.map(sitemapUrls))).flat()
}

function sameSitePages(urls) {
  const pages = urls
    .map((url) => new URL(url))
    .filter((url) => url.host === HOST)
    .map((url) => `https://${url.host}${url.pathname}${url.search}`)
  return [...new Set(pages)].slice(0, LIMIT)
}

async function scan(context, url) {
  const page = await context.newPage()
  try {
    const response = await page.goto(url, { waitUntil: "load" })
    if (!response?.ok()) throw new Error(`HTTP ${response?.status()}`)
    const { violations } = await new AxeBuilder({ page })
      .exclude("[data-disable-axe]")
      .exclude('iframe[src*="impactco2.fr"]')
      .withTags(WCAG_TAGS)
      .analyze()
    return { url, violations }
  } catch (error) {
    return { url, violations: [], error: String(error.message ?? error) }
  } finally {
    await page.close()
  }
}

function summarize(results) {
  const rules = new Map()
  for (const { url, violations } of results) {
    for (const violation of violations) {
      const rule = rules.get(violation.id) ?? { ...violation, pages: [] }
      rule.pages.push(url)
      rules.set(violation.id, rule)
    }
  }
  const errors = results.filter((result) => result.error)
  const lines = [
    `# Axe : ${results.length} pages, ${rules.size} règles en défaut, ${errors.length} pages en erreur`,
  ]
  for (const rule of [...rules.values()].sort((a, b) => b.pages.length - a.pages.length)) {
    lines.push(
      "",
      `## ${rule.id} (${rule.impact}) : ${rule.pages.length} pages`,
      `${rule.help} ([détail](${rule.helpUrl}))`,
      `Exemple : \`${rule.nodes[0].target.join(" ")}\``,
      ...rule.pages.slice(0, EXAMPLES_PER_RULE).map((url) => `- ${url}`),
    )
  }
  if (errors.length) {
    lines.push("", "## Pages en erreur", ...errors.map((e) => `- ${e.url} : ${e.error}`))
  }
  return { failed: rules.size + errors.length > 0, markdown: lines.join("\n") + "\n" }
}

const pages = sameSitePages(await sitemapUrls(SITEMAP))
const browser = await chromium.launch()
const context = await browser.newContext()
// Third parties (analytics, error tracking) must not see these visits.
await context.route(
  (url) => url.host !== HOST,
  (route) => route.abort(),
)

const results = []
let next = 0
await Promise.all(
  Array.from({ length: WORKERS }, async () => {
    while (next < pages.length) results.push(await scan(context, pages[next++]))
  }),
)
await browser.close()

const { failed, markdown } = summarize(results)
writeFileSync("axe-report.json", JSON.stringify(results, null, 2))
console.log(markdown)
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, markdown)
process.exit(failed ? 1 : 0)
