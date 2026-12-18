# Cookie consent (tarteaucitron)

The consent banner is rendered by `templates/ui/analytics/consent.html`. It is shown only when `use_tarteaucitron` is checked in the Wagtail settings « Scripts personnalisés » (`CustomScriptsSettings`, from Sites Conformes), and never inside an iframe.

## PostHog persistence

| Visitor's choice           | PostHog persistence     | Lifetime                 |
| -------------------------- | ----------------------- | ------------------------ |
| No answer, refusal, iframe | `sessionStorage`        | until the tab is closed  |
| Accepted                   | `localStorage` + cookie | 183 days, as the consent |

Without consent, visits are still measured anonymously, as before the banner. Accepting keeps the same identifier, moved to a cookie, so a journey can be followed across visits. Withdrawing the consent goes back to `sessionStorage` and removes the cookie. The switch lives in `controllers/shared/analytics.ts`, which listens to the `posthogqf_allowed` / `posthogqf_disallowed` events of tarteaucitron.

## Texts

The texts of the banner and of the panel are editable in the Wagtail settings « Consentement aux cookies » (`qfdmd.ConsentSettings`). They are plain text: HTML is escaped.

- The banner text, the optional text at the top of the panel and the text of the mandatory cookies line replace tarteaucitron's `alertBigPrivacy`, `disclaimer` and `mandatoryText` through `tarteaucitronCustomText`.
- Each service has its own name and description (`posthog_name`, `posthog_description`). tarteaucitron has no description per service: `templates/ui/analytics/consent.html` adds it under the service name when the panel opens (`tac.open_panel`), and links the Allow and Deny buttons to it with `aria-describedby`.

A new service needs code anyway (its tarteaucitron entry, and what it does once allowed): add its fields to `ConsentSettings` and its entry to `ConsentSettings.services()` at the same time.

Any change to these texts should stay in line with the « Données personnelles » page.
