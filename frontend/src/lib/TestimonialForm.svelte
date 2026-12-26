<!--
	TestimonialForm — shared form body for create + edit flows.

	Extracted from /testimonials/new/+page.svelte so the edit route
	(/testimonials/[id]/edit) can reuse the exact same validation,
	sanitization, and submit lifecycle. Two modes:

	  - `mode="create"` — POSTs testimonialsCreate(), optionally
	    transitions draft → under_review via testimonialsSubmitCreate.
	    After a successful create the form resets to a fresh blank
	    entry (the create flow's "save another" affordance).
	  - `mode="edit"`   — PATCHes testimonialsUpdate(id, body). Only
	    callable on rows where the current viewer can edit (the
	    backend's CanEditOwnOrReview gate). Published/archived rows
	    are immutable from the volunteer side — the edit page should
	    never reach this component for them; if it does, the server
	    will 403.

	The component is the single source of truth for the testimonial
	field set — adding / renaming a field happens here, not in two
	places.
-->
<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import Icon from '$lib/Icon.svelte';
	import FormOutline from '$lib/FormOutline.svelte';
	import { extractCreatedId } from '$lib/api/drfCompat';
	import {
		testimonialsCreate,
		testimonialsSubmitCreate,
		testimonialsUpdate,
	} from '$lib/api/generated/endpoints';
	import { user } from '$lib/session';
	import { focusFirstFormError } from '$lib/formFocus';
	import type { User } from '$lib/types';
	import type { TestimonialWriteRequest } from '$lib/api/generated/endpoints.schemas';
	import PersonPicker from '$lib/PersonPicker.svelte';
	import {
		newTestimonialSchema,
		zodToFieldErrors,
		type NewTestimonialInput,
	} from '$lib/schemas/testimonialForm';
	import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';

	type Mode = 'create' | 'edit';
	type TestimonialWriteRequestWithExtras = TestimonialWriteRequest & {
		incident_date_precision?: 'exact' | 'approximate' | 'unknown';
		incident_types?: string[];
	};

	// Widen TestimonialPublic with the Internal-only fields the edit
	// form needs (source_visibility / location_visibility / status).
	// Anonymous GETs won't reach the edit page (it requires owning
	// the row, which is auth-gated), but the widen is safe either way.
	type EditableTestimonial = TestimonialPublic & {
		readonly status?: string;
		readonly source_visibility?: string;
		readonly location_visibility?: string;
	};

	interface Props {
		mode: Mode;
		/** Required when mode='edit' — the row to PATCH. */
		testimonial?: EditableTestimonial | null;
		/** SSR-hydrated current user (from +layout.svelte). */
		pageUser?: User | null;
		/** anonHref for the sign-in CTA when not authenticated. */
		anonHref?: string | null;
	}

	let { mode, testimonial = null, pageUser = null, anonHref }: Props = $props();

	let currentUser = $derived(pageUser ?? $user);
	let canPublish = $derived(
		currentUser?.authenticated
			? currentUser.is_staff === true
				|| (currentUser.groups ?? []).includes('Advocate')
			: false,
	);

	// Form state — pre-populated from `testimonial` in edit mode.
	let title = $state(untrack(() => testimonial?.title ?? ''));
	let country = $state(untrack(() => testimonial?.country ?? ''));
	let region = $state(untrack(() => testimonial?.region ?? ''));
	let incidentDate = $state(untrack(() => testimonial?.incident_date ?? ''));
	let incidentDatePrecision = $state<'exact' | 'approximate' | 'unknown'>(
		'unknown',
	);
	let summary = $state(untrack(() => testimonial?.summary ?? ''));
	let narrative = $state(untrack(() => testimonial?.narrative ?? ''));
	let outcome = $state(untrack(() => testimonial?.outcome ?? ''));
	let language = $state(untrack(() => testimonial?.language ?? 'en'));
	let verificationLevel = $state(untrack(() => testimonial?.verification_level ?? ''));
	let sourceVisibility = $state<
		'hidden' | 'public_anonymous' | 'public_named'
	>(
		untrack(() => (testimonial?.source_visibility as
			| 'hidden' | 'public_anonymous' | 'public_named' | undefined) ?? 'hidden'),
	);
	let publicSourceLabel = $state(untrack(() => testimonial?.public_source_label ?? ''));
	let locationVisibility = $state<
		'public_precise' | 'public_region' | 'public_country' | 'hidden'
	>(
		untrack(() => (testimonial?.location_visibility as
			| 'public_precise' | 'public_region' | 'public_country' | 'hidden'
			| undefined) ?? 'public_region'),
	);
	let familyProtected = $state(untrack(() => testimonial?.family_protected ?? true));
	let contactProtected = $state(untrack(() => testimonial?.contact_protected ?? true));

	// Linked person (FK on Testimonial.person). The picker component
	// is self-contained — it fetches the display info on its own when
	// this value is non-null, so the form just needs to round-trip the id.
	let personId = $state<number | null>(
		untrack(() => (testimonial?.linked_person_id as number | null | undefined) ?? null),
	);

	let saving = $state(false);
	let errors = $state<Record<string, string>>({});
	let formError = $state('');
	let formSuccess = $state('');

	function buildInput(): NewTestimonialInput {
		return {
			title,
			country,
			region,
			incidentDate,
			incidentDatePrecision,
			language,
			summary,
			narrative,
			outcome,
			verificationLevel,
			sourceVisibility,
			publicSourceLabel,
			locationVisibility,
			familyProtected,
			contactProtected,
			person: personId,
		};
	}

	function buildBody(): TestimonialWriteRequestWithExtras {
		return {
			title,
			country,
			region,
			incident_date: incidentDate || null,
			incident_date_precision: incidentDatePrecision,
			summary,
			narrative,
			outcome,
			language,
			verification_level: (verificationLevel || undefined) as
				| TestimonialWriteRequest['verification_level']
				| undefined,
			source_visibility: sourceVisibility,
			public_source_label: publicSourceLabel,
			location_visibility: locationVisibility,
			family_protected: familyProtected,
			contact_protected: contactProtected,
			person: personId,
		};
	}

	// Visual order on the page — top-to-bottom. Zod field names use
	// camelCase but the form's input ids are kebab-case for the renamed
	// fields; see TESTIMONIAL_FIELD_ID_MAP.
	const TESTIMONIAL_FIELD_ORDER = [
		'title', 'country', 'region', 'incidentDate', 'incidentDatePrecision',
		'language', 'summary', 'narrative', 'outcome', 'verificationLevel',
		'sourceVisibility', 'publicSourceLabel', 'locationVisibility',
		'familyProtected', 'contactProtected', 'person',
	];
	const TESTIMONIAL_FIELD_ID_MAP: Record<string, string[]> = {
		incidentDate: ['incident-date'],
		incidentDatePrecision: ['incident-precision'],
		sourceVisibility: ['source-visibility'],
		publicSourceLabel: ['public-source-label'],
		locationVisibility: ['location-visibility'],
		verificationLevel: ['verification'],
	};

	async function save(submitAfter: boolean) {
		if (saving) return;
		const result = newTestimonialSchema.safeParse(buildInput());
		if (!result.success) {
			const v = zodToFieldErrors(result.error);
			errors = v;
			formError = 'Some fields need attention — see below.';
			focusFirstFormError(v, {
				order: TESTIMONIAL_FIELD_ORDER,
				idMap: TESTIMONIAL_FIELD_ID_MAP,
			});
			return;
		}

		saving = true;
		formError = '';
		formSuccess = '';
		errors = {};

		try {
			if (mode === 'edit' && testimonial) {
				await testimonialsUpdate(
					testimonial.id,
					buildBody() as TestimonialWriteRequest,
					{ method: 'PATCH' },
				);
				formSuccess = 'Changes saved.';
				await goto(`${base}/testimonials/${testimonial.id}`);
				return;
			}

			// Create mode.
			let id: number;
			try {
				id = extractCreatedId(await testimonialsCreate(buildBody()));
			} catch (e: unknown) {
				formError =
					e instanceof Error ? e.message : 'Could not create the testimonial.';
				return;
			}
			if (!submitAfter) {
				formSuccess = 'Draft saved.';
				title = '';
				country = '';
				region = '';
				incidentDate = '';
				incidentDatePrecision = 'unknown';
				summary = '';
				narrative = '';
				outcome = '';
				verificationLevel = '';
				publicSourceLabel = '';
				sourceVisibility = 'hidden';
				locationVisibility = 'public_region';
				familyProtected = true;
				contactProtected = true;
				return;
			}
			try {
				await testimonialsSubmitCreate(id, {});
			} catch (e: unknown) {
				formError =
					e instanceof Error
						? `Saved as draft, but submission failed: ${e.message}. You can retry the submit from the testimonial page.`
						: 'Saved as draft, but submission failed. You can retry from the testimonial page.';
				return;
			}
			await goto(`${base}/testimonials/${id}`);
		} finally {
			saving = false;
		}
	}
</script>

{#if currentUser?.authenticated}
	<div class="form-layout">
	<FormOutline
		sections={[
			['tf-identity', 'Identity'],
			['tf-narrative', 'Narrative'],
			['tf-source', 'Source privacy'],
			['tf-location', 'Location privacy'],
			['tf-flags', 'Automatic protection'],
		]}
	/>
	<form onsubmit={(e) => e.preventDefault()}>
		<fieldset class="form-section">
			<legend id="tf-identity" class="form-section-title">Identity</legend>
			<div class="field-stack">

			<div class="field">
				<label for="title">Title <span class="required-mark" aria-hidden="true">*</span></label>
				<input id="title" type="text" maxlength="255" bind:value={title}
					placeholder="Detention in Erbil, March 2024"
					aria-invalid={errors.title ? 'true' : undefined}
					aria-describedby={errors.title ? 'title-error' : undefined} />
				{#if errors.title}<p id="title-error" class="field-error">{errors.title}</p>{/if}
			</div>

			<div class="form-grid">
				<div class="field">
					<label for="country">Country <span class="required-mark" aria-hidden="true">*</span></label>
					<input id="country" type="text" maxlength="100" bind:value={country}
						placeholder="Iraq"
						aria-invalid={errors.country ? 'true' : undefined}
						aria-describedby={errors.country ? 'country-error' : undefined} />
					{#if errors.country}<p id="country-error" class="field-error">{errors.country}</p>{/if}
				</div>
				<div class="field">
					<label for="region">Region / province</label>
					<input id="region" type="text" maxlength="255" bind:value={region} placeholder="Erbil" />
				</div>
			</div>

			<div class="form-grid">
				<div class="field">
					<label for="incident-date">Incident date</label>
					<input id="incident-date" type="date" bind:value={incidentDate} />
				</div>
				<div class="field">
					<label for="incident-precision">Date precision</label>
					<select id="incident-precision" bind:value={incidentDatePrecision}>
						<option value="unknown">Unknown</option>
						<option value="approximate">Approximate</option>
						<option value="exact">Exact</option>
					</select>
				</div>
			</div>

			<div class="field">
				<PersonPicker
					value={personId}
					onChange={(id) => (personId = id)}
					inputId="testimonial-person"
				/>
			</div>

			<div class="field">
				<label for="language">Language</label>
				<select id="language" bind:value={language}>
					<option value="en">English</option>
					<option value="ar">Arabic</option>
					<option value="fa">Farsi</option>
					<option value="es">Spanish</option>
					<option value="fr">French</option>
				</select>
			</div>
			</div>
		</fieldset>

		<fieldset class="form-section">
			<legend id="tf-narrative" class="form-section-title">Narrative</legend>
			<div class="field-stack">

			<div class="field">
				<label for="summary">Summary (1–2 paragraphs) <span class="required-mark" aria-hidden="true">*</span></label>
				<textarea id="summary" rows="3" maxlength="2000" bind:value={summary}
					aria-invalid={errors.summary ? 'true' : undefined}
					aria-describedby={errors.summary ? 'summary-error' : undefined}></textarea>
				{#if errors.summary}<p id="summary-error" class="field-error">{errors.summary}</p>{/if}
			</div>

			<div class="field">
				<label for="narrative">Narrative (long form) <span class="required-mark" aria-hidden="true">*</span></label>
				<textarea id="narrative" rows="8" maxlength="20000" bind:value={narrative}
					aria-invalid={errors.narrative ? 'true' : undefined}
					aria-describedby={errors.narrative ? 'narrative-error' : undefined}></textarea>
				{#if errors.narrative}<p id="narrative-error" class="field-error">{errors.narrative}</p>{/if}
			</div>

			<div class="field">
				<label for="outcome">Outcome</label>
				<textarea id="outcome" rows="3" maxlength="5000" bind:value={outcome}></textarea>
			</div>

			<div class="field">
				<label for="verification">Verification level</label>
				<select id="verification" bind:value={verificationLevel}>
					<option value="">Not set</option>
					<option value="level_1_reported">Level 1 — Reported</option>
					<option value="level_2_partially_verified">Level 2 — Partially verified</option>
					<option value="level_3_corroborated">Level 3 — Corroborated</option>
					<option value="level_4_documented">Level 4 — Documented</option>
				</select>
			</div>
			</div>
		</fieldset>

		<fieldset class="form-section">
			<legend id="tf-source" class="form-section-title">Source privacy</legend>
			<p class="form-section-desc">
				The real source identity stays encrypted on the server and is
				never shown to the public. The label below is what readers see.
			</p>
			<div class="field-stack">

			<div class="field">
				<label for="source-visibility">Source visibility</label>
				<select id="source-visibility" bind:value={sourceVisibility}>
					<option value="hidden">Hidden (recommended for sensitive sources)</option>
					<option value="public_anonymous">Public — anonymous tag only</option>
					{#if canPublish}
						<option value="public_named">Public — named (requires Advocate role)</option>
					{/if}
				</select>
				<p class="field-help private-mark"><Icon name="lock" size={15} /> Encrypted on the server</p>
			</div>

			<div class="field">
				<label for="public-source-label">Public source label</label>
				<input id="public-source-label" type="text" maxlength="255"
					bind:value={publicSourceLabel}
					placeholder="Family member · Local witness · Press excerpt" />
			</div>
			</div>
		</fieldset>

		<fieldset class="form-section">
			<legend id="tf-location" class="form-section-title">Location privacy</legend>
			<div class="field-stack">
			<div class="field">
				<label for="location-visibility">Location visibility</label>
				<select id="location-visibility" bind:value={locationVisibility}>
					<option value="hidden">Hidden</option>
					<option value="public_country">Public — country only</option>
					<option value="public_region">Public — region only</option>
					<option value="public_precise">Public — precise</option>
				</select>
				<p class="field-help private-mark"><Icon name="lock" size={15} /> Encrypted on the server</p>
			</div>
			</div>
		</fieldset>

		<fieldset class="form-section">
			<legend id="tf-flags" class="form-section-title">Automatic protection</legend>
			<div>
			<label class="check-row">
				<input type="checkbox" bind:checked={familyProtected} />
				Replace family member identities with role labels
			</label>
			<label class="check-row">
				<input type="checkbox" bind:checked={contactProtected} />
				Never display contact information publicly
			</label>
			</div>
		</fieldset>

		{#if formSuccess}<div class="form-success" role="status">{formSuccess}</div>{/if}
		{#if formError}<div class="form-error" role="alert">{formError}</div>{/if}

		<div class="form-actions">
			{#if mode === 'create'}
				<button type="button" class="btn btn-secondary" disabled={saving}
					onclick={() => save(false)}>Save as draft</button>
				<button type="button" class="btn" disabled={saving}
					onclick={() => save(true)}>
					{saving ? 'Submitting…' : 'Submit for review'}
				</button>
			{:else}
				<button type="button" class="btn" disabled={saving}
					onclick={() => save(false)}>
					{saving ? 'Saving…' : 'Save changes'}
				</button>
				<a class="btn btn-secondary" href="{base}/testimonials/{testimonial?.id}">Cancel</a>
			{/if}
		</div>
	</form>
	</div>
{:else if anonHref}
	<div class="state-actions">
		<a class="btn" href={anonHref}>Sign in with Google</a>
	</div>
{/if}


<style>
	.form-success {
		margin-bottom: 1.25rem;
		color: var(--color-success);
		font-weight: 700;
	}
</style>
