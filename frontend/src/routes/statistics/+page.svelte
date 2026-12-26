<script lang="ts">
	import { untrack } from 'svelte';
	import { getStatistics } from '$lib/api';
	import ErrorState from '$lib/ErrorState.svelte';
	import { statusLabels } from '$lib/StatusBadge.svelte';
	import StatisticsCard from '$lib/StatisticsCard.svelte';
	import StatRow from '$lib/StatRow.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import { countUp } from '$lib/motion';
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
		health_concerns: 'Health Concerns',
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

	const sortedByStatus = $derived(
		Object.entries(stats?.by_status ?? {}).sort(
			(a, b) => (b[1] as number) - (a[1] as number),
		),
	);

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
	<header class="page-header">
		<div class="page-header-text">
			<h1>Statistics</h1>
			<p class="page-subtitle">
				Aggregate breakdown of documented cases across status, geography, category, and
				medical condition.
			</p>
		</div>
		{#if loading}
			<div class="total-badge" aria-busy="true" role="status" aria-label="Loading total">
				<span class="total-number">
					<Skeleton variant="text" width="3rem" />
				</span>
				<span class="total-label">Total cases</span>
			</div>
		{:else if stats}
			<div class="total-badge">
				<!-- The count-up writes into .total-number-digits. The static
				     fallback carries the number for readers without scripting;
				     .sr-only carries it for screen readers, so the value is
				     announced once either way. -->
				<span class="total-number">
					<span
						class="total-number-digits"
						aria-hidden="true"
						style="min-width: {String(stats.total).length}ch"
						use:countUp={{ value: stats.total, when: 'visible' }}
					></span>
					<span class="total-number-fallback" aria-hidden="true">{stats.total}</span>
					<span class="sr-only">{stats.total} total cases</span>
				</span>
				<span class="total-label" aria-hidden="true">Total cases</span>
			</div>
		{/if}
	</header>

	{#if loading}
		<div class="stats-grid" aria-busy="true" role="status" aria-label="Loading statistics">
			<Skeleton variant="stat-card" lines={4} />
			<Skeleton variant="stat-card" lines={5} />
			<Skeleton variant="stat-card" lines={3} />
			<Skeleton variant="stat-card" lines={3} />
		</div>
	{:else if error}
		<ErrorState error={error} title="Could not load statistics" onRetry={loadStats} />
	{:else if stats}
		<div class="stats-grid">
			<StatisticsCard variant="section" title="By Status" meta="{sortedByStatus.length} categories" revealIndex={0}>
				{#if sortedByStatus.length > 0}
					<ul class="stat-list">
						{#each sortedByStatus as [key, count] (key)}
							<StatRow label={statusLabels[key] || key} count={count as number} {total} />
						{/each}
					</ul>
				{:else}
					<p class="stat-empty">No data yet</p>
				{/if}
			</StatisticsCard>

			<StatisticsCard variant="section" title="By Country" meta="{countries.length} countries" revealIndex={1}>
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
				title="By Category"
				meta="{sortedCategories.length} categories"
				revealIndex={2}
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
				title="By Medical Status"
				meta="{sortedByMedical.length} statuses"
				revealIndex={3}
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
	.total-badge {
		flex: none;
	}
	.total-number {
		display: block;
		font-family: var(--font-serif);
		font-size: 2.75rem;
		font-weight: 700;
		line-height: 1;
		color: var(--color-primary);
		font-variant-numeric: tabular-nums;
	}
	.total-number-digits {
		display: none;
	}
	@media (scripting: enabled) {
		.total-number-fallback {
			display: none;
		}
		.total-number-digits {
			display: inline-block;
		}
	}
	.total-label {
		color: var(--color-text-muted);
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
