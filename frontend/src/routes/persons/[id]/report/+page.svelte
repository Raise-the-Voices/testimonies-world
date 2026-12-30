<!-- Add a report to a case, or edit one of its reports with `?id=`. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getPerson } from '$lib/api';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { describeFailure } from '$lib/formError';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import ReportForm from '$lib/ReportForm.svelte';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import { showToast } from '$lib/toast';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let allowed = $derived(isVolunteer(currentUser));
	let personId = $derived(page.params.id!);
	let reportId = $derived(Number(page.url.searchParams.get('id')) || null);
	let title = $derived(reportId === null ? 'Add a report' : 'Edit report');

	let person = $state<{ id: number; name: string } | null>(null);
	let loadError = $state('');
	let dirty = $state(false);
	warnBeforeLeaving(() => dirty);

	let token = 0;
	async function load(id: string) {
		const mine = ++token;
		person = null;
		loadError = '';
		try {
			const answer = await getPerson(id);
			if (mine === token) person = { id: answer.id, name: answer.name };
		} catch (e) {
			const { message } = await describeFailure(e, 'load');
			if (mine === token) loadError = message;
		}
	}
	$effect(() => {
		if (allowed) void load(personId);
	});

	async function done() {
		dirty = false;
		showToast(reportId === null ? 'The report is saved.' : 'Your changes are saved.', { variant: 'success' });
		await goto(`${base}/persons/${personId}`, { replaceState: true });
	}
</script>

<svelte:head>
	<title>{title} — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !allowed}
	<LoginRequired message="You must be logged in as a volunteer to add reports." next="/persons/{personId}/report" />
{:else}
	<header class="form-header">
		<a class="back-link" href="{base}/persons/{personId}">← Back to the case</a>
		<h1>{title}{#if person}: <bdi>{person.name}</bdi>{/if}</h1>
	</header>

	{#if loadError}
		<ErrorCard title="The case could not be opened" message={loadError} retry={() => load(personId)} headingLevel={2} />
	{:else if person}
		<div class="form-narrow">
			{#key `${person.id}/${reportId}`}
				<ReportForm
					{person}
					{reportId}
					canMarkSensitive={isAdvocate(currentUser)}
					bind:dirty
					onSuccess={done}
					onCancel={() => goto(`${base}/persons/${personId}`)}
				/>
			{/key}
		</div>
	{:else}
		<div role="status" aria-label="Loading the case"><Skeleton variant="card" /></div>
	{/if}
{/if}
