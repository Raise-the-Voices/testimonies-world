<script lang="ts">
	import { base } from '$app/paths';
	import FormOutline from '$lib/FormOutline.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { beforeNavigate, goto, invalidateAll } from '$app/navigation';
	import { onMount } from 'svelte';
	import { user, isVolunteer, isAdvocate, isAdmin, loadSession } from '$lib/session';
	import { createPerson, createReport, getCategories, request, ApiError } from '$lib/api';
	import { showToast } from '$lib/toast';
	import Icon from '$lib/Icon.svelte';
	import SourcesField from '$lib/SourcesField.svelte';
	import type { SourceEntry } from '$lib/SourcesField.svelte';
	import MediaField from '$lib/MediaField.svelte';
	import type { MediaEntry } from '$lib/MediaField.svelte';
	import type { PersonCategory } from '$lib/types';
	import {
		loadDraft,
		saveDraft,
		clearDraft,
		hasDraft,
		formatDraftAge,
		type SubmitDraft,
	} from '$lib/submitDraft';
	import { focusFirstFormError } from '$lib/formFocus';
	import { monthYearToIsoDate } from '$lib/dateFormat';
	import { validatePersonWriteRequest } from '$lib/schemas/personForm';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth: read `data.user` first (populated by +layout.ts
	// on every navigation) so SSR HTML matches post-hydration HTML on
	// hard refresh. Falls back to `$user` for client-side reactivity
	// (logout, cross-tab session expiry).
	let currentUser = $derived(data.user ?? $user);
	let isAdminUser = $derived(isAdmin(currentUser));
	// Reactive: hide `sensitive` from media visibility dropdown for users
	// who can't mark sensitive. Mirrors MediaUploadModal + the
	// MediaViewSet server-side gate (views.py:904). Re-evaluates when
	// the user store flips (login, role change).
	let canMarkSensitiveMedia = $derived(
		isAdvocate(currentUser) || isAdmin(currentUser),
	);
	let categories: PersonCategory[] = $state([]);
	let saving = $state(false);
	let refreshing = $state(false);
	// Top-level banner — ONLY for API / auth / server failures.
	let formError = $state('');
	let formErrorKind = $state<'auth' | 'server' | 'other'>('other');
	// Per-media-item failure messages collected after the Report POST
	// succeeds. The partial-failure banner renders when this is non-
	// empty. Cleared on a successful submit or when the volunteer
	// dismisses it.
	let mediaFailures = $state<string[]>([]);
	// Per-field errors — shown inline below each field.
	let errors = $state<Record<string, string>>({});

	// `draftSavedAt` drives the "Saved Xm ago" status pill in the header.
	// `justRestored` shows the transient "Draft restored from your last
	// session" pill for ~6s after mount-time auto-restore, then falls
	// back to the steady pill. `restoredSnapshot` is the payload JSON
	// captured at restore, used by the auto-save $effect to detect the
	// first user edit and dismiss the flash.
	// `draftSaveError` surfaces localStorage quota / private-mode
	// failures in the same pill (silent failure is worse than no draft).
	let draftSavedAt = $state<string | null>(null);
	let justRestored = $state(false);
	let restoredSnapshot: string | null = null;
	let restoreClearTimer: ReturnType<typeof setTimeout> | null = null;
	let draftSaveError = $state(false);
	// Resets to "" once a submit succeeds — gates the beforeNavigate
	// guard so the post-submit goto() doesn't trigger the unsaved-changes
	// prompt. Set to true after handleSubmit() resolves successfully.
	let submitted = $state(false);
	// Dirty-tracking: captured once on mount (after restoreFromDraft, if
	// any). The form is "dirty" iff the current serialized payload
	// diverges from this snapshot. Drives the beforeNavigate prompt.
	let initialSnapshot = '';
	// Per-call guard: the helper APIs need a non-undefined username,
	// but TS can't narrow `currentUser.username` through the
	// `authenticated` check alone. Empty string makes loadDraft /
	// saveDraft / clearDraft no-op (their first guard is `if (!username)
	// return`), so this is safe.
	const draftKey = $derived(currentUser.username ?? '');

	// Character-counter ceilings
	const MAX_NARRATIVE = 5000;
	const MAX_SHORT = 1000;
	const MAX_ALIASES = 500;       // matches models.Person.aliases
	const MAX_LEGAL_NAME = 255;
	const MAX_PROFILE_IMAGE = 5 * 1024 * 1024; // 5 MB

	// Person fields — identity
	let name = $state('');
	let legalName = $state('');
	let aliasesRaw = $state('');         // comma-separated; presented as tags
	let country = $state('');

	// Person fields — demographics & location
	let currentStatus = $state('unknown');
	let medicalStatus = $state('unknown');
	let roughLocation = $state('');
	let preciseLocation = $state('');
	let lastKnownDate = $state('');
	// Form holds YYYY-MM; wire (DateField) needs YYYY-MM-DD. Derive once
	// so both multipart and JSON submit paths stay in sync.
	let lastKnownDateIso = $derived(monthYearToIsoDate(lastKnownDate));
	let ethnicity = $state('');
	let gender = $state('');
	// Age at the time of the incident (replaces Date of Birth — we
	// usually don't have a precise DOB but we can usually guess the
	// age). Empty string means "unspecified"; the wire field is
	// `age_at_incident`. Validated 0-150 server-side.
	let ageAtIncident = $state<number | ''>('');
	// Person's occupation at the time of the incident. Backend field
	// is `occupation`; max_length 255, blank allowed.
	let occupation = $state('');

	// Person fields — media, evidence quality, privacy, verification
	let qualityTier = $state<number | ''>('');
	let profileImageFile = $state<File | null>(null);
	let profileImagePreview = $state<string | null>(null);
	let profileImageCleared = $state(false);  // explicit "remove image" signal
	let medicalNotes = $state('');
	let authoritativeSource = $state('');
	let authoritativeUrl = $state('');
	let isPublished = $state(true);
	let selectedCategories: number[] = $state([]);

	// Re-added — was lost in the script-block rewrite above.
	let summaryNarrative = $state('');

	// Initial report fields
	let sourceType = $state('firsthand');
	let sourceAttribution = $state('');
	let reporterName = $state('');
	let reporterContact = $state('');
	let reportDateStart = $state('');
	let reportRoughLocation = $state('');
	let narrative = $state('');
	let suspectedReason = $state('');
	let officialReason = $state('');

	// Sources + Media attached to the new Report. The bound arrays are
	// owned by the child components (SourcesField / MediaField); the
	// parent reads them at submit time. With the 2026-10-02 link-only
	// simplification, MediaField entries have no `file` field — only
	// url / description / visibility / media_type.
	let sourceEntries = $state<SourceEntry[]>([]);
	let mediaEntries = $state<MediaEntry[]>([]);

	function buildDraftPayload(): Record<string, unknown> {
		// The `profileImageFile` binary is intentionally NOT included —
		// it doesn't survive JSON.stringify and would blow past the
		// ~5MB localStorage quota. The `profileImageCleared` flag IS
		// saved so the user's "remove image" intent survives a refresh.
		// Media rows are now link-only (url + description) and round-
		// trip cleanly without stripping.
		return {
			name,
			legalName,
			aliasesRaw,
			country,
			currentStatus,
			medicalStatus,
			roughLocation,
			preciseLocation,
			lastKnownDate,
			ethnicity,
			gender,
			ageAtIncident,
			occupation,
			qualityTier,
			profileImageCleared,
			medicalNotes,
			authoritativeSource,
			authoritativeUrl,
			isPublished,
			selectedCategories: [...selectedCategories],
			summaryNarrative,
			sourceType,
			sourceAttribution,
			reporterName,
			reporterContact,
			reportDateStart,
			reportRoughLocation,
			narrative,
			suspectedReason,
			officialReason,
			sourceEntries: sourceEntries.map((s) => ({ ...s })),
			mediaEntries: mediaEntries.map((m) => ({ ...m })),
		};
	}

	// Local draft shapes — used purely by restoreFromDraft's runtime
	// type guards. Drafts are untyped JSON, so each property is
	// optional in the guard. Keeping these private to this file
	// avoids widening the global lib/types.ts surface for one call
	// site.
	interface DraftSourceShape {
		uid?: unknown;
		source_type?: unknown;
		source_attribution?: unknown;
		narrative?: unknown;
		is_private?: unknown;
	}
	interface DraftMediaShape {
		uid?: unknown;
		media_type?: unknown;
		visibility?: unknown;
		description?: unknown;
		url?: unknown;
	}

	function isDraftSource(s: unknown): s is SourceEntry {
		if (typeof s !== 'object' || s === null) return false;
		const o = s as DraftSourceShape;
		return (
			typeof o.uid === 'number' &&
			typeof o.source_type === 'string' &&
			typeof o.source_attribution === 'string' &&
			typeof o.narrative === 'string' &&
			typeof o.is_private === 'boolean'
		);
	}

	function isDraftMedia(m: unknown): m is MediaEntry {
		if (typeof m !== 'object' || m === null) return false;
		const o = m as DraftMediaShape;
		return (
			typeof o.uid === 'number' &&
			typeof o.media_type === 'string' &&
			typeof o.visibility === 'string' &&
			typeof o.description === 'string' &&
			typeof o.url === 'string'
		);
	}

	function restoreFromDraft(draft: SubmitDraft) {
		const p = draft.payload as Record<string, unknown>;
		// Defensive per-field assignment — keeps the form usable even
		// if a future schemaVersion-bumped payload is partially valid
		// (loadDraft drops unknown-schema drafts, but a same-version
		// payload with a renamed field would otherwise throw on
		// destructuring).
		if (typeof p.name === 'string') name = p.name;
		if (typeof p.legalName === 'string') legalName = p.legalName;
		if (typeof p.aliasesRaw === 'string') aliasesRaw = p.aliasesRaw;
		if (typeof p.country === 'string') country = p.country;
		if (typeof p.currentStatus === 'string') currentStatus = p.currentStatus;
		if (typeof p.medicalStatus === 'string') medicalStatus = p.medicalStatus;
		if (typeof p.roughLocation === 'string') roughLocation = p.roughLocation;
		if (typeof p.preciseLocation === 'string') preciseLocation = p.preciseLocation;
		if (typeof p.lastKnownDate === 'string') lastKnownDate = p.lastKnownDate;
		if (typeof p.ethnicity === 'string') ethnicity = p.ethnicity;
		if (typeof p.gender === 'string') gender = p.gender;
		// ageAtIncident: empty string OR a finite number
		if (p.ageAtIncident === '' || (typeof p.ageAtIncident === 'number' && Number.isFinite(p.ageAtIncident))) {
			ageAtIncident = p.ageAtIncident;
		}
		if (typeof p.occupation === 'string') occupation = p.occupation;
		if (p.qualityTier === '' || typeof p.qualityTier === 'number') qualityTier = p.qualityTier;
		if (typeof p.profileImageCleared === 'boolean') profileImageCleared = p.profileImageCleared;
		if (typeof p.medicalNotes === 'string') medicalNotes = p.medicalNotes;
		if (typeof p.authoritativeSource === 'string') authoritativeSource = p.authoritativeSource;
		if (typeof p.authoritativeUrl === 'string') authoritativeUrl = p.authoritativeUrl;
		if (typeof p.isPublished === 'boolean') isPublished = p.isPublished;
		if (Array.isArray(p.selectedCategories)) {
			selectedCategories = p.selectedCategories.filter((n: unknown) => typeof n === 'number');
		}
		if (typeof p.summaryNarrative === 'string') summaryNarrative = p.summaryNarrative;
		if (typeof p.sourceType === 'string') sourceType = p.sourceType;
		if (typeof p.sourceAttribution === 'string') sourceAttribution = p.sourceAttribution;
		if (typeof p.reporterName === 'string') reporterName = p.reporterName;
		if (typeof p.reporterContact === 'string') reporterContact = p.reporterContact;
		if (typeof p.reportDateStart === 'string') reportDateStart = p.reportDateStart;
		if (typeof p.reportRoughLocation === 'string') reportRoughLocation = p.reportRoughLocation;
		if (typeof p.narrative === 'string') narrative = p.narrative;
		if (typeof p.suspectedReason === 'string') suspectedReason = p.suspectedReason;
		if (typeof p.officialReason === 'string') officialReason = p.officialReason;
		// Sources restored from draft — text only (no file concept here).
		// Per-field guards drop malformed entries; same defensive pattern
		// as the rest of this function.
		if (Array.isArray(p.sourceEntries)) {
			sourceEntries = (p.sourceEntries as unknown[]).filter(isDraftSource);
		}
		// Media restored from draft — round-trip url/visibility/media_type
		// cleanly (no `file` field any more, per 2026-10-02 link-only
		// simplification). Defense in depth: force-snap
		// `visibility: 'sensitive'` to `'restricted'` if the current
		// user lacks permission, so the backend doesn't 403 an entry
		// that survived only because the draft key was shared between
		// users.
		if (Array.isArray(p.mediaEntries)) {
			mediaEntries = (p.mediaEntries as unknown[])
				.filter(isDraftMedia)
				.map((m) => ({
					...m,
					media_type: 'link',
					visibility:
						!canMarkSensitiveMedia && m.visibility === 'sensitive'
							? 'restricted'
							: m.visibility,
				}));
		}
	}

	function clearRestoredFlash() {
		justRestored = false;
		restoredSnapshot = null;
		if (restoreClearTimer) {
			clearTimeout(restoreClearTimer);
			restoreClearTimer = null;
		}
	}

	function discardDraft() {
		if (!currentUser.authenticated) return;
		clearDraft(draftKey);
		clearRestoredFlash();

		// Reset every form field to its initial state. Same defaults as
		// the `let ... = $state(...)` declarations above. Without this
		// the form stays pre-filled after Discard — the manual banner
		// era never had this problem because the form started empty.
		name = ''; legalName = ''; aliasesRaw = ''; country = '';
		currentStatus = 'unknown'; medicalStatus = 'unknown';
		roughLocation = ''; preciseLocation = ''; lastKnownDate = '';
		ethnicity = ''; gender = ''; ageAtIncident = ''; occupation = '';
		qualityTier = ''; profileImageFile = null;
		profileImagePreview = null; profileImageCleared = false;
		medicalNotes = ''; authoritativeSource = '';
		authoritativeUrl = ''; isPublished = true;
		selectedCategories = [];
		summaryNarrative = '';
		sourceType = 'firsthand'; sourceAttribution = '';
		reporterName = ''; reporterContact = '';
		reportDateStart = ''; reportRoughLocation = '';
		narrative = ''; suspectedReason = ''; officialReason = '';
		sourceEntries = []; mediaEntries = [];
		errors = {};

		draftSavedAt = null;
	}

	// --- Auto-save $effect ------------------------------------------------
	// Debounced write: only after the user has paused for 1.5s, then
	// every change restarts the timer. This keeps localStorage writes
	// to a few per minute during heavy editing, not per keystroke.
	// The skipIfSamePayload guard prevents re-writing identical state
	// (e.g., a user typing and deleting back to the original text).
	let saveTimer: ReturnType<typeof setTimeout> | null = null;
	let lastSerialized = '';
	$effect(() => {
		// Track every captured field. Touching each one re-runs the
		// effect. We don't read the values — only access them — and
		// then serialize inside the timeout callback.
		const payload = buildDraftPayload();
		const serialized = JSON.stringify(payload);
		// Don't subscribe to the user id for a save effect — we re-read
		// draftKey fresh inside the timer. Subscribing here would
		// cause a save immediately after logout, which we don't want.
		void draftKey;
		if (!currentUser.authenticated) return;
		if (serialized === lastSerialized) return;
		lastSerialized = serialized;
		// First user edit after auto-restore: dismiss the "Draft
		// restored" flash pill. The snapshot is captured right after
		// restoreFromDraft() in onMount, so any divergence means the
		// user touched something.
		if (restoredSnapshot !== null && serialized !== restoredSnapshot) {
			clearRestoredFlash();
		}
		if (saveTimer) clearTimeout(saveTimer);
		saveTimer = setTimeout(() => {
			try {
				saveDraft(draftKey, payload);
				draftSavedAt = new Date().toISOString();
				draftSaveError = false;
			} catch {
				draftSaveError = true;
			}
		}, 1500);
	});

	onMount(async () => {
		try {
			const data = await getCategories();
			categories = Array.isArray(data) ? data : data.results ?? [];
		} catch (e) {
			console.error(e);
		}

		// Draft check runs once on mount. If a valid draft exists,
		// restore its fields silently — the user gets the same effect as
		// Google Docs: reopen the page, your work is there. A subtle
		// pill ("Draft restored from your last session") confirms what
		// just happened, then fades to the steady "Draft saved Xm ago"
		// pill.
		if (currentUser.authenticated && hasDraft(draftKey)) {
			const draft = loadDraft(draftKey);
			if (draft) {
				restoreFromDraft(draft);
				// Re-save immediately so the steady pill reads "Saved
				// just now" instead of the stale draft age. Mirrors the
				// post-restore behavior the manual banner used to do.
				saveDraft(draftKey, buildDraftPayload());
				draftSavedAt = new Date().toISOString();
				const snapshot = JSON.stringify(buildDraftPayload());
				restoredSnapshot = snapshot;
				initialSnapshot = snapshot;
				justRestored = true;
				if (restoreClearTimer) clearTimeout(restoreClearTimer);
				restoreClearTimer = setTimeout(() => {
					justRestored = false;
					restoreClearTimer = null;
				}, 6_000);
			} else {
				initialSnapshot = JSON.stringify(buildDraftPayload());
			}
		} else {
			initialSnapshot = JSON.stringify(buildDraftPayload());
		}
	});

	// beforeNavigate — prompts on in-app navigation away from the form
	// when the user has typed something the server hasn't seen yet.
	// Skipped when:
	//   - submitted successfully (post-submit goto() is intentional)
	//   - form is unchanged from the initial / restored state
	//   - the navigation is 'form' (SvelteKit's form-action submit; not a leave)
	beforeNavigate(({ cancel, type }) => {
		if (submitted) return;
		if (type === 'form') return;
		const current = JSON.stringify(buildDraftPayload());
		if (current === initialSnapshot) return;
		if (!confirm('You have unsaved changes. Leave anyway?')) {
			cancel();
		}
	});

	// beforeunload — same protection for tab close / hard refresh.
	// Modern browsers ignore the return value and just show their own
	// "Leave site?" dialog; setting returnValue is the cross-browser
	// hint that triggers it. Skip when submitted or when clean.
	$effect(() => {
		const handler = (e: BeforeUnloadEvent) => {
			if (submitted) return;
			const current = JSON.stringify(buildDraftPayload());
			if (current === initialSnapshot) return;
			e.preventDefault();
			// Deprecated but required for some browsers.
			e.returnValue = '';
		};
		window.addEventListener('beforeunload', handler);
		return () => window.removeEventListener('beforeunload', handler);
	});

	function toggleCategory(id: number) {
		if (selectedCategories.includes(id)) {
			selectedCategories = selectedCategories.filter((c) => c !== id);
		} else {
			selectedCategories = [...selectedCategories, id];
		}
	}

	/* --- Aliases — comma-joined tag-style input ----------------------- */
	function getAliases(): string[] {
		return aliasesRaw
			.split(',')
			.map((s) => s.trim())
			.filter(Boolean);
	}
	function setAliases(list: string[]) {
		aliasesRaw = list.join(', ');
	}
	function addAliasFromInput(raw: string) {
		// Split on commas so users can paste "A, B, C" in one go.
		const parts = raw
			.split(',')
			.map((s) => s.trim())
			.filter(Boolean);
		if (parts.length === 0) return;
		const merged = Array.from(new Set([...getAliases(), ...parts]));
		setAliases(merged);
	}
	function removeAlias(target: string) {
		setAliases(getAliases().filter((a) => a !== target));
	}

	/* --- Profile image preview --------------------------------------- */
	$effect(() => {
		if (profileImageFile && profileImageFile.type.startsWith('image/')) {
			const url = URL.createObjectURL(profileImageFile);
			profileImagePreview = url;
			return () => URL.revokeObjectURL(url);
		} else {
			profileImagePreview = null;
		}
	});
	
	function onProfileImageChange(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const f = input.files?.[0] ?? null;
		if (f && f.size > MAX_PROFILE_IMAGE) {
			errors.profile_image = `Image is too large (${(f.size / 1024 / 1024).toFixed(1)} MB). Max 5 MB.`;
			input.value = '';
			profileImageFile = null;
			return;
		}
		if (errors.profile_image) clearError('profile_image');
		profileImageFile = f;
		profileImageCleared = false;
	}
	function clearProfileImage() {
		profileImageFile = null;
		profileImageCleared = true;
	}

	function clearError(field: string) {
		if (errors[field]) {
			const next = { ...errors };
			delete next[field];
			errors = next;
		}
		if (formError) formError = '';
	}

	function validate(): Record<string, string> {
		const e: Record<string, string> = {};
		if (!name.trim()) e.name = 'Add the person’s name — even a partial name helps.';
		else if (name.length > MAX_SHORT) e.name = `Keep the name under ${MAX_SHORT.toLocaleString()} characters.`;

		if (!country.trim()) e.country = 'Which country is this case in?';
		else if (country.length > MAX_SHORT) e.country = `Keep this under ${MAX_SHORT.toLocaleString()} characters.`;

		if (!narrative.trim())
			e.narrative = 'Tell us what happened — even one sentence about the first report is required.';
		else if (narrative.length > MAX_NARRATIVE)
			e.narrative = `Trim this down — please keep it under ${MAX_NARRATIVE.toLocaleString()} characters.`;

		if (summaryNarrative.length > MAX_NARRATIVE)
			e.summary = `Trim this down — please keep it under ${MAX_NARRATIVE.toLocaleString()} characters.`;
		if (sourceAttribution.length > MAX_SHORT)
			e.source_attr = `Keep this under ${MAX_SHORT.toLocaleString()} characters.`;
		if (reportRoughLocation.length > MAX_SHORT)
			e.report_location = `Keep this under ${MAX_SHORT.toLocaleString()} characters.`;
		if (suspectedReason.length > MAX_NARRATIVE)
			e.suspected_reason = `Keep this under ${MAX_NARRATIVE.toLocaleString()} characters.`;
		if (officialReason.length > MAX_NARRATIVE)
			e.official_reason = `Keep this under ${MAX_NARRATIVE.toLocaleString()} characters.`;

		if (lastKnownDate) {
			if (!/^\d{4}-\d{2}$/.test(lastKnownDate)) e.last_known_date = 'That doesn’t look like a valid month and year.';
		}
		// ageAtIncident: optional, but if the user typed something it
		// must be a positive integer in the 0-150 range. Empty string
		// (default state) means "unspecified".
		if (ageAtIncident !== '' && ageAtIncident !== null && ageAtIncident !== undefined) {
			if (!Number.isInteger(ageAtIncident) || ageAtIncident < 0 || ageAtIncident > 150) {
				e.age_at_incident = 'Enter an age between 0 and 150.';
			}
		}
		if (reportDateStart) {
			if (Number.isNaN(new Date(reportDateStart).getTime())) e.report_date = 'That doesn’t look like a valid date.';
		}
		if (legalName && legalName.length > MAX_LEGAL_NAME) {
			e.legal_name = `Keep this under ${MAX_LEGAL_NAME.toLocaleString()} characters.`;
		}
		if (aliasesRaw && aliasesRaw.length > MAX_ALIASES) {
			e.aliases = `Total aliases are too long (max ${MAX_ALIASES.toLocaleString()} characters).`;
		}
		if (authoritativeUrl && !/^https?:\/\//i.test(authoritativeUrl.trim())) {
			e.authoritative_url = 'URL must start with http:// or https://';
		}

		return e;
	}

	/**
	 * Map error keys to the DOM IDs that actually exist on the form.
	 * Most fields use the error key as the input id directly (e.g. `name`),
	 * but a handful were renamed during the form's evolution. Keep this
	 * map in sync with the form's `id="..."` attributes — otherwise the
	 * scroll-to-error silently no-ops for those keys.
	 */
	const FIELD_DOM_IDS: Record<string, string[]> = {
		aliases: ['aliases-input'],
	};

	const FIELD_ORDER = [
		'name', 'legal_name', 'aliases', 'country', 'status', 'medical',
		'rough_location', 'precise_location', 'last_known_date', 'ethnicity',
		'gender', 'age_at_incident', 'quality_tier', 'profile_image', 'medical_notes',
		'authoritative_source', 'authoritative_url', 'is_published',
		'summary', 'source_type', 'source_attr', 'reporter_name', 'reporter_contact',
		'report_date', 'report_location', 'narrative', 'suspected_reason', 'official_reason',
	];

	function focusFirstError(errs: Record<string, string>) {
		focusFirstFormError(errs, { order: FIELD_ORDER, idMap: FIELD_DOM_IDS });
	}

	async function doRefreshSession() {
		refreshing = true;
		try {
			await loadSession();
		} finally {
			refreshing = false;
		}
	}

	async function handleSubmit() {
		// Re-entrancy guard — a fast double-click can beat the
		// disabled={saving} DOM attribute while a request is in
		// flight. Bail before any state changes.
		if (saving) return;
		errors = {};
		formError = '';

		const v = validate();
		if (Object.keys(v).length > 0) {
			errors = v;
			focusFirstError(v);
			return;
		}

		saving = true;
		try {
			const aliases = getAliases();
			const hasProfileImage = !!profileImageFile;

			let payload: Record<string, unknown> | FormData;
			if (hasProfileImage) {
				// multipart path — the file forces multipart/form-data.
				const fd = new FormData();
				fd.append('name', name.trim());
				fd.append('country', country.trim());
				fd.append('current_status', currentStatus);
				fd.append('medical_status', medicalStatus);
				fd.append('rough_location', roughLocation.trim());
				fd.append('precise_location', preciseLocation.trim());
				fd.append('summary_narrative', summaryNarrative.trim());
				fd.append('ethnicity', ethnicity.trim());
				if (gender) fd.append('gender', gender);
				if (lastKnownDateIso) fd.append('last_known_date', lastKnownDateIso);
				// age_at_incident is optional + server-validated to 0-150.
				if (ageAtIncident !== '' && ageAtIncident !== null && ageAtIncident !== undefined) {
					fd.append('age_at_incident', String(ageAtIncident));
				}
				// occupation is a CharField(max_length=255, blank=True).
				if (occupation.trim()) fd.append('occupation', occupation.trim());
				if (legalName.trim()) fd.append('legal_name', legalName.trim());
				if (aliases.length) fd.append('aliases', aliases.join(', '));
				if (qualityTier !== '') fd.append('quality_tier', String(qualityTier));
				if (medicalNotes.trim()) fd.append('medical_notes', medicalNotes.trim());
				if (authoritativeSource.trim()) fd.append('authoritative_source', authoritativeSource.trim());
				if (authoritativeUrl.trim()) fd.append('authoritative_url', authoritativeUrl.trim());
				fd.append('is_published', String(isPublished));
				for (const catId of selectedCategories) fd.append('category_ids', String(catId));
				fd.append('profile_image', profileImageFile!);
				payload = fd;
			} else {
				payload = {
					name: name.trim(),
					country: country.trim(),
					current_status: currentStatus,
					medical_status: medicalStatus,
					rough_location: roughLocation.trim(),
					precise_location: preciseLocation.trim(),
					summary_narrative: summaryNarrative.trim(),
					ethnicity: ethnicity.trim(),
					gender: gender || undefined,
					category_ids: selectedCategories,
				};
				if (lastKnownDateIso) payload.last_known_date = lastKnownDateIso;
				if (ageAtIncident !== '' && ageAtIncident !== null && ageAtIncident !== undefined) {
					payload.age_at_incident = ageAtIncident;
				}
				if (occupation.trim()) payload.occupation = occupation.trim();
				if (legalName.trim()) payload.legal_name = legalName.trim();
				if (aliases.length) payload.aliases = aliases.join(', ');
				if (qualityTier !== '') payload.quality_tier = qualityTier;
				if (medicalNotes.trim()) payload.medical_notes = medicalNotes.trim();
				if (authoritativeSource.trim()) payload.authoritative_source = authoritativeSource.trim();
				if (authoritativeUrl.trim()) payload.authoritative_url = authoritativeUrl.trim();
				payload.is_published = isPublished;

				// Front-load cheap schema checks so the volunteer sees
				// the inline error immediately instead of waiting for a
				// 400 round-trip. The page's own `validate()` already
				// covers the required-field basics; this catches the
				// shape + length + enum failures that would otherwise
				// land as a 400 from DRF. The backend remains the
				// source of truth for validation; this just avoids a
				// network call for the obvious cases. The FormData
				// branch above is skipped because file payloads aren't
				// zod-friendly — those flow straight to the API.
				const schemaResult = validatePersonWriteRequest(payload);
				if (!schemaResult.ok) {
					errors = schemaResult.errors;
					focusFirstError(errors);
					saving = false;
					return;
				}
			}

			const person = await createPerson(payload);

			// Build sources array — drop empty rows so a volunteer who
			// clicked "+ Add another" by mistake doesn't create a blank
			// row server-side. Same rule as ReportForm.handleSubmit.
			const sources = sourceEntries
				.filter(
					(s) =>
						s.source_attribution.trim() || s.narrative.trim(),
				)
				.map((s) => ({
					source_type: s.source_type,
					source_attribution: s.source_attribution.trim(),
					date_start: s.date_start || null,
					narrative: s.narrative.trim(),
					is_private: s.is_private,
				}));

			const report = await createReport({
				person: person.id,
				source_type: sourceType,
				source_attribution: sourceAttribution.trim(),
				reporter_name: reporterName.trim(),
				reporter_contact: reporterContact.trim(),
				date_start: reportDateStart || null,
				rough_location: reportRoughLocation.trim(),
				narrative: narrative.trim(),
				suspected_reason: suspectedReason.trim(),
				official_reason: officialReason.trim(),
				// Nested sources: ReportSerializer.sources creates them
				// atomically inside the same transaction as the Report
				// (serializers.py line 229). Either every source lands
				// or none do.
				sources,
			});

			// Attach each media item separately. ReportSerializer has
			// media_files as read-only nested, so a second POST per item
			// is required. Track failures but don't fail the whole flow —
			// the report itself is saved. Per 2026-10-02 product
			// direction, /submit accepts external URL links only — no
			// file/binary uploads. Each link POST is JSON. A row with
			// neither URL nor description is filtered out so empty
			// rows don't trigger a 400.
			const failures: string[] = [];
			for (let i = 0; i < mediaEntries.length; i++) {
				const m = mediaEntries[i];
				const hasUrl = !!m.url.trim();
				const hasDesc = !!m.description.trim();
				if (!hasUrl && !hasDesc) continue;
				try {
					await request<unknown>('/media/', {
						method: 'POST',
						body: JSON.stringify({
							// Bind both person and report so media
							// uploaded from /submit is visible on
							// the case detail page (which filters
							// /api/media by `person`).
							person: person.id,
							report: report.id,
							media_type: 'link',
							visibility: m.visibility,
							description: m.description.trim(),
							url: m.url.trim(),
						}),
					});
				} catch (mErr: unknown) {
					// Session-expired during the loop — abort the rest
					// of the media uploads and surface the auth banner
					// instead of N "session expired" failures.
					if (mErr instanceof ApiError && mErr.isUnauthorized) {
						formErrorKind = 'auth';
						formError =
							'Your session expired while saving media. ' +
							'Try refreshing your session — if that doesn’t work, log in again.';
						mediaFailures = failures;
						throw mErr; // triggers catch (e) below for the
						            // outer state cleanup; auth banner
						            // already set above.
					}
					const msg =
						mErr instanceof Error ? mErr.message : 'unknown error';
					failures.push(`Media #${i + 1}: ${msg}`);
				}
			}

			// Submission succeeded — clear the draft so the next visit
			// to /submit starts fresh. Also clears the localStorage
			// entry so it doesn't sit around as PII on a shared
			// browser. Belt-and-suspenders with the logout-clears-
			// draft hook in +layout.svelte.
			clearDraft(draftKey);
			draftSavedAt = null;

			// Capture the server-generated case_id for the toast details.
			const submittedCaseId = person.case_id ?? null;
			mediaFailures = failures;
			// Mark submitted so beforeNavigate / beforeunload skip the
			// unsaved-changes prompt on the post-submit goto() below.
			submitted = true;

			// Fire the success toast BEFORE the navigation. The toast
			// store is module-scope — renders on the destination page.
			// details carries the new Person record so the operator
			// sees the assigned id + created_at without expanding.
			showToast('Case submitted.', {
				variant: 'success',
				details: { ...(person as unknown as Record<string, unknown>), case_id: submittedCaseId },
			});

			// Surface media partial-failures as a second toast so the
			// volunteer knows which items didn't make it. Stays on the
			// form for a moment so the count is visible during the
			// transition; the case page itself can be used to retry.
			if (failures.length > 0) {
				showToast(
					`${failures.length} media ${failures.length === 1 ? 'item' : 'items'} failed to upload.`,
					{ variant: 'warning', durationMs: 10_000 },
				);
			}

			// replaceState so Back from the case page doesn't return to
			// a stale form with the case we just submitted.
			// invalidateAll() busts any cached loads so the destination
			// page and the next Dashboard / Statistics visit show the new count.
			await invalidateAll();
			void goto(`${base}/persons/${person.id}`, { replaceState: true });
		} catch (e: unknown) {
			if (e instanceof ApiError) {
				if (e.isValidation && Object.keys(e.fieldErrors).length > 0) {
					const mapped: Record<string, string> = {};
					for (const [k, msgs] of Object.entries(e.fieldErrors)) {
						mapped[k] = msgs[0];
					}
					errors = mapped;
					focusFirstError(mapped);
				} else if (e.isUnauthorized) {
					formErrorKind = 'auth';
					formError =
						'Your session has expired, or you don’t have permission to submit cases. ' +
						'Try refreshing your session — if that doesn’t work, log in again.';
				} else if (e.isServer || e.status === 0) {
					formErrorKind = 'server';
					// Surface the server's request_id when present so
					// the volunteer (or the operator they hand it to)
					// can grep journalctl for the matching traceback.
					// The backend's json_500 envelope is what sends it.
					const ref = e.requestId ? ` Reference: ${e.requestId}.` : '';
					formError = (e.message || 'The server hit a snag. Please try again in a moment.') + ref;
				} else {
					formErrorKind = 'other';
					formError = e.message || 'Something went wrong. Please try again.';
				}
			} else {
				formErrorKind = 'other';
				formError = 'Something went wrong. Please try again.';
			}
		} finally {
			saving = false;
		}
	}

	// Live counts for character counters
	const narrativeCount = $derived(narrative.length);
	const summaryCount = $derived(summaryNarrative.length);
	const suspectedCount = $derived(suspectedReason.length);
	const officialCount = $derived(officialReason.length);
</script>

<svelte:head>
	<title>Submit Case — Testimonies.world</title>
	<meta name="description" content="Document someone new facing oppression. Capture the essentials so future volunteers have a starting point." />
	<meta property="og:description" content="Document someone new facing oppression. Capture the essentials so future volunteers have a starting point." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Document someone new facing oppression. Capture the essentials so future volunteers have a starting point." />
</svelte:head>

<div>
	{#if !isVolunteer(currentUser)}
		<LoginRequired
			title="Submit a case"
			message="You must be logged in as a volunteer to submit cases."
			next="/submit"
		/>
	{:else}
		<header class="form-header">
			<h1>Submit a case</h1>
			<p class="form-intro">
				Tell us what you know. Only a name, a country and what happened are needed. The rest can
				wait.
			</p>
			<div class="draft-status">
								<!-- Draft status pill. Three states:
				     - error:  "Could not save draft" (localStorage failed)
				     - flash:  "Draft restored from your last session"
				       (just auto-restored on mount; success-tinted,
				       auto-clears in ~6s or on first user edit)
				     - steady: "Draft saved Xm ago"
				       (default; pill is hidden when there's no draft yet
				       and no error) -->
				{#if draftSaveError}
					<span class="draft-error" role="status">
						Could not save draft
					</span>
				{:else if justRestored}
					<span
						class="draft-restored"
						role="status"
						aria-live="polite"
					>
						Draft restored from your last session
					</span>
				{:else if draftSavedAt}
					<span class="muted" role="status" aria-live="polite">
						Draft saved {formatDraftAge(draftSavedAt)}
					</span>
				{/if}
				<!-- Discreet Discard control. Always available whenever a
				     draft exists; clears localStorage AND resets every
				     form field. Sits next to the pill in the header so
				     it's discoverable but doesn't draw the eye. -->
				{#if draftSavedAt && !draftSaveError}
					<button
						type="button"
						class="row-action row-action-danger"
						data-testid="submit-discard-draft"
						onclick={discardDraft}
						aria-label="Discard draft and clear the form"
					>
						Discard draft
					</button>
				{/if}
			</div>
		</header>

		{#if formError}
			<div
				class="form-error-banner form-error-{formErrorKind}"
				role="alert"
				aria-live="assertive"
			>
				<div class="form-error-body">
					<p class="form-error-message">{formError}</p>
					{#if formErrorKind === 'auth'}
						<div class="form-error-actions">
							<button
								type="button"
								class="btn btn-secondary"
								onclick={doRefreshSession}
								disabled={refreshing}
							>
								{refreshing ? 'Refreshing…' : 'Refresh session'}
							</button>
							<a
								href="{base}/accounts/google/login/?next={base}/submit"
								class="btn"
							>
								Log in again
							</a>
						</div>
					{/if}
				</div>
				<button
					type="button"
					class="form-error-dismiss"
					aria-label="Dismiss error"
					onclick={() => (formError = '')}
				>×</button>
			</div>
		{/if}

		<!-- ============== Media partial-failure banner ============== -->
		<!-- Case submitted, but N media items failed to attach. Volunteer
		     can retry by uploading the failed items on the case page. -->
		{#if mediaFailures.length > 0}
			<div class="notice-warning" role="status" aria-live="polite">
				<strong>
						Case submitted, but {mediaFailures.length} media
						{mediaFailures.length === 1 ? 'item' : 'items'} failed to attach:
					</strong>
				<ul>
					{#each mediaFailures as msg (msg)}
						<li>{msg}</li>
					{/each}
				</ul>
				<p>
					You can re-upload these files from the case page.
				</p>
				<button
						type="button"
						class="btn btn-secondary"
						onclick={() => (mediaFailures = [])}
					>Dismiss</button>
			</div>
		{/if}

		<div class="form-layout">
		<FormOutline
			sections={[
				['sec-person', 'Person information'],
				['sec-case-details', 'Case details'],
				['sec-privacy', 'Privacy'],
				['sec-verify', 'Verification and publication'],
				['sec-summary', 'Summary and categories'],
				['sec-report', 'Initial report'],
				['sec-sources', 'Sources'],
				['sec-media', 'Media'],
			]}
		>
			<div class="notice-dark">
				<h2>What the public sees</h2>
				<p>Name, country, region, status and what happened.</p>
				<h2>What stays private</h2>
				<p>Anything marked with a lock, such as the exact address, medical notes and who reported it.</p>
			</div>
		</FormOutline>
		<svelte:boundary
			onerror={(e) => console.error('[submit] form section failed:', e)}
		>
		<form onsubmit={(e) => { e.preventDefault(); handleSubmit(); }} novalidate>
			<!-- ============== Section 1: Person information ============== -->
			<section class="form-section" aria-labelledby="sec-person">
				<h2 id="sec-person" class="form-section-title">
					Person information
				</h2>
				<p class="form-section-desc">Basic identifying details about the person.</p>

				<div class="form-grid">
					<div class="field" class:has-error={errors.name}>
						<label for="name">Name <span class="required-mark" aria-hidden="true">*</span></label>
						<input
							id="name"
							bind:value={name}
							oninput={() => clearError('name')}
							required
							aria-required="true"
							placeholder="Person's full name"
							autocomplete="off"
							aria-invalid={errors.name ? 'true' : 'false'}
							aria-describedby={errors.name ? 'name-error' : 'name-help'}
						/>
						{#if errors.name}
							<p class="field-error" id="name-error" role="alert">{errors.name}</p>
						{:else}
							<p class="field-help" id="name-help">Full name, partial name, or alias — anything that identifies them.</p>
						{/if}
					</div>

					<div class="field" class:has-error={errors.country}>
						<label for="country">Country <span class="required-mark" aria-hidden="true">*</span></label>
						<input
							id="country"
							bind:value={country}
							oninput={() => clearError('country')}
							required
							aria-required="true"
							placeholder="Country where the case is"
							autocomplete="country-name"
							aria-invalid={errors.country ? 'true' : 'false'}
							aria-describedby={errors.country ? 'country-error' : 'country-help'}
						/>
						{#if errors.country}
							<p class="field-error" id="country-error" role="alert">{errors.country}</p>
						{:else}
							<p class="field-help" id="country-help">Where the case is happening — country-level is enough.</p>
						{/if}
					</div>

					<!-- Legal name -->
					<div class="field">
						<label for="legal_name">
							Legal name <span class="optional-mark">optional</span>
						</label>
						<input
							id="legal_name"
							type="text"
							bind:value={legalName}
							oninput={() => clearError('legal_name')}
							placeholder="Full legal name, if it differs"
							maxlength={MAX_LEGAL_NAME}
							autocomplete="off"
							aria-invalid={errors.legal_name ? 'true' : 'false'}
							aria-describedby={errors.legal_name ? 'legal-name-error' : 'legal-name-help'}
						/>
						{#if errors.legal_name}
							<p class="field-error" id="legal-name-error" role="alert">{errors.legal_name}</p>
						{:else}
							<p class="field-help" id="legal-name-help">For verification only.</p>
						{/if}
					</div>

					<!-- Aliases — tag input, comma-joined on submit -->
					<div class="field field-full" class:has-error={errors.aliases}>
						<label for="aliases-input">
							Aliases <span class="optional-mark">optional</span>
						</label>
						<!-- Hidden input lets users submit tags via Enter or comma.
						     We don't bind this to state — we read from aliasesRaw on save. -->
						<input
							id="aliases-input"
							type="text"
							placeholder="Type an alias, press Enter or comma to add"
							onkeydown={(e) => {
								if (e.key === 'Enter' || e.key === ',') {
									e.preventDefault();
									const v = (e.currentTarget as HTMLInputElement).value.trim();
									if (v) {
										addAliasFromInput(v);
										(e.currentTarget as HTMLInputElement).value = '';
									}
								} else if (e.key === 'Backspace' && (e.currentTarget as HTMLInputElement).value === '' && getAliases().length > 0) {
									e.preventDefault();
									const all = getAliases();
									all.pop();
									setAliases(all);
								}
							}}
							onblur={(e) => {
								const v = (e.currentTarget as HTMLInputElement).value.trim();
								if (v) {
									addAliasFromInput(v);
									(e.currentTarget as HTMLInputElement).value = '';
								}
							}}
							aria-describedby="aliases-help"
						/>
						{#if getAliases().length > 0}
							<div class="chips" role="list" aria-label="Aliases">
								{#each getAliases() as alias (alias)}
									<span class="chip" role="listitem">
										{alias}
										<button
											type="button"
											class="chip-remove"
											aria-label={`Remove alias "${alias}"`}
											onclick={() => removeAlias(alias)}
										>×</button>
									</span>
								{/each}
							</div>
						{/if}
						{#if errors.aliases}
							<p class="field-error" role="alert">{errors.aliases}</p>
						{:else}
							<p class="field-help" id="aliases-help">
								Other names this person goes by — birth name, nom de guerre, common misspelling.
							</p>
						{/if}
					</div>

					<!-- Occupation / profession (Section B). Optional. -->
					<div class="field">
						<label for="occupation">
							Profession or occupation <span class="optional-mark">optional</span>
						</label>
						<input
							id="occupation"
							type="text"
							bind:value={occupation}
							oninput={() => clearError('occupation')}
							placeholder="e.g. journalist, teacher, farmer"
							maxlength={255}
							autocomplete="off"
							aria-invalid={errors.occupation ? 'true' : 'false'}
							aria-describedby={errors.occupation ? 'occupation-error' : 'occupation-help'}
						/>
						{#if errors.occupation}
							<p class="field-error" id="occupation-error" role="alert">{errors.occupation}</p>
						{:else}
							<p class="field-help" id="occupation-help">
								Their role at the time of the incident — helps build the case narrative.
							</p>
						{/if}
					</div>

					<div class="field">
						<label for="status">Current status</label>
						<select id="status" bind:value={currentStatus}>
							<option value="unknown" disabled hidden>Select current status…</option>
							<option value="detained">Detained</option>
							<option value="disappeared">Disappeared</option>
							<option value="restricted_movement">Restricted movement</option>
							<option value="released">Released</option>
							<option value="deceased">Deceased</option>
							<option value="stateless">Stateless</option>
							<option value="rights_restricted">Rights restricted</option>
						</select>
					</div>

					<div class="field">
						<label for="medical">Medical status</label>
						<select id="medical" bind:value={medicalStatus}>
							<option value="unknown">Unknown</option>
							<option value="healthy">Healthy</option>
							<option value="health_concerns">Health concerns</option>
							<option value="critical">Critical</option>
							<option value="deceased">Deceased</option>
						</select>
					</div>

					<div class="field">
						<label for="rough_location">
							Location
							<span class="optional-mark">public</span>
						</label>
						<input
							id="rough_location"
							bind:value={roughLocation}
							placeholder="Region or city"
						/>
						<p class="field-help">Region- or city-level — shown publicly.</p>
					</div>

					<div class="field">
						<label for="precise_location">
							Precise location
							<span class="private-mark"><Icon name="lock" size={15} /> private</span>
						</label>
						<input
							id="precise_location"
							bind:value={preciseLocation}
							placeholder="Street address or coordinates"
						/>
						<p class="field-help">Address or coordinates — stored privately, never displayed publicly.</p>
					</div>

					<div class="field">
						<label for="last_known_date">Last known date</label>
						<input
							id="last_known_date"
							type="month"
							min="1900-01"
							max="2100-12"
							bind:value={lastKnownDate}
							aria-describedby="last_known_date-help"
						/>
						<p class="field-help" id="last_known_date-help">
							Month and year only — the exact day is rarely known. Year range covers 1900–2100 for older cases.
						</p>
					</div>

					<div class="field">
						<label for="ethnicity">Ethnicity</label>
						<input id="ethnicity" bind:value={ethnicity} placeholder="Ethnicity or heritage" />
					</div>

					<div class="field">
						<label for="gender">Gender</label>
						<select id="gender" bind:value={gender}>
							<option value="" disabled hidden>Select gender…</option>
							<option value="M">Male</option>
							<option value="F">Female</option>
							<option value="O">Other</option>
							<option value="U">Unknown</option>
						</select>
					</div>

					<!-- Age at incident (replaces Date of Birth). We usually
					     know the approximate age even when we don't know
					     the precise DOB; this is what gets persisted. -->
					<div class="field" class:has-error={!!errors.age_at_incident}>
						<label for="age_at_incident">
							Age at incident <span class="optional-mark">optional</span>
						</label>
						<input
							id="age_at_incident"
							type="number"
							inputmode="numeric"
							min="0"
							max="150"
							step="1"
							bind:value={ageAtIncident}
							oninput={() => clearError('age_at_incident')}
							placeholder="e.g. 34"
							autocomplete="off"
							aria-invalid={errors.age_at_incident ? 'true' : 'false'}
							aria-describedby={errors.age_at_incident ? 'age-at-incident-error' : 'age-at-incident-help'}
						/>
						{#if errors.age_at_incident}
							<p class="field-error" id="age-at-incident-error" role="alert">{errors.age_at_incident}</p>
						{:else}
							<p class="field-help" id="age-at-incident-help">
								Approximate age when the incident occurred. Leave blank if unknown.
							</p>
						{/if}
					</div>

					<!-- Quality tier — evidence reliability rating -->
					<div class="field">
						<label for="quality_tier">
							Evidence tier <span class="optional-mark">optional</span>
						</label>
						<select id="quality_tier" bind:value={qualityTier}>
							<option value={''}>Not yet rated</option>
							<option value={1}>Tier 1 — strong evidence</option>
							<option value={2}>Tier 2 — average evidence</option>
							<option value={3}>Tier 3 — weak evidence</option>
						</select>
						<p class="field-help">How confident are we in the facts of this case?</p>
					</div>

					<!-- Profile image upload -->
					<div class="field field-full" class:has-error={errors.profile_image}>
						<label for="profile_image">
							Profile image <span class="optional-mark">optional</span>
						</label>
						<div class="profile-image-row">
							{#if profileImagePreview}
								<img
									src={profileImagePreview}
									alt=""
									class="profile-image-preview"
									decoding="async"
									width="96"
									height="96"
								/>
							{/if}
							<div class="profile-image-controls">
								<input
									id="profile_image"
									type="file"
									accept="image/*"
									onchange={onProfileImageChange}
									aria-describedby="profile-image-help"
								/>
								{#if profileImageFile}
									<button
										type="button"
										class="btn btn-secondary"
										onclick={clearProfileImage}
									>Clear</button>
								{/if}
							</div>
						</div>
						{#if errors.profile_image}
							<p class="field-error" role="alert">{errors.profile_image}</p>
						{:else}
							<p class="field-help" id="profile-image-help">
								PNG or JPG, up to 5 MB. Shown on the public case page if it exists.
							</p>
						{/if}
					</div>
				</div>
			</section>

			<!-- ============== Section 1c: Case details ============== -->
			<!-- The case_id is server-generated (Person.case_id is a
			     UUIDField with default=uuid.uuid4 + editable=False), so
			     the volunteer never types it. We surface it here so
			     they have a moment to copy it after submit. -->
			<section class="form-section" aria-labelledby="sec-case-details">
				<h2 id="sec-case-details" class="form-section-title">
					Case details
				</h2>
				<p class="form-section-desc">
					A unique Case ID is auto-generated when you save. Save it
					for your records — it's how you'll find this case later.
				</p>

				{#if false}
					<!-- Post-submit copy-card removed: success now fires a
					     toast and goto()s the case page. Kept the
					     `{#if false}` so the slot stays in place for any
					     future post-submit UI without re-introducing the old
					     inline card. -->
				{:else}
					<!-- Pre-submit: empty placeholder so the volunteer
					     understands the case_id will appear here. -->
					<div class="field">
						<label for="case_id_placeholder">Case ID</label>
						<input
							id="case_id_placeholder"
							type="text"
							value=""
							readonly
							aria-readonly="true"
							placeholder="Will be assigned on submit"
						/>
						<p class="field-help">
							You don't need to fill this in — the backend
							generates a UUID when the form saves.
						</p>
					</div>
				{/if}
			</section>

			<!-- ============== Section 1b: Privacy ============== -->
			<section class="form-section" aria-labelledby="sec-privacy">
				<h2 id="sec-privacy" class="form-section-title">Privacy</h2>
				<p class="form-section-desc">Sensitive details about this person's health and situation.</p>

				<div class="field-stack">
					<div class="field" class:has-error={errors.medical_notes}>
						<label for="medical_notes">
							Medical notes
							<span class="private-mark"><Icon name="lock" size={15} /> private</span>
						</label>
						<textarea
							id="medical_notes"
							bind:value={medicalNotes}
							oninput={() => clearError('medical_notes')}
							rows="4"
							maxlength={MAX_NARRATIVE}
							placeholder="Health conditions, medications, ongoing treatment — anything that helps the team support this person safely."
							aria-invalid={errors.medical_notes ? 'true' : 'false'}
							aria-describedby={errors.medical_notes ? 'medical-notes-error' : 'medical-notes-help'}
						></textarea>
						{#if errors.medical_notes}
							<p class="field-error" id="medical-notes-error" role="alert">{errors.medical_notes}</p>
						{:else}
							<p class="field-help" id="medical-notes-help">
								Hidden from the public case page — visible only to volunteers and admins.
							</p>
						{/if}
					</div>
				</div>
			</section>

			<!-- ============== Section 1c: Verification & publication ============== -->
			<section class="form-section" aria-labelledby="sec-verify">
				<h2 id="sec-verify" class="form-section-title">Verification and publication</h2>
				<p class="form-section-desc">
					Where did this case come from, and who should see it?
				</p>

				<div class="form-grid">
					<div class="field" class:has-error={errors.authoritative_source}>
						<label for="authoritative_source">
							Authoritative source <span class="optional-mark">optional</span>
						</label>
						<input
							id="authoritative_source"
							type="text"
							bind:value={authoritativeSource}
							oninput={() => clearError('authoritative_source')}
							maxlength={MAX_SHORT}
							autocomplete="off"
							placeholder='e.g. "AAPP", "HRW", "shahit.biz"'
							aria-invalid={errors.authoritative_source ? 'true' : 'false'}
							aria-describedby={errors.authoritative_source ? 'auth-source-error' : 'auth-source-help'}
						/>
						{#if errors.authoritative_source}
							<p class="field-error" id="auth-source-error" role="alert">{errors.authoritative_source}</p>
						{:else}
							<p class="field-help" id="auth-source-help">Name of the source database or organization.</p>
						{/if}
					</div>

					<div class="field" class:has-error={errors.authoritative_url}>
						<label for="authoritative_url">
							Source URL <span class="optional-mark">optional</span>
						</label>
						<input
							id="authoritative_url"
							type="url"
							bind:value={authoritativeUrl}
							oninput={() => clearError('authoritative_url')}
							maxlength={1000}
							autocomplete="off"
							placeholder="https://example.org/case/12345"
							aria-invalid={errors.authoritative_url ? 'true' : 'false'}
							aria-describedby={errors.authoritative_url ? 'auth-url-error' : 'auth-url-help'}
						/>
						{#if errors.authoritative_url}
							<p class="field-error" id="auth-url-error" role="alert">{errors.authoritative_url}</p>
						{:else}
							<p class="field-help" id="auth-url-help">Link to this case in the original source.</p>
						{/if}
					</div>

					<!-- is_published — admin-only toggle -->
					{#if isAdminUser}
						<div class="field field-full">
							<label class="check-row">
								<input
									id="is_published"
									type="checkbox"
									bind:checked={isPublished}
								/>
								<span>
									<strong>Published on the public site</strong>
									<span class="field-help">
										When off, the case is hidden from public listings and search. Admins only.
									</span>
								</span>
							</label>
						</div>
					{/if}
				</div>
			</section>

			<!-- ============== Section 2: Summary & Categories ============== -->
			<section class="form-section" aria-labelledby="sec-summary">
				<h2 id="sec-summary" class="form-section-title">
					Summary and categories
				</h2>
				<p class="form-section-desc">A short overview and the categories that apply to this case.</p>

				<div class="field-stack">
					<div class="field">
						<label for="summary">Summary</label>
						<textarea
							id="summary"
							bind:value={summaryNarrative}
							placeholder="A few sentences is enough — this can grow later."
						></textarea>
						<p class="field-help">
							Plain prose — no need to be exhaustive. The first report below carries the detail.
						</p>
					</div>

					<div class="field">
						<span class="form-label">Categories</span>
						{#if categories.length === 0}
							<p class="field-help">No categories configured yet.</p>
						{:else}
							<div class="check-grid" role="group" aria-label="Categories">
								{#each categories as cat (cat.id)}
									<label class="check-row">
										<input
											type="checkbox"
											checked={selectedCategories.includes(cat.id)}
											onchange={() => toggleCategory(cat.id)}
										/>
										<span>{cat.name}</span>
									</label>
								{/each}
							</div>
						{/if}
					</div>
				</div>
			</section>

			<!-- ============== Section 3: Initial Report ============== -->
			<section class="form-section" aria-labelledby="sec-report">
				<h2 id="sec-report" class="form-section-title">
					Initial report
				</h2>
				<p class="form-section-desc">The first testimony or report about this person — what happened, and what's known.</p>

				<div class="field-stack">
				<div class="form-grid">
					<div class="field">
						<label for="source_type">Source type</label>
						<select id="source_type" bind:value={sourceType}>
							<option value="firsthand" disabled hidden>Select source type…</option>
							<option value="firsthand">Firsthand</option>
							<option value="secondhand">Secondhand</option>
							<option value="news">News report</option>
							<option value="document">Document</option>
						</select>
					</div>

					<div class="field">
						<label for="source_attr">
							Source attribution
							<span class="optional-mark">public</span>
						</label>
						<input
							id="source_attr"
							bind:value={sourceAttribution}
							placeholder='e.g. "family member", "BBC article"'
						/>
						<p class="field-help">Shown publicly — e.g. "family member" or a media outlet name.</p>
					</div>

					<div class="field">
						<label for="reporter_name">
							Reporter name
							<span class="private-mark"><Icon name="lock" size={15} /> private</span>
						</label>
						<input
							id="reporter_name"
							bind:value={reporterName}
							placeholder="Reporter's name"
							autocomplete="off"
						/>
						<p class="field-help">Stored privately — never displayed on the public case page.</p>
					</div>

					<div class="field">
						<label for="reporter_contact">
							Reporter contact
							<span class="private-mark"><Icon name="lock" size={15} /> private</span>
						</label>
						<input
							id="reporter_contact"
							bind:value={reporterContact}
							placeholder="Email, phone, or Signal handle"
							autocomplete="off"
						/>
						<p class="field-help">Stored privately. Used only by casework volunteers to verify or follow up.</p>
					</div>

					<div class="field">
						<label for="report_date">Date of event</label>
						<input id="report_date" type="date" bind:value={reportDateStart} />
					</div>

					<div class="field">
						<label for="report_location">Event location</label>
						<input id="report_location" bind:value={reportRoughLocation} placeholder="Where the event took place" />
					</div>
				</div>

				<div class="field" class:has-error={errors.narrative}>
						<label for="narrative">
							What happened? <span class="required-mark" aria-hidden="true">*</span>
						</label>
						<textarea
							id="narrative"
							bind:value={narrative}
							oninput={() => clearError('narrative')}
							required
							aria-required="true"
							rows="5"
							placeholder="Describe what happened, when, and what's known so far."
							aria-invalid={errors.narrative ? 'true' : 'false'}
							aria-describedby={[
								errors.narrative ? 'narrative-error' : 'narrative-help',
								'narrative-counter',
							]
								.filter(Boolean)
								.join(' ')}
						></textarea>
						<div class="field-meta">
							{#if errors.narrative}
								<p class="field-error" id="narrative-error" role="alert">{errors.narrative}</p>
							{:else}
								<p class="field-help" id="narrative-help">
									Plain prose. Dates, names, places — the more concrete the better.
								</p>
							{/if}
							<p
								id="narrative-counter"
								class="field-counter"
								class:over={narrativeCount > MAX_NARRATIVE}
							>
								{narrativeCount.toLocaleString()} / {MAX_NARRATIVE.toLocaleString()}
							</p>
						</div>
					</div>

					<div class="form-grid">
						<div class="field">
							<label for="suspected_reason">Suspected reason</label>
							<textarea
								id="suspected_reason"
								bind:value={suspectedReason}
								rows="3"
								placeholder="What do sources believe is the reason?"
							></textarea>
						</div>

						<div class="field">
							<label for="official_reason">Official reason</label>
							<textarea
								id="official_reason"
								bind:value={officialReason}
								rows="3"
								placeholder="What did the state officially charge?"
							></textarea>
						</div>
					</div>
				</div>
			</section>

			<!-- ============== Section 4: Sources ============== -->
			<!-- Repeating row list, owned by <SourcesField>. Bound array
			     `sourceEntries` is sent nested in the Report POST body
			     (ReportSerializer.sources — atomic on the backend).
			     Wrapped in submit's section chrome so the visual rhythm
			     matches Person / Summary / Initial Report. -->
			<section class="form-section" aria-labelledby="sec-sources">
				<h2 id="sec-sources" class="form-section-title">
					Sources
				</h2>
				<p class="form-section-desc">
					Add supporting sources for this case — each witness,
					news article, or supporting document gets its own
					entry with its own attribution, narrative, and
					privacy flag.
				</p>

				<SourcesField bind:entries={sourceEntries} disabled={saving} />
			</section>

			<!-- ============== Section 5: Media ============== -->
			<!-- Repeating row list, owned by <MediaField>. Bound array
			     `mediaEntries` is sent one POST per item, with the
			     `report` FK set to the new report's id. Per 2026-10-02
			     product direction, /submit accepts external URL links
			     only — no file uploads. Per-item failures are collected
			     into `mediaFailures` and shown in a partial-failure
			     banner (mirrors /reports UX). -->
			<section class="form-section" aria-labelledby="sec-media">
				<h2 id="sec-media" class="form-section-title">
					Media
				</h2>
				<p class="form-section-desc">
					Paste URLs to external articles, documents, videos,
					or images that support this report. Each item gets
					its own visibility tier; "Sensitive" requires
					Advocate/Admin role.
				</p>

				<MediaField
					bind:entries={mediaEntries}
					disabled={saving}
					canMarkSensitive={canMarkSensitiveMedia}
				/>
			</section>

			<!-- Submit -->
			<div class="form-actions">
				<p class="form-actions-note">You'll be taken to the case page after submission.</p>
				<button type="submit" class="btn" disabled={saving}>
					{#if saving}
						<span class="spinner" aria-hidden="true"></span>
						Saving…
					{:else}
						Submit case
					{/if}
				</button>
			</div>
		</form>
			{#snippet failed(error, reset)}
				<div class="form-section">
					<ErrorCard
						title="Couldn't render part of the form"
						message="A section of the form failed to render. Your typed data is safe — it's been auto-saved to localStorage and the page will reload with everything intact."
						kind="server"
						retry={reset}
					/>
				</div>
			{/snippet}
		</svelte:boundary>
		</div>
	{/if}
</div>


<style>
	.draft-status {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0 1.25rem;
		min-height: 44px;
	}
	.draft-error {
		color: var(--color-danger);
		font-weight: 700;
	}
	.draft-restored {
		color: var(--color-success);
		font-weight: 700;
	}
</style>
