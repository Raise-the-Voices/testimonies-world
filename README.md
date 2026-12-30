<div align="center">
  <img src="docs/assets/banner.png" alt="Testimonies.world" width="820">
</div>

<div align="center">

**[Live app](https://cases.raisethevoices.org/testimonies/)** · **[API schema](https://cases.raisethevoices.org/testimonies/api/schema/)** · **[Source](https://github.com/Raise-the-Voices/testimonies-world)** · **[Raise the Voices](https://raisethevoices.org/)**

[![CI](https://img.shields.io/github/actions/workflow/status/Raise-the-Voices/testimonies-world/ci.yml?branch=main&label=CI&color=25646a)](https://github.com/Raise-the-Voices/testimonies-world/actions/workflows/ci.yml)
[![Django](https://img.shields.io/badge/Django-6.0-25646a?style=flat-square)](backend/requirements.txt)
[![SvelteKit](https://img.shields.io/badge/SvelteKit-2.70-25646a?style=flat-square)](frontend/package.json)
[![Python](https://img.shields.io/badge/Python-3.12-25646a?style=flat-square)](backend/requirements.txt)
[![DRF](https://img.shields.io/badge/DRF-3.18-25646a?style=flat-square)](backend/requirements.txt)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-25646a?style=flat-square)](backend/testimonies/settings.py)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.9-25646a?style=flat-square)](frontend/package.json)
[![OpenAPI](https://img.shields.io/badge/OpenAPI-schema-25646a?style=flat-square)](openapi.yml)

</div>

<div align="center" style="background-color:#f4f7f6;border:1px solid #e2e8f0;padding:12px">

**218 cases recorded** &nbsp;·&nbsp; **208 published** &nbsp;·&nbsp; **25 countries** &nbsp;·&nbsp; **80 disappeared** &nbsp;·&nbsp; **14 detained** &nbsp;·&nbsp; **25 published testimonials**

</div>

---

<h2 style="color:#25646a">What this is</h2>

A record of one person's case, and the advocacy that followed it.

Cases of enforced disappearance, arbitrary detention, restricted rights and
statelessness are usually scattered: a news clipping, a court filing, a
family member's account, a lawyer's file. They get separated, and they get
forgotten. Testimonies.world keeps them attached to a single **Person** record
so the file grows over time instead of dissolving.

A case can be opened with three lines: a name, a country, a status. Everything
else can arrive later, as a dated **Report** attached to the same person, with
its own source and its own verification level. Nothing has to be complete on
day one.

The platform is operated by [Raise the Voices](https://raisethevoices.org/),
modeled on [shahit.biz](https://shahit.biz/), and built for human-rights
volunteers and caseworkers who are doing this alongside their day jobs.

<h2 style="color:#25646a">Who it is for</h2>

<table>
  <thead>
    <tr>
      <th style="background-color:#25646a;color:#fafafa;text-align:left">Role</th>
      <th style="background-color:#25646a;color:#fafafa;text-align:left">What they can do</th>
    </tr>
  </thead>
  <tbody>
    <tr><td><b>Public</b></td><td>Read published cases, public reports, published testimonials</td></tr>
    <tr><td><b>Volunteer</b></td><td>Open and edit cases, add reports, attach and see restricted media, draft testimonials, record what a family allows and make it stricter, make a report private or a file less visible. Show a file to more people only when they uploaded it. Cannot delete cases or make a private report public again</td></tr>
    <tr><td><b>Advocate</b></td><td>Also casework records, contacts, family links, sensitive media, review and publish testimonials, read review notes, make a family's answers less strict, make a private report public, show any file to more people</td></tr>
    <tr><td><b>Admin</b></td><td>Everything, including deleting cases, audit logs and users</td></tr>
  </tbody>
</table>

Roles are Django groups (`Volunteer`, `Advocate`, `Admin`) plus `is_staff`,
defined in `backend/cases/roles.py`. Signing in alone grants nothing. The
backend decides; the pages only hide what the API would refuse anyway.

<h2 style="color:#25646a">How a case moves</h2>

1. **Open the case.** A volunteer records the person: name, country, status,
   rough location. A precise location, medical notes and reporter identity
   are stored but never leave the server for anyone without the role.
2. **Attach reports.** Each report is one dated update with a narrative and
   a source type (`firsthand`, `secondhand`, `news`, `document`). A case
   accumulates one, then five, then forty.
3. **Work the case.** Casework records track what was actually done (a legal
   filing, a letter, media engagement, an investigation) and notify
   advocates when something changes.
4. **Publish a testimonial.** When a family wants the story told publicly, an
   advocate publishes it with the source identity encrypted and the location
   coarsened to whatever the family consented to.

<h2 style="color:#25646a">The screens</h2>

<p align="center"><b style="color:#25646a">Landing</b>: platform totals, and the four ways to contribute</p>
<p align="center"><img src="docs/assets/landing.png" alt="Landing page, platform totals and how to help" width="830"></p>

<p align="center"><b style="color:#25646a">Cases</b>: the searchable catalog of published cases</p>
<p align="center"><img src="docs/assets/cases.png" alt="Case catalog with search, status, country and activity filters" width="1000"></p>

<p align="center"><b style="color:#25646a">Case detail</b>: one person: summary, dated reports, media, and the record's own metadata</p>
<p align="center"><img src="docs/assets/case-detail.png" alt="Case detail page" width="1000"></p>

<p align="center"><b style="color:#25646a">Statistics</b>: cases broken down by category and by medical condition</p>
<p align="center"><img src="docs/assets/statistics.png" alt="Statistics by category and by medical status" width="1000"></p>

<p align="center"><b style="color:#25646a">Testimonials</b>: the published archive</p>
<p align="center"><img src="docs/assets/testimonials.png" alt="Testimonials list" width="1000"></p>

<p align="center"><b style="color:#25646a">Published testimonial</b>: the public artifact, with the privacy rules stated on the page itself</p>
<p align="center"><img src="docs/assets/testimonial-detail.png" alt="Published testimonial page" width="900"></p>

Every image above is a real screenshot of the running app. Regenerate them
with:

```bash
cd frontend
npm run dev -- --host 127.0.0.1 --port 3040   # dev server
node scripts/capture-readme-screenshots.mjs    # → docs/assets/*.png
node scripts/capture-readme-banner.mjs         # → docs/assets/banner.png
```

<h2 style="color:#25646a">What stays private</h2>

<div style="background-color:#f4f7f6;border-left:4px solid #25646a;padding:12px 16px">

**What the family decided**: how much of the name, the place and the photo is
shown, and whether the case is published at all, follows the answers recorded on
the case. The rules are in one file, `backend/cases/publication.py`. The answers
are recorded in the Django admin, in the person form under "What the family
allows us to publish". A volunteer cannot make them less strict.

**Private fields**: medical notes, exact locations and who reported are left out
of every public answer. The public API sends a fixed list of allowed fields.

**Internal**: `risk_level`, `risk_concerns`, `internal_notes`. Advocate and
staff only, because risk metadata can expose a source to retaliation.

**Media**: three tiers. `public` is anyone. `restricted` needs the Volunteer role.
`sensitive` needs Advocate or staff. A file marked public is only public while its
case and report are. Public photos are copies without hidden data such as the
place a photo was taken. Videos and documents are published exactly as uploaded
and can contain the place, the author and the device. Anyone who may edit a file
can make it less visible; showing it to more people is for whoever uploaded it,
Advocates and staff.

**Testimonials**: `source` and `precise_location` are Fernet-encrypted in the
database. They are read through separate endpoints
(`/api/testimonials/{id}/source/`, `/api/testimonials/{id}/precise_location/`)
that are not part of the public serializer, so the URL is the security
boundary, and every read writes an audit row.

**Audit**: every create, update, view, download and delete on a sensitive
record writes an `AuditLog` row with user, target, action and IP address.

</div>

<h2 style="color:#25646a">Run it locally</h2>

Two processes: Django on `:8040`, SvelteKit on `:3040`.

```bash
# Backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env      # then set SECRET_KEY, DEBUG=True and your own
                          # database: PG_*, or USE_SQLITE=True
../scripts/gen-dev-key.sh # prints TESTIMONIALS_FERNET_KEY for .env
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver 127.0.0.1:8040

# Frontend (second shell)
cd frontend
npm ci
PUBLIC_BASE_PATH=/testimonies npm run dev -- --host 127.0.0.1 --port 3040
```

Open <http://localhost:3040/testimonies/>. Never use the live database for
development.

The Vite dev server passes `/testimonies/api/*` on to the backend on
`127.0.0.1:8040`, so start the backend first. `VITE_API_PROXY_TARGET` chooses
another one. Do not point it at the live site: what you enter would be real.

On the server:

```bash
sudo systemctl start rtv-cases-backend rtv-cases-frontend
sudo journalctl -u rtv-cases-backend -f
```

<h2 style="color:#25646a">Repository layout</h2>

```
testimonies-world/
├── backend/
│   ├── cases/               Person, Report, Media, Source, CaseEvent,
│   │                        CaseUpdate, FamilyRelationship, AuditLog,
│   │                        CaseCategory, Testimonial, TestimonialTag
│   │   └── testimonials/    Encryption, permissions, export contract, workflow
│   ├── casework/            CaseworkRecord, Notification, UserPreference
│   ├── contacts/            Contact, always private
│   └── testimonies/         Settings, URLs, WSGI/ASGI, healthz
├── frontend/
│   ├── src/routes/          Pages (file-based routing)
│   ├── src/lib/             Components, stores, API client
│   ├── src/app.css          Design tokens, single source of truth
│   └── scripts/             OpenAPI codegen, README capture scripts
├── scripts/                 deploy.sh, backup_db.sh, nginx, systemd, docker
├── docs/assets/             README screenshots and banner
├── .github/workflows/       ci.yml, audit.yml, deploy.yml
├── openapi.yml              Generated from drf-spectacular, checked in
├── docs/operations.md       Deploy, rollback, backup, restore, secrets
└── CLAUDE.md                Project facts for contributors and tools
```

<h2 style="color:#25646a">Contributing</h2>

Read [`CLAUDE.md`](CLAUDE.md) first. It is short.

- Work on a branch (`feat/`, `fix/`, `docs/`, `chore/`), never on `main`.
- Conventional commits, one logical change per commit.
- A PR to `main` needs green CI. The four required checks are
  listed in [`docs/operations.md`](docs/operations.md#github-settings).
- Run `npm run check` and `npm run test` before pushing; run the Django suite
  if you touched the backend.
- No credentials in the repo, in a diff, or in chat.

---

<h2 style="color:#25646a">Technical reference</h2>

Everything below is for people working on the code. The sections collapse.

<details>
<summary><b>Stack and versions</b></summary>

| Layer | Version | Notes |
|---|---|---|
| Python | 3.12 | Virtualenv at `backend/.venv` |
| Django | 6.0 | `testimonies.settings`, fail-closed `SECRET_KEY` / `ALLOWED_HOSTS` |
| DRF | 3.18.3 | `SessionAuthentication`, `IsAuthenticatedOrReadOnly` default |
| django-filter | 25.1 | `DjangoFilterBackend` + `SearchFilter` + `OrderingFilter` |
| django-allauth | 65.23.3 | Google OAuth in production |
| drf-spectacular | 0.28.0 | Generates `openapi.yml`; Swagger/Redoc are dev-only |
| cryptography | 50.0.1 | Fernet for testimonial source + precise location |
| gunicorn | 23.0.0 | 2 workers, journald via `StandardOutput=journal` |
| SvelteKit | 2.70.4 | `adapter-node` 5.5.8 |
| Svelte | 5.57.1 | Runes |
| Vite | 7.3.8 | Dev proxy `/testimonies/api` → backend |
| TypeScript | 5.9.3 | `strict` |
| Vitest | 5.1.2 | Unit tests |
| Playwright | 1.63.0 | E2E tests, not part of CI |
| orval | 7.21.0 | OpenAPI → TypeScript client + Zod schemas |
| PostgreSQL | 16 | `testimonies_world`, on its own server |

Ports: Django `8040`, SvelteKit dev `3040`, SvelteKit prod `3000`, Postgres
`5432` (remote), Redis `6379`.

</details>

<details>
<summary><b>Data model</b></summary>

`Person` is the centre. Everything else hangs off a person, or off a report.

**`Person`** (56 fields): identity (`name`, `legal_name`, `aliases`,
`country`, `ethnicity`, `gender`, `date_of_birth`), status (`current_status`,
`current_status_date`, `current_status_source`, `current_status_verification`),
medical (`medical_status`, `medical_notes`), location (`rough_location`,
`precise_location`, `district`, `province`, `last_known_date`), narrative
(`summary_narrative`, `public_summary`), classification (`categories`,
`quality_tier`, `is_published`), publication consent
(`public_identity_level`, `public_location_level`, `photograph_public`,
`consent_public_publication`), verification (`verification_level`,
`public_verification_level`), provenance (`authoritative_source`,
`authoritative_url`, `case_received_date`, `case_received_by`,
`case_source_types`, `duplicate_check`, `duplicate_of`), citation
(`public_reference`, a human-readable reference such as `ED-2026-0042`,
unique, blank until the case has one), and audit (`created_by`, `created_at`,
`updated_at`, `case_id`).

`current_status`: `detained`, `disappeared`, `restricted_movement`, `released`,
`deceased`, `unknown`, `stateless`, `rights_restricted`,
`ongoing_enforced_disappearance`, `found_alive`.

`medical_status`: `unknown`, `healthy`, `health_concerns`, `critical`,
`deceased`.

`quality_tier`: `1` strong evidence, `2` average, `3` weak.

**`Report`** (79 fields): the chronological update. `person`, `source_type`,
`source_attribution`, `reporter_name`, `reporter_contact`, `date_start`,
`date_end`, `rough_location`, `precise_location`, `narrative`,
`suspected_reason`, `official_reason`, `is_private`, plus the case-file
sections: incident, detention, primary/additional sources and consistency,
legal (FIR, court case, commission complaint), official response, the
abduction block (`date_of_abduction`, `time_of_abduction`,
`place_of_abduction`, `abductors`), verification ladder, risk assessment, and
the 14-field QC checklist.

`source_type`: `firsthand`, `secondhand`, `news`, `document`.

**`Media`**: `person` or `report`, `file` or `url`, `media_type`
(`photo`, `document`, `video`, `link`), `visibility` (`public`, `restricted`,
`sensitive`), `description`, `evidence_kind`, `evidence_status`,
`evidence_reference_number`.

**`Source`**: a source attached to a report: `source_type`,
`source_attribution`, `date_start`, `narrative`, `is_private`.

**`Testimonial`** (39 fields): `title`, `slug`, `language`, `country`,
`region`, `incident_date`, `incident_types`, `summary`, `narrative`,
`outcome`, `source_visibility`, `source_encrypted`, `public_source_label`,
`location_visibility`, `precise_location_encrypted`,
`public_location_display`, `family_protected`, `contact_protected`, `status`,
`verification_level`, `tags`, `schema_version`, plus the workflow stamps.

**Also**: `CaseCategory` (taxonomy, M2M), `FamilyRelationship` (typed link
between two people), `CaseEvent` (timeline), `CaseUpdate` (new information
and status change), `AuditLog` (`user`, `action`, `target_type`,
`target_id`, `details`, `ip_address`, `timestamp`), `CaseworkRecord`
(`persons` M2M, `action_type`, `description`, `date`, `performed_by`,
`status`, `next_steps`, `notes`), `Notification`, `UserPreference`,
`Contact` (always private), `PreApprovedEmail`, `TestimonialTag`.

</details>

<details>
<summary><b>API surface</b></summary>

Generated by drf-spectacular into [`openapi.yml`](openapi.yml) and
regenerated into a typed client with `npm run gen:api`.

| Resource | Endpoints |
|---|---|
| Persons | `GET/POST /api/persons/`, `GET/PUT/PATCH/DELETE /api/persons/{id}/`, `GET /api/persons/statistics/`, `/countries/`, `/watchdog/`, `/attention/`, `/{id}/related/` |
| Reports | `GET/POST /api/reports/`, `GET/PUT/PATCH/DELETE /api/reports/{id}/`, `PUT/PATCH /api/reports/{id}/internal/` |
| Media | `GET/POST /api/media/`, `GET/PUT/PATCH/DELETE /api/media/{id}/` |
| Sources | `GET/POST /api/sources/`, `GET/PUT/PATCH/DELETE /api/sources/{id}/` |
| Categories | `GET /api/categories/`, `/{id}/` |
| Relationships | `GET/POST /api/relationships/`, `/{id}/` |
| Casework | `GET/POST /api/casework/`, `/{id}/` |
| Notifications | `GET /api/notifications/`, `/{id}/`, `/{id}/read/`, `/read-all/`, `/unread-count/` |
| Preferences | `GET/POST /api/preferences/`, `/{id}/` |
| Contacts | `GET/POST /api/contacts/`, `/{id}/` |
| Audit logs | `GET /api/audit-logs/`, `/{id}/` (staff only) |
| Dashboard | `GET /api/dashboard/` (role-scoped aggregator) |
| Testimonials | `GET/POST /api/testimonials/`, `/{id}/`, `/{id}/submit/`, `/{id}/approve/`, `/{id}/reject/`, `/{id}/archive/`, `/{id}/source/`, `/{id}/precise_location/` |
| Testimonial tags | `GET/POST /api/testimonial-tags/`, `/{id}/` |
| Session | `GET /api/session/` returns groups, `is_staff`, email |
| Schema | `GET /api/schema/`, `/schema/swagger-ui/`, `/schema/redoc/` |
| Other | `GET /healthz` (gunicorn only, not public), `/accounts/` (allauth), `/admin/` |

Auth is Django session cookie (`sessionid`). Pagination is
`PageNumberPagination` with `PAGE_SIZE = 10`; list endpoints accept
`page_size`. Rate limits are applied to reads and authenticated writes.

**`GET /api/persons/attention/`** is the list of cases that need a voice, for
dashboards of other apps. It needs no sign-in (read access is open, as for
`/api/persons/`).

- Shape: `{"count": N, "entries": [...]}`. `count` is every qualifying case,
  whatever the limit.
- Which cases: published, and not `released` or `deceased`.
- Order: the case that has gone longest without a *public* report first. A case
  with no public report comes first of all (`days_since_last_report` is `null`).
  Ties go by `id`.
- `?limit=N` returns at most N entries. Without it, or with a value below 1 or
  not a number, every qualifying case is returned.
- Entry keys: `id`, `display_name`, `status`, `status_label`, `location`
  (`country`, `display`, `precision`; `null` when the case withholds it),
  `days_since_last_report` (integer or `null`), `severity` (`ok`, `warn` from
  30 days, `serious` from 90 days or no report) and `withheld`.
- The name and the location are the public Case Information Card's: they follow
  `public_identity_level` and `public_location_level`, and a blank level
  publishes what the public case page does. The precise location, the aliases
  and the date of birth are never in it.

</details>

<details>
<summary><b>Privacy model</b></summary>

**What the public sees of a case**: `backend/cases/publication.py`. The answers on
the case decide: `public_identity_level`, `public_location_level`,
`photograph_public`, `consent_public_publication` and
`information_restricted_from_publication`. A blank answer is no decision and
shows what a published case always showed. The API, the card, search, sorting,
the attention list and the folder of a file all follow the same rules.

**Fields**: visitors get the fields in `PUBLIC_PERSON_FIELDS`,
`PUBLIC_REPORT_FIELDS` and `PUBLIC_MEDIA_FIELDS`, so a new field stays private
until someone adds it. Risk notes and internal notes of a report are for
Advocates and staff only: they could expose a source to retaliation.

**Rows**: `backend/cases/visibility.py`. An unpublished case, a private report, and
a report whose review says *internal only* or *do not publish* are for the team.

**Files**: `public`, `restricted` and `sensitive`, in three folders. nginx serves
only `public_media` itself. `backend/cases/files.py` puts a file there only while
its case, its report and the family's answers allow it, and images only as copies
without hidden data. Everything else goes through `MediaDownloadView`, which
checks the row and records sensitive downloads.

**Testimonial encryption**: `source` and `precise_location` are Fernet
(AES-128-CBC + HMAC) at the field level. The key lives in
`settings.TESTIMONIALS_FERNET_KEY`; there is no development fallback, so a
missing key raises `ImproperlyConfigured` at first use regardless of `DEBUG`.

**Error handling**: 404 and 500 return a stable JSON envelope with no path,
query string or traceback. The real traceback goes to journald and Sentry.
Every response carries a `request_id` an operator can grep by.

</details>

<details>
<summary><b>Frontend routes</b></summary>

| Path | Page | Access |
|---|---|---|
| `/` | Landing: platform totals, how to help | Public |
| `/persons` | Case catalog: search, filters, cards or list | Public |
| `/persons/[id]` | Case detail: summary, reports, media, metadata | Public |
| `/persons/[id]/edit` | Edit a case | Volunteer |
| `/persons/[id]/report` | Add a report to a case | Volunteer |
| `/submit` | Submit a case | Volunteer |
| `/reports` | Reports list | Volunteer |
| `/testimonials` | Published testimonials | Public |
| `/testimonials/[id]` | Testimonial detail | Public |
| `/testimonials/new` | Compose a testimonial | Volunteer |
| `/testimonials/[id]/edit` | Edit a testimonial | Author / Advocate |
| `/statistics` | Aggregate statistics and charts | Public |
| `/watchdog` | Cases needing attention: stale, no recent report | Public |
| `/dashboard` | Operator dashboard | Volunteer |
| `/dashboard/audit-logs` | Sensitive-data access log | Staff |
| `/notifications` | In-app notifications | Authenticated |
| `/casework`, `/casework/new` | Advocacy records | Advocate |
| `/contacts`, `/contacts/new` | Contacts | Advocate |
| `/settings` | User preferences | Authenticated |

Data loading is universal (`+page.ts`), so pages render populated HTML on the
first request. Skeleton loaders match the final layout; no bare "Loading…".

</details>

<details>
<summary><b>Design system</b></summary>

[`frontend/src/app.css`](frontend/src/app.css) is the single source of truth.
No hardcoded colours anywhere else.

| Token | Value | Used by |
|---|---|---|
| `--color-primary` | `#25646a` | Buttons, headings, stat numbers |
| `--color-primary-light` | `#477c81` | Hover on primary surfaces |
| `--color-bg` | `#f4f7f6` | Page background |
| `--color-surface` | `#f8fafb` | Catalog surfaces |
| `--color-bg-white` | `#fff` | Cards |
| `--color-text` | `#1a1a1a` | Body copy |
| `--color-text-muted` | `#666` | Secondary copy, labels |
| `--color-border-light` | `#e2e8f0` | Card borders |
| `--color-success` / `--color-danger` | `#2f855a` / `#d91616` | Status |
| `--radius-card` / `--radius-card-lg` / `--radius-input` | `8px` / `16px` / `10px` | Corners |
| `--shadow-card` | `0 1px 2px rgba(0,0,0,.04), 0 1px 3px rgba(0,0,0,.06)` | Elevation |
| `--transition-card` | `0.2s ease` | Card transitions |

Type is PT Sans, bundled via `@fontsource/pt-sans`, so there is no external font request.
Entrance animations (`fadeSlideUp`, `fadeSlideUpSmall`, `fade-in-stagger`) all
honour `prefers-reduced-motion: reduce`.

</details>

<details>
<summary><b>Notifications and email</b></summary>

Casework actions (create, update, done, seen by) create a Django
`Notification` row and, by default, an email to eligible advocates and staff.
A per-record 24-hour anti-spam rule lives in
[`backend/casework/notifications.py`](backend/casework/notifications.py).
Dispatch is wrapped in `transaction.on_commit` and pushed onto a daemon thread
so the request never blocks on SMTP.

Production mail goes through **Migadu** rather than a self-hosted Postfix.
Deliverability on our IP range is the risk that matters, not effort. In
development `EMAIL_BACKEND` is the console backend, so emails print to stdout.
The Django test runner overrides it to `locmem`, so tests assert on
`mail.outbox`.

`DEFAULT_FROM_EMAIL` must sit on the same domain as the Migadu mailbox, or
recipients see an "on behalf of" stamp that looks like phishing. SPF, DKIM and
DMARC records have to be published before the mailbox goes live or major
receivers silently file notifications as spam.

</details>

<details>
<summary><b>Development workflow</b></summary>

```bash
# Frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 3040
npm run check          # svelte-check
npm run test           # vitest
npm run build          # production build
npm run gen:api        # regenerate the OpenAPI client
npm run gen:api:check  # fail if the committed client drifted

# Backend
.venv/bin/python manage.py makemigrations
.venv/bin/python manage.py migrate
.venv/bin/python manage.py test
.venv/bin/python manage.py createsuperuser
```

`npm run gen:api:check` is the drift gate: it regenerates the client from the
live schema and fails if `frontend/src/lib/api/generated/` or `openapi.yml`
changed. CI runs it.

Gotchas worth knowing before you touch a deploy:

- `PUBLIC_BASE_PATH` is set at **both** build time and runtime. The build-time
  value is baked into asset URLs; the runtime value is SvelteKit's URL
  rewrite. Change one without the other and you get 404s on assets.
- The running Node server keeps the asset names of the build it started with.
  Restart it after a build, or pages ask for files that are gone.
- `SCRIPT_NAME` stays empty on the backend. gunicorn reads it too and would
  answer 500 to every request.

</details>

<details>
<summary><b>Deployment and backups</b></summary>

One server with nginx and systemd. TLS ends at the proxy in front of it; nginx
speaks plain HTTP and sends `X-Forwarded-Proto: https`. Using `$scheme` there
causes redirect loops.

When CI has passed on `main`, `.github/workflows/deploy.yml` builds the frontend
from that commit and runs `scripts/deploy.sh` on the server. The script checks
the server first, saves the current version, installs the new one and checks the
site. If a step fails, it puts the previous version back.

The database and the uploaded files are backed up every night on the same
server. A copy on another machine and encryption need settings that only the
owners can choose.

[`docs/operations.md`](docs/operations.md) has the commands for deploying,
going back, backup, restore, secrets and logs.

</details>

<details>
<summary><b>Docker files (not ready to use)</b></summary>

`docker-compose.yml`, the two Dockerfiles, `docker/` and `scripts/docker/` are
the start of a container setup. The live site does not use them, the images do
not build and the nginx file is not valid yet. Do not run the `prod-remote`
profile: its backend migrates the live database when it starts.

</details>

<details>
<summary><b>Tests</b></summary>

| Suite | Command |
|---|---|
| Backend (Django) | `cd backend && .venv/bin/python manage.py test` |
| Frontend (Vitest) | `cd frontend && npm test` |
| E2E (Playwright) | `cd frontend && npx playwright test`, only against a local site: the tests submit forms |

`tests_security.py` covers the privacy guarantees: that private fields are
absent from responses, that media tiers hold, that a volunteer cannot reach
an advocate-only endpoint, and that every sensitive access writes an audit
row.

</details>

<details>
<summary><b>Further reading</b></summary>

| Document | What it holds |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | Project facts: stack, commands, data model, permissions, privacy |
| [`docs/operations.md`](docs/operations.md) | Deploy, rollback, backup, restore, secrets, CI and server checks |
| [`frontend/README.md`](frontend/README.md) | Frontend design system and per-component notes |
| [`AUDIT_REPORT.md`](AUDIT_REPORT.md) | Security audit and its findings |
| [`UPGRADE_PLAN.md`](UPGRADE_PLAN.md) | Plan that followed the audit |
| [`docs/case-info-card-architecture.md`](docs/case-info-card-architecture.md) | Design of the case information card |
| [Live app](https://cases.raisethevoices.org/testimonies/) | The running platform |
| [Raise the Voices](https://raisethevoices.org/) | The organization behind it |

</details>

---

<div align="center">

**Testimonies.world**: a record of one person's case, and the advocacy that followed it.

[Raise the Voices](https://raisethevoices.org/). Every person matters.

</div>
