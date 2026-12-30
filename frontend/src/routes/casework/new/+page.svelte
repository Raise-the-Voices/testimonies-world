<!-- Add a casework record, or edit one with `?id=`. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { createCasework, getCasework, getCaseworkRecord, updateCasework } from '$lib/api';
	import { createOnce } from '$lib/createOnce';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import FormField from '$lib/FormField.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import Icon from '$lib/Icon.svelte';
	import { caseworkActionLabels, caseworkStatusLabels } from '$lib/labels';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import PersonMultiPicker from '$lib/PersonMultiPicker.svelte';
	import { rememberName } from '$lib/personNames.svelte';
	import { isAdvocate, user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import { showToast } from '$lib/toast';
	import type { CaseworkActionType, CaseworkRecord, CaseworkStatus } from '$lib/types';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let allowed = $derived(isAdvocate(data.user ?? $user));
	let recordId = $derived(Number(page.url.searchParams.get('id')) || null);
	let title = $derived(recordId === null ? 'New casework record' : 'Edit casework record');

	const MAX = 5000;
	const FIELDS = ['action_type', 'date', 'status', 'description', 'next_steps', 'notes', 'persons'];

	/** Today where the person is, not in UTC. */
	const today = () => {
		const now = new Date();
		return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
	};
	const empty = () => ({
		action_type: 'outreach' as CaseworkActionType,
		date: today(),
		status: 'open' as CaseworkStatus,
		description: '',
		next_steps: '',
		notes: '',
		persons: [] as number[],
	});
	let form = $state(empty());
	let loaded = $state(JSON.stringify(empty()));

	let stage = $state<'loading' | 'failed' | 'ready'>('loading');
	let loadError = $state('');
	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);
	let errors = $derived(failure?.fieldErrors ?? {});
	let formEl: HTMLFormElement | null = $state(null);

	warnBeforeLeaving(() => stage === 'ready' && JSON.stringify(form) !== loaded);

	// Back and Forward between two records must not show the slower answer.
	let token = 0;
	async function load(id: number | null) {
		const mine = ++token;
		failure = null;
		let values = empty();
		if (id !== null) {
			stage = 'loading';
			try {
				const r = await getCaseworkRecord(id);
				r.person_names?.forEach(rememberName);
				values = {
					action_type: r.action_type,
					date: r.date,
					status: r.status,
					description: r.description,
					next_steps: r.next_steps ?? '',
					notes: r.notes ?? '',
					persons: r.persons ?? [],
				};
			} catch (e) {
				const { message } = await describeFailure(e, 'load');
				if (mine !== token) return;
				loadError = message;
				stage = 'failed';
				return;
			}
			if (mine !== token) return;
		}
		form = values;
		loaded = JSON.stringify(values);
		stage = 'ready';
	}
	$effect(() => {
		if (allowed) void load(recordId);
	});

	const once = createOnce<Record<string, unknown>, CaseworkRecord>(
		createCasework,
		async (body) => {
			const answer = await getCasework({ ordering: '-created_at' });
			const rows = Array.isArray(answer) ? answer : answer.results;
			return rows.find((row) => row.description === body.description && row.date === body.date);
		},
		(row, body) => updateCasework(row.id, body),
	);

	async function save() {
		if (saving) return;
		const problems: Record<string, string> = {};
		if (!form.date) problems.date = 'Choose the day of this action.';
		if (!form.description.trim()) problems.description = 'Describe what was done. One sentence is enough.';
		for (const key of ['description', 'next_steps', 'notes'] as const)
			if (form[key].length > MAX) problems[key] = `Shorten this to ${MAX.toLocaleString('en')} characters.`;
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		saving = true;
		failure = null;
		try {
			const body = {
				...$state.snapshot(form),
				description: form.description.trim(),
				next_steps: form.next_steps.trim(),
				notes: form.notes.trim(),
			};
			if (recordId === null) await once.create(body);
			else await updateCasework(recordId, body);
			loaded = JSON.stringify(form);
			showToast('The record is saved.', { variant: 'success' });
			await goto(`${base}/casework`, { replaceState: true });
		} catch (e) {
			failure = await describeFailure(e);
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head>
	<title>{title} — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div class="form-narrow">
	{#if !allowed}
		<LoginRequired message="You must be logged in as an advocate to work on casework records." next="/casework" />
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/casework">← Back to casework</a>
			<h1>{title}</h1>
		</header>

		{#if stage === 'loading'}
			<div role="status" aria-label="Loading the record"><Skeleton variant="card" /></div>
		{:else if stage === 'failed'}
			<ErrorCard title="The record could not be opened" message={loadError} retry={() => load(recordId)} headingLevel={2} />
		{:else}
			<form bind:this={formEl} onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
				<section class="form-section" aria-labelledby="sec-action">
					<h2 id="sec-action" class="form-section-title">The action</h2>
					<p class="form-section-desc">
						<span class="private-mark"><Icon name="lock" size={15} /></span>
						Only advocates and admins can read casework.
					</p>
					<div class="form-grid">
						<FormField id="action_type" label="Type of action" error={errors.action_type}>
							{#snippet children(a)}
								<select {...a} bind:value={form.action_type}>
									{#each Object.entries(caseworkActionLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
								</select>
							{/snippet}
						</FormField>
						<FormField id="date" label="Date" required error={errors.date}>
							{#snippet children(a)}<input {...a} type="date" bind:value={form.date} />{/snippet}
						</FormField>
						<FormField id="status" label="Status" error={errors.status}>
							{#snippet children(a)}
								<select {...a} bind:value={form.status}>
									{#each Object.entries(caseworkStatusLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
								</select>
							{/snippet}
						</FormField>
					</div>
					<PersonMultiPicker
						label="Cases this is about"
						inputId="casework-persons"
						value={form.persons}
						onChange={(ids) => (form.persons = ids)}
						error={errors.persons}
					/>
				</section>

				<section class="form-section" aria-labelledby="sec-text">
					<h2 id="sec-text" class="form-section-title">What happened</h2>
					<div class="field-stack">
						<FormField
							id="description"
							label="Description"
							required
							error={errors.description}
							help="What was done, with whom, and the result."
							count={{ used: form.description.length, max: MAX }}
						>
							{#snippet children(a)}<textarea {...a} rows="5" bind:value={form.description} dir="auto"></textarea>{/snippet}
						</FormField>
						<FormField id="next_steps" label="Next steps" error={errors.next_steps} count={{ used: form.next_steps.length, max: MAX }}>
							{#snippet children(a)}<textarea {...a} rows="4" bind:value={form.next_steps} dir="auto"></textarea>{/snippet}
						</FormField>
						<FormField id="notes" label="Internal notes" error={errors.notes} count={{ used: form.notes.length, max: MAX }}>
							{#snippet children(a)}<textarea {...a} rows="4" bind:value={form.notes} dir="auto"></textarea>{/snippet}
						</FormField>
					</div>
				</section>

				<FormErrorBanner {failure} shownFields={FIELDS} />
				<div class="form-actions">
					<button type="submit" class="btn" disabled={saving}>{saving ? 'Saving…' : recordId === null ? 'Add record' : 'Save changes'}</button>
					<a href="{base}/casework" class="btn btn-secondary">Cancel</a>
				</div>
			</form>
		{/if}
	{/if}
</div>
