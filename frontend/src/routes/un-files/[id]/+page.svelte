<script lang="ts">
	import { base } from '$app/paths';
	import FormOutline from '$lib/FormOutline.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { beforeNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import { user, isAdvocate } from '$lib/session';
	import { focusFirstFormError } from '$lib/formFocus';
	import {
		dateErrorPartners,
		fieldOrder,
		validateDisappearanceForm,
	} from '$lib/schemas/disappearanceForm';
	import {
		ApiError,
		disappearanceFormUrl,
		getDisappearanceFile,
		updateDisappearanceFile,
		type DisappearanceAnswers,
		type DisappearanceFile,
	} from '$lib/api';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let allowed = $derived(isAdvocate(data.user ?? $user));
	let personId = $derived(page.params.id!);
	let record = $state<DisappearanceFile | null>(null);
	// Mixed inputs share one form object, so values are untyped here
	let form: Record<string, any> = $state({});
	let errorMsg = $state('');
	let saving = $state(false);
	let saved = $state(false);
	// A wrong value shows under its box once the person leaves it, or on save.
	let shown: Record<string, boolean> = $state({});
	// An error from the server stays until the box changes.
	let serverErrors: Record<string, { message: string; value: unknown }> = $state({});
	// Set when a save was refused, so the note beside the button stays until it is fixed.
	let refusedSave = $state(false);

	// What the saved file still needs. A refusal is the family's answer, not a gap.
	let refused = $derived(record?.file.family_consent === 'no');
	let nonState = $derived(record?.file.perpetrator_type === 'non_state');
	let outstanding = $derived(
		(record?.missing_groups ?? []).filter((g) => !(refused && g.fields.includes('family_consent')))
	);
	let neededFields = $derived(new Set(outstanding.flatMap((g) => g.fields)));
	let savedAt = $derived(
		typeof record?.file.updated_at === 'string'
			? new Date(record.file.updated_at).toLocaleString(undefined, {
					dateStyle: 'medium',
					timeStyle: 'short',
				})
			: ''
	);
	let saveNote = $derived(
		!record
			? ''
			: refused
				? 'Saved. The family refused: this case is not to be sent.'
				: nonState
					? 'Saved. The UN has a different form for this case, so there is no download here.'
					: outstanding.length
						? `Saved. ${outstanding.length} required ${outstanding.length === 1 ? 'answer is' : 'answers are'} still missing.`
						: 'Saved. All required information is present.'
	);

	// Boxes the page hides for the current answers are not checked.
	function visibleAnswers(answers: Record<string, any>) {
		const hidden: string[] = [];
		if (answers.seen_after !== 'yes') hidden.push('last_seen_date', 'last_seen_place');
		if (answers.submitter_role === 'family') hidden.push('organization_name', 'organization_contact', 'can_follow_up');
		return Object.fromEntries(Object.entries(answers).filter(([key]) => !hidden.includes(key)));
	}
	let problems = $derived(validateDisappearanceForm(visibleAnswers(form)));

	function errorFor(field: string): string {
		const fromServer = serverErrors[field];
		if (fromServer && fromServer.value === form[field]) return fromServer.message;
		const own = problems[field];
		if (!own) return '';
		return [field, ...(dateErrorPartners[field] ?? [])].some((f) => shown[f]) ? own : '';
	}
	let shownErrors = $derived(fieldOrder.filter((field) => errorFor(field)));
	function touch(field: string) {
		shown[field] = true;
	}

	function goToField(field: string) {
		const el = document.getElementById(field);
		el?.scrollIntoView({ block: 'center' });
		el?.focus();
	}

	const genders: Record<string, string> = { M: 'Male', F: 'Female', O: 'Other', U: 'Unknown' };
	const yesNo = { yes: 'Yes', no: 'No' };
	const today = new Date().toISOString().slice(0, 10);

	const nullable = ['disappearance_date', 'consent_date', 'date_of_birth', 'id_issue_date', 'age'];

	// Send only what changed, so two people can fill different questions
	let changes = $derived(
		Object.fromEntries(
			Object.entries(form)
				.map(([key, value]) => [key, nullable.includes(key) ? (value === '' ? null : (value ?? null)) : value])
				.filter(([key, value]) => value !== record?.file[key as string])
		)
	);
	let dirty = $derived(Object.keys(changes).length > 0);

	// Same prompt as the submit page, for links inside the site.
	// Tab close and reload are covered by onbeforeunload below.
	beforeNavigate(({ cancel, type }) => {
		if (type === 'leave' || type === 'form' || !dirty) return;
		if (!confirm('You have unsaved changes. Leave anyway?')) cancel();
	});

	function apply(response: DisappearanceFile, sent?: Record<string, any>) {
		record = response;
		const { updated_at, ...fields } = response.file;
		if (sent) {
			// Keep anything typed while the save was in flight
			for (const key of Object.keys(fields)) {
				if (!Object.is(form[key], sent[key])) fields[key] = form[key];
			}
		}
		form = fields;
		serverErrors = {};
		// An old file that already holds a wrong value shows it on the box
		shown = Object.fromEntries(Object.keys(validateDisappearanceForm(visibleAnswers(form))).map((k) => [k, true]));
	}

	async function load(id: string) {
		try {
			apply(await getDisappearanceFile(id));
		} catch (e) {
			errorMsg = `Could not load this file. ${e instanceof Error ? e.message : ''}`;
		}
	}

	$effect(() => {
		if (allowed) load(personId);
	});

	async function save() {
		if (saving || !dirty) return;
		saved = false;
		errorMsg = '';
		// A wrong value is never sent. The answers stay as they are.
		if (Object.keys(problems).length) {
			refusedSave = true;
			shown = Object.fromEntries(fieldOrder.map((field) => [field, true]));
			focusFirstFormError(problems, { order: fieldOrder });
			return;
		}
		saving = true;
		const sent = $state.snapshot(form);
		try {
			apply(await updateDisappearanceFile(personId, changes as DisappearanceAnswers), sent);
			saved = true;
			refusedSave = false;
		} catch (e) {
			if (e instanceof ApiError && e.status === 400) {
				const rejected: Record<string, string> = {};
				const rest: string[] = [];
				const onPage = visibleAnswers(form);
				for (const [key, messages] of Object.entries(e.fieldErrors)) {
					if (fieldOrder.includes(key) && key in onPage) {
						serverErrors[key] = { message: messages[0], value: form[key] };
						rejected[key] = messages[0];
					} else {
						rest.push(`${key}: ${messages[0]}`);
					}
				}
				refusedSave = true;
				if (rest.length) errorMsg = `Not saved. ${rest.join(' ')}`;
				focusFirstFormError(rejected, { order: fieldOrder });
			} else {
				errorMsg = `Not saved. Your answers are still on this page. ${e instanceof Error ? e.message : ''}`;
			}
		}
		saving = false;
	}
</script>

<svelte:head>
	<title>UN file — Testimonies.world</title>
</svelte:head>

<svelte:window onbeforeunload={(e) => { if (dirty) e.preventDefault(); }} />

{#snippet need(field: string)}
	{#if errorFor(field)}
		<p class="field-error" id="{field}-error" role="alert">{errorFor(field)}</p>
	{:else if neededFields.has(field)}
		<p class="field-help need">Required. Not answered yet.</p>
	{/if}
{/snippet}

{#snippet suggestion(field: string)}
	{@const value = record?.suggestions[field]}
	{#if value && form[field] !== value}
		<p class="field-help">
			On the case page: <strong>{field === 'gender' ? genders[value] : String(value).length > 160 ? String(value).slice(0, 160) + '…' : value}</strong>
			<button type="button" class="row-action" onclick={() => (form[field] = value)}>Use this</button>
		</p>
	{/if}
{/snippet}

{#snippet text(field: string, label: string, options: { max: number; placeholder?: string; hint?: string })}
	<div class="field" class:needed={neededFields.has(field)} class:has-error={errorFor(field)}>
		<label for={field}>{label}</label>
		{@render need(field)}
		<input id={field} bind:value={form[field]} placeholder={options.placeholder} dir="auto" onblur={() => touch(field)} aria-invalid={errorFor(field) ? 'true' : 'false'} aria-describedby={errorFor(field) ? `${field}-error` : undefined} />
		{#if options.hint}<p class="field-help">{options.hint}</p>{/if}
		{@render suggestion(field)}
	</div>
{/snippet}

{#snippet area(field: string, label: string, placeholder = '')}
	<div class="field field-full" class:needed={neededFields.has(field)} class:has-error={errorFor(field)}>
		<label for={field}>{label}</label>
		{@render need(field)}
		<textarea id={field} bind:value={form[field]} {placeholder} onblur={() => touch(field)} aria-invalid={errorFor(field) ? 'true' : 'false'} aria-describedby={errorFor(field) ? `${field}-error` : undefined}></textarea>
		{@render suggestion(field)}
	</div>
{/snippet}

{#snippet date(field: string, label: string, hint = '')}
	<div class="field" class:needed={neededFields.has(field)} class:has-error={errorFor(field)}>
		<label for={field}>{label}</label>
		{@render need(field)}
		<input id={field} type="date" max={today} bind:value={form[field]} onblur={() => touch(field)} aria-invalid={errorFor(field) ? 'true' : 'false'} aria-describedby={errorFor(field) ? `${field}-error` : undefined} />
		{#if hint}<p class="field-help">{hint}</p>{/if}
		{@render suggestion(field)}
	</div>
{/snippet}

{#snippet select(field: string, label: string, options: Record<string, string>, empty = 'Not answered')}
	<div class="field" class:needed={neededFields.has(field)} class:has-error={errorFor(field)}>
		<label for={field}>{label}</label>
		{@render need(field)}
		<select id={field} bind:value={form[field]} onblur={() => touch(field)} aria-invalid={errorFor(field) ? 'true' : 'false'} aria-describedby={errorFor(field) ? `${field}-error` : undefined}>
			<option value="">{empty}</option>
			{#each Object.entries(options) as [value, name]}<option {value}>{name}</option>{/each}
		</select>
		{@render suggestion(field)}
	</div>
{/snippet}

<div>
	{#if !allowed}
		<LoginRequired
			title="UN file"
			message="You must be logged in as an advocate to view UN files."
			next="/un-files/{personId}"
		/>
	{:else if !record}
		{#if errorMsg}
			<div class="error-banner" role="alert">{errorMsg}</div>
		{:else}
			<p class="muted">Loading...</p>
		{/if}
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/un-files">All UN files</a>
			<h1>UN file: {record.name}</h1>
			<p class="form-intro">
				Private. Write in English, French or Spanish. Answers marked * are required.
				<a href="{base}/persons/{personId}" target="_blank">Open the case page</a> to read the reports.
			</p>
		</header>

		<div class="form-layout">
		<FormOutline
			sections={[
				['un-person', 'The disappeared person'],
				['un-what', 'What happened'],
				['un-steps', 'What was done to find them'],
				['un-submitter', 'The submitter'],
				['un-consent', 'Family consent'],
				['un-privacy', 'Confidentiality'],
				['un-notes', 'Team notes'],
			]}
		>
		<div class={outstanding.length || refused || nonState ? 'notice-warning' : 'notice'}>
			{#if outstanding.length}
				<strong>Still missing</strong>
				<ul class="missing">
					{#each outstanding as group}
						<li>
							<a
								href="#{group.fields[0]}"
								onclick={(e) => {
									e.preventDefault();
									goToField(group.fields[0]);
								}}>{group.label}</a>
						</li>
					{/each}
				</ul>
			{:else if !refused && !nonState}
				<strong class="done">All required information is present.</strong>
			{/if}
			{#if record.ready}
				<p>
					{#if dirty}
						<span>Save your changes to download the Word file.</span>
					{:else}
						<a class="btn" href={disappearanceFormUrl(personId)} download>Download UN form (Word)</a>
					{/if}
				</p>
				<p>Before it is emailed: the lawyer reviews it, and the submitter adds the date, place and signature at the end.</p>
			{/if}
			{#if record.urgent}
				<p>Within the last 3 months: the UN has a faster, urgent procedure for this case.</p>
			{/if}
			{#each record.warnings as warning}
				<p>{warning}</p>
			{/each}
		</div>

		</FormOutline>

		<form novalidate onsubmit={(e) => { e.preventDefault(); save(); }}>
			<section class="form-section" aria-labelledby="un-person">
				<h2 id="un-person" class="form-section-title">The disappeared person</h2>
				<div class="form-grid">
			{@render text('given_names', 'Given names *', { max: 255, hint: 'If there is a family name, put it in the next box.' })}
			{@render text('family_names', 'Family names', { max: 255 })}
			{@render text('name_original_language', 'Full name in the original language', { max: 255, hint: 'For example in Urdu or Arabic.' })}
			{@render text('aliases', 'Other names they are known by', { max: 500 })}
			{@render select('gender', 'Sex', genders)}
			{@render text('nationality', 'Nationality', { max: 100 })}
			{@render text('occupation', 'Occupation or affiliation', { max: 255 })}
			{@render text('father_name', "Father's name", { max: 255 })}
			{@render text('mother_name', "Mother's name", { max: 255 })}
			{@render date('date_of_birth', 'Date of birth')}
			<div class="field" class:has-error={errorFor('age')}>
				<label for="age">Age when they disappeared, if the date of birth is unknown</label>
				{#if errorFor('age')}<p class="field-error" id="age-error" role="alert">{errorFor('age')}</p>{/if}
				<input id="age" type="number" min="0" max="120" step="1" bind:value={form.age} onblur={() => touch('age')} aria-invalid={errorFor('age') ? 'true' : 'false'} aria-describedby={errorFor('age') ? 'age-error' : undefined} />
				{@render suggestion('age')}
			</div>
			{@render text('place_of_birth', 'Place and country of birth', { max: 255 })}
			{@render text('address', 'Usual address', { max: 500 })}
			{@render text('other_address', 'Any other address at the time', { max: 500 })}
			{@render text('marital_status', 'Marital status', { max: 50 })}
			{@render text('id_type', 'Identity document: type', { max: 100, placeholder: 'Passport, national identity card...' })}
			{@render text('id_number', 'Identity document: number', { max: 100 })}
			{@render date('id_issue_date', 'Identity document: date of issue')}
			{@render text('id_issue_place', 'Identity document: place and country of issue', { max: 255 })}
			{@render select('indigenous', 'Member of an indigenous people', yesNo)}
			{@render select('pregnant', 'Pregnant at the time', yesNo)}

				</div>
			</section>

			<section class="form-section" aria-labelledby="un-what">
				<h2 id="un-what" class="form-section-title">What happened</h2>
				<div class="form-grid">
			{@render date('disappearance_date', 'Day they disappeared *', 'If unknown, the day they were last seen.')}
			<div class="field">
				<label class="check-row"><input type="checkbox" bind:checked={form.date_is_approximate} /> <span>Only the month and year are known (choose any day in that month)</span></label>
			</div>
			{@render text('disappearance_place', 'Where they disappeared *', { max: 500, placeholder: 'As exact as possible: street, city, province', hint: 'If unknown, where they were last seen.' })}
			{@render select('seen_after', 'Was the person seen after the disappearance? *', { yes: 'Yes', no: 'No, or not known' })}
			{#if form.seen_after === 'yes'}
				{@render text('last_seen_date', 'When they were seen later * (at least month and year)', { max: 255 })}
				{@render area('last_seen_place', 'Where they were seen later *', 'For example a prison: name, street, city')}
			{/if}
			{@render area('circumstances', 'How the disappearance happened', 'Not required, but more detail raises the chance of finding the person.')}
			{@render select('perpetrator_type', 'Who is believed responsible *', {
				state: 'State forces (police, army, intelligence)',
				state_supported: 'A group supported by the State',
				unidentified: 'Not identified, but believed linked to the State',
				non_state: 'A group not linked to the State'
			})}
			{@render area('perpetrator_details', 'Which force, and why the family believes so *', 'Full names of institutions, unit, rank, uniforms, vehicles. No abbreviations.')}
			{@render area('witnesses', 'Witnesses and evidence', 'Names and relation to the person. If they want to stay anonymous, only say: relative, bystander...')}
			{@render area('additional_information', 'Anything else that could help find the person')}

				</div>
			</section>

			<section class="form-section" aria-labelledby="un-steps">
				<h2 id="un-steps" class="form-section-title">What was done to find them *</h2>
				<p class="form-section-desc">Answer at least one. Say when, by whom, to which authority, and the result.</p>
				<div class="form-grid">
			{@render area('complaints', 'Complaints', 'Police reports, court petitions, commissions')}
			{@render area('other_steps', 'Other steps', 'Visits to prisons or hospitals, letters, media')}
			{@render area('no_action_reason', 'If nothing was done, why')}

				</div>
			</section>

			<section class="form-section" aria-labelledby="un-submitter">
				<h2 id="un-submitter" class="form-section-title">Who is submitting</h2>
				<div class="form-grid">
			{#if record.last_submitter}
				<p class="field-help field-full">
					Last used: <strong>{record.last_submitter.organization_name || record.last_submitter.submitter_given_name}</strong>
					<button type="button" class="row-action" onclick={() => Object.assign(form, record?.last_submitter)}>Use the same submitter</button>
				</p>
			{/if}
			{@render select('submitter_role', 'The submitter is *', {
				organization: 'An organization acting for the family',
				family: 'A relative of the person'
			})}
			{@render text('submitter_given_name', "Submitter's given name *", { max: 255 })}
			{@render text('submitter_family_name', "Submitter's family name", { max: 255 })}
			{@render text('submitter_relationship', form.submitter_role === 'family' ? 'Relation to the disappeared person *' : 'Relation to the disappeared person', { max: 255 })}
			{@render area('submitter_contact', "Submitter's contact details *", 'Address, phone, email')}
			{#if form.submitter_role !== 'family'}
				{@render text('organization_name', 'Organization *', { max: 255 })}
				{@render area('organization_contact', "Organization's contact details", 'Address, phone, email')}
			{/if}

				</div>
			</section>

			<section class="form-section" aria-labelledby="un-consent">
				<h2 id="un-consent" class="form-section-title">Family consent</h2>
				<p class="form-section-desc">An organization can submit only if the family agreed first.</p>
				<div class="form-grid">
			{@render select('family_consent', 'Did the family agree to send this case to the UN? *', { yes: 'Yes, they agreed', no: 'No, they refused' }, 'Not asked yet')}
			{@render text('consent_given_by', 'Who answered (name and relation) *', { max: 255, hint: 'For our records. Not printed on the form.' })}
			{@render date('consent_date', 'Date they answered')}
			{#if form.submitter_role !== 'family'}
				{@render select('can_follow_up', 'Can the organization pass messages between the family and the UN until the person is found? *', yesNo)}
			{/if}

				</div>
			</section>

			<section class="form-section" aria-labelledby="un-privacy">
				<h2 id="un-privacy" class="form-section-title">Confidentiality</h2>
				<div class="form-grid">
			{@render select('keep_name_confidential', "Keep the person's name out of public UN reports?", { yes: 'Yes, keep it confidential', no: 'No, the name can appear' })}

				</div>
			</section>

			<section class="form-section" aria-labelledby="un-notes">
				<h2 id="un-notes" class="form-section-title">Team notes</h2>
				<div class="form-grid">
			{@render area('internal_notes', 'Notes for the team', 'Not printed on the form')}

				</div>
			</section>

			{#if errorMsg}
				<div class="error-banner" role="alert">{errorMsg}</div>
			{/if}
			<div class="form-actions save-bar">
				<button type="submit" class="btn" disabled={saving || !dirty}>{saving ? 'Saving...' : 'Save'}</button>
				<span role="status" class="{outstanding.length || refused || nonState ? '' : 'done'}">
					{#if refusedSave && shownErrors.length}
						<span class="field-error">Not saved. Fix {shownErrors.length} {shownErrors.length === 1 ? 'answer' : 'answers'}.</span>
					{:else if saved && !dirty}
						{saveNote}
						{#if !refused && !nonState && outstanding.length}
							<a
								href="#{outstanding[0].fields[0]}"
								onclick={(e) => {
									e.preventDefault();
									goToField(outstanding[0].fields[0]);
								}}>{outstanding[0].label}</a>
						{/if}
					{/if}
				</span>
				{#if savedAt}<span class="muted">Last saved {savedAt}</span>{/if}
			</div>
		</form>
		</div>
	{/if}
</div>


<style>
	/* Saving stays in reach: the form is long. */
	.save-bar {
		position: sticky;
		bottom: 0;
		z-index: 5;
		padding-block: 0.9rem;
		background: var(--color-bg);
	}
	.need {
		margin: 0 0 0.4rem;
		color: var(--color-warn-text);
	}
	.done {
		color: var(--color-success);
		font-weight: 700;
	}
</style>
