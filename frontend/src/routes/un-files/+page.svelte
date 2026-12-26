<script lang="ts">
	import { base } from '$app/paths';
	import { user, isAdvocate } from '$lib/session';
	import { getDisappearanceFiles, type DisappearanceSummary } from '$lib/api';
	import type { PageData } from './$types';
	import LoginRequired from '$lib/LoginRequired.svelte';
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
		<LoginRequired
			title="UN files"
			message="UN files are private. Only advocates and admins can see them. Log in to continue."
			next="/un-files"
		/>
	{:else}
		<header class="page-header">
			<div>
				<h1>UN files</h1>
				<p class="page-subtitle">
					What the UN Working Group on Enforced Disappearances needs for each case. Only advocates and
					admins can see this.
				</p>
			</div>
		</header>

		{#if errorMsg}
			<div class="error-banner" role="alert">{errorMsg}</div>
		{:else if loading}
			<p class="muted">Loading...</p>
		{:else}
			<p class="mb-1"><strong>{complete} of {rows.length}</strong> cases have all required information.</p>
			<div class="filter-bar un-filters">
				<label class="field">
					<span class="form-label">Name</span>
					<input type="search" bind:value={search} placeholder="Search by name" />
				</label>
				<label class="field">
					<span class="form-label">Show</span>
					<select bind:value={show}>
						<option value="all">All cases</option>
						<option value="incomplete">Something missing</option>
						<option value="complete">All information present</option>
						<option value="urgent">Last 3 months (urgent)</option>
					</select>
				</label>
			</div>

			<ul class="ruled-list">
				{#each visible as row (row.person_id)}
					<li class="card record">
						<div class="record-side">
							<a href="{base}/un-files/{row.person_id}"><strong>{row.name}</strong></a>
							<span class="small muted">{row.country}</span>
							<StatusBadge status={row.current_status} />
							{#if row.urgent}<span class="badge badge-detained">Urgent: last 3 months</span>{/if}
						</div>
						<div class="record-main">
							{#if row.blocker}
								<!-- The warning below says why -->
							{:else if row.missing.length}
								<p><strong class="missing">Still missing:</strong> {row.missing.join(', ')}</p>
							{:else}
								<p><strong class="done">Ready.</strong> All required information is present.</p>
							{/if}
							{#each row.warnings as warning}
								<p class="warning">{warning}</p>
							{/each}
						</div>
					</li>
				{:else}
					<li class="muted">No cases match.</li>
				{/each}
			</ul>
		{/if}
	{/if}
</div>

<style>
	.un-filters {
		margin: 1.25rem 0 1.75rem;
	}
	.missing,
	.warning {
		color: var(--status-disappeared);
	}
	.done {
		color: var(--status-released);
	}
</style>
