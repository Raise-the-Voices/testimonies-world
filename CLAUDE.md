# Testimonies.world

Person-centered casework platform for people facing oppression — enforced disappearances, arbitrary detention, restricted rights, statelessness, and more. Modeled after shahit.biz, expanded globally.

## Stack
- **Backend**: Django 6.0 + DRF, gunicorn on :8040
- **Frontend**: SvelteKit (adapter-node) on :3000, dev server on :3040
- **Database**: PostgreSQL `testimonies_world` on its own server (`PG_HOST` in `backend/.env`)
- **Deployment**: merge to `main` → CI green → `.github/workflows/deploy.yml` runs `scripts/deploy.sh` on the server

## Operations
Deploy, rollback, backup, restore, secrets and CI are in `docs/operations.md`.
- `scripts/deploy.sh` returns to the previous version when a step fails, but does not undo migrations. A migration must work with the previous code.
- Files changed by hand on the server stop the deploy. Host settings go in `backend/.env`.
- `PG_HOST` has no default outside `DEBUG`: a command without it stops instead of reaching some database.
- After the first deploy with migration 0026 `manage.py repair_data` must be run once, see the runbook.
- `SCRIPT_NAME` stays empty in every environment: gunicorn reads it too and answers 500 to every request.
- A new top-level backend file or folder must be added to `PATHS` in `scripts/deploy.sh`, and a new Django route to `scripts/nginx/rtv-cases`.

## Live site
- URL: `cases.raisethevoices.org/testimonies/`
- Django admin: `cases.raisethevoices.org/testimonies/admin/` (ask an administrator for an account; never write credentials in this repository)
- API root: `cases.raisethevoices.org/testimonies/api/`

## Project structure
```
backend/               Django project
  testimonies/         Settings, URLs, WSGI
  cases/               Person, Report, Media, CaseCategory, FamilyRelationship,
                       AuditLog, Testimonial, TestimonialTag
  cases/testimonials/  Testimonials subpackage — encryption.py, permissions.py,
                       serializers.py, views.py, export.py, tests.py,
                       export_schema.json
  casework/            CaseworkRecord
  contacts/            Contact
  .venv/               Python virtualenv
  .env                 Environment config (not in git)
frontend/              SvelteKit project
  src/routes/          Pages
  src/lib/             Components, stores, API client
scripts/               Deploy, backup, nginx, systemd
docs/operations.md     Server runbook
```

## Key commands
```bash
# Backend, with a local database (never the live one)
backend/.venv/bin/python backend/manage.py runserver 127.0.0.1:8040
backend/.venv/bin/python backend/manage.py makemigrations
backend/.venv/bin/python backend/manage.py migrate

# Frontend
cd frontend
PUBLIC_BASE_PATH=/testimonies npm run dev -- --host 127.0.0.1 --port 3040

# Tests
cd backend && .venv/bin/python manage.py test
cd frontend && npm run check && npm test
npm run gen:api            # after an API change; commit the result
```

## Data model
- **Person**: the central record — name, country, status, medical status, location (rough=public, precise=private)
- **Report**: chronological updates on a person — source type, narrative, suspected/official reason, privacy flags
- **Media**: files/links with 3 visibility tiers (public, restricted, sensitive)
- **CaseworkRecord**: advocacy actions linked to persons
- **DisappearanceFile**: answers for the UN disappearance form, one per person (always private, advocates and staff only). `cases/un_files/form.py` fills the official Word form, which is only produced once every required answer and the family's consent are recorded. Nothing is emailed by the app
- **Contact**: people involved in cases (always private, access-controlled)
- **AuditLog**: tracks access to sensitive data
- **Testimonial** + **TestimonialTag**: publication-facing wrappers around cases (separate from raw casework). See "Testimonials" below.

## Permissions
Roles are groups, defined in `cases/roles.py`. Signing in alone grants nothing.
- Public: browse published persons, public reports/media
- Volunteer: enter/edit cases and reports, upload media, restricted media, **submit testimonial drafts**. Can make a report private or a file less visible, but cannot make a private report public again, and shows a file to more people only when they uploaded it
- Advocate: also casework, contacts, family links, sensitive media, **review / publish testimonials, read review notes, decrypt source identities**, make private reports public, show any file to more people
- Admin (staff): everything including deleting cases and audit logs
- Review notes of a testimonial: its author, Advocates and staff only

## Privacy model
- `cases/publication.py` decides what of a case the public sees. It follows the family's answers (identity and location level, photograph, consent, restrictions). Every public surface asks it; each rule exists for a loaded row and as a query, and `cases/test_publication.py` checks that both agree
- The public API answers with lists of allowed fields (`PUBLIC_*_FIELDS`). A new field stays private until it is added there
- `cases/visibility.py` decides which rows a request may see. Reports that are private, or whose review says internal or do not publish, are for the team only
- Media.visibility is the most a file may be shown. `cases/files.py` keeps each file in the folder its case, report and visibility allow, and publishes cleaned copies of images. Videos and documents are published as uploaded, with whatever place, author and device data they hold
- nginx serves `public_media` without asking Django. Everything else goes through `MediaDownloadView`

## Testimonials

Testimonials are publication artifacts (separate from casework) that
present case narratives for public / website / partner use. They have
their own lifecycle, encryption posture, and export contract.

### Encryption

The `source` and `precise_location` columns are field-level-encrypted
via Fernet (AES-128-CBC + HMAC). Key in `settings.TESTIMONIALS_FERNET_KEY`
as urlsafe-base64(32 bytes).

The key is `TESTIMONIALS_FERNET_KEY` in `backend/.env`, made with
`./scripts/gen-dev-key.sh`. There is no fallback: without it, encrypting or
decrypting raises `ImproperlyConfigured`. Text encrypted with a lost key cannot
be read again, and backups do not contain the key (see `docs/operations.md`).

### Workflow

```
DRAFT ──submit──> UNDER_REVIEW ──approve──> PUBLISHED ──archive──> ARCHIVED
                     └──reject──> REJECTED ──edit──> DRAFT
```

Only Advocate / Admin can approve (which publishes), reject or archive —
volunteers submit drafts and wait. Every transition writes an
`AuditLog` row with `target_type='testimonial'`.

### Schema versioning

`Testimonial.schema_version` is a `PositiveSmallIntegerField=1` that
pins the export contract. **Bump manually** when changing
`TestimonialExportSerializer` or `EXPORT_SCHEMA`. Bumps must happen
atomically with:

1. Update `TestimonialExportSerializer.Meta.fields` in `cases/testimonials/export.py`.
2. Update the matching JSON Schema at `$id` ...v{N}.json.
3. Add a README / CLAUDE.md changelog entry.
4. Re-export any downstream consumers pinned to the previous
   `$id` (they'll start failing validation).

The first version is **v1** and is current as of the initial
testimonials rollout. The JSON Schema lives at:
```
backend/cases/testimonials/export_schema.json
```
The on-disk JSON Schema and the Python `EXPORT_SCHEMA` dict must
match — `cases/testimonials/tests.py` pins this contract via
`SchemaVersionPinTests`.

### Endpoints

```
GET    /api/testimonials/                 — public list (PUBLISHED only for anon)
GET    /api/testimonials/{id}/           — public detail
POST   /api/testimonials/                — create draft (auth required)
PATCH  /api/testimonials/{id}/           — update own draft (auth)
POST   /api/testimonials/{id}/submit/    — draft → under_review
POST   /api/testimonials/{id}/approve/   — under_review → published (Advocate+)
POST   /api/testimonials/{id}/reject/    — under_review → rejected (Advocate+)
POST   /api/testimonials/{id}/archive/   — published → archived (Advocate+)
GET    /api/testimonials/{id}/source/         — decrypted source (Advocate+)
GET    /api/testimonials/{id}/precise_location/  — decrypted precise location (Advocate+)
```

The `/source/` and `/precise_location/` endpoints NEVER appear in the
public serializer; they're separate routes so the URL itself is the
security boundary. Every read leaves an `AuditLog` row.
