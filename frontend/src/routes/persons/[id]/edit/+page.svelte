<script lang="ts">
	import { base } from '$app/paths';
	import FormOutline from '$lib/FormOutline.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { user, isVolunteer, isAdmin, loadSession } from '$lib/session';
	import { getPerson, updatePerson, getCategories, ApiError } from '$lib/api';
	import { focusFirstFormError } from '$lib/formFocus';
import Skeleton from '$lib/Skeleton.svelte';
	import MediaImage from '$lib/MediaImage.svelte';
	import { monthYearToIsoDate, isoToMonthYear } from '$lib/dateFormat';
	import Icon from '$lib/Icon.svelte';
	import type { Person, PersonCategory } from '$lib/types';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);
	let isAdminUser = $derived(isAdmin(currentUser));
	let categories: PersonCategory[] = $state([]);
	let saving = $state(false);
	let loading = $state(true);
	let refreshing = $state(false);
	// Top-level banner — API / auth / server failures.
	let formError = $state('');
	let formErrorKind = $state<'auth' | 'server' | 'other'>('other');
	let errors = $state<Record<string, string>>({});

	const MAX_NARRATIVE = 5000;
	const MAX_SHORT = 1000;
	const MAX_LEGAL_NAME = 255;
	const MAX_ALIASES = 500;        // matches models.Person.aliases
	const MAX_PROFILE_IMAGE = 5 * 1024 * 1024; // 5 MB

	// Person fields — identity
	let name = $state('');
	let legalName = $state('');
	let aliasesRaw = $state('');   // tag input, comma-joined on save
	let country = $state('');

	// Demographics & location
	let currentStatus = $state('unknown');
	let medicalStatus = $state('unknown');
	let roughLocation = $state('');
	let preciseLocation = $state('');
	let lastKnownDate = $state('');
	// Form holds YYYY-MM; wire (DateField) needs YYYY-MM-DD.
	let lastKnownDateIso = $derived(monthYearToIsoDate(lastKnownDate));
	let summaryNarrative = $state('');
	let ethnicity = $state('');
	let gender = $state('');
	// Age at incident (replaces date_of_birth — most cases don't have a
	// precise DOB but we can usually guess the age at the incident).
	// Empty string means "unspecified"; the wire field is
	// `age_at_incident`. Backend validates 0-150.
	let ageAtIncident = $state<number | ''>('');
	let occupation = $state('');

	// Media, evidence quality, privacy, verification
	let qualityTier = $state<number | ''>('');
	let profileImageFile = $state<File | null>(null);
	let profileImagePreview = $state<string | null>(null);
	let profileImageCleared = $state(false);
	let existingProfileImageUrl = $state<string | null>(null);
	let medicalNotes = $state('');
	let authoritativeSource = $state('');
	let authoritativeUrl = $state('');
	let isPublished = $state(true);
	let selectedCategories: number[] = $state([]);

	let personId = $derived(page.params.id!);

	// Refetch-guard token so Back/Forward between /persons/X/edit and
	// /persons/Y/edit can't let a slow response for X clobber state for Y.
	let loadToken = 0;

	async function load() {
		const token = ++loadToken;
		loading = true;
		formError = '';
		errors = {};
		try {
			const [person, catData] = await Promise.all([
				getPerson(personId),
				getCategories(),
			]);
			if (token !== loadToken) return;
			categories = Array.isArray(catData) ? catData : catData.results ?? [];

			populateFromPerson(person);
		} catch (e: unknown) {
			if (token !== loadToken) return;
			formError = e instanceof Error ? e.message : 'Failed to load case data.';
		} finally {
			if (token === loadToken) loading = false;
		}
	}

	// Re-fetch on every navigation to this route. Svelte's $effect dedupes
	// when personId is unchanged, so this is effectively a one-shot on first
	// mount and then re-runs only when the param actually moves.
	$effect(() => {
		void personId;
		void load();
	});

	function populateFromPerson(person: Person) {
		name = person.name || '';
		legalName = person.legal_name || '';
		aliasesRaw = person.aliases || '';
		country = person.country || '';
		currentStatus = (person.current_status as string) || 'unknown';
		medicalStatus = (person.medical_status as string) || 'unknown';
		roughLocation = person.rough_location || '';
		preciseLocation = person.precise_location || '';
		lastKnownDate = isoToMonthYear(person.last_known_date);
		summaryNarrative = person.summary_narrative || '';
		ethnicity = person.ethnicity || '';
		gender = (person.gender as string) || '';
		ageAtIncident = person.age_at_incident ?? '';
		occupation = person.occupation || '';
		qualityTier = person.quality_tier ?? '';
		medicalNotes = person.medical_notes || '';
		authoritativeSource = person.authoritative_source || '';
		authoritativeUrl = person.authoritative_url || '';
		isPublished = person.is_published ?? true;
		existingProfileImageUrl = person.profile_image_url ?? null;
		selectedCategories = (person.categories || []).map((c: PersonCategory) => c.id);
	}

	function toggleCategory(id: number) {
		if (selectedCategories.includes(id)) {
			selectedCategories = selectedCategories.filter((c) => c !== id);
		} else {
			selectedCategories = [...selectedCategories, id];
		}
	}

	function clearError(field: string) {
		if (errors[field]) {
			const next = { ...errors };
			delete next[field];
			errors = next;
		}
		if (formError) formError = '';
	}

	/* --- Aliases — tag-style input ----------------------------------- */
	function getAliases(): string[] {
		return aliasesRaw.split(',').map((s) => s.trim()).filter(Boolean);
	}
	function setAliases(list: string[]) {
		aliasesRaw = list.join(', ');
	}
	function addAliasFromInput(raw: string) {
		const parts = raw.split(',').map((s) => s.trim()).filter(Boolean);
		if (parts.length === 0) return;
		setAliases(Array.from(new Set([...getAliases(), ...parts])));
	}
	function removeAlias(target: string) {
		setAliases(getAliases().filter((a) => a !== target));
	}

	/* --- Profile image ----------------------------------------------- */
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
		existingProfileImageUrl = null;
	}

	/* --- Validation -------------------------------------------------- */
	function validate(): Record<string, string> {
		const e: Record<string, string> = {};
		if (!name.trim()) e.name = 'Name is required.';
		else if (name.length > MAX_SHORT) e.name = `Keep the name under ${MAX_SHORT.toLocaleString()} characters.`;
		if (!country.trim()) e.country = 'Country is required.';
		else if (country.length > MAX_SHORT) e.country = `Keep this under ${MAX_SHORT.toLocaleString()} characters.`;
		if (legalName && legalName.length > MAX_LEGAL_NAME) {
			e.legal_name = `Keep this under ${MAX_LEGAL_NAME.toLocaleString()} characters.`;
		}
		if (aliasesRaw && aliasesRaw.length > MAX_ALIASES) {
			e.aliases = `Total aliases are too long (max ${MAX_ALIASES.toLocaleString()} characters).`;
		}
		if (authoritativeUrl && !/^https?:\/\//i.test(authoritativeUrl.trim())) {
			e.authoritative_url = 'URL must start with http:// or https://';
		}
		if (lastKnownDate && !/^\d{4}-\d{2}$/.test(lastKnownDate)) {
			e.last_known_date = "That doesn't look like a valid month and year.";
		}
		if (
			ageAtIncident !== '' &&
			ageAtIncident !== null &&
			ageAtIncident !== undefined &&
			(!Number.isInteger(ageAtIncident) || (ageAtIncident as number) < 0 || (ageAtIncident as number) > 150)
		) {
			e.age_at_incident = 'Enter an age between 0 and 150.';
		}
		return e;
	}

	function focusFirstError(errs: Record<string, string>) {
		focusFirstFormError(errs, {
			order: [
				'name', 'legal_name', 'aliases', 'country', 'status', 'medical',
				'rough_location', 'precise_location', 'last_known_date', 'ethnicity',
				'gender', 'dob', 'quality_tier', 'profile_image', 'medical_notes',
				'authoritative_source', 'authoritative_url',
				'summary',
			],
			idMap: {
				aliases: ['aliases-input'],
			},
		});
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

			const baseData: Record<string, unknown> = {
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
			baseData.last_known_date = lastKnownDateIso || null;
			if (ageAtIncident !== '' && ageAtIncident !== null && ageAtIncident !== undefined) {
				baseData.age_at_incident = ageAtIncident;
			} else {
				baseData.age_at_incident = null;
			}
			baseData.occupation = occupation.trim();
			baseData.legal_name = legalName.trim(); // '' when blank: the API rejects null
			if (aliases.length) baseData.aliases = aliases.join(', ');
			else baseData.aliases = '';
			if (qualityTier !== '') baseData.quality_tier = qualityTier;
			else baseData.quality_tier = null;
			if (medicalNotes.trim()) baseData.medical_notes = medicalNotes.trim();
			else baseData.medical_notes = '';
			if (authoritativeSource.trim()) baseData.authoritative_source = authoritativeSource.trim();
			else baseData.authoritative_source = '';
			if (authoritativeUrl.trim()) baseData.authoritative_url = authoritativeUrl.trim();
			else baseData.authoritative_url = '';
			// Only include is_published if the user can edit it (admin).
			if (isAdminUser) baseData.is_published = isPublished;

			let payload: Record<string, unknown> | FormData;
			if (hasProfileImage) {
				const fd = new FormData();
				for (const [k, v] of Object.entries(baseData)) {
					if (v === null || v === undefined) continue;
					if (Array.isArray(v)) {
						for (const item of v) fd.append(k, String(item));
					} else {
						fd.append(k, String(v));
					}
				}
				fd.append('profile_image', profileImageFile!);
				payload = fd;
			} else {
				payload = baseData;
			}

			await updatePerson(personId, payload);
			// replaceState: true so Back from the saved case doesn't return
			// to a stale form with the data we just persisted.
			await goto(`${base}/persons/${personId}`, { replaceState: true });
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
						'Your session has expired, or you don’t have permission to edit cases. ' +
						'Try refreshing your session — if that doesn’t work, log in again.';
				} else if (e.isServer || e.status === 0) {
					formErrorKind = 'server';
					formError = e.message || 'The server hit a snag. Please try again in a moment.';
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

	function cancel() {
		// await keeps the navigation completion in the same micro-task as
		// the click, so the click handler can't fire twice on slow links.
		void goto(`${base}/persons/${personId}`);
	}
</script>

<svelte:head>
	<title>Edit Case — Testimonies.world</title>
	<meta name="description" content="Edit this person — name, status, location, dates. Edits are recorded in the audit log." />
	<meta property="og:description" content="Edit this person — name, status, location, dates. Edits are recorded in the audit log." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Edit this person — name, status, location, dates. Edits are recorded in the audit log." />
</svelte:head>

<div>
	{#if loading}
		<div class="field-stack" role="status" aria-label="Loading case">
			<Skeleton variant="circle" width="180px" height="180px" />
			<Skeleton variant="text-block" lines={6} />
			<Skeleton variant="rect" width="100%" height="8rem" />
		</div>
	{:else if !isVolunteer(currentUser)}
		<LoginRequired
			title="Edit case"
			message="You must be logged in as a volunteer to edit cases."
			next="/persons/{personId}/edit"
		/>
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/persons/{personId}">Back to the case</a>
			<h1>Edit case</h1>
			<p class="form-intro">
				Update information for this person. Fields marked <span class="required-mark" aria-hidden="true">*</span> are required.
			</p>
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
							>{refreshing ? 'Refreshing…' : 'Refresh session'}</button>
							<a href="{base}/accounts/google/login/?next={base}/persons/{personId}/edit" class="btn">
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

		<div class="form-layout">
		<FormOutline
			sections={[
				['sec-person', 'Person information'],
				['sec-privacy', 'Privacy'],
				['sec-verify', 'Verification and publication'],
				['sec-summary', 'Summary and categories'],
			]}
		/>
		<form onsubmit={(e) => { e.preventDefault(); handleSubmit(); }} novalidate>
			<!-- ============== Section 1: Person Information ============== -->
			<section class="form-section" aria-labelledby="sec-person">
				<h2 id="sec-person" class="form-section-title">Person information</h2>
				<p class="form-section-desc">Basic identifying details about the person.</p>

				<div class="form-grid">
					<div class="field" class:has-error={errors.name}>
						<label for="name">Name <span class="required-mark" aria-hidden="true">*</span></label>
						<input
							id="name"
							type="text"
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
							type="text"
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

					<div class="field" class:has-error={errors.legal_name}>
						<label for="legal_name">Legal name <span class="optional-mark">optional</span></label>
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

					<!-- Aliases — tag input -->
					<div class="field field-full" class:has-error={errors.aliases}>
						<label for="aliases-input">
							Aliases <span class="optional-mark">optional</span>
						</label>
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
							<p class="field-help" id="aliases-help">Other names this person goes by — birth name, common misspelling.</p>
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
							placeholder="e.g. journalist, teacher, farmer"
							maxlength={255}
							autocomplete="off"
						/>
						<p class="field-help">
							Their role at the time of the incident — helps build the case narrative.
						</p>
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
						<label for="rough_location">Location <span class="optional-mark">public</span></label>
						<input id="rough_location" type="text" bind:value={roughLocation} placeholder="Region or city" />
					</div>

					<div class="field">
						<label for="precise_location">
							Precise location
							<span class="private-mark"><Icon name="lock" size={15} /> private</span>
						</label>
						<input id="precise_location" type="text" bind:value={preciseLocation} placeholder="Street address or coordinates" />
					</div>

					<div class="field" class:has-error={errors.last_known_date}>
						<label for="last_known_date">Last known date</label>
						<input
							id="last_known_date"
							type="month"
							min="1900-01"
							max="2100-12"
							bind:value={lastKnownDate}
							oninput={() => clearError('last_known_date')}
							aria-invalid={errors.last_known_date ? 'true' : 'false'}
							aria-describedby={errors.last_known_date ? 'lkd-error' : 'lkd-help'}
						/>
						<p class="field-help" id="lkd-help">
							Month and year only — the exact day is rarely known. Year range covers 1900–2100 for older cases.
						</p>
						{#if errors.last_known_date}<p class="field-error" id="lkd-error" role="alert">{errors.last_known_date}</p>{/if}
					</div>

					<div class="field">
						<label for="ethnicity">Ethnicity</label>
						<input id="ethnicity" type="text" bind:value={ethnicity} placeholder="Ethnicity or heritage" />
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
							aria-describedby={errors.age_at_incident ? 'age-at-incident-error' : undefined}
						/>
						{#if errors.age_at_incident}
							<p class="field-error" id="age-at-incident-error" role="alert">{errors.age_at_incident}</p>
						{/if}
					</div>

					<div class="field">
						<label for="quality_tier">Evidence tier <span class="optional-mark">optional</span></label>
						<select id="quality_tier" bind:value={qualityTier}>
							<option value={''}>Not yet rated</option>
							<option value={1}>Tier 1 — strong evidence</option>
							<option value={2}>Tier 2 — average evidence</option>
							<option value={3}>Tier 3 — weak evidence</option>
						</select>
						<p class="field-help">How confident are we in the facts of this case?</p>
					</div>

					<!-- Profile image — show existing OR preview OR placeholder -->
					<div class="field field-full" class:has-error={errors.profile_image}>
						<label for="profile_image">
							Profile image <span class="optional-mark">optional</span>
						</label>
						<div class="profile-image-row">
							{#if profileImagePreview}
								<img
									src={profileImagePreview}
									alt="Preview of new"
									class="profile-image-preview"
									decoding="async"
									width="96"
									height="96"
								/>
							{:else if existingProfileImageUrl}
								<MediaImage
									src={existingProfileImageUrl}
									alt="Current profile"
									class="profile-image-preview"
									decoding="async"
									width="96"
									height="96"
								/>
							{:else}
								<div class="profile-image-preview" aria-hidden="true"></div>
							{/if}
							<div class="profile-image-controls">
								<input
									id="profile_image"
									type="file"
									accept="image/*"
									onchange={onProfileImageChange}
									aria-describedby="profile-image-help"
								/>
								{#if profileImageFile || existingProfileImageUrl}
									<button
										type="button"
										class="btn btn-secondary"
										onclick={clearProfileImage}
									>{profileImageFile ? 'Discard new upload' : 'Remove image'}</button>
								{/if}
							</div>
						</div>
						{#if errors.profile_image}
							<p class="field-error" role="alert">{errors.profile_image}</p>
						{:else}
							<p class="field-help" id="profile-image-help">
								PNG or JPG, up to 5 MB. Replaces the current image on save.
							</p>
						{/if}
					</div>
				</div>
			</section>

			<!-- ============== Section 1b: Privacy ============== -->
			<section class="form-section" aria-labelledby="sec-privacy">
				<h2 id="sec-privacy" class="form-section-title">Privacy</h2>
				<p class="form-section-desc">Sensitive details — hidden from public view.</p>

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
						placeholder="Health conditions, medications, ongoing treatment."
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
			</section>

			<!-- ============== Section 1c: Verification & publication ============== -->
			<section class="form-section" aria-labelledby="sec-verify">
				<h2 id="sec-verify" class="form-section-title">Verification and publication</h2>
				<p class="form-section-desc">
					Where did the case come from, and who should see it?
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
							placeholder='e.g. "AAPP", "HRW", "shahit.biz"'
							autocomplete="off"
						/>
						<p class="field-help">Name of the source database or organization.</p>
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
							placeholder="https://example.org/case/12345"
							autocomplete="off"
						/>
						{#if errors.authoritative_url}
							<p class="field-error" role="alert">{errors.authoritative_url}</p>
						{/if}
					</div>

					<!-- is_published — admin only -->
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
				<h2 id="sec-summary" class="form-section-title">Summary and categories</h2>
				<p class="form-section-desc">A short overview and the categories that apply.</p>

				<div class="field-stack">
					<div class="field">
						<label for="summary">Summary</label>
						<textarea
							id="summary"
							bind:value={summaryNarrative}
							rows="4"
							placeholder="A few sentences is enough. The first report carries the detail."
						></textarea>
						<p class="field-help">
							Plain prose — no need to be exhaustive.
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

			<!-- ============== Actions ============== -->
			<div class="form-actions">
				<p class="form-actions-note">You'll be taken back to the case page after saving.</p>
				<button
					type="submit"
					class="btn"
					disabled={saving}
				>
					{#if saving}
						<span class="spinner" aria-hidden="true"></span>
						Saving…
					{:else}
						Save changes
					{/if}
				</button>
				<button
					type="button"
					class="btn btn-secondary"
					onclick={cancel}
					disabled={saving}
				>Cancel</button>
			</div>
		</form>
		</div>
	{/if}
</div>
