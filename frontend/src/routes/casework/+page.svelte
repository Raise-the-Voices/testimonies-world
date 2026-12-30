<!-- The log of what advocates did for the cases. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import { deleteCasework } from '$lib/api';
	import DateText from '$lib/DateText.svelte';
	import DeleteDialog from '$lib/DeleteDialog.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { caseworkActionLabels, caseworkStatusLabels } from '$lib/labels';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { needNames, personNames } from '$lib/personNames.svelte';
	import { isAdvocate, user } from '$lib/session';
	import type { CaseworkRecord } from '$lib/types';
	import { setFilters } from '$lib/urlFilters';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let allowed = $derived(isAdvocate(currentUser));
	let status = $derived(page.url.searchParams.get('status') ?? '');
	let action = $derived(page.url.searchParams.get('action_type') ?? '');
	let filtered = $derived(!!status || !!action);
	const clearFilters = () => setFilters({ status: '', action_type: '' });

	$effect(() => {
		if (allowed) needNames(data.records.flatMap((record) => record.persons ?? []));
	});

	let deleting = $state<CaseworkRecord | null>(null);
	let target = $derived.by(() => {
		const record = deleting;
		if (!record) return null;
		return {
			text: `“${record.description.slice(0, 120)}” will be removed for everyone. This cannot be undone.`,
			remove: async () => {
				await deleteCasework(record.id);
				await invalidateAll();
			},
		};
	});
</script>

<svelte:head>
	<title>Casework — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !allowed}
	<LoginRequired message="You must be logged in as an advocate to view casework." next="/casework" />
{:else}
	<header class="page-header">
		<div>
			<h1>Casework</h1>
			<p class="page-subtitle">What was done for the cases, and what comes next. Only advocates and admins see this.</p>
		</div>
		<a href="{base}/casework/new" class="btn">Add a record</a>
	</header>

	<div class="filter-bar casework-filters">
		<div class="field">
			<label for="filter-status">Status</label>
			<select id="filter-status" value={status} onchange={(e) => setFilters({ status: e.currentTarget.value })}>
				<option value="">All</option>
				{#each Object.entries(caseworkStatusLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
			</select>
		</div>
		<div class="field">
			<label for="filter-action">Type of action</label>
			<select id="filter-action" value={action} onchange={(e) => setFilters({ action_type: e.currentTarget.value })}>
				<option value="">All</option>
				{#each Object.entries(caseworkActionLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
			</select>
		</div>
		{#if filtered}<button type="button" class="link-btn" onclick={clearFilters}>Clear filters</button>{/if}
	</div>

	{#if data.error}
		<ErrorCard title="The casework could not be loaded" message={data.error} retry={invalidateAll} headingLevel={2} />
	{:else if data.records.length === 0}
		<div class="state-card state-empty">
			<h2 class="state-title">{filtered ? 'No records match these filters' : 'No casework yet'}</h2>
			<p class="state-body">
				Record each call, filing or meeting here, so that the next advocate can continue where you stopped.
			</p>
		</div>
	{:else}
		<h2 class="sr-only">Records</h2>
		<p class="muted" role="status">{data.records.length} {data.records.length === 1 ? 'record' : 'records'}</p>
		<ul class="ruled-list">
			{#each data.records as record (record.id)}
				<li class="record">
					<div class="record-side">
						<strong>{caseworkActionLabels[record.action_type] ?? record.action_type}</strong>
						<span class="badge badge-{record.status}">{caseworkStatusLabels[record.status] ?? record.status}</span>
						<span class="muted"><DateText value={record.date} /></span>
					</div>
					<div class="record-main">
						<div class="record-actions">
							<a href="{base}/casework/new?id={record.id}" class="row-action">Edit</a>
							<button type="button" class="row-action row-action-danger" onclick={() => (deleting = record)}
								>Delete</button
							>
						</div>
						{#if record.persons?.length}
							<p class="linked">
								{#each record.persons as id (id)}
									<a href="{base}/persons/{id}"><bdi>{personNames.get(id)?.name ?? `Case ${id}`}</bdi></a>
								{/each}
							</p>
						{/if}
						<p class="text" dir="auto">{record.description}</p>
						{#if record.next_steps}
							<p class="text" dir="auto"><strong>Next steps:</strong> {record.next_steps}</p>
						{/if}
						{#if record.notes}
							<details class="record-notes">
								<summary>Internal notes</summary>
								<p class="text" dir="auto">{record.notes}</p>
							</details>
						{/if}
						{#if record.performed_by_name}
							<p class="small muted">
								By <bdi>{record.performed_by_name}</bdi>
								{#if record.seen_by?.length}
									· Seen by {record.seen_by.slice(0, 3).map((s) => s.name).join(', ')}{record.seen_by.length > 3
										? ` and ${record.seen_by.length - 3} more`
										: ''}
								{/if}
							</p>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
	{/if}

	<DeleteDialog what="casework record" {target} onClose={() => (deleting = null)} />
{/if}

<style>
	.casework-filters {
		max-width: 520px;
		margin-bottom: 1.75rem;
	}
	.linked {
		display: flex;
		flex-wrap: wrap;
		gap: 0 1rem;
		font-weight: 700;
	}
	.text {
		white-space: pre-line;
		overflow-wrap: anywhere;
	}
	.record-notes summary {
		display: flex;
		align-items: center;
		min-height: 44px;
		color: var(--color-primary);
		font-weight: 700;
		text-decoration: underline;
		cursor: pointer;
	}
</style>
