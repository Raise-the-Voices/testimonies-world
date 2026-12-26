<script lang="ts">
	import { untrack } from 'svelte';
	import { getStatistics } from '$lib/api';
	import ErrorState from '$lib/ErrorState.svelte';
	import StatusBreakdownChart from '$lib/StatusBreakdownChart.svelte';
	import StatisticsCard from '$lib/StatisticsCard.svelte';
	import StatRow from '$lib/StatRow.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import type { PageData } from './$types';
	import type { MedicalStatus, Statistics as StatisticsT } from '$lib/types';

	let { data }: { data: PageData } = $props();

	// Initialize from server-side data; if the load() returned null
	// (error or empty), the client may refetch via getStatistics() on
	// user-initiated actions (currently none — this page is read-only).
	let stats = $state<StatisticsT | null>(untrack(() => data.statistics));
	let loading = $state(false);
	let error: string | null = $state(untrack(() => data.error));

	const medicalLabels: Record<string, string> = {
		unknown: 'Unknown',
		healthy: 'Healthy',
		health_concerns: 'Health concerns',
		critical: 'Critical',
		deceased: 'Deceased',
	};

	const total = $derived(stats?.total ?? 0);

	/**
	 * The backend can return stats.by_country in one of two shapes:
	 *   1) Array of tuples from `_aggregate_countries()` —
	 *      [['Pakistan', 60], ['India', 47], ...]
	 *   2) Array of objects from `PersonViewSet.countries()` —
	 *      [{country: 'Pakistan', count: 60}, ...]
	 * The previous version called Object.entries() on shape #1, which
	 * produced [[0, ['Pakistan', 60]], ...] and rendered "0 / Pakistan,60".
	 * Normalize both into a single [label, count] tuple shape.
	 */
	function normalizeCountries(byCountry: StatisticsT['by_country']): [string, number][] {
		if (!byCountry) return [];
		if (!Array.isArray(byCountry)) {
			return Object.entries(byCountry) as [string, number][];
		}
		const first = byCountry[0];
		if (first && typeof first === 'object' && !Array.isArray(first)) {
			return (byCountry as Array<{ country?: string; name?: string; count: number }>).map(
				(row) => [row.country ?? row.name ?? '', Number(row.count)],
			);
		}
		return (byCountry as Array<[string, number]>).map((row) => [row[0], Number(row[1])]);
	}

	const countries = $derived(
		normalizeCountries(stats?.by_country ?? []).sort((a, b) => b[1] - a[1]),
	);

	const disappeared = $derived(stats?.by_status?.disappeared ?? 0);

	const sortedByMedical = $derived(
		Object.entries(stats?.by_medical ?? {}).sort(
			(a, b) => (b[1] as number) - (a[1] as number),
		),
	);

	const sortedCategories = $derived(
		((stats?.by_category ?? []) as Array<{ name: string; count: number }>)
			.filter((c) => c.count > 0)
			.sort((a, b) => b.count - a.count),
	);

	async function loadStats() {
		loading = true;
		error = null;
		try {
			stats = await getStatistics();
		} catch (e: unknown) {
			console.error(e);
			error = e instanceof Error ? e.message : 'Failed to load statistics.';
		} finally {
			loading = false;
		}
	}

	// Initial paint is served by +page.ts universal load; no onMount
// refetch needed (this page is read-only — no user action triggers
// a new fetch). loadStats() is kept available for the Retry button.
</script>

<svelte:head>
	<title>Statistics — Testimonies.world</title>
	<meta name="description" content="Platform-wide statistics — total cases, country distribution, status breakdown. A snapshot of the work." />
	<meta property="og:description" content="Platform-wide statistics — total cases, country distribution, status breakdown. A snapshot of the work." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Platform-wide statistics — total cases, country distribution, status breakdown. A snapshot of the work." />
</svelte:head>

<div class="statistics-page">
	<section class="stats-hero full-bleed">
		{#if stats && disappeared > 0}
			<h1>{disappeared} of {total} people on record have disappeared</h1>
		{:else}
			<h1>Statistics</h1>
		{/if}
		<p class="page-subtitle">All documented cases, by what we last knew about the person.</p>
		{#if loading}
			<div class="stats-hero-chart" aria-busy="true" role="status" aria-label="Loading total">
				<Skeleton variant="rect" height="4.5rem" />
			</div>
		{:else if stats}
			<div class="stats-hero-chart">
				<StatusBreakdownChart counts={stats.by_status} large />
			</div>
		{/if}
	</section>

	{#if loading}
		<div class="stats-grid" aria-busy="true" role="status" aria-label="Loading statistics">
			<Skeleton variant="stat-card" lines={5} />
			<Skeleton variant="stat-card" lines={5} />
			<Skeleton variant="stat-card" lines={3} />
		</div>
	{:else if error}
		<ErrorState error={error} title="Could not load statistics" onRetry={loadStats} />
	{:else if stats}
		<div class="stats-grid">
			<StatisticsCard variant="section" title="Where they are from" meta="{countries.length} countries" revealIndex={0}>
				{#if countries.length > 0}
					<ul class="stat-list">
						{#each countries as [country, count] (country)}
							<StatRow label={country} {count} {total} />
						{/each}
					</ul>
				{:else}
					<p class="stat-empty">No data yet</p>
				{/if}
			</StatisticsCard>

			<StatisticsCard
				variant="section"
				title="What happened to them"
				meta="{sortedCategories.length} categories"
				revealIndex={1}
			>
				{#if sortedCategories.length > 0}
					<ul class="stat-list">
						{#each sortedCategories as cat (cat.name)}
							<StatRow label={cat.name} count={cat.count} {total} />
						{/each}
					</ul>
				{:else}
					<p class="stat-empty">No data yet</p>
				{/if}
			</StatisticsCard>

			<StatisticsCard
				variant="section"
				title="Their health"
				meta="As last reported"
				revealIndex={2}
			>
				{#if sortedByMedical.length > 0}
					<ul class="stat-list">
						{#each sortedByMedical as [key, count] (key)}
							<StatRow
								label={medicalLabels[key] || key}
								count={count as number}
								{total}
							/>
						{/each}
					</ul>
				{:else}
					<p class="stat-empty">No data yet</p>
				{/if}
			</StatisticsCard>
		</div>
	{/if}
</div>

<style>
	.stats-hero {
		margin-top: calc(-1 * clamp(1.75rem, 4vw, 2.5rem));
		padding-block: clamp(2rem, 5vw, 3.25rem);
		background: var(--color-bg-white);
		border-bottom: 1px solid var(--color-border-light);
	}
	.stats-hero h1 {
		max-width: 760px;
		margin: 0;
		font-size: clamp(2.2rem, 5vw, 3.4rem);
	}
	.stats-hero-chart {
		margin-top: 1.75rem;
	}
	.stats-grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
		gap: 2.5rem 3rem;
		padding-top: clamp(2rem, 5vw, 3rem);
	}
	.stat-empty {
		margin: 0;
		color: var(--color-text-muted);
	}
</style>
