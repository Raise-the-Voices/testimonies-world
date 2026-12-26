<script lang="ts">
	import { base } from '$app/paths';
	import Icon from '$lib/Icon.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { user, isAdvocate, loadSession } from '$lib/session';
	import {
		createCasework,
		getCaseworkRecord,
		updateCasework,
		ApiError,
	} from '$lib/api';
	import { classifyFormError, reportFormError, type FormErrorKind } from '$lib/formError';
	import { focusFirstFormError } from '$lib/formFocus';
	import Skeleton from '$lib/Skeleton.svelte';
	import PersonMultiPicker from '$lib/PersonMultiPicker.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);
	let saving = $state(false);
	let refreshing = $state(false);
	let loading = $state(true);
	let loadError = $state('');
	let formError = $state('');
	let formErrorKind = $state<FormErrorKind>('generic');
	let errors = $state<Record<string, string>>({});
	let selectedPersons: number[] = $state([]);

	// Edit mode: when ?id=X is present, we load and PATCH instead of POST.
	// Reactive so Back/Forward between ?id=5 and ?id=7 re-hydrates the form.
	let recordId: number | null = $derived.by(() => {
		const raw = $page.url.searchParams.get('id');
		if (!raw) return null;
		const n = Number(raw);
		return Number.isFinite(n) && n > 0 ? n : null;
	});
	const isEdit = $derived(recordId !== null);

	let actionType = $state('outreach');
	let description = $state('');
	let date = $state(new Date().toISOString().split('T')[0]);
	let status = $state('open');
	let nextSteps = $state('');
	let notes = $state('');

	const MAX_FIELD = 5000;

	const actionLabels: Record<string, string> = {
		outreach: 'Outreach',
		legal_filing: 'Legal filing',
		media: 'Media',
		advocacy: 'Advocacy',
		investigation: 'Investigation',
		other: 'Other',
	};

	const validActions = new Set(Object.keys(actionLabels));
	const validStatuses = new Set(['open', 'in_progress', 'done']);

	// Refetch-guard token: Back/Forward between ?id=5 and ?id=7 must not
	// let a slow response for 5 clobber the form populated for 7.
	let loadToken = 0;

	async function load() {
		const token = ++loadToken;
		loadError = '';
		if (recordId === null) {
			// edit → create: clear stale fields.
			actionType = 'outreach';
			description = '';
			date = new Date().toISOString().split('T')[0];
			status = 'open';
			nextSteps = '';
			notes = '';
			selectedPersons = [];
			loading = false;
			return;
		}
		loading = true;
		try {
			const r = await getCaseworkRecord(recordId);
			if (token !== loadToken) return;
			actionType = r.action_type;
			description = r.description;
			date = r.date;
			status = r.status;
			nextSteps = r.next_steps ?? '';
			notes = r.notes ?? '';
			selectedPersons = Array.isArray(r.persons) ? r.persons.slice() : [];
		} catch (e: unknown) {
			if (token !== loadToken) return;
			if (e instanceof ApiError && e.status === 404) {
				loadError = 'That record no longer exists.';
			} else if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
				loadError = "You don't have permission to edit this record.";
			} else {
				loadError = e instanceof Error ? e.message : "Couldn't load this record.";
			}
		} finally {
			if (token === loadToken) loading = false;
		}
	}

	// Re-fetch whenever the route or its ?id= param changes. $effect
	// dedupes unchanged deps, so first-mount + reactive on subsequent nav.
	$effect(() => {
		void recordId;
		void load();
	});

	/** Remove a field's error — fires on every input so users see instant feedback when they fix it. */
	function clearError(field: string) {
		if (errors[field]) {
			const next = { ...errors };
			delete next[field];
			errors = next;
		}
		// Also clear the top-level banner once the user is editing again.
		if (formError) formError = '';
	}

	/** Map server error field names → our form's field ids (DRF uses snake_case). */
	function mapServerField(name: string): string {
		if (name === 'action_type' || name === 'date' || name === 'status' ||
			name === 'description' || name === 'next_steps' || name === 'notes' ||
			name === 'persons') {
			return name;
		}
		return name; // unknown fields stay as-is — they surface at top
	}

	/** Run client-side validation. Returns a map of field → message; empty if all good. */
	function validate(): Record<string, string> {
		const e: Record<string, string> = {};
		if (!actionType) e.action_type = 'Pick the type of action.';
		else if (!validActions.has(actionType))
			e.action_type = 'That action type isn’t recognized.';

		if (!date) e.date = 'Pick a date for this action.';
		else {
			const d = new Date(date);
			if (Number.isNaN(d.getTime())) e.date = 'That doesn’t look like a valid date.';
		}

		if (!status) e.status = 'Pick a status.';
		else if (!validStatuses.has(status)) e.status = 'That status isn’t recognized.';

		const descTrim = description.trim();
		if (!descTrim) e.description = 'Tell us what happened — even one sentence helps.';
		else if (descTrim.length > MAX_FIELD)
			e.description = `Trim this down — please keep it under ${MAX_FIELD.toLocaleString()} characters.`;

		if (nextSteps.length > MAX_FIELD)
			e.next_steps = `Trim this down — please keep it under ${MAX_FIELD.toLocaleString()} characters.`;
		if (notes.length > MAX_FIELD)
			e.notes = `Trim this down — please keep it under ${MAX_FIELD.toLocaleString()} characters.`;

		return e;
	}

	function focusFirstError(errs: Record<string, string>) {
		focusFirstFormError(errs, {
			order: ['action_type', 'date', 'status', 'description', 'next_steps', 'notes'],
		});
	}

	async function refreshSession() {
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
			const payload = {
				action_type: actionType,
				description: description.trim(),
				date,
				status,
				next_steps: nextSteps.trim(),
				notes: notes.trim(),
				persons: selectedPersons,
			};
			if (recordId !== null) {
				await updateCasework(recordId, payload);
				// replaceState: true so Back from the list doesn't return to
				// a stale form with the record we just saved.
				await goto(`${base}/casework?saved=1`, { replaceState: true });
			} else {
				await createCasework(payload);
				await goto(`${base}/casework?saved=1`, { replaceState: true });
			}
		} catch (e: unknown) {
			// Centralized classification — see $lib/formError for the full
			// validation / auth / network / server / generic contract.
			const shape = classifyFormError(e);
			formErrorKind = shape.kind;
			formError = shape.message;

			if (shape.kind === 'validation' && shape.fieldErrors) {
				// Map server snake_case keys → the form's element ids
				// (kept here, not in the utility, because the mapping is
				// form-specific — different forms use different ids).
				const mapped: Record<string, string> = {};
				for (const [k, msg] of Object.entries(shape.fieldErrors)) {
					mapped[mapServerField(k)] = msg;
				}
				errors = mapped;
				focusFirstError(mapped);
			} else {
				// Non-validation failures clear any stale field-level
				// errors so a red border doesn't linger from a prior
				// submit attempt that the user has since fixed.
				errors = {};
			}

			// Transient toast for non-validation failures. The helper
			// no-ops on `kind === 'validation'`, so we don't double-
			// report field problems with a banner + toast.
			reportFormError(e);
		} finally {
			// Reset regardless of success/failure so the submit button
			// never gets stuck disabled.
			saving = false;
		}
	}

	// Live counts for character counters
	const descCount = $derived(description.length);
	const nextCount = $derived(nextSteps.length);
	const notesCount = $derived(notes.length);
</script>

<svelte:head>
	<title>{isEdit ? 'Edit' : 'New'} Casework Record — Testimonies.world</title>
	<meta name="description" content="Log a new advocacy action — call, filing, meeting — so the next advocate can pick up where you left off." />
	<meta property="og:description" content="Log a new advocacy action — call, filing, meeting — so the next advocate can pick up where you left off." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Log a new advocacy action — call, filing, meeting — so the next advocate can pick up where you left off." />
</svelte:head>

<div class="form-narrow">
	{#if !isAdvocate(currentUser)}
		<LoginRequired
			title="Casework"
			message="You must be logged in as an advocate to manage casework."
			next="/casework"
		/>
	{:else if loading}
		<header class="form-header">
			<a class="back-link" href="{base}/casework">Back to casework</a>
			<h1>{isEdit ? 'Edit' : 'New'} casework record</h1>
			<p class="form-intro">
				<Skeleton variant="text" width="60%" height="1rem" />
			</p>
		</header>
	{:else if loadError}
		<div class="state-card state-error" role="alert">
			<h2 class="state-title">Couldn't load this record</h2>
			<p class="state-body">{loadError}</p>
			<div class="state-actions">
				<a href="{base}/casework" class="btn btn-primary">Back to casework</a>
			</div>
		</div>
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/casework">Back to casework</a>
			<h1>{isEdit ? 'Edit' : 'New'} casework record</h1>
			<p class="form-intro">
				{#if isEdit}
					Update the details below. Changes are saved when you click <em>Save changes</em>.
				{:else}
					Log an advocacy action — outreach, a legal filing, media engagement, or anything
					else you’ve done for a case. Only the <em>description</em> is required; link the
					person(s) it concerns at the bottom.
				{/if}
			</p>
		</header>

		<!-- ============== Top-level error banner (only auth / server / unknown) ============== -->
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
								onclick={refreshSession}
								disabled={refreshing}
							>
								{refreshing ? 'Refreshing…' : 'Refresh session'}
							</button>
							<a
								href="{base}/accounts/google/login/?next={base}/casework/new"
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

		<form onsubmit={(e) => { e.preventDefault(); handleSubmit(); }} novalidate>
			<!-- ============== Section 1: Action details ============== -->
			<section class="form-section" aria-labelledby="sec-action">
				<h2 id="sec-action" class="form-section-title">
					Action details
				</h2>
				<p class="form-section-desc">What kind of action, when, and where it stands.</p>

				<div class="form-grid">
					<div class="field" class:has-error={errors.action_type}>
						<label for="action_type">Action type</label>
						<select
							id="action_type"
							bind:value={actionType}
							onchange={() => clearError('action_type')}
							aria-invalid={errors.action_type ? 'true' : 'false'}
							aria-describedby={errors.action_type ? 'action_type-error' : 'action_type-help'}
						>
							{#each Object.entries(actionLabels) as [value, label]}
								<option {value}>{label}</option>
							{/each}
						</select>
						{#if errors.action_type}
							<p class="field-error" id="action_type-error" role="alert">{errors.action_type}</p>
						{:else}
							<p class="field-help" id="action_type-help">What category of advocacy was this?</p>
						{/if}
					</div>

					<div class="field" class:has-error={errors.date}>
						<label for="date">Date</label>
						<input
							id="date"
							type="date"
							bind:value={date}
							oninput={() => clearError('date')}
							aria-invalid={errors.date ? 'true' : 'false'}
							aria-describedby={errors.date ? 'date-error' : 'date-help'}
						/>
						{#if errors.date}
							<p class="field-error" id="date-error" role="alert">{errors.date}</p>
						{:else}
							<p class="field-help" id="date-help">When the action took place — defaults to today.</p>
						{/if}
					</div>

					<div class="field" class:has-error={errors.status}>
						<label for="status">Status</label>
						<select
							id="status"
							bind:value={status}
							onchange={() => clearError('status')}
							aria-invalid={errors.status ? 'true' : 'false'}
							aria-describedby={errors.status ? 'status-error' : 'status-help'}
						>
							<option value="open">Open</option>
							<option value="in_progress">In progress</option>
							<option value="done">Done</option>
						</select>
						{#if errors.status}
							<p class="field-error" id="status-error" role="alert">{errors.status}</p>
						{:else}
							<p class="field-help" id="status-help">Open while it’s still pending; done when complete.</p>
						{/if}
					</div>
				</div>
			</section>

			<!-- ============== Section 2: What happened ============== -->
			<section class="form-section" aria-labelledby="sec-description">
				<h2 id="sec-description" class="form-section-title">
					What happened
				</h2>
				<p class="form-section-desc">
					A clear description of the action taken — what was done, with whom, and the outcome.
				</p>

				<div class="field" class:has-error={errors.description}>
					<label for="description">
						Description <span class="required-mark" aria-hidden="true">*</span>
					</label>
					<textarea
						id="description"
						bind:value={description}
						oninput={() => clearError('description')}
						required
						aria-required="true"
						aria-invalid={errors.description ? 'true' : 'false'}
						aria-describedby={[
							errors.description ? 'description-error' : 'description-help',
							'description-counter',
						]
							.filter(Boolean)
							.join(' ')}
						rows="5"
						placeholder="What action was taken or needs to be taken?"
					></textarea>
					<div class="field-meta">
						{#if errors.description}
							<p class="field-error" id="description-error" role="alert">{errors.description}</p>
						{:else}
							<p class="field-help" id="description-help">
								Concrete details help the next advocate pick up where you left off.
							</p>
						{/if}
						<p
							id="description-counter"
							class="field-counter"
							class:over={descCount > MAX_FIELD}
						>
							{descCount.toLocaleString()} / {MAX_FIELD.toLocaleString()}
						</p>
					</div>
				</div>
			</section>

			<!-- ============== Section 3: Follow-up ============== -->
			<section class="form-section" aria-labelledby="sec-followup">
				<h2 id="sec-followup" class="form-section-title">
					Follow-up
				</h2>
				<p class="form-section-desc">What’s next, plus any private notes for fellow advocates.</p>

				<div class="form-grid">
					<div class="field" class:has-error={errors.next_steps}>
						<label for="next_steps">Next steps</label>
						<textarea
							id="next_steps"
							bind:value={nextSteps}
							oninput={() => clearError('next_steps')}
							rows="4"
							placeholder="What should happen next?"
							aria-invalid={errors.next_steps ? 'true' : 'false'}
							aria-describedby={errors.next_steps ? 'next_steps-error' : 'next_steps-help'}
						></textarea>
						<div class="field-meta">
							{#if errors.next_steps}
								<p class="field-error" id="next_steps-error" role="alert">{errors.next_steps}</p>
							{:else}
								<p class="field-help" id="next_steps-help">
									Open tasks or follow-ups — visible to fellow advocates.
								</p>
							{/if}
							<p
								class="field-counter"
								class:over={nextCount > MAX_FIELD}
							>
								{nextCount.toLocaleString()} / {MAX_FIELD.toLocaleString()}
							</p>
						</div>
					</div>

					<div class="field" class:has-error={errors.notes}>
						<label for="notes">Internal notes <span class="private-mark"><Icon name="lock" size={15} /> private</span></label>
						<textarea
							id="notes"
							bind:value={notes}
							oninput={() => clearError('notes')}
							rows="4"
							placeholder="Anything sensitive only advocates should see"
							aria-invalid={errors.notes ? 'true' : 'false'}
							aria-describedby={errors.notes ? 'notes-error' : 'notes-help'}
						></textarea>
						<div class="field-meta">
							{#if errors.notes}
								<p class="field-error" id="notes-error" role="alert">{errors.notes}</p>
							{:else}
								<p class="field-help" id="notes-help">
									Private to the casework team — never shown publicly.
								</p>
							{/if}
							<p
								class="field-counter"
								class:over={notesCount > MAX_FIELD}
							>
								{notesCount.toLocaleString()} / {MAX_FIELD.toLocaleString()}
							</p>
						</div>
					</div>
				</div>
			</section>

			<!-- ============== Section 4: Linked people ============== -->
			<section class="form-section" aria-labelledby="sec-persons">
				<h2 id="sec-persons" class="form-section-title">
					Linked people
				</h2>
				<p class="form-section-desc">
					Select the case file(s) this action relates to. Skip if not yet linked to a person.
				</p>

				<PersonMultiPicker
					value={selectedPersons}
					onChange={(ids) => (selectedPersons = ids)}
					inputId="casework-persons"
					label="Linked people"
				/>
			</section>

			<!-- Submit -->
			<div class="form-actions">
				<button type="submit" class="btn" disabled={saving}>
					{#if saving}
						<span class="spinner" aria-hidden="true"></span>
						Saving…
					{:else}
						{isEdit ? 'Save changes' : 'Create record'}
					{/if}
				</button>
				<a href="{base}/casework" class="btn btn-secondary">Cancel</a>
			</div>
		</form>
	{/if}
</div>
