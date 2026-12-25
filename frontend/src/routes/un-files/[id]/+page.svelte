<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { user, isAdvocate } from '$lib/session';
	import {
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

	function apply(response: DisappearanceFile) {
		record = response;
		const { updated_at, ...fields } = response.file;
		form = fields;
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
		saving = true;
		saved = false;
		errorMsg = '';
		try {
			apply(await updateDisappearanceFile(personId, changes as DisappearanceAnswers));
			saved = true;
		} catch (e) {
			errorMsg = `Not saved. Your answers are still on this page. ${e instanceof Error ? e.message : ''}`;
		}
		saving = false;
	}
</script>

<svelte:head>
	<title>UN file — Testimonies.world</title>
</svelte:head>

<svelte:window onbeforeunload={(e) => { if (dirty) e.preventDefault(); }} />

{#snippet suggestion(field: string)}
	{@const value = record?.suggestions[field]}
	{#if value && form[field] !== value}
		<p class="small hint">
			On the case page: <strong>{field === 'gender' ? genders[value] : String(value).length > 160 ? String(value).slice(0, 160) + '…' : value}</strong>
			<button type="button" class="use" onclick={() => (form[field] = value)}>Use this</button>
		</p>
	{/if}
{/snippet}

{#snippet text(field: string, label: string, options: { max: number; placeholder?: string; hint?: string })}
	<div class="field">
		<label for={field}>{label}</label>
		<input id={field} bind:value={form[field]} maxlength={options.max} placeholder={options.placeholder} dir="auto" />
		{#if options.hint}<p class="small muted hint">{options.hint}</p>{/if}
		{@render suggestion(field)}
	</div>
{/snippet}

{#snippet area(field: string, label: string, placeholder = '')}
	<div class="field">
		<label for={field}>{label}</label>
		<textarea id={field} bind:value={form[field]} {placeholder}></textarea>
		{@render suggestion(field)}
	</div>
{/snippet}

{#snippet date(field: string, label: string, hint = '')}
	<div class="field">
		<label for={field}>{label}</label>
		<input id={field} type="date" max={today} bind:value={form[field]} />
		{#if hint}<p class="small muted hint">{hint}</p>{/if}
		{@render suggestion(field)}
	</div>
{/snippet}

{#snippet select(field: string, label: string, options: Record<string, string>, empty = 'Not answered')}
	<div class="field">
		<label for={field}>{label}</label>
		<select id={field} bind:value={form[field]}>
			<option value="">{empty}</option>
			{#each Object.entries(options) as [value, name]}<option {value}>{name}</option>{/each}
		</select>
		{@render suggestion(field)}
	</div>
{/snippet}

<div class="un-page">
	{#if !allowed}
		<p class="muted">You must be logged in as an advocate to view UN files. <a href="{base}/accounts/google/login/?next={base}/un-files/{personId}">Login</a></p>
	{:else if !record}
		{#if errorMsg}
			<div class="error-banner" role="alert">{errorMsg}</div>
		{:else}
			<p class="muted">Loading...</p>
		{/if}
	{:else}
		<p class="small"><a href="{base}/un-files">← All UN files</a></p>
		<h1>UN file: {record.name}</h1>
		<p class="muted">Private. <a href="{base}/persons/{personId}" target="_blank">Open the case page</a> to read the reports.</p>

		<div class="card mb-2">
			{#if record.missing.length}
				<strong>Still missing</strong>
				<ul class="missing">
					{#each record.missing as item}<li>{item}</li>{/each}
				</ul>
			{:else}
				<strong class="done">All required information is present.</strong>
			{/if}
			{#if record.ready}
				<p class="mt-1">
					{#if dirty}
						<span class="small muted">Save your changes to download the Word file.</span>
					{:else}
						<a class="btn btn-primary" href={disappearanceFormUrl(personId)} download>Download UN form (Word)</a>
					{/if}
				</p>
				<p class="small muted">Before it is emailed: the lawyer reviews it, and the submitter adds the date, place and signature at the end.</p>
			{/if}
			{#if record.urgent}
				<p class="small warning">Within the last 3 months: the UN has a faster, urgent procedure for this case.</p>
			{/if}
			{#each record.warnings as warning}
				<p class="small warning">{warning}</p>
			{/each}
		</div>

		<form onsubmit={(e) => { e.preventDefault(); save(); }}>
			<p class="small muted">Write in English, French or Spanish. Answers marked * are required.</p>

			<h2>1. The disappeared person</h2>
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
			<div class="field">
				<label for="age">Age when they disappeared, if the date of birth is unknown</label>
				<input id="age" type="number" min="0" max="120" step="1" bind:value={form.age} />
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

			<h2>2. What happened</h2>
			{@render date('disappearance_date', 'Day they disappeared *', 'If unknown, the day they were last seen.')}
			<div class="field">
				<label class="check"><input type="checkbox" bind:checked={form.date_is_approximate} /> Only the month and year are known (choose any day in that month)</label>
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

			<h2>3. What was done to find them *</h2>
			<p class="small muted">Answer at least one. Say when, by whom, to which authority, and the result.</p>
			{@render area('complaints', 'Complaints', 'Police reports, court petitions, commissions')}
			{@render area('other_steps', 'Other steps', 'Visits to prisons or hospitals, letters, media')}
			{@render area('no_action_reason', 'If nothing was done, why')}

			<h2>4. Who is submitting</h2>
			{#if record.last_submitter}
				<p class="small hint">
					Last used: <strong>{record.last_submitter.organization_name || record.last_submitter.submitter_given_name}</strong>
					<button type="button" class="use" onclick={() => Object.assign(form, record?.last_submitter)}>Use the same submitter</button>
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

			<h2>Family consent</h2>
			<p class="small muted">An organization can submit only if the family agreed first.</p>
			{@render select('family_consent', 'Did the family agree to send this case to the UN? *', { yes: 'Yes, they agreed', no: 'No, they refused' }, 'Not asked yet')}
			{@render text('consent_given_by', 'Who answered (name and relation) *', { max: 255, hint: 'For our records. Not printed on the form.' })}
			{@render date('consent_date', 'Date they answered')}
			{#if form.submitter_role !== 'family'}
				{@render select('can_follow_up', 'Can the organization pass messages between the family and the UN until the person is found? *', yesNo)}
			{/if}

			<h2>5. Confidentiality</h2>
			{@render select('keep_name_confidential', "Keep the person's name out of public UN reports?", { yes: 'Yes, keep it confidential', no: 'No, the name can appear' })}

			<h2>Team notes</h2>
			{@render area('internal_notes', 'Notes for the team', 'Not printed on the form')}

			{#if errorMsg}
				<div class="error-banner mb-1" role="alert">{errorMsg}</div>
			{/if}
			<div class="save-bar">
				<button type="submit" class="btn btn-primary" disabled={saving || !dirty}>{saving ? 'Saving...' : 'Save'}</button>
				<span role="status" class="small done">{saved && !dirty ? 'Saved.' : ''}</span>
			</div>
		</form>
	{/if}
</div>

<style>
	.un-page {
		max-width: var(--max-w-page);
		margin: 0 auto;
	}
	form {
		max-width: 720px;
	}
	form h2 {
		margin-top: 2rem;
	}
	.check {
		font-weight: normal;
	}
	.check input {
		width: auto;
	}
	.save-bar {
		position: sticky;
		bottom: 0;
		padding: 0.75rem 0;
		background: var(--color-bg);
	}
	.missing {
		list-style: disc;
		padding-left: 1.25rem;
	}
	.hint {
		margin: 6px 0 0;
	}
	.use {
		background: none;
		border: none;
		padding: 4px 6px;
		color: var(--color-primary);
		text-decoration: underline;
	}
	.done {
		color: var(--color-success);
	}
	.warning {
		color: #975a16;
		margin: 0.5rem 0 0;
	}
	button:disabled {
		opacity: 0.5;
		cursor: default;
	}
</style>
