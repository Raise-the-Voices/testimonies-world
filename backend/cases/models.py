import uuid
from pathlib import Path

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.core.validators import MaxValueValidator
from django.db import models

from cases.countries import normalize_country
from cases.storage import media_storage_router, profile_storage_router


# Centralized allow-list for uploaded evidence files. Photos, PDFs, and
# short videos — what the platform actually accepts. Rejecting
# arbitrary extensions at the model layer (rather than only at the
# frontend) means a direct API POST can't smuggle a .exe or .html
# into the bucket. nginx also caps request size at 25m but that's a
# transport-layer limit; this is the application-layer contract.
ALLOWED_UPLOAD_EXTENSIONS = [
    # Images
    'jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'tiff', 'bmp',
    # Documents
    'pdf',
    # Video (small clips; large uploads use signed URLs in a future PR)
    'mp4', 'mov', 'webm',
]
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB — slightly above the 25 MB
                                       # nginx cap to leave room for
                                       # multipart overhead without
                                       # letting the bucket fill with
                                       # 1GB junk.

# Single validator instance reused per save — Django looks up
# `validators` on the field and runs each on every full_clean().
upload_extension_validator = FileExtensionValidator(
    allowed_extensions=ALLOWED_UPLOAD_EXTENSIONS,
)


def _upload_size_validator(file_obj):
    """Reject oversized uploads at the model layer.

    FileField doesn't accept `max_length` for size; we use a custom
    validator that inspects `.size`. Runs on every `full_clean()` —
    DRF's ModelSerializer calls `full_clean()` via `is_valid()` for
    write operations, so an oversized direct API POST gets a clean
    400 with the validator's message instead of silently filling
    the bucket.
    """
    if file_obj.size > MAX_UPLOAD_BYTES:
        from django.core.exceptions import ValidationError
        raise ValidationError(
            f'File too large: {file_obj.size} bytes '
            f'(max {MAX_UPLOAD_BYTES} = {MAX_UPLOAD_BYTES // 1024 // 1024} MB).',
            code='file_too_large',
        )


def _random_path(folder, filename):
    # The uploaded name can identify people and must not be guessable.
    return f'{folder}{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class StoredFileModel(models.Model):
    """Remembers which file name was read, so that saving can tell a new file
    from a name that is out of date. See `cases.signals`."""

    stored_file_field = ''
    loaded_file = None

    class Meta:
        abstract = True

    @classmethod
    def from_db(cls, *args, **kwargs):
        instance = super().from_db(*args, **kwargs)
        instance.remember_file()
        return instance

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self.remember_file()

    def remember_file(self):
        # Not through the attribute: a column left out of the query stays out.
        value = self.__dict__.get(self.stored_file_field, self)
        self.loaded_file = None if value is self else getattr(value, 'name', value) or ''


def _media_upload_path(instance, filename):
    """New uploads go to a private folder first. `cases.files` moves them on
    once the row says who may see them."""
    sensitive = instance.visibility == Media.Visibility.SENSITIVE
    return _random_path('sensitive/' if sensitive else 'uploads/', filename)


def _portrait_upload_path(instance, filename):
    return _random_path('uploads/', filename)


# --------------------------------------------------------------------------
# Documentation form enum choices (Case Documentation Form Sections A-Q).
#
# These back the new structured fields added in migrations 0006-0012. They
# are intentionally module-level (not nested inside the model classes) so
# serializers, management commands, and tests can import them directly
# without going through a model instance. The case-file values that
# already existed on Person (Status / MedicalStatus / Gender /
# QualityTier) stay nested in their model for historical reasons — they
# predate the structured-form rollout and renaming them would touch
# existing rows that the legacy UI still displays.
# --------------------------------------------------------------------------


class DuplicateCheck(models.TextChoices):
    NO_DUPLICATE = 'no_duplicate', 'No duplicate identified'
    POSSIBLE_DUPLICATE = 'possible_duplicate', 'Possible duplicate'
    EXISTING_CASE = 'existing_case', 'Existing case'


class DatePrecision(models.TextChoices):
    EXACT = 'exact', 'Exact'
    APPROXIMATE = 'approximate', 'Approximate'
    UNKNOWN = 'unknown', 'Unknown'


class YesNoUnknown(models.TextChoices):
    YES = 'yes', 'Yes'
    NO = 'no', 'No'
    UNKNOWN = 'unknown', 'Unknown'


class VerificationLevel(models.TextChoices):
    """Section L — case-level verification ladder (4 stars on the form)."""
    REPORTED = 'level_1_reported', 'Level 1 — Reported'
    PARTIALLY = 'level_2_partially_verified', 'Level 2 — Partially verified'
    CORROBORATED = 'level_3_corroborated', 'Level 3 — Corroborated'
    DOCUMENTED = 'level_4_documented', 'Level 4 — Documented'


class VerificationStatus(models.TextChoices):
    """Section H / J — per-evidence and per-response verification status.
    Distinct from `VerificationLevel` (case-level ladder)."""
    REPORTED = 'reported', 'Reported'
    PARTIALLY = 'partially_verified', 'Partially verified'
    CORROBORATED = 'corroborated', 'Corroborated'
    DOCUMENTED = 'documented', 'Documented'


class VerificationStatusUpdate(models.TextChoices):
    """Section Q — verification status on a future update. Includes
    Unverified / Pending states that the case-level ladder
    (`VerificationLevel`) does not."""
    UNVERIFIED = 'unverified', 'Unverified'
    PENDING = 'pending', 'Pending'
    PARTIALLY = 'partially_verified', 'Partially verified'
    CORROBORATED = 'corroborated', 'Corroborated'
    VERIFIED = 'verified', 'Verified'


class PublicIdentityLevel(models.TextChoices):
    FULL = 'full', 'Full name'
    PARTIAL = 'partial', 'Partial name'
    ANONYMOUS = 'anonymous', 'Anonymous'


class PublicLocationLevel(models.TextChoices):
    PROVINCE = 'province', 'Province'
    DISTRICT = 'district', 'District'
    CITY = 'city', 'City / general area'
    DO_NOT_DISCLOSE = 'do_not_disclose', 'Do not disclose'


class ConsentStatus(models.TextChoices):
    YES = 'yes', 'Yes'
    NO = 'no', 'No'
    PENDING = 'pending', 'Pending'


class EvidenceStatus(models.TextChoices):
    VERIFIED = 'verified', 'Verified'
    PARTIALLY = 'partially_verified', 'Partially verified'
    UNVERIFIED = 'unverified', 'Unverified'
    PENDING = 'pending', 'Pending'


class EvidenceKind(models.TextChoices):
    FIR = 'fir', 'FIR'
    COURT_PETITION = 'court_petition_order', 'Court petition/order'
    GOVERNMENT_DOCUMENT = 'government_document', 'Government document'
    IDENTITY_DOCUMENT = 'identity_document', 'Identity document'
    PHOTOGRAPH = 'photograph', 'Photograph'
    MEDICAL_DOCUMENT = 'medical_document', 'Medical document'
    INTERVIEW_TRANSCRIPT = 'interview_transcript', 'Interview/transcript'
    MEDIA_REPORT = 'media_report', 'Media report'
    NGO_REPORT = 'ngo_report', 'NGO report'
    OTHER = 'other', 'Other'


class PrimarySourceType(models.TextChoices):
    VICTIM_SURVIVOR = 'victim_survivor', 'Victim/survivor'
    FAMILY = 'family', 'Family'
    WITNESS = 'witness', 'Witness'
    OFFICIAL_DOCUMENT = 'official_document', 'Official document'


class AdditionalSourceType(models.TextChoices):
    LAWYER = 'lawyer', 'Lawyer'
    NGO = 'ngo', 'NGO'
    MEDIA = 'media', 'Media'
    COURT = 'court', 'Court'
    GOVERNMENT = 'government', 'Government'
    OTHER = 'other', 'Other'


class SourceConsistency(models.TextChoices):
    CONSISTENT = 'consistent', 'Consistent'
    SOME_DIFFERENCES = 'some_differences', 'Some differences'
    MAJOR_CONFLICT = 'major_conflict', 'Major conflict'
    REQUIRES_FURTHER = 'requires_further_verification', 'Requires further verification'


class ResponseType(models.TextChoices):
    CONFIRMATION = 'confirmation', 'Confirmation'
    DENIAL = 'denial', 'Denial'
    INVESTIGATION = 'investigation', 'Investigation'
    DETENTION_ACKNOWLEDGED = 'detention_acknowledged', 'Detention acknowledged'
    RELEASE_CONFIRMED = 'release_confirmed', 'Release confirmed'
    OTHER = 'other', 'Other'


class RiskLevel(models.TextChoices):
    LOW = 'low', 'Low'
    MODERATE = 'moderate', 'Moderate'
    HIGH = 'high', 'High'
    CRITICAL = 'critical', 'Critical'
    NOT_ASSESSED = 'not_assessed', 'Not assessed'


class RiskConcern(models.TextChoices):
    VICTIM = 'victim', 'Victim'
    FAMILY = 'family', 'Family'
    SOURCE = 'source', 'Source'
    INTERVIEWER = 'interviewer', 'Interviewer'
    SENSITIVE_LOCATION = 'sensitive_location', 'Sensitive location'
    RETALIATION = 'retaliation', 'Retaliation'
    SURVEILLANCE = 'surveillance', 'Surveillance'
    OTHER = 'other', 'Other'


class ReviewDecision(models.TextChoices):
    APPROVED = 'approved', 'Approved'
    CORRECTIONS_REQUIRED = 'corrections_required', 'Corrections required'
    MORE_VERIFICATION = 'more_verification_required', 'More verification required'
    INTERNAL_ONLY = 'internal_only', 'Internal only'
    DO_NOT_PUBLISH = 'do_not_publish', 'Do not publish'


class CaseCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default='')

    class Meta:
        verbose_name_plural = 'case categories'
        ordering = ['name']

    def __str__(self):
        return self.name


class Person(StoredFileModel):
    stored_file_field = 'profile_image'

    class Status(models.TextChoices):
        DETAINED = 'detained', 'Detained'
        DISAPPEARED = 'disappeared', 'Disappeared'
        RESTRICTED_MOVEMENT = 'restricted_movement', 'Restricted Movement'
        RELEASED = 'released', 'Released'
        DECEASED = 'deceased', 'Deceased'
        UNKNOWN = 'unknown', 'Unknown'
        STATELESS = 'stateless', 'Stateless'
        RIGHTS_RESTRICTED = 'rights_restricted', 'Rights Restricted'
        # Additions for Documentation Form Section D — appended (not
        # reordered) so existing rows are not remapped by accident.
        ONGOING_ENFORCED_DISAPPEARANCE = (
            'ongoing_enforced_disappearance', 'Ongoing alleged enforced disappearance',
        )
        FOUND_ALIVE = 'found_alive', 'Found alive'
        FOUND_DEAD = 'found_dead', 'Found dead'
        CASE_CLOSED = 'case_closed', 'Case closed'
        OTHER = 'other', 'Other'

    class MedicalStatus(models.TextChoices):
        UNKNOWN = 'unknown', 'Unknown'
        HEALTHY = 'healthy', 'Healthy'
        HEALTH_CONCERNS = 'health_concerns', 'Health Concerns'
        CRITICAL = 'critical', 'Critical'
        DECEASED = 'deceased', 'Deceased'

    class Gender(models.TextChoices):
        MALE = 'M', 'Male'
        FEMALE = 'F', 'Female'
        OTHER = 'O', 'Other'
        UNKNOWN = 'U', 'Unknown'

    class QualityTier(models.IntegerChoices):
        STRONG = 1, 'Tier 1 — Strong evidence'
        AVERAGE = 2, 'Tier 2 — Average evidence'
        WEAK = 3, 'Tier 3 — Weak evidence'

    # Identity
    name = models.CharField(max_length=255)
    legal_name = models.CharField(max_length=255, blank=True, default='')
    aliases = models.CharField(max_length=500, blank=True, default='')
    country = models.CharField(max_length=100)
    ethnicity = models.CharField(max_length=100, blank=True, default='')
    gender = models.CharField(
        max_length=1, choices=Gender.choices, blank=True, default=''
    )
    date_of_birth = models.DateField(null=True, blank=True)

    # Status
    current_status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.UNKNOWN
    )
    medical_status = models.CharField(
        max_length=20, choices=MedicalStatus.choices, default=MedicalStatus.UNKNOWN
    )
    medical_notes = models.TextField(blank=True, default='')  # PRIVATE

    # Location
    rough_location = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Country/region level — shown publicly'
    )
    precise_location = models.CharField(
        max_length=500, blank=True, default='',
        help_text='City/address level — private by default'
    )
    last_known_date = models.DateField(null=True, blank=True)

    # Narrative
    summary_narrative = models.TextField(blank=True, default='')
    # In the public folder only while the case and the photo are public, and
    # then as a cleaned copy. See `cases.files`.
    profile_image = models.ImageField(
        upload_to=_portrait_upload_path, null=True, blank=True,
        storage=profile_storage_router,
    )
    # Stored name of the untouched upload while `profile_image` is a copy.
    profile_image_original = models.CharField(
        max_length=255, null=True, blank=True, editable=False,
    )

    # Source attribution — for cases imported from external databases
    authoritative_source = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Name of source database — e.g. "AAPP", "HRW", "shahit.biz"'
    )
    authoritative_url = models.URLField(
        max_length=1000, blank=True, default='',
        help_text='Link to this case in the original database'
    )

    # Classification
    categories = models.ManyToManyField(CaseCategory, blank=True)
    quality_tier = models.IntegerField(
        choices=QualityTier.choices, null=True, blank=True
    )
    is_published = models.BooleanField(default=True)

    # Meta
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='persons_created'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # =====================================================================
    # Documentation form fields — Sections A, B, D, K, N, P.
    #
    # All defaults are null / blank / empty-string so legacy rows
    # migrate without data loss and without forcing the legacy UI to
    # render the new structured fields. The structure-rollout cutoff
    # is enforced at the serializer layer (see settings.STRUCTURED_FORM_CUTOFF).
    # =====================================================================

    # ----- Section A: CASE IDENTIFICATION -----
    case_id = models.UUIDField(
        default=uuid.uuid4, unique=True, editable=False,
        help_text='External / website case ID (Section A).',
    )
    public_reference = models.CharField(
        max_length=32, unique=True, null=True, blank=True,
        help_text='Human-readable public case reference, e.g. "ED-2026-0042". '
                  'Blank means the case has no citable reference yet.',
    )
    case_received_date = models.DateField(
        null=True, blank=True,
        help_text='Date the case file was received by the documentation officer (Section A).',
    )
    case_received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='cases_received',
        help_text='Documentation officer who received the case (Section A).',
    )
    case_source_types = models.JSONField(
        default=list, blank=True,
        help_text='Source-of-case checklist — list from {research_interview, '
                 'family, victim_survivor, lawyer, ngo_cso, media, '
                 'government_document, other} (Section A).',
    )
    case_source_other = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Free-text when "other" is selected above (Section A).',
    )
    duplicate_check = models.CharField(
        max_length=20, blank=True, default='',
        choices=DuplicateCheck.choices,
        help_text='Duplicate-check outcome (Section A).',
    )
    duplicate_of = models.ForeignKey(
        'self', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='duplicates',
        help_text='Set when duplicate_check = existing_case (Section A).',
    )

    # ----- Section B: PERSON -----
    age_at_incident = models.PositiveIntegerField(
        null=True, blank=True,
        help_text='Age at the time of the incident (Section B). Distinct from date_of_birth.',
    )
    occupation = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Occupation at time of incident (Section B).',
    )
    district = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Person-level administrative district (Section B). Distinct from Report.incident_district.',
    )
    province = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Person-level administrative province (Section B). Distinct from Report.incident_province.',
    )
    identity_verified_methods = models.JSONField(
        default=list, blank=True,
        help_text='Identity-verification checklist — list from {interview, family, '
                 'identity_document, court_document, other} (Section B).',
    )
    identity_verified_other = models.CharField(
        max_length=255, blank=True, default='',
    )

    # ----- Section D: CURRENT STATUS (metadata of the current status) -----
    current_status_date = models.DateField(
        null=True, blank=True,
        help_text='Date the current status was confirmed (Section D).',
    )
    current_status_source = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Source of the current-status claim (Section D).',
    )
    current_status_verification = models.CharField(
        max_length=50, blank=True, default='',
        choices=VerificationLevel.choices,
        help_text='Verification level of the current status (Section D).',
    )

    # ----- Section K: CONSENT / PUBLICATION (person-level) -----
    consent_documentation = models.CharField(
        max_length=20, blank=True, default='',
        choices=ConsentStatus.choices,
        help_text='Consent for documentation — Yes / No / Pending (Section K).',
    )
    consent_public_publication = models.CharField(
        max_length=20, blank=True, default='',
        choices=ConsentStatus.choices,
        help_text='Consent for public publication (Section K).',
    )
    public_identity_level = models.CharField(
        max_length=20, blank=True, default='',
        choices=PublicIdentityLevel.choices,
        help_text='Full / Partial / Anonymous (Section K).',
    )
    photograph_public = models.CharField(
        max_length=20, blank=True, default='',
        choices=ConsentStatus.choices,
        help_text='Yes / No / Pending (Section K).',
    )
    public_location_level = models.CharField(
        max_length=20, blank=True, default='',
        choices=PublicLocationLevel.choices,
        help_text='Province / District / City / Do not disclose (Section K).',
    )
    information_restricted_from_publication = models.TextField(
        blank=True, default='',
        help_text='Free-text list of items withheld from publication (Section K).',
    )

    # ----- Section N: PUBLIC CASE SUMMARY -----
    public_summary = models.TextField(
        blank=True, default='',
        help_text='Approved-for-publication summary (Section N).',
    )
    public_status_text = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Public-facing status text (Section N).',
    )
    public_verification_level = models.CharField(
        max_length=50, blank=True, default='',
        choices=VerificationLevel.choices,
        help_text='Mirror of Section L for the public-facing display (Section N).',
    )

    # ----- Section P: WEBSITE ENTRY -----
    entered_in_world = models.CharField(
        max_length=20, blank=True, default='',
        choices=ConsentStatus.choices,
        help_text='Has the case been entered into Testimonies.World — Yes / No / Pending (Section P).',
    )
    entry_date = models.DateField(null=True, blank=True)
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='persons_entered',
    )
    second_person_check_completed = models.BooleanField(default=False)
    checked_against_original_documentation = models.BooleanField(default=False)
    final_reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='persons_final_reviewed',
    )
    final_date = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name_plural = 'persons'
        ordering = ['-updated_at']
        indexes = [
            # Single-column indexes accelerate common equality / ordering
            # paths used by the filter UI and statistics endpoint.
            models.Index(fields=['country'], name='person_country_idx'),
            models.Index(fields=['current_status'], name='person_current_status_idx'),
            models.Index(fields=['is_published'], name='person_is_published_idx'),
            models.Index(fields=['-updated_at'], name='person_updated_desc_idx'),
            # Composite covers the most common access path:
            # "published persons grouped by status" (statistics endpoint)
            # and the default list filter for unauthenticated viewers.
            models.Index(
                fields=['is_published', 'current_status'],
                name='person_pub_status_idx',
            ),
            # Standalone -created_at for the documented ?ordering=-created_at
            # sort on /api/persons/ and the "newest cases" landing page.
            models.Index(fields=['-created_at'], name='person_created_at_desc_idx'),
        ]

    def __str__(self):
        return f'{self.name} ({self.country})'

    def save(self, *args, **kwargs):
        self.country = normalize_country(self.country)
        super().save(*args, **kwargs)


class Report(models.Model):
    class SourceType(models.TextChoices):
        FIRSTHAND = 'firsthand', 'Firsthand'
        SECONDHAND = 'secondhand', 'Secondhand'
        NEWS = 'news', 'News report'
        DOCUMENT = 'document', 'Document'

    person = models.ForeignKey(
        Person, on_delete=models.CASCADE, related_name='reports'
    )
    source_type = models.CharField(
        max_length=20, choices=SourceType.choices, default=SourceType.FIRSTHAND
    )
    source_attribution = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Public attribution — e.g. "family member", "BBC report"'
    )
    reporter_name = models.CharField(
        max_length=255, blank=True, default=''
    )  # PRIVATE
    reporter_contact = models.TextField(blank=True, default='')  # PRIVATE

    # Dates — can be a range or single date
    date_start = models.DateField(null=True, blank=True)
    date_end = models.DateField(
        null=True, blank=True,
        help_text='Leave blank for single-date events'
    )

    # Location
    rough_location = models.CharField(max_length=255, blank=True, default='')
    precise_location = models.CharField(
        max_length=500, blank=True, default=''
    )  # PRIVATE

    # Content
    narrative = models.TextField()
    suspected_reason = models.TextField(
        blank=True, default='',
        help_text='What family/source believes is the reason'
    )
    official_reason = models.TextField(
        blank=True, default='',
        help_text='What the state officially charged'
    )

    is_private = models.BooleanField(
        default=False,
        help_text='If true, entire report hidden from public view'
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reports_created'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # =====================================================================
    # Documentation form fields — Sections C, D-metadata, F, G, I, J, L, M, O.
    # Same rule as Person: null / blank / empty-string defaults so legacy
    # reports remain valid; cutoff enforcement lives in serializers.
    # =====================================================================

    # ----- Section C: INCIDENT -----
    case_types = models.JSONField(
        default=list, blank=True,
        help_text='Section C case-type checklist — list from '
                 '{enforced_disappearance, arbitrary_detention, detention, '
                 'release_following, death_following, other}.',
    )
    case_type_other = models.CharField(
        max_length=255, blank=True, default='',
    )
    incident_date = models.DateField(
        null=True, blank=True,
        help_text='Date of incident / disappearance (Section C, 4-star field).',
    )
    incident_date_precision = models.CharField(
        max_length=20, blank=True, default='',
        choices=DatePrecision.choices,
        help_text='Exact / Approximate / Unknown (Section C).',
    )
    last_known_location = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Last known location of the person (Section C, 4-star field).',
    )
    incident_district = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Administrative district of the incident (Section C).',
    )
    incident_province = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Administrative province of the incident (Section C).',
    )
    # NOTE: existing `narrative` TextField is repurposed as Section C's
    # "General circumstances" — it has always been the free-text
    # incident narrative. We do not rename it for backwards
    # compatibility with legacy records and the existing UI.
    incident_information_source = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Source of this specific incident information (Section C).',
    )
    incident_verification = models.CharField(
        max_length=50, blank=True, default='',
        choices=VerificationLevel.choices,
        help_text='Verification status of the incident (Section C).',
    )

    # ----- Section F: DETENTION -----
    detention_alleged = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
        help_text='Section F (4-star): Was detention alleged?',
    )
    alleged_detention_location = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Alleged detention location (Section F).',
    )
    detention_acknowledged = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
        help_text='Was the detention officially acknowledged? (Section F)',
    )
    detention_information = models.TextField(
        blank=True, default='',
        help_text='Information / evidence about the detention (Section F).',
    )
    detention_verification = models.CharField(
        max_length=20, blank=True, default='',
        choices=VerificationStatus.choices,
        help_text='Per-detention verification status (Section F).',
    )

    # ----- Section G: SOURCES -----
    primary_source_type = models.CharField(
        max_length=30, blank=True, default='',
        choices=PrimarySourceType.choices,
        help_text='Primary source type (Section G).',
    )
    primary_source_description = models.CharField(
        max_length=500, blank=True, default='',
    )
    additional_source_type = models.CharField(
        max_length=30, blank=True, default='',
        choices=AdditionalSourceType.choices,
        help_text='Additional source type (Section G).',
    )
    additional_source_description = models.CharField(
        max_length=500, blank=True, default='',
    )
    source_consistency = models.CharField(
        max_length=30, blank=True, default='',
        choices=SourceConsistency.choices,
        help_text='Consistency between primary and additional sources (Section G).',
    )
    source_verification_notes = models.TextField(
        blank=True, default='',
        help_text='Free-text verification notes (Section G).',
    )

    # ----- Section I: LEGAL ACTION -----
    legal_fir_filed = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
        help_text='Was an FIR filed? (Section I, starred on the form)',
    )
    fir_number = models.CharField(max_length=200, blank=True, default='')
    police_station = models.CharField(max_length=255, blank=True, default='')
    legal_court_case = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
        help_text='Was a court case / petition filed? (Section I, starred)',
    )
    court_name = models.CharField(max_length=255, blank=True, default='')
    case_number = models.CharField(max_length=200, blank=True, default='')
    legal_commission_complaint = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
    )
    legal_lawyer_involved = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
    )
    current_legal_status = models.TextField(
        blank=True, default='',
        help_text='Current status of the legal process (Section I).',
    )

    # ----- Section J: GOVERNMENT / AUTHORITY RESPONSE -----
    official_response = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
    )
    responding_authority = models.CharField(
        max_length=255, blank=True, default='',
    )
    response_date = models.DateField(null=True, blank=True)
    response_type = models.CharField(
        max_length=30, blank=True, default='',
        choices=ResponseType.choices,
    )
    response_source_document = models.CharField(
        max_length=500, blank=True, default='',
    )
    response_verification = models.CharField(
        max_length=20, blank=True, default='',
        choices=VerificationStatus.choices,
        help_text='Per-response verification status (Section J).',
    )

    # ----- ABDUCTION / TAKING-INTO-CUSTODY EVENT -----
    # The structured form splits the incident across Sections C, F and J
    # (what happened, detention, official response). The publication card
    # needs one flat block for the abduction event itself — when it
    # happened, where, and who was responsible — so a reader does not have
    # to reconcile three sections into a single sentence. Kept on Report
    # (not Person) because the abduction is an event documented per
    # report, and a case file can carry several reports of the same event.
    date_of_abduction = models.DateField(
        null=True, blank=True,
        help_text='Date the person was abducted or taken into custody, when documented.',
    )
    time_of_abduction = models.TimeField(
        null=True, blank=True,
        help_text='Time of day of the abduction, when known.',
    )
    place_of_abduction = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Place where the abduction or custody event occurred.',
    )
    abductors = models.TextField(
        blank=True, default='',
        help_text='Identified or alleged perpetrators or state actors, when documented.',
    )

    # ----- Section L: VERIFICATION LEVEL -----
    verification_level = models.CharField(
        max_length=50, blank=True, default='',
        choices=VerificationLevel.choices,
        help_text='Case-level verification ladder (Section L).',
    )
    verification_reason = models.TextField(
        blank=True, default='',
        help_text='Why this level was assigned (Section L).',
    )
    unverified_information_remaining = models.TextField(
        blank=True, default='',
        help_text='Information that remains unverified (Section L).',
    )

    # ----- Section M: INTERNAL RISK / SECURITY (NEVER exposed publicly) -----
    # Gated by serializer — see `to_representation` in serializers.py.
    # The model fields exist on every Report; the serializer strips them
    # for everyone below Advocate role, and `internal_notes` for everyone
    # below Admin.
    risk_level = models.CharField(
        max_length=20, blank=True, default='',
        choices=RiskLevel.choices,
        help_text='INTERNAL — Section M. Never exposed via public API.',
    )
    risk_concerns = models.JSONField(
        default=list, blank=True,
        help_text='INTERNAL — Section M checklist.',
    )
    risk_concerns_other = models.CharField(
        max_length=255, blank=True, default='',
        help_text='INTERNAL — free-text when "other" is selected.',
    )
    internal_notes = models.TextField(
        blank=True, default='',
        help_text='INTERNAL — Section M. Stripped from public API always.',
    )

    # ----- Section O: QUALITY CONTROL -----
    qc_name_checked = models.BooleanField(default=False)
    qc_duplicate_check_completed = models.BooleanField(default=False)
    qc_date_checked = models.BooleanField(default=False)
    qc_location_checked = models.BooleanField(default=False)
    qc_status_checked = models.BooleanField(default=False)
    qc_sources_recorded = models.BooleanField(default=False)
    qc_evidence_checked = models.BooleanField(default=False)
    qc_legal_information_checked = models.BooleanField(default=False)
    qc_government_response_checked = models.BooleanField(default=False)
    qc_allegations_identified = models.BooleanField(default=False)
    qc_consent_checked = models.BooleanField(default=False)
    qc_sensitive_information_removed = models.BooleanField(default=False)
    qc_verification_level_assigned = models.BooleanField(default=False)
    qc_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reports_qc_reviewed',
    )
    qc_review_date = models.DateField(null=True, blank=True)
    qc_review_decision = models.CharField(
        max_length=30, blank=True, default='',
        choices=ReviewDecision.choices,
    )

    class Meta:
        ordering = ['-date_start', '-created_at']
        indexes = [
            # The default anonymous-viewer path filters by
            # `person__is_published=True AND is_private=False`. This
            # composite covers the per-person private-filter scan inside
            # ReportViewSet.get_queryset.
            models.Index(
                fields=['person', 'is_private'],
                name='report_person_private_idx',
            ),
            # Standalone indexes for the default Meta.ordering path
            # ('-date_start', '-created_at') and the
            # ?date_from/?date_to filter lookups. The composite above
            # doesn't cover the global sort.
            models.Index(fields=['-date_start'], name='report_date_start_desc_idx'),
            models.Index(fields=['-created_at'], name='report_created_at_desc_idx'),
        ]

    def __str__(self):
        return f'Report on {self.person.name} ({self.get_source_type_display()})'


class Source(models.Model):
    """A single source backing a Report.

    Reports are the canonical narrative; a Report can have multiple
    Sources attached (one per witness / news article / document). Each
    Source carries its own attribution, narrative, and privacy flag,
    so a public Report can still cite private sources without exposing
    them in the public read.

    Field shape mirrors Report.source_* intentionally — that lets a
    volunteer copy/paste between the primary-report fields and an
    additional-source entry without re-learning the form.
    """

    class SourceType(models.TextChoices):
        FIRSTHAND = 'firsthand', 'Firsthand'
        SECONDHAND = 'secondhand', 'Secondhand'
        NEWS = 'news', 'News report'
        DOCUMENT = 'document', 'Document'

    report = models.ForeignKey(
        Report, on_delete=models.CASCADE, related_name='sources',
    )
    source_type = models.CharField(
        max_length=20, choices=SourceType.choices, default=SourceType.FIRSTHAND,
    )
    source_attribution = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Public attribution — e.g. "family member", "BBC report"',
    )
    date_start = models.DateField(null=True, blank=True)
    narrative = models.TextField(blank=True, default='')
    is_private = models.BooleanField(
        default=False,
        help_text='Hide this source from public reads.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'Source for report {self.report_id} ({self.get_source_type_display()})'


class Media(StoredFileModel):
    stored_file_field = 'file'

    class MediaType(models.TextChoices):
        PHOTO = 'photo', 'Photo'
        DOCUMENT = 'document', 'Document'
        VIDEO = 'video', 'Video'
        LINK = 'link', 'External link'

    class Visibility(models.TextChoices):
        PUBLIC = 'public', 'Public'
        RESTRICTED = 'restricted', 'Restricted — authenticated users only'
        SENSITIVE = 'sensitive', 'Sensitive — advocates/admin only'

    person = models.ForeignKey(
        Person, on_delete=models.CASCADE,
        null=True, blank=True, related_name='media_files'
    )
    report = models.ForeignKey(
        Report, on_delete=models.CASCADE,
        null=True, blank=True, related_name='media_files'
    )
    file = models.FileField(
        upload_to=_media_upload_path,
        storage=media_storage_router,
        null=True, blank=True,
        validators=[upload_extension_validator, _upload_size_validator],
    )
    # Stored name of the untouched upload while `file` is a cleaned copy.
    original_file = models.CharField(
        max_length=255, null=True, blank=True, editable=False)
    # What the file was called when it was uploaded.
    original_name = models.CharField(
        max_length=255, null=True, blank=True, editable=False)
    url = models.URLField(max_length=1000, blank=True, default='')
    media_type = models.CharField(
        max_length=20, choices=MediaType.choices, default=MediaType.PHOTO
    )
    visibility = models.CharField(
        max_length=20, choices=Visibility.choices, default=Visibility.RESTRICTED
    )
    description = models.CharField(max_length=500, blank=True, default='')
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    # =====================================================================
    # Documentation form fields — Section H (Evidence classification).
    # Adds role labels on top of the existing file/visibility pipeline.
    # =====================================================================
    evidence_kind = models.CharField(
        max_length=40, blank=True, default='',
        choices=EvidenceKind.choices,
        help_text='Section H: FIR / Court petition / Photograph / etc.',
    )
    evidence_kind_other = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Free-text when evidence_kind = other.',
    )
    evidence_reference_number = models.CharField(
        max_length=200, blank=True, default='',
    )
    evidence_status = models.CharField(
        max_length=20, blank=True, default='',
        choices=EvidenceStatus.choices,
        help_text='Section H: Verified / Partially / Unverified / Pending.',
    )

    class Meta:
        verbose_name_plural = 'media'
        ordering = ['-created_at']
        indexes = [
            # Person/media-by-visibility is the most common media lookup
            # (person-detail page rendering photos first, then filtered
            # to visibility for the requester).
            models.Index(
                fields=['person', 'visibility'],
                name='media_person_visibility_idx',
            ),
            models.Index(
                fields=['report', 'visibility'],
                name='media_report_visibility_idx',
            ),
            # For the "show me photos for this person" / "show me docs
            # for this report" gallery views.
            models.Index(
                fields=['person', 'media_type'],
                name='media_person_type_idx',
            ),
        ]

    def __str__(self):
        target = self.person or self.report
        return f'{self.get_media_type_display()} — {target}'


class FamilyRelationship(models.Model):
    class RelationType(models.TextChoices):
        PARENT = 'parent', 'Parent'
        CHILD = 'child', 'Child'
        SIBLING = 'sibling', 'Sibling'
        SPOUSE = 'spouse', 'Spouse'
        OTHER = 'other', 'Other relative'

    person_a = models.ForeignKey(
        Person, on_delete=models.CASCADE, related_name='relationships_as_a'
    )
    person_b = models.ForeignKey(
        Person, on_delete=models.CASCADE, related_name='relationships_as_b'
    )
    relationship_type = models.CharField(
        max_length=20, choices=RelationType.choices
    )
    notes = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        indexes = [
            # relationship_type is low-cardinality but cheap to index;
            # speeds up `?relationship_type=sibling` style filters.
            models.Index(
                fields=['relationship_type'],
                name='familyrel_type_idx',
            ),
        ]
        constraints = [
            # Replaces the legacy `unique_together = ['person_a', 'person_b']`.
            # Semantically identical: one row per ordered (person_a, person_b)
            # pair regardless of relationship_type. Kept under the modern
            # constraints API so the rule surfaces in admin / inspectdb
            # and emits an explicit ALTER TABLE in migrations.
            models.UniqueConstraint(
                fields=['person_a', 'person_b'],
                name='familyrel_unique_pair',
            ),
            # Schema-level self-link guard. `FamilyRelationshipSerializer.validate`
            # rejects `person_a == person_b` with a friendly message; this
            # is defense-in-depth against direct ORM / admin / management-command
            # writes that bypass the serializer.
            models.CheckConstraint(
                condition=~models.Q(person_a=models.F('person_b')),
                name='familyrel_no_self_link',
            ),
        ]

    def __str__(self):
        return f'{self.person_a.name} — {self.get_relationship_type_display()} — {self.person_b.name}'


class CaseEvent(models.Model):
    """Documentation-form Section E — case timeline event.

    One row per dated event in the case file (detention, transfer,
    court hearing, release, status change, etc.). The form's "Event"
    column is captured in both `event_kind` (machine-readable) and
    `description` (free text), so the timeline can be displayed as
    chips on the structured side and a paragraph on the legacy side.

    Always child of `Person` (one timeline per case file). Optionally
    soft-linked back to the `Report` that introduced the event — that
    link is nullable and `SET_NULL` on delete so removing a Report
    doesn't also remove history.
    """

    class EventKind(models.TextChoices):
        INCIDENT = 'incident', 'Incident'
        DETENTION = 'detention', 'Detention'
        TRANSFER = 'transfer', 'Transfer'
        COURT_HEARING = 'court_hearing', 'Court hearing'
        RELEASE = 'release', 'Release'
        STATUS_CHANGE = 'status_change', 'Status change'
        OTHER = 'other', 'Other'

    person = models.ForeignKey(
        'Person', on_delete=models.CASCADE,
        related_name='timeline_events',
    )
    report = models.ForeignKey(
        'Report', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='events',
        help_text='Optional soft link back to the originating Report.',
    )
    event_date = models.DateField(null=True, blank=True)
    event_kind = models.CharField(
        max_length=30, blank=True, default='',
        choices=EventKind.choices,
    )
    description = models.TextField(blank=True, default='')
    source = models.CharField(max_length=500, blank=True, default='')
    verification = models.CharField(
        max_length=50, blank=True, default='',
        choices=VerificationLevel.choices,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # FK to the user who created the row. Nullable so historical
    # rows from before this column was added survive without a
    # forced backfill. SET_NULL on delete so removing a user
    # doesn't cascade-delete timeline history.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='+',
        help_text='User who created this event row. NULL for legacy rows or system actions.',
    )

    class Meta:
        ordering = ['event_date', '-created_at']
        indexes = [
            # Default per-person timeline read path: "show me this
            # person's events newest-first-by-event-date, fallback to
            # created_at". The composite covers the per-person list
            # query without a per-row sort.
            models.Index(
                fields=['person', '-event_date'],
                name='caseevent_person_date_idx',
            ),
        ]

    def __str__(self):
        kind = self.get_event_kind_display() if self.event_kind else 'Event'
        return f'{kind} — {self.person.name} ({self.event_date})'


class CaseUpdate(models.Model):
    """Documentation-form Section Q — Future Update on a case.

    One row per follow-up update after the case was first entered
    into Testimonies.World. Distinct from `CaseEvent`, which records
    anything that happened to the person; this records anything that
    happened to *the case file* (new evidence, new status, new
    verification).

    Always child of `Person` (a case file is per-person). Verification
    uses `VerificationStatusUpdate` (5-state) — distinct from the
    case-level `VerificationLevel` ladder; an update may be
    Unverified or Pending without retroactively changing the case
    ladder.
    """

    person = models.ForeignKey(
        'Person', on_delete=models.CASCADE,
        related_name='updates',
    )
    update_date = models.DateField(null=True, blank=True)
    new_information = models.TextField(blank=True, default='')
    source = models.CharField(max_length=500, blank=True, default='')
    evidence = models.TextField(blank=True, default='')
    verification = models.CharField(
        max_length=20, blank=True, default='',
        choices=VerificationStatusUpdate.choices,
    )
    status_changes = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
        help_text='Does this update change the case status?',
    )
    new_status = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Free-text new status (Section Q).',
    )
    website_updated = models.CharField(
        max_length=20, blank=True, default='',
        choices=YesNoUnknown.choices,
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='case_updates_verified',
    )
    verified_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Newest update first — the dashboard "what's changed
        # recently?" view.
        ordering = ['-update_date', '-created_at']

    def __str__(self):
        return f'Update on {self.person.name} ({self.update_date})'


class AuditLog(models.Model):
    class Action(models.TextChoices):
        VIEWED = 'viewed', 'Viewed'
        DOWNLOADED = 'downloaded', 'Downloaded'
        EDITED = 'edited', 'Edited'
        DELETED = 'deleted', 'Deleted'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='audit_logs'
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    target_type = models.CharField(max_length=50)
    target_id = models.IntegerField()
    details = models.TextField(blank=True, default='')
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']
        indexes = [
            # AuditLog is the canonical "what happened to object X?" log —
            # (target_type, target_id) is the lookup that powers that view.
            models.Index(
                fields=['target_type', 'target_id'],
                name='audit_target_idx',
            ),
            # "Show me everything user U did, newest first" — the
            # accountability surface for advocates reviewing their own
            # activity.
            models.Index(
                fields=['user', '-timestamp'],
                name='audit_user_time_idx',
            ),
            # Standalone -timestamp for the default /api/audit-logs/
            # list page, which sorts by -timestamp without a user
            # filter (so audit_user_time_idx doesn't apply).
            models.Index(fields=['-timestamp'], name='audit_timestamp_desc_idx'),
        ]

    def __str__(self):
        return f'{self.user} {self.action} {self.target_type}#{self.target_id}'


class PreApprovedEmail(models.Model):
    """Email addresses authorized to create an account via Google OAuth.

    Used by ``cases.adapters.CustomSocialAccountAdapter`` as one of
    the three authorization gates alongside ``is_staff`` and
    membership in the ``Volunteer`` / ``Advocate`` groups. Admin-only
    via Django admin (see ``cases/admin.py``); no self-service signup
    path exists or will be added — invitations are issued by an
    operator and recorded here before the invitee tries to log in.

    The table is intentionally empty on first deploy; admins populate
    it as new invites come in. No seed data ships in any migration.
    """
    email = models.EmailField(unique=True)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='preapproved_emails_added',
    )
    added_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(
        max_length=255, blank=True, default='',
        help_text='Why this email was pre-approved — e.g. "partner NGO contact".',
    )

    class Meta:
        ordering = ['email']
        verbose_name = 'pre-approved email'
        verbose_name_plural = 'pre-approved emails'

    def __str__(self):
        return self.email


# ============================================================================
# Testimonials — publication-facing wrapper around cases.
#
# Testimonials are read-mostly "published artifacts" derived from
# casework (Person / Report). They have their own lifecycle (draft →
# review → published) and a stricter privacy posture than the source
# casework (source-hidden, location-masking, family-protection).
#
# All "export-relevant" columns are simple primitives — title,
# narrative, dates — to keep the export contract stable. Encrypted
# columns (source identity, precise location) live in `BinaryField`
# slots and never leave the server in plaintext.
#
# Schema-versioning: see the README "Testimonials" section. Bump
# `schema_version` manually when adding a column that participates
# in the canonical export shape (`TestimonialExportSerializer`).
# ============================================================================


class TestimonialTag(models.Model):
    """Free-form tag taxonomy for testimonials (e.g. `arbitrary-detention`,
    `family-testimony`, `press-quote`). Stored as a lookup table so the
    frontend and export contract can reference stable IDs."""

    name = models.SlugField(max_length=64, unique=True)
    description = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Testimonial(models.Model):
    class SourceVisibility(models.TextChoices):
        PUBLIC_NAMED = 'public_named', 'Public — named'
        PUBLIC_ANONYMOUS = 'public_anonymous', 'Public — anonymous'
        HIDDEN = 'hidden', 'Hidden'

    class LocationVisibility(models.TextChoices):
        PUBLIC_PRECISE = 'public_precise', 'Public — precise'
        PUBLIC_REGION = 'public_region', 'Public — region only'
        PUBLIC_COUNTRY = 'public_country', 'Public — country only'
        HIDDEN = 'hidden', 'Hidden'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        UNDER_REVIEW = 'under_review', 'Under review'
        PUBLISHED = 'published', 'Published'
        REJECTED = 'rejected', 'Rejected'
        ARCHIVED = 'archived', 'Archived'
        # NOTE: 'approved' is intentionally NOT a current Status. The
        # 2-step workflow (under_review → approved → published) was
        # collapsed into a single /approve/ action that lands at
        # PUBLISHED directly. The 'approved' string may still exist
        # in the database column for legacy rows pre-dating the
        # collapse; the model does not enumerate it, and no code path
        # creates new rows at this status. The approved_by /
        # approved_at columns are likewise legacy-only.

    # ----- Reference to source casework (soft FK) -----
    person = models.ForeignKey(
        'Person', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials',
        help_text='Underlying Person this testimonial is built from.',
    )
    report = models.ForeignKey(
        'Report', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials',
        help_text='Optional Report-level link (one event, one testimonial).',
    )

    # ----- Identity -----
    title = models.CharField(max_length=255, blank=True, default='')
    # Slug is auto-generated in save() when blank, so a creator
    # never needs to invent one. Slug remains unique=True so the
    # model enforces no-collision; the auto-gen uses a 12-hex prefix
    # of uuid4 → collision probability is ~1e-7 over 1B rows.
    slug = models.SlugField(max_length=255, unique=True, blank=True)
    language = models.CharField(max_length=10, default='en')

    # ----- Structured content (front-end falls back to legacy case data) -----
    country = models.CharField(max_length=100, blank=True, default='')
    region = models.CharField(max_length=255, blank=True, default='')
    incident_date = models.DateField(null=True, blank=True)
    incident_types = models.JSONField(default=list, blank=True)
    summary = models.TextField(blank=True, default='')
    narrative = models.TextField(blank=True, default='')
    outcome = models.TextField(blank=True, default='')

    # ----- Source privacy -----
    source_visibility = models.CharField(
        max_length=20, choices=SourceVisibility.choices,
        default=SourceVisibility.HIDDEN,
    )
    # Fernet ciphertext of the real source identity. Decrypted only via
    # `Testimonial.get_source()` (gated by CanViewEncryptedSource).
    source_encrypted = models.BinaryField(null=True, blank=True)
    # Public-safe descriptor (e.g. "Family member", "Witness"). Always
    # available — this is what shows on the public page.
    public_source_label = models.CharField(max_length=255, blank=True, default='')

    # ----- Location privacy -----
    location_visibility = models.CharField(
        max_length=20, choices=LocationVisibility.choices,
        default=LocationVisibility.PUBLIC_REGION,
    )
    precise_location_encrypted = models.BinaryField(null=True, blank=True)
    public_location_display = models.CharField(max_length=500, blank=True, default='')

    # ----- Auto-protection flags -----
    family_protected = models.BooleanField(default=True)
    contact_protected = models.BooleanField(default=True)

    # ----- Approval workflow -----
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DRAFT,
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials_submitted',
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials_reviewed',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True, default='')
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials_approved',
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials_published',
    )
    published_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    # ----- Verification (mirrors cases.Report.verification_level) -----
    verification_level = models.CharField(
        max_length=50, blank=True, default='',
        choices=VerificationLevel.choices,
    )

    tags = models.ManyToManyField(TestimonialTag, blank=True, related_name='testimonials')

    # ----- Schema versioning + export lock -----
    # Bump manually when adding a column that participates in the
    # canonical export shape (`TestimonialExportSerializer`). See
    # README "Testimonials — schema versioning".
    schema_version = models.PositiveSmallIntegerField(default=1)
    # Set when an export has been generated for this row. Acts as a
    # "pinned" mark so re-exports don't churn.
    is_exported = models.BooleanField(default=False)

    # ----- Meta -----
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='testimonials_created',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Translation group: siblings (different languages of the same
    # testimonial) share a UUID. Single-language testimonials share
    # their own UUID with themselves — pattern matches international-
    # body expectations (one row per language per topic).
    translation_group = models.UUIDField(default=uuid.uuid4, editable=False)

    class Meta:
        ordering = ['-published_at', '-created_at']
        indexes = [
            # Default publication list: published, newest first.
            models.Index(
                fields=['status', '-published_at'],
                name='testim_status_pub_idx',
            ),
            # Locale filter on public list / sitemap.
            models.Index(
                fields=['language', 'status'],
                name='testim_lang_status_idx',
            ),
            # Translation siblings lookup (translation switcher).
            models.Index(
                fields=['translation_group'],
                name='testim_translation_idx',
            ),
        ]

    def __str__(self):
        return f'{self.title or "(untitled)"} [{self.language}] {self.status}'

    def save(self, *args, **kwargs):
        """Auto-generate slug from translation_group UUID when blank.

        Pre-fill before super().save() so the unique constraint can
        fail loudly at INSERT rather than on a follow-up UPDATE.
        """
        if not self.slug:
            # 12 hex chars from the translation_group uuid — same
            # language siblings share a translation_group and get
            # different slugs because uuid.uuid4 is called again
            # here (we don't reuse the group as the slug).
            base = uuid.uuid4().hex[:12]
            self.slug = f't-{base}'
        super().save(*args, **kwargs)

    # -- Encrypted accessors -----------------------------------------------
    # These are the only sanctioned read paths for the ciphertext
    # columns. Direct .source_encrypted access is forbidden by the
    # serializer (not exposed) — that contract is what makes the
    # encryption meaningful.

    def set_source(self, plaintext: str) -> None:
        from .testimonials.encryption import encrypt_str
        self.source_encrypted = encrypt_str(plaintext or '')

    def get_source(self):
        """Return the decrypted source identity. Caller MUST verify
        `CanViewEncryptedSource` first — see views.py."""
        from .testimonials.encryption import decrypt_str
        return decrypt_str(self.source_encrypted)

    def set_precise_location(self, plaintext: str) -> None:
        from .testimonials.encryption import encrypt_str
        self.precise_location_encrypted = encrypt_str(plaintext or '')

    def get_precise_location(self):
        from .testimonials.encryption import decrypt_str
        return decrypt_str(self.precise_location_encrypted)


class CaseAdoption(models.Model):
    """A volunteer's claim: "I am responsible for following this case".

    This app owns the fact; other apps (VolKit) only read it. It is a
    table of its own and not a CaseworkRecord: casework is the
    advocate's record of actions taken, an adoption is who is watching.

    One adopter per case, enforced by the unique `person`. The row stays
    in the table after it lapses. Whether it still holds is computed on
    read from `renewed_at` and `settings.ADOPTION_DAYS` (see
    `cases/adoption.py`); nothing expires it in the background, and
    adopting a case whose row has lapsed replaces that row.
    """

    person = models.OneToOneField(
        Person, on_delete=models.CASCADE, related_name='adoption',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='case_adoptions',
    )
    adopted_at = models.DateTimeField()
    renewed_at = models.DateTimeField()

    class Meta:
        indexes = [
            # "my active adoptions" (?adopted=1) reads by user.
            models.Index(fields=['user'], name='adoption_user_idx'),
        ]

    def __str__(self):
        return f'person {self.person_id} adopted by user {self.user_id}'


class DisappearanceFile(models.Model):
    """What the UN Working Group on Enforced Disappearances needs for one case.

    PRIVATE: advocates and admins only, and never part of the person API.
    See `cases/un_files/`.
    """

    class PerpetratorType(models.TextChoices):
        STATE = 'state', 'State forces'
        STATE_SUPPORTED = 'state_supported', 'State-supported forces'
        UNIDENTIFIED = 'unidentified', 'Not identified, but believed linked to the State'
        NON_STATE = 'non_state', 'Non-State actor'

    class SubmitterRole(models.TextChoices):
        FAMILY = 'family', 'Relative of the disappeared person'
        ORGANIZATION = 'organization', 'Organization acting for the family'

    class YesNo(models.TextChoices):
        YES = 'yes', 'Yes'
        NO = 'no', 'No'

    person = models.OneToOneField(
        Person, on_delete=models.CASCADE, related_name='disappearance_file'
    )

    # Values are entered or confirmed by the team, never copied silently from the
    # public case. Section numbers follow the UN form.

    # 1. The disappeared person
    given_names = models.CharField(max_length=255, blank=True, default='')
    family_names = models.CharField(max_length=255, blank=True, default='')
    name_original_language = models.CharField(max_length=255, blank=True, default='')
    aliases = models.CharField(max_length=500, blank=True, default='')
    gender = models.CharField(
        max_length=1, choices=Person.Gender.choices, blank=True, default=''
    )
    occupation = models.CharField(max_length=255, blank=True, default='')
    father_name = models.CharField(max_length=255, blank=True, default='')
    mother_name = models.CharField(max_length=255, blank=True, default='')
    date_of_birth = models.DateField(null=True, blank=True)
    age = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(120)],
        help_text='Age when they disappeared, if the date of birth is unknown'
    )
    place_of_birth = models.CharField(max_length=255, blank=True, default='')
    id_type = models.CharField(max_length=100, blank=True, default='')
    id_number = models.CharField(max_length=100, blank=True, default='')
    id_issue_date = models.DateField(null=True, blank=True)
    id_issue_place = models.CharField(max_length=255, blank=True, default='')
    nationality = models.CharField(max_length=100, blank=True, default='')
    address = models.CharField(max_length=500, blank=True, default='')
    other_address = models.CharField(max_length=500, blank=True, default='')
    marital_status = models.CharField(max_length=50, blank=True, default='')
    indigenous = models.CharField(
        max_length=3, choices=YesNo.choices, blank=True, default=''
    )
    pregnant = models.CharField(
        max_length=3, choices=YesNo.choices, blank=True, default=''
    )

    # 2. The facts
    disappearance_date = models.DateField(null=True, blank=True)
    date_is_approximate = models.BooleanField(
        default=False, help_text='Only the month and year are known'
    )
    disappearance_place = models.CharField(max_length=500, blank=True, default='')
    seen_after = models.CharField(
        max_length=3, choices=YesNo.choices, blank=True, default='',
        help_text='Was the person seen after the disappearance?'
    )
    last_seen_date = models.CharField(max_length=255, blank=True, default='')
    last_seen_place = models.TextField(blank=True, default='')
    circumstances = models.TextField(blank=True, default='')
    perpetrator_type = models.CharField(
        max_length=20, choices=PerpetratorType.choices, blank=True, default=''
    )
    perpetrator_details = models.TextField(blank=True, default='')
    witnesses = models.TextField(blank=True, default='')
    additional_information = models.TextField(blank=True, default='')

    # 3. Actions taken after the disappearance
    complaints = models.TextField(blank=True, default='')
    other_steps = models.TextField(blank=True, default='')
    no_action_reason = models.TextField(blank=True, default='')

    # 4. Who is submitting
    submitter_role = models.CharField(
        max_length=20, choices=SubmitterRole.choices, blank=True, default=''
    )
    submitter_given_name = models.CharField(max_length=255, blank=True, default='')
    submitter_family_name = models.CharField(max_length=255, blank=True, default='')
    submitter_relationship = models.CharField(max_length=255, blank=True, default='')
    submitter_contact = models.TextField(blank=True, default='')
    organization_name = models.CharField(max_length=255, blank=True, default='')
    organization_contact = models.TextField(blank=True, default='')

    # Mandatory questions when an organization submits
    family_consent = models.CharField(
        max_length=3, choices=YesNo.choices, blank=True, default=''
    )
    consent_given_by = models.CharField(max_length=255, blank=True, default='')
    consent_date = models.DateField(null=True, blank=True)
    can_follow_up = models.CharField(
        max_length=3, choices=YesNo.choices, blank=True, default=''
    )

    # 5. Keep the victim's name out of public UN reports
    keep_name_confidential = models.CharField(
        max_length=3, choices=YesNo.choices, blank=True, default=''
    )

    internal_notes = models.TextField(blank=True, default='')

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'UN file — {self.person.name}'

    @property
    def full_name(self):
        return f'{self.given_names} {self.family_names}'.strip()

    def requirements(self):
        """The one rule for what the UN form needs.

        Returns (label, [(field, answered), ...]) for every required answer.
        `missing_items` and `missing_fields` are both read from this.
        """
        by_family = self.submitter_role == self.SubmitterRole.FAMILY
        yes = self.YesNo.YES
        seen_later = self.seen_after == yes
        reqs = [
            ('Full name', [('given_names', self.given_names)]),
            ('Date of disappearance', [('disappearance_date', self.disappearance_date)]),
            ('Place of disappearance', [('disappearance_place', self.disappearance_place)]),
            ('Whether they were seen later', [
                ('seen_after', self.seen_after),
                *([('last_seen_date', self.last_seen_date),
                   ('last_seen_place', self.last_seen_place)] if seen_later else []),
            ]),
            ('Forces considered responsible', [
                ('perpetrator_type', self.perpetrator_type),
                ('perpetrator_details', self.perpetrator_details),
            ]),
            # Any one of the three answers it; the first box is where to start
            ('Search efforts', [(
                'complaints',
                self.complaints or self.other_steps or self.no_action_reason,
            )]),
            ('Who is submitting', [
                ('submitter_role', self.submitter_role),
                ('submitter_given_name', self.submitter_given_name),
                ('submitter_contact', self.submitter_contact),
                *([('submitter_relationship', self.submitter_relationship)] if by_family
                  else [('organization_name', self.organization_name)]),
            ]),
        ]
        if not by_family:
            reqs += [
                ('Family consent', [
                    ('family_consent', self.family_consent == yes),
                    ('consent_given_by', self.consent_given_by),
                ]),
                ('Follow-up with the family', [('can_follow_up', self.can_follow_up == yes)]),
            ]
        elif self.family_consent == self.YesNo.NO:
            reqs.append(('Family consent', [('family_consent', False)]))
        return reqs

    def missing_groups(self):
        """[{'label', 'fields'}] for each required answer not complete yet."""
        groups = []
        for label, checks in self.requirements():
            fields = [field for field, answered in checks if not answered]
            if fields:
                groups.append({'label': label, 'fields': fields})
        return groups

    def missing_items(self):
        """Labels of every required answer the UN form still needs."""
        return [group['label'] for group in self.missing_groups()]

    def missing_fields(self):
        """Names of the exact fields that are empty, in form order."""
        return [field for group in self.missing_groups() for field in group['fields']]

    @property
    def is_ready(self):
        """The standard form covers State and State-linked forces only."""
        return (
            self.perpetrator_type != self.PerpetratorType.NON_STATE
            and not self.missing_items()
        )
