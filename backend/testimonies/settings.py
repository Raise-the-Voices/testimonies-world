"""
Django settings for testimonies project (testimonies.world).
"""

import os
import sys
from pathlib import Path

from decouple import config

# Set up test-mode flag early so the REST_FRAMEWORK block below can
# branch on it. The flag is checked again later in the file (the
# `_IS_TEST_RUNNER` near the cookie config) — this early definition
# just makes it available to the throttle config.
_IS_TEST_RUNNER = 'test' in sys.argv

BASE_DIR = Path(__file__).resolve().parent.parent

# === Critical security defaults (C3 + M4) ===========================
# These three settings previously defaulted to insecure values, which
# meant a missing-or-typo'd ``.env`` file on any future deploy would
# silently run Django with DEBUG=True and a hard-coded dev SECRET_KEY.
# The defaults are now fail-closed:
#
#   * ``DEBUG`` defaults to ``False``. Local dev sets it via .env.
#   * ``SECRET_KEY`` raises ``ImproperlyConfigured`` if missing or
#     empty in production (DEBUG=False). Local dev uses the explicit
#     dev fallback to keep ``manage.py`` and ``runserver`` working
#     out of the box.
#   * ``ALLOWED_HOSTS`` defaults to a specific list of our known
#     production hosts (not ``*``). Local dev uses the wildcard
#     default by setting ``ALLOWED_HOSTS=*`` in .env.
#
# The dev fallback is intentionally the SAME string as the previous
# (insecure) default — operators upgrading from the old version see
# no behavior change in development. A real production deploy is
# expected to set ``SECRET_KEY`` and ``ALLOWED_HOSTS`` explicitly.

DEFAULT_PROD_HOSTS = ','.join([
    'cases.raisethevoices.org',
    'www.cases.raisethevoices.org',
])

DEBUG = config('DEBUG', default=False, cast=bool)

# Read SECRET_KEY without a default first so we can raise on the
# production path. If we passed ``default='something'`` the failure
# mode would be 'silently use the weak fallback' — the opposite of
# fail-closed.
# Accept either DJANGO_SECRET_KEY (the documented convention used by
# CI, pre-push, validate.sh, and CI_CD_TROUBLESHOOTING.md) or SECRET_KEY
# (the raw name still used by the production systemd unit's .env). Prefer
# the prefixed form when both are set so the canonical name wins.
_raw_secret = config('DJANGO_SECRET_KEY', default='') or config('SECRET_KEY', default='')
if _raw_secret:
    SECRET_KEY = _raw_secret
elif DEBUG:
    # Local dev (runserver, manage.py shell) — keep the historical
    # weak fallback so existing developer workflows don't break.
    # NEVER reachable in production (DEBUG=False above).
    SECRET_KEY = 'dev-insecure-change-in-production'
else:
    # Production deploy without a SECRET_KEY → refuse to start.
    # The error message tells the operator exactly what to do.
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured(
        'SECRET_KEY is not set in the environment. Refusing to start. '
        'Generate one with `python -c "from django.core.management.utils '
        "import get_random_secret_key; print(get_random_secret_key())\"` "
        'and add it to /etc/systemd/system/rtv-cases-backend.service.d/'
        'override.conf (Environment=) or backend/.env.'
    )

if DEBUG:
    # Local dev: explicit wildcard keeps the previous dev behaviour.
    ALLOWED_HOSTS = ['*']
else:
    # Production: parse the operator-supplied list, fall back to the
    # known prod hosts. If neither is set we end up with the prod
    # defaults — no ``*`` ever leaks into production.
    _raw_hosts = config('ALLOWED_HOSTS', default='')
    ALLOWED_HOSTS = [h.strip() for h in _raw_hosts.split(',') if h.strip()] or DEFAULT_PROD_HOSTS.split(',')

SCRIPT_NAME = config('SCRIPT_NAME', default='')
FORCE_SCRIPT_NAME = SCRIPT_NAME or None

# How many days a case adoption holds after it is made or renewed. Read
# on every request (cases/adoption.py), so changing it moves every
# existing adoption's expiry.
ADOPTION_DAYS = config('ADOPTION_DAYS', default=30, cast=int)

# TLS is terminated upstream by Cloudflare/Caddy on the hypervisor; nginx on
# this VM only sees plain HTTP on loopback. Tell Django to trust the
# X-Forwarded-Proto header so request.is_secure() reflects the public scheme.
# Required for allauth to build OAuth redirect_uri values as https:// —
# otherwise Google rejects the handshake with `redirect_uri_mismatch`
# (2026-08-27 outage on cases.raisethevoices.org).
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# --- Cookie + transport security ---------------------------------------
# Defaults are safe (HTTPS-only, SameSite=Lax) for any DEBUG=False
# deployment. We pin them explicitly rather than relying on Django's
# auto-derived defaults — explicit settings make the security posture
# auditable from a single grep.
#
# Test-environment note: the .env on this VM sets DEBUG=False (matching
# prod), but the Django test client runs over plain HTTP and can't
# `Set-Cookie: Secure` or follow SECURE_SSL_REDIRECT. So we disable
# the runtime-only settings (cookie-secure, ssl-redirect) under the
# test runner; HSTS settings are kept because they're response headers
# — test client ignores them.
#
# `not DEBUG` is preserved as the default so a real prod deploy
# (DEBUG=False) gets the hardened behavior automatically.

_IS_TEST_RUNNER = 'test' in sys.argv
_PROD_HARDEN = not DEBUG and not _IS_TEST_RUNNER

# M3 (2026-09-18): pinned SESSION_COOKIE_SECURE / CSRF_COOKIE_SECURE
# to True unconditionally. Was previously gated by _PROD_HARDEN;
# the literal makes the security posture greppable and survives a
# future refactor of _PROD_HARDEN. The test-runner override further
# down disables Secure on the plain-HTTP test client — that path
# is the only exception to the unconditional True.
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True  # not a default in older Django versions
CSRF_COOKIE_HTTPONLY = False     # JS needs to read the CSRF cookie
# M3 (2026-09-18): tightened SameSite from 'None' to 'Lax'. The 'None'
# was previously load-bearing for cross-origin downloads through
# serve_protected_media(); those clients must now switch to a
# signed-URL flow (see cases/views.py serve_protected_media) or the
# request will 401. Dev keeps 'Lax' unconditionally — browsers
# require HTTPS for SameSite=None anyway.
# CSRF protection unaffected — CsrfViewMiddleware still validates
# Origin/Referer on state-changing requests.
# Reference: https://owasp.org/www-community/SameSite
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'

# HSTS — once a browser has seen the header, all subsequent
# requests to the domain must be HTTPS for the configured lifetime.
# 1 year is the recommended production floor. Include subdomains
# since cases.raisethevoices.org lives on the same infra as other
# properties (e.g. help.raisethevoices.org) that share the same
# CA / cert chain.
SECURE_HSTS_SECONDS = 31536000  # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Always redirect plain-HTTP requests to HTTPS. Disabled in tests
# (the test client can't follow TLS redirects on a plain-HTTP loopback).
SECURE_SSL_REDIRECT = _PROD_HARDEN

# --- Other security headers (HSTS is set above) ------------------------
# These all default-on in modern Django but we pin them so a
# refactor of SecurityMiddleware, a future Django upgrade, or an
# explicit `del settings.SECURE_HSTS_SECONDS` line can't silently
# regress the security posture. All three are response headers —
# the test client doesn't follow them, so they apply uniformly
# under DEBUG=True and DEBUG=False.
SECURE_CONTENT_TYPE_NOSNIFF = True   # X-Content-Type-Options: nosniff
SECURE_REFERRER_POLICY = 'same-origin'  # Referrer-Policy: same-origin
X_FRAME_OPTIONS = 'DENY'              # X-Frame-Options: DENY (clickjacking)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'whitenoise.runserver_nostatic',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    # Third party
    'rest_framework',
    'django_filters',
    'corsheaders',
    'drf_spectacular',
    'drf_spectacular_sidecar',
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.google',
    # Our apps
    'cases',
    'casework',
    'contacts',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    # RequestIdMiddleware (cases.middleware) — attaches a short UUID
    # to every request as `request.request_id` so the 500 handler can
    # surface it to the client and operators can grep journalctl by id.
    # Placed after SessionMiddleware so request.user is populated by
    # the time a future log call reads it; before everything else.
    'cases.middleware.RequestIdMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
]

ROOT_URLCONF = 'testimonies.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'testimonies' / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'testimonies.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('PG_DB', default='testimonies_world'),
        'USER': config('PG_USER', default='testimonies'),
        'PASSWORD': config('PG_PASSWORD', default=''),
        'HOST': config('PG_HOST', default='10.0.0.100'),
        'PORT': config('PG_PORT', default='5432'),
    }
}

# SQLite swap — used by:
#   - the test runner (always, unless USE_POSTGRES_FOR_TESTS=1)
#   - CI commands that need Django's app registry but no real DB
#     connection (e.g. `manage.py spectacular` for OpenAPI generation,
#     and `manage.py check`, `manage.py makemigrations` on runners
#     without network access to the prod Postgres host).
#
# Why SQLite and not Postgres in CI:
#   - No DB credentials in the runner secret store
#   - No network hop to 10.0.0.100 (PG host) from a fresh ubuntu-latest
#   - The OpenAPI bounds it emits for BigIntegerField (±2^31) are the
#     CANONICAL bounds committed to openapi.yml — see SPECTACULAR_SETTINGS
#     comment and CI_CD_TROUBLESHOOTING.md for why this matters.
#
# The shared dev Postgres user lacks CREATEDB, and the schema is portable
# (no PG-specific features), so the swap is safe. NAME is a string here so
# Django's PG connection code never tries to parse it as a SQL identifier.
import sys as _sys
if not config('USE_POSTGRES_FOR_TESTS', default=False, cast=bool) and (
    'test' in _sys.argv or config('USE_SQLITE', default=False, cast=bool)
):
    DATABASES['default'] = {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': str(BASE_DIR / 'test_db.sqlite3'),
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = f'{SCRIPT_NAME}/static/' if SCRIPT_NAME else '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
# Project-level static dir (auth.css for the allauth templates lives here).
# App-level static/ dirs are still picked up automatically because TEMPLATES
# has APP_DIRS=True — equivalent for staticfiles is the default Finder.
STATICFILES_DIRS = [BASE_DIR / 'testimonies' / 'static']
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# Media files
MEDIA_URL = f'{SCRIPT_NAME}/media/' if SCRIPT_NAME else '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Sensitive media stored separately
SENSITIVE_MEDIA_ROOT = BASE_DIR / 'sensitive_media'

# --- Public media -----------------------------------------------------
# A second media root that nginx serves straight off disk, with no auth
# gate in front of it. MEDIA_ROOT stays behind serve_protected_media()
# (401/403 per Media.visibility) so evidence documents keep their access
# control; PUBLIC_MEDIA_ROOT holds only files meant to be world-readable,
# which today means Person.profile_image.
#
# Why two roots rather than one root and a smarter view: the auth gate is
# then the default. A file placed under MEDIA_ROOT is protected whether or
# not anyone remembered to classify it, and the only way to publish
# something is to move it into a directory whose entire purpose is
# public-by-definition. Getting that wrong fails closed (a public file
# 401s) instead of open (a sensitive file leaks). It also keeps the hot
# path for profile photos off gunicorn entirely.
#
# Adding another public file type later: point its FileField at
# cases.storage.public_media_storage and add an AlterField migration.
# Do NOT widen the /media/ gate to accommodate it.
PUBLIC_MEDIA_URL = f'{SCRIPT_NAME}/public-media/' if SCRIPT_NAME else '/public-media/'
PUBLIC_MEDIA_ROOT = BASE_DIR / 'public_media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Sites framework (required by allauth)
SITE_ID = 1

# Email — used by casework notifications. Console backend in dev prints to
# stdout (look for "Subject:" lines). In prod we route through Migadu, an
# external transactional mailer — chosen over a self-hosted Postfix to
# avoid deliverability / spam-classification risk on our IP range.
#
# Migadu SMTP (see https://migadu.com/guides/ for canonical recipe):
#   host:   smtp.migadu.com
#   port:   465 with implicit SSL  (recommended)
#         | 587 with STARTTLS        (fallback if 465 is blocked)
#   auth:   full mailbox email address + password
#   from:   must live on the same domain as the mailbox or messages will
#           be sent "on behalf of" and look spammy to recipients
#
# To enable in prod, set in .env:
#   EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
#   EMAIL_HOST=smtp.migadu.com
#   EMAIL_PORT=465
#   EMAIL_USE_SSL=True
#   EMAIL_USE_TLS=False
#   EMAIL_HOST_USER=noreply@<migadu-domain>
#   EMAIL_HOST_PASSWORD=<mailbox password>     # never commit
#   DEFAULT_FROM_EMAIL=Testimonies.world <noreply@<migadu-domain>>
#
# Never commit SMTP credentials. .env is gitignored; .env.example lists
# the keys without values.
EMAIL_BACKEND = config(
    'EMAIL_BACKEND',
    default='django.core.mail.backends.console.EmailBackend',
)
EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = config('EMAIL_PORT', default='587', cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
# EMAIL_USE_TLS is STARTTLS (typically port 587). EMAIL_USE_SSL is implicit
# TLS (typically port 465). Set exactly one — they're mutually exclusive.
# Dev defaults to STARTTLS so a hypothetical future 587-only environment
# works out of the box; production sets EMAIL_USE_SSL=True for Migadu.
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
# Defensive cap so a hung SMTP handshake can't tie up a gunicorn worker
# indefinitely. Django's default is None (system default, ~minutes).
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=15, cast=int)
DEFAULT_FROM_EMAIL = config(
    'DEFAULT_FROM_EMAIL',
    default='Testimonies.world <noreply@linkedtrust.us>',
)

# Public base URL used in notification email bodies. Honored by the
# casework notifications module — keep this in sync with the deploy target
# (VM 511, cases.raisethevoices.org, app under the /testimonies base path).
SITE_URL = config('SITE_URL', default='https://cases.raisethevoices.org/testimonies')

# Encrypts the testimonial source and precise location. Text encrypted with
# this key cannot be read again without it, so keep a copy off the server.
TESTIMONIALS_FERNET_KEY = config('TESTIMONIALS_FERNET_KEY', default='')

# DRF
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticatedOrReadOnly',
    ],
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
    # Rate limiting — protects against scrapers enumerating /api/persons/?
    # search= and authenticated spammers POSTing /submit. Limits are
    # generous enough not to trip real users but block obvious abuse:
    #   - anon: 60 reads/min — covers a normal anon browser session
    #     (catalog + a few detail views) without false positives
    #   - user: 600 reads/min — 10/sec, well above any human pace
    # Per-action overrides via the ActionScopedThrottle class (see
    # cases/throttles.py) which reads `throttle_scopes` from each
    # viewset. Scoped rates are stacked ON TOP of the anon/user base
    # rates — they narrow the cap for the named action but the base
    # caps still apply.
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '60/minute',
        'user': '600/minute',
        # Test environment: drop throttle classes entirely. The
        # existing 22 test classes (cases/tests.py, casework/tests.py,
        # contacts/tests.py) make heavy use of POST/PATCH/DELETE
        # without cache resets between tests — adding throttles
        # would 429 them partway through a run. The new
        # ThrottleTests in cases/tests_security.py opts back in via
        # @override_settings(REST_FRAMEWORK=...) and uses cache.clear()
        # in setUp. Production keeps the real rates (see the
        # non-test branch in the conditional below).
        # Per-action caps (applied by ActionScopedThrottle):
        #   - submit:        /submit Person create — high-friction,
        #                    high-spam-risk surface; 10/hour is a
        #                    real-user ceiling, blocks automation
        #   - submit_report: /submit Report create (second POST);
        #                    slightly higher cap since one submission
        #                    is 1 POST (not 2 — Person is the bigger gate)
        #   - media_upload:  multipart POSTs are heavier; 30/hour
        #                    is 1 every 2 minutes — a real case
        #                    upload pattern
        #   - mutation:      catch-all for non-create writes (PATCH,
        #                    PUT, DELETE) on any viewset; 60/min is
        #                    1/sec, well above human pace
        #   - audit_log:     audit-log list/retrieve is staff-only
        #                    but still PII-adjacent (echoes case
        #                    narratives, IPs, user activity). 120/min
        #                    is 2/sec — blocks scrapers
        'submit': '10/hour',
        'submit_report': '20/hour',
        'media_upload': '30/hour',
        'mutation': '60/minute',
        'audit_log': '120/minute',
    },
}

# --- Test-environment throttle disable ---------------------------------
# When the test runner is active, drop the throttle classes entirely
# so the existing 22 test classes (which make heavy use of
# POST/PATCH/DELETE without cache resets between tests) aren't 429'd
# by a counter inherited from a previous test. The new ThrottleTests
# in cases/tests_security.py opts back in via
# `@override_settings(REST_FRAMEWORK=...)` and uses `cache.clear()`
# in setUp so the counter is fresh per test. Production keeps the
# real rates via the non-test branch below.
if _IS_TEST_RUNNER:
    REST_FRAMEWORK['DEFAULT_THROTTLE_CLASSES'] = []
    # The plain-HTTP test client can't `Set-Cookie: Secure` and can't
    # follow SECURE_SSL_REDIRECT. M3 (2026-09-18) pinned the prod
    # defaults to True unconditionally; this block is the documented
    # exception. SameSite stays at 'Lax' (already the unconditional
    # default above) — no override needed here.
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
    SECURE_SSL_REDIRECT = False

# --- OpenAPI schema (drf-spectacular) -----------------------------------
# The frontend's `gen:api` script (see frontend/package.json) calls
# `manage.py spectacular --file openapi.yml` and feeds the result to
# `orval` to generate TypeScript types + Zod schemas. CI runs
# `gen:api:check` on every PR; if the freshly-generated TS differs
# from the committed copy, the build fails — that's the drift gate.
#
# COMPONENT_SPLIT_REQUEST is critical: DRF PATCH serializers often have
# different fields than GET serializers (write_only for input, read_only
# for output). Without this split, orval would generate one merged type
# and PATCH requests would either fail validation (extra fields) or
# silently drop fields (missing required).
#
# Determinism contract.
#
#   The committed openapi.yml is the canonical artifact — every setting
#   here was chosen so spectacular regenerates that file bit-for-bit.
#   **Do not add new keys without regenerating and committing the file.**
#   Adding seemingly-inert keys (e.g. SORT_OPERATIONS=False when the
#   default is True) changes the iteration order spectacular uses,
#   which cascades into a 2,500-line diff that breaks the drift gate.
#
#   Verified keys you can change safely without disturbing the schema:
#     - TITLE, DESCRIPTION, VERSION      metadata only
#     - SERVE_INCLUDE_SCHEMA            schema-serving flag
#     - GENERIC_ADDITIONAL_PROPERTIES   schema-validation policy
#     - TAGS                            tag-list for the docs UI
#     - COMPONENT_SPLIT_REQUEST         serializer splitting (already on)
#
#   Keys you must NOT change without regenerating:
#     - SORT_OPERATIONS                 default True → alphabetical; setting
#                                       False reorders ops and explodes
#                                       the diff
#     - SCHEMA_PATH_PREFIX              changes path-stripping in tags/IDs
#     - OPERATION_ID_* / ENUM_NAME_OVERRIDES  any operation/enum naming
#
#   The drift gate (CI .github/workflows/ci.yml, job `api-drift`) is the
#   final authority. If you change something here and the gate fails,
#   look at the diff in the CI logs — the affected section tells you
#   exactly which key to revert.
#
#   See CI_CD_TROUBLESHOOTING.md for the diagnostic flow when this gate
#   fires for a real serializer change.
SPECTACULAR_SETTINGS = {
    'TITLE': 'Testimonies.world API',
    'DESCRIPTION': (
        'Casework platform for documenting human rights cases. '
        'Sensitive endpoints (contacts, sensitive media) require authentication.'
    ),
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'GENERIC_ADDITIONAL_PROPERTIES': False,
    # ENUM_NAME_OVERRIDES collapses drf-spectacular's per-field enum
    # component names (auto-derived from the field name) into a
    # single canonical name per shared TextChoices. Without this,
    # spectacular warns that the same choice values are emitted
    # under multiple distinct component names — visually fine but
    # polluting the schema, and triggering `spectacular --fail-on-warn`
    # in CI.
    #
    # Format (verified against drf_spectacular/plumbing.py):
    #   { <canonical_name>: <choices_class_or_value_list> }
    # The KEY is the canonical OpenAPI component name. The VALUE is
    # the TextChoices class as a dotted import path (or the class
    # itself, or a list of (value, label) tuples). When a serializer
    # field's choices match one of these values, spectacular emits
    # it under the canonical name — collapsing duplicates.
    #
    # Bump protocol: when a new TextChoices is introduced, add it
    # here so future fields have an obvious canonical name to reuse.
    'ENUM_NAME_OVERRIDES': {
        # YesNoUnknown — yes / no / unknown. Used on many Report
        # fields in the Cases module.
        'YesNoUnknownEnum': 'cases.models.YesNoUnknown',

        # ConsentStatus — yes / no / pending. Person-level consent
        # + website-entry flags.
        'ConsentStatusEnum': 'cases.models.ConsentStatus',

        # VerificationLevel — Level 1..4 case-level ladder.
        # Used on Report.verification_level + Person mirrors.
        'VerificationLevelEnum': 'cases.models.VerificationLevel',

        # VerificationStatus — per-evidence / per-response status
        # (Reported / Partially / Corroborated / Documented).
        # Distinct from the case-level ladder above.
        'VerificationStatusEnum': 'cases.models.VerificationStatus',

        # Testimonial enums: each used by multiple serializers
        # (public / internal / write all reference the same column).
        'TestimonialSourceVisibilityEnum':
            'cases.models.Testimonial.SourceVisibility',
        'TestimonialLocationVisibilityEnum':
            'cases.models.Testimonial.LocationVisibility',
        'TestimonialStatusEnum': 'cases.models.Testimonial.Status',

        # Activity feed entry kinds. Named so the feed's `kind` does not
        # take the generic KindEnum name from the casework record kinds.
        'ActivityKindEnum': 'cases.activity.KINDS',
        # Keeps the existing name for the notification kinds.
        'KindEnum': 'casework.models.Notification.Kind',
    },
    'TAGS': [
        {'name': 'persons', 'description': 'Person records (cases) — read public, write auth'},
        {'name': 'media', 'description': 'Media files (photos, videos, documents, links)'},
        {'name': 'reports', 'description': 'Chronological reports on a person'},
        {'name': 'relationships', 'description': 'Family relationships between persons'},
        {'name': 'contacts', 'description': 'Always-private contact records (advocate-only)'},
        {'name': 'casework', 'description': 'Casework records (advocacy actions)'},
        {'name': 'categories', 'description': 'Case categories'},
        {'name': 'testimonials', 'description': 'Publication-facing wrappers around cases'},
        {'name': 'testimonial-tags', 'description': 'Tag taxonomy for testimonials'},
        {'name': 'session', 'description': 'Current session / authentication'},
    ],
}

# CORS — allow SvelteKit dev server
CORS_ALLOWED_ORIGINS = config(
    'CORS_ALLOWED_ORIGINS',
    default='http://localhost:3040,http://127.0.0.1:3040'
).split(',')
CORS_ALLOW_CREDENTIALS = True

# CSRF — trust SvelteKit origin
CSRF_TRUSTED_ORIGINS = config(
    'CSRF_TRUSTED_ORIGINS',
    default='http://localhost:3040,http://127.0.0.1:3040,https://demos.linkedtrust.us,https://cases.raisethevoices.org'
).split(',')

# Belt-and-braces: production origins are ALWAYS trusted, even if a
# per-host .env overrides CSRF_TRUSTED_ORIGINS without listing them.
# Without this, a stale or typo'd .env silently locks every production
# user out of /accounts/login/ with a 403 CSRF — observed on 2026-09-25
# for Nazir on cases.raisethevoices.org. The .env value still wins for
# any *additional* origins (e.g. a staging deployment); this only
# guarantees the production host can never be removed.
if not DEBUG:
    for _origin in (
        'https://cases.raisethevoices.org',
        'https://www.cases.raisethevoices.org',
    ):
        if _origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(_origin)

# Auth — allauth with Google OAuth
AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]
LOGIN_REDIRECT_URL = f'{SCRIPT_NAME}/' if SCRIPT_NAME else '/'
LOGOUT_REDIRECT_URL = '/logout/done/'
# allauth reads ACCOUNT_LOGOUT_REDIRECT_URL in preference to LOGOUT_REDIRECT_URL
# — we point it at our own success screen so the volunteer sees a "You're
# signed out" confirmation before being returned to the app. The view at
# /logout/done/ (cases.views.logout_done) honours ?next=… with a same-origin
# check so it can't be abused as an open-redirector.
ACCOUNT_LOGOUT_REDIRECT_URL = '/logout/done/'
ACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_LOGIN_ON_GET = True
# 'none' = no verification, AND (in allauth 0.63.x) suppresses EmailAddress
# row creation on signup. That orphans users in allauth's email-keyed
# OAuth lookup and produces the "An account already exists" / "user with
# that username already exists" dead end on Google login for any user
# whose row predates this fix. 'optional' = still no verification
# required, but the EmailAddress row IS created — so a future custom
# SocialAccountAdapter (see cases.adapters.CustomSocialAccountAdapter)
# can find them by email and complete the link.
ACCOUNT_EMAIL_VERIFICATION = 'optional'
ACCOUNT_LOGOUT_ON_GET = True
# Tightened in M2 — auto-signup is OFF; the custom adapter in
# cases.adapters.CustomSocialAccountAdapter decides per-request
# whether the incoming Google account is on the approved list
# (existing SocialAccount, is_staff, in Volunteer/Advocate group, or
# email in PreApprovedEmail). Anything else is rejected with a
# friendly error rather than silently creating an account.
SOCIALACCOUNT_AUTO_SIGNUP = False
SOCIALACCOUNT_ADAPTER = 'cases.adapters.CustomSocialAccountAdapter'
ACCOUNT_ADAPTER = 'cases.adapters.CustomAccountAdapter'

# Google OAuth — configure client_id and secret in Django admin → Social Applications
SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'SCOPE': ['profile', 'email'],
        'AUTH_PARAMS': {'access_type': 'online'},
        'APP': {
            'client_id': config('GOOGLE_CLIENT_ID', default=''),
            'secret': config('GOOGLE_CLIENT_SECRET', default=''),
        },
    },
}

# Cookie paths for subdir deployment
if SCRIPT_NAME:
    SESSION_COOKIE_PATH = SCRIPT_NAME + '/'
    CSRF_COOKIE_PATH = SCRIPT_NAME + '/'

# Logging — 12-factor in prod (JSON to stdout), human-friendly
# in dev. The implementation lives in testimonies/ops.py so the
# VM's locally-customized settings.py (per scripts/deploy.sh:64
# and the autostash workflow) doesn't conflict with main
# changes to the ops wiring. The deploy failure on 2026-09-09
# 12:05 UTC (when the dashboard-polish PR cutover triggered
# `git stash pop` on the live VM) was caused by exactly this
# conflict — main had added LOGGING/CACHES/Sentry inline, and
# the operator's locally-tweaked settings.py couldn't
# auto-merge. Lifting these into ops.py shrinks the merge
# surface for settings.py on every future ops change.
from .ops import get_logging_config, init_logging, configure_cache, init_sentry
LOGGING = get_logging_config(debug=DEBUG)
init_logging(debug=DEBUG, base_dir=BASE_DIR)

os.makedirs(SENSITIVE_MEDIA_ROOT, exist_ok=True)
os.makedirs(PUBLIC_MEDIA_ROOT, exist_ok=True)

# Caches — Redis when REDIS_URL is set, LocMem otherwise.
# LocMem is per-process, which means with gunicorn -w 2 the
# DRF throttle counters (AnonRateThrottle / UserRateThrottle /
# ScopedRateThrottle) don't share state — the effective per-user
# rate is 2x the configured cap. Redis gives one shared counter
# and matches the production deployment. The fall-through to
# LocMem keeps `manage.py test` working without a Redis running.
REDIS_URL = config('REDIS_URL', default='')
CACHES = configure_cache(redis_url=REDIS_URL)

# Sentry — init if SENTRY_DSN is set. No-op in dev. PII is
# opt-in (send_default_pii=False) per the project's data
# policy on testimonies-world: this app handles sensitive
# human-rights PII and we don't ship that to a third-party
# service unless an operator explicitly opts in via env.
init_sentry(dsn=config('SENTRY_DSN', default=''))

# --- E2E test-only auth bootstrap ------------------------------------
# Two knobs work together to enable the Playwright auth bootstrap.
#
#   ENABLE_E2E_TEST_AUTH  master switch (bool, default False).
#                         Off in every environment by default. When
#                         True, registers /__test__/login/ AND
#                         relaxes cookie/SSL settings below for
#                         plain-HTTP local + CI use.
#
#   TESTIMONIAL_E2E_AUTH_TOKEN
#                         Per-deploy random secret. Even with
#                         ENABLE_E2E_TEST_AUTH=True, the URL is
#                         not registered unless this is a non-empty
#                         string. Generate with:
#                           python -c "import secrets; print(secrets.token_urlsafe(32))"
#
# Defense in depth: production should have BOTH off. A prod deploy
# with ENABLE_E2E_TEST_AUTH accidentally True is still safe as
# long as the token is unset. A prod deploy with the token set but
# the master switch off is also safe. Only when BOTH are set does
# the surface exist.
ENABLE_E2E_TEST_AUTH = config('ENABLE_E2E_TEST_AUTH', default=False, cast=bool)
TESTIMONIAL_E2E_AUTH_TOKEN = config('TESTIMONIAL_E2E_AUTH_TOKEN', default='')

if ENABLE_E2E_TEST_AUTH:
    # E2E bootstrap runs over plain HTTP (the local dev server +
    # most CI runners). Cookies marked Secure would be dropped.
    # The token gate above keeps this from mattering in prod —
    # ENABLE_E2E_TEST_AUTH is False there.
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
    SECURE_SSL_REDIRECT = False
    # SameSite=None requires Secure=True; the overrides above disabled
    # Secure, so we must also relax SameSite to 'Lax' or browsers (per
    # RFC 6265bis) silently drop the cookie. CSRF protection unaffected
    # — CsrfViewMiddleware still validates Origin/Referer on
    # state-changing requests.
    SESSION_COOKIE_SAMESITE = 'Lax'
    CSRF_COOKIE_SAMESITE = 'Lax'
    # CSRF_COOKIE_HTTPONLY stays False — the SvelteKit API mutator
    # reads the csrftoken cookie via document.cookie to populate
    # X-CSRFToken on state-changing requests. (Already False in
    # the base config; pinned here so a future refactor can't
    # silently break the test surface.)

    # The browser-driven E2E spec hits the backend from
    # http://127.0.0.1:3040 / http://localhost:3040 — Django's
    # CSRF middleware rejects state-changing requests whose Origin
    # header isn't in CSRF_TRUSTED_ORIGINS. The .env on a real
    # deploy typically overrides CSRF_TRUSTED_ORIGINS to the prod
    # hostname only (no dev origins); we union the dev origins in
    # here so the spec works without polluting the prod .env.
    # Production deploys leave ENABLE_E2E_TEST_AUTH unset, so this
    # block is a no-op there.
    for origin in ('http://localhost:3040', 'http://127.0.0.1:3040'):
        if origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(origin)
