export async function initSentry(dsn: string, environment: string) {
  if (!dsn) return
  // Its own chunk: only downloaded when Sentry is configured.
  const Sentry = await import("@sentry/browser")
  Sentry.init({
    dsn,
    environment,
    tracesSampleRate: 0.01,
    integrations: [Sentry.browserTracingIntegration()],
  })
}
