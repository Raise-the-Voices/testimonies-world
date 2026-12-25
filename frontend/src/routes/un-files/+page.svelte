<script lang="ts">
	import { base } from '$app/paths';
	import { user, isAdvocate } from '$lib/session';
	import { getDisappearanceFiles, type DisappearanceSummary } from '$lib/api';
	import type { PageData } from './$types';
	import StatusBadge from '$lib/StatusBadge.svelte';

	let { data }: { data: PageData } = $props();

	let allowed = $derived(isAdvocate(data.user ?? $user));
	let rows = $state<DisappearanceSummary[]>([]);
	let loading = $state(true);
	let errorMsg = $state('');
	let search = $state('');
	let show = $state('all');

	// "Complete" means the Word file can be downloaded. A refusal or a Non-State
	// case is neither complete nor missing something.
	let complete = $derived(rows.filter((r) => r.ready).length);
	let visible = $derived(
		rows.filter(
			(r) =>
				r.name.toLowerCase().includes(search.trim().toLowerCase()) &&
				(show === 'all' ||
					(show === 'complete' && r.ready) ||
					(show === 'incomplete' && !r.blocker && r.missing.length > 0) ||
					(show === 'urgent' && r.urgent))
		)
	);

	async function load() {
		try {
			rows = await getDisappearanceFiles();
		} catch (e) {
			errorMsg = `Could not load the UN files. ${e instanceof Error ? e.message : ''}`;
		}
		loading = false;
	}

	$effect(() => {
		if (allowed) load();
	});
</script>

<svelte:head>
	<title>UN files — Testimonies.world</title>
</svelte:head>

<div class="un-page">
	{#if !allowed}
		<p class="muted">You must be logged in as an advocate to view UN files. <a href="{base}/accounts/google/login/?next={base}/un-files">Login</a></p>
	{:else}
		<h1>UN files</h1>
		<p class="muted mb-2">
			What the UN Working Group on Enforced Disappearances needs for each disappearance case. Only advocates and admins can see this.
		</p>

		{#if errorMsg}
			<div class="error-banner" role="alert">{errorMsg}</div>
		{:else if loading}
			<p class="muted">Loading...</p>
		{:else}
			<p class="mb-1"><strong>{complete} of {rows.length}</strong> cases have all required information.</p>
			<div class="filters mb-2">
				<input type="search" bind:value={search} placeholder="Search by name" aria-label="Search by name" />
				<select bind:value={show} aria-label="Show">
					<option value="all">All cases</option>
					<option value="incomplete">Something missing</option>
					<option value="complete">All information present</option>
					<option value="urgent">Last 3 months (urgent)</option>
				</select>
			</div>

			{#each visible as row (row.person_id)}
				<div class="card mb-1">
					<div class="flex flex-wrap items-center gap-1">
						<a href="{base}/un-files/{row.person_id}"><strong>{row.name}</strong></a>
						<span class="small muted">{row.country}</span>
						<StatusBadge status={row.current_status} />
						{#if row.urgent}<span class="badge badge-detained">Urgent: last 3 months</span>{/if}
					</div>
					{#if row.blocker}
						<!-- The warning below says why -->
					{:else if row.missing.length}
						<p class="small mt-1"><strong>Missing:</strong> {row.missing.join(', ')}</p>
					{:else}
						<p class="small mt-1 done">All required information is present.</p>
					{/if}
					{#each row.warnings as warning}
						<p class="small warning">{warning}</p>
					{/each}
				</div>
			{:else}
				<p class="muted">No cases match.</p>
			{/each}
		{/if}
	{/if}
</div>

<style>
	.un-page {
		max-width: var(--max-w-page);
		margin: 0 auto;
	}
	.filters {
		display: grid;
		grid-template-columns: 1fr auto;
		gap: 0.5rem;
	}
	.card p {
		margin-bottom: 0;
	}
	.done {
		color: var(--color-success);
	}
	.warning {
		color: #975a16;
		margin-top: 0.25rem;
	}
	@media (max-width: 600px) {
		.filters {
			grid-template-columns: 1fr;
		}
	}
</style>
