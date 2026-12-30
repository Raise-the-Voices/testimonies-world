# Frontend — Testimonies.world

SvelteKit 2 + Svelte 5 app, served under `/testimonies/`.

The main project README is at [`../README.md`](../README.md) — stack and data model live there. Deployment is in [`../docs/operations.md`](../docs/operations.md). This README covers frontend-only concerns: setup, scripts, environment, architecture, and the API client.

---

## Requirements

- **Node 22.18+** (`.npmrc` sets `engine-strict=true`; npm refuses to install otherwise).
- **npm** (ships with Node 22).

The pages need a backend for their data. The dev server passes `/testimonies/api/*`, `/testimonies/accounts/*` and `/testimonies/public-media/*` on to it.

---

## Install

```bash
cd frontend
npm ci
```

First install, or after any change to `package.json` / `package-lock.json`.

---

## Run locally

```bash
PUBLIC_BASE_PATH=/testimonies npm run dev -- --host 127.0.0.1 --port 3040
```

- `PUBLIC_BASE_PATH=/testimonies` — the same base path as the live site.
- Open <http://localhost:3040/testimonies/>.

Start the backend first, on `http://127.0.0.1:8040` (see the main README). `VITE_API_PROXY_TARGET` chooses another one. Do not point it at the live site: what you enter would be real.

---

## Environment variables

| Variable | Used at | Default | Purpose |
|---|---|---|---|
| `PUBLIC_BASE_PATH` | build (`svelte.config.js`) | `frontend/.env.production` | SvelteKit `paths.base`. Single source of truth; CI exports it from `.env.production` before `npm run build`, and the systemd unit reads it via `EnvironmentFile=`. |
| `ORIGIN` | prod server (`build/index.js`) | — | CSRF / cookie scoping. Must match the public origin (`https://cases.raisethevoices.org` in prod). |
| `VITE_API_PROXY_TARGET` | dev (`vite.config.ts`) | `http://127.0.0.1:8040` | The backend the dev server passes requests on to. |

`PUBLIC_*` vars are inlined into the client bundle at build time. Non-`PUBLIC` server-only vars go through `$env/dynamic/private`.

The frontend sends nothing to Sentry or any other outside service.

---

## Scripts

```bash
npm run dev              # vite dev server
npm run build            # production build → ./build/
npm run preview          # serve ./build/ locally for smoke testing
npm start                # node build/index.js — prod server (used by systemd rtv-cases-frontend)
npm run check            # svelte-check (TypeScript + Svelte diagnostics)
npm run test             # vitest unit tests
npm run test:watch       # vitest in watch mode
npm run gen:api          # regenerate src/lib/api/generated/ from ../openapi.yml
npm run gen:api:check    # CI drift gate — fails if regen would change a committed file
npm run audit:lh         # lighthouse against running dev server
npm run audit:lh:build   # lighthouse against built bundle (preview server)
```

E2E tests live in `tests/` and run via Playwright separately — see [`playwright.config.ts`](playwright.config.ts).

---

## Architecture

```
frontend/
├── src/
│   ├── routes/              File-based routing (SvelteKit)
│   ├── lib/                 Components, stores, API client, helpers
│   ├── app.css              Design system tokens (single source of truth)
│   ├── app.html             HTML shell
│   ├── app.d.ts             Type ambient declarations
│   ├── hooks.server.ts      Error logging on the server
│   └── hooks.client.ts      Error logging in the browser
├── static/                  Static assets (favicon, etc.)
├── tests/                   Playwright E2E specs
├── playwright.config.ts
├── svelte.config.js         adapter-node + paths.base
├── vite.config.ts           Dev proxy + allowedHosts
├── orval.config.ts          OpenAPI → TypeScript codegen
├── tsconfig.json
└── package.json
```

### Routes (`src/routes/`)

File-based; `+page.svelte` is a page, `+page.ts` is its data loader, `+layout.svelte` wraps children, `+error.svelte` is the error boundary.

```
/                          home / landing
/casework/                 CaseworkRecord CRUD (advocate)
/contacts/                 Contacts (advocate)
/dashboard/                Operator dashboard
/dashboard/audit-logs/    Sensitive-data access log
/notifications/            In-app notifications
/persons/                  Cases catalog (search/filter/cards-vs-list)
/persons/[id]/             Case detail
/persons/[id]/edit/        Edit case
/persons/[id]/report/      Add a Report to the case
/reports/                  Reports CRUD
/settings/                 User settings
/statistics/               Stats dashboards
/submit/                   Submit-a-case intake
/testimonials/             Published testimonials list
/testimonials/[id]/        Testimonial detail
/testimonials/new/         Compose new testimonial
/watchdog/                 Watchdog surface
```

### `src/lib/` layout

- **Components** (`*.svelte`) — UI primitives and composite widgets: `Modal`, `Toast`, `StatusBadge`, `PersonCard`, `ViewToggle`, `FilterToolbar`, `ReportForm`, `TestimonialForm`, `MediaUploadModal`, `Icon`, etc.
- **API client** (`api/`) — see [API client](#api-client) below.
- **Schemas** (`schemas/`) — Zod schemas that check the forms before they are sent.
- **Stores / state** — Svelte 5 runes-based modules: `session.ts`, `toast.ts`, `notification.ts`, `formError.ts`, `formFocus.ts`, `dataLoader.svelte.ts`.
- **Utilities** — `sanitize.ts` (user text), `submitDraft.ts` (auto-save drafts), `statusPresentation.ts`, `debounce.ts`, `types.ts`.
- **Assets** (`assets/`) — fonts, images, anything bundled.

### Design system

All visual tokens (colors, radii, shadows, spacing, motion) live in `src/app.css` `:root`. Components reference them via `var(--…)` — never hardcode. `prefers-reduced-motion: reduce` is respected globally.

---

## API client

The client is **generated** from `../openapi.yml` (the Django backend's OpenAPI schema) using [orval](https://orval.dev/). Do not edit generated files by hand — re-run `npm run gen:api`.

```bash
npm run gen:api           # regenerate src/lib/api/generated/
npm run gen:api:check    # CI: fails if regen would change committed output
```

The pipeline:

1. `manage.py spectacular` (in the backend) dumps `../openapi.yml`.
2. orval reads it and writes `src/lib/api/generated/endpoints.ts` + `endpoints.schemas.ts` (TypeScript types + Zod schemas per endpoint family).
3. `scripts/fix-orval-order.js` reorders declarations so forward references don't break strict TS.
4. Every generated function calls the `fetcher` in [`src/lib/api/mutator.ts`](src/lib/api/mutator.ts). The mutator handles:
   - Forwarding session cookies (credentials).
   - Forwarding CSRF token on non-GET methods (`X-CSRFToken` from `csrftoken` cookie).
   - Prepending `base` (PUBLIC_BASE_PATH) to every URL — required for the `/testimonies/` sub-path deploy.
   - Returning the parsed body, or throwing an `ApiError`. It uses the same `request()` as `src/lib/api.ts`.

Custom error handling lives in `src/lib/api/errors.ts` + `handleError.ts`.

When you change a serializer in the backend:

1. Run the backend's `manage.py spectacular` (or rely on CI to flag drift).
2. Run `npm run gen:api` locally.
3. Fix any type errors in the consuming code.
4. Commit `openapi.yml` + the regenerated `src/lib/api/generated/` together.

---

## Production build

```bash
PUBLIC_BASE_PATH=/testimonies npm run build
PORT=3000 HOST=127.0.0.1 ORIGIN=http://127.0.0.1:3000 npm start
```

The deploy workflow does the build, with `PUBLIC_BASE_PATH` from `.env.production`. The systemd unit reads the same file and sets `ORIGIN` to the public address, which SvelteKit compares when a form is sent. nginx serves the files of `build/client/testimonies/` from `/var/www/cases/`.

---

## Testing

```bash
npm run test                 # unit tests (vitest)
npm run test:watch           # unit tests in watch mode
npm run check                # type-check (svelte-check)
npm run gen:api:check        # API drift gate (CI)
npm run audit:lh:build       # lighthouse audit against built bundle
```

E2E (Playwright) — see [`playwright.config.ts`](playwright.config.ts) and [`tests/`](tests/). Run them only against a local site: they fill in and submit forms.

---

## Conventions

- **No hardcoded paths or IDs.** All paths flow through `$app/paths` (or the generated orval client's `base`).
- **No raw `fetch` in components.** Use the generated API client so CSRF, cookies, and error handling stay consistent.
- **User text stays plain text.** Render it with `{value}`, which Svelte escapes, never with `{@html}`. `sanitizeText` in `src/lib/sanitize.ts` turns a missing value into an empty string.
- **New packages go into `devDependencies`.** The build includes those. A package in `dependencies` stays outside the build, and the server has no `node_modules`. CI starts the build without them.
- **Status / type enums** are mirrored from `backend/cases/models.py`. When the backend adds a value, update `statusPresentation.ts` + any UI badge map in the consuming component.