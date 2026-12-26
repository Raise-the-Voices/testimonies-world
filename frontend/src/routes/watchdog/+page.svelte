<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { getWatchdog } from '$lib/api';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
import ErrorCard from '$lib/ErrorCard.svelte';
	import { reveal } from '$lib/motion';
	import type { PageData } from './$types';
	import type { Person } from '$lib/types';

	let { data }: { data: PageData } = $props();

	// Initial paint from +page.ts universal load. Client-side refetch
	// is not exposed (the watchdog view is read-only).
	let persons: Person[] = $state(untrack(() => data.persons ?? []));
	let loading = $state(false);
	let error: string | null = $state(untrack(() => data.error));

	async function loadWatchdog() {
		loading = true;
		error = null;
		try {
			persons = await getWatchdog();
		} catch (e: unknown) {
			console.error(e);
			error = e instanceof Error ? e.message : 'Failed to load watchdog.';
		} finally {
			loading = false;
		}
	}

	// Returns a relative-time string. Older entries read as more urgent
	// so the watchdog column has natural visual weight — newer entries
	// are quieter, older ones louder.
	function daysSince(dateStr: string | Date | null | undefined): string {
		if (!dateStr) return 'never';
		const days = Math.floor((Date.now() - new Date(dateStr).getTime()) / 86400000);
		if (days === 0) return 'today';
		if (days === 1) return '1 day ago';
		return `${days} days ago`;
	}

	// 0–29 days = fresh (muted text), 30–89 = stale (warning),
	// 90+ = urgent (danger). Returns a CSS class so the cell can
	// pick up the visual weight without the script leaking
	// inline styles.
	function recencyClass(dateStr: string | Date | null | undefined): 'fresh' | 'stale' | 'urgent' | 'never' {
		if (!dateStr) return 'never';
		const days = Math.floor((Date.now() - new Date(dateStr).getTime()) / 86400000);
		if (days >= 90) return 'urgent';
		if (days >= 30) return 'stale';
		return 'fresh';
	}
</script>

<svelte:head>
	<title>Watchdog — Testimonies.world</title>
	<meta name="description" content="Cases needing fresh reporting. Sorted by recency — the most stale cases surface first." />
	<meta property="og:description" content="Cases needing fresh reporting. Sorted by recency — the most stale cases surface first." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Cases needing fresh reporting. Sorted by recency — the most stale cases surface first." />
</svelte:head>

<div class="watchdog-page">
	<header class="page-header">
		<div>
		<h1>Watchdog</h1>
		<p class="page-subtitle">
			Cases most urgently needing an update — sorted by time since the last
			report. Older entries are louder so volunteers can spot them first.
		</p>
		</div>
	</header>

	{#if loading}
		<section aria-busy="true" aria-label="Loading watchdog cases">
			<div class="watchdog-skeleton">
				{#each Array.from({ length: 6 }, (_, i) => i) as i (i)}
					<Skeleton variant="table-row" cols={6} />
				{/each}
			</div>
		</section>
	{:else if error}
		<ErrorCard
			title="Could not load the watchdog"
			message={error}
			kind="network"
			retry={loadWatchdog}
		/>
	{:else if persons.length === 0}
		<section class="state-card">
			<header class="empty-header">
				<span class="empty-icon" aria-hidden="true">✓</span>
				<h2>Nothing needs attention right now</h2>
			</header>
			<p class="empty-message">
				Every case on the platform has had a report within the last 30 days.
				Check back later, or visit <a href="{base}/persons">all cases</a> to browse the full record.
			</p>
		</section>
	{:else}
		<section aria-label="Watchdog cases">
			<header class="watchdog-card-header">
				<span class="card-count" aria-label="{persons.length} cases">
					<strong>{persons.length}</strong> case{persons.length === 1 ? '' : 's'} waiting
				</span>
				<span class="card-legend">
					<span class="legend-item"><span class="legend-dot legend-dot-fresh" aria-hidden="true"></span> Fresh (&lt;30 days)</span>
					<span class="legend-item"><span class="legend-dot legend-dot-stale" aria-hidden="true"></span> Stale (30–89 days)</span>
					<span class="legend-item"><span class="legend-dot legend-dot-urgent" aria-hidden="true"></span> Urgent (90+ days)</span>
				</span>
			</header>
			<div class="data-table-wrap" use:reveal>
				<table class="data-table">
					<thead>
						<tr>
							<th scope="col">Name</th>
							<th scope="col">Country</th>
							<th scope="col">Status</th>
							<th scope="col">Medical</th>
							<th scope="col">Last Report</th>
							<th scope="col">Reports</th>
						</tr>
					</thead>
					<tbody>
						{#each persons as person (person.id)}
							{@const recency = recencyClass(person.last_known_date)}
							<tr>
								<!-- data-label is read by the card-reflow CSS
								     at <768px. The <th> row remains the canonical
								     semantic source for screen readers; the
								     pseudo-element is aria-hidden by default. -->
								<td data-label="Name">
									<a class="person-link" href="{base}/persons/{person.id}">{person.name}</a>
								</td>
								<td data-label="Country">{person.country || '—'}</td>
								<td data-label="Status" class="cell-key">
									{#if person.current_status}
										<StatusBadge status={person.current_status} />
									{:else}
										<span class="muted">—</span>
									{/if}
								</td>
								<td data-label="Medical" class="cell-labelled">{person.medical_status || '—'}</td>
								<td data-label="Last Report" class="cell-recency cell-{recency}">
									<span class="recency-dot" aria-hidden="true"></span>
									<span class="recency-text">{daysSince(person.last_known_date)}</span>
								</td>
								<td data-label="Reports" class="cell-labelled">{person.report_count ?? 0}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>
	{/if}
</div>

<style>
	.watchdog-card-header {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 0.5rem 2rem;
		margin-bottom: 1rem;
	}
	.card-legend {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.25rem 1.25rem;
		color: var(--color-text-muted);
	}
	.legend-dot,
	.recency-dot {
		display: inline-block;
		width: 0.625rem;
		height: 0.625rem;
		border-radius: 50%;
		background: var(--color-text-muted);
	}
	.legend-item {
		white-space: nowrap;
	}
	.legend-dot-stale,
	.cell-stale .recency-dot {
		background: var(--status-disappeared);
	}
	.legend-dot-urgent,
	.cell-urgent .recency-dot {
		background: var(--status-detained);
	}
	.person-link {
		font-weight: 700;
	}
	.cell-stale .recency-text {
		color: var(--status-disappeared);
		font-weight: 700;
	}
	.cell-urgent .recency-text {
		color: var(--status-detained);
		font-weight: 700;
	}
</style>
