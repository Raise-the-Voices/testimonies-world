<!-- Open cases that have had no report for a while. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { medicalStatusLabels } from '$lib/labels';
	import { reveal } from '$lib/motion';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import type { Person } from '$lib/types';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	function lastReport({ days_since_last_report: days, report_count }: Person): { text: string; tone: string } {
		if (days == null) return { text: report_count ? 'Date unknown' : 'Never', tone: 'never' };
		const text = days === 0 ? 'Today' : `${days} ${days === 1 ? 'day' : 'days'} ago`;
		return { text, tone: days >= 90 ? 'urgent' : days >= 30 ? 'stale' : 'fresh' };
	}
</script>

<svelte:head>
	<title>Watchdog — Testimonies.world</title>
	<meta name="description" content="Open cases that have gone longest without a new report." />
</svelte:head>

<header class="page-header">
	<div>
		<h1>Watchdog</h1>
		<p class="page-subtitle">
			Open cases without a recent dated report. Cases never reported on come first, then the longest wait.
		</p>
	</div>
</header>

{#if data.error}
	<ErrorCard title="The watchdog could not be loaded" message={data.error} retry={invalidateAll} headingLevel={2} />
{:else if data.persons.length === 0}
	<div class="state-card state-empty">
		<h2 class="state-title">No case is waiting</h2>
		<p class="state-body">Every open case had a report in the last 30 days. <a href="{base}/persons">See all cases</a></p>
	</div>
{:else}
	<div class="summary">
		<p><strong>{data.persons.length}</strong> {data.persons.length === 1 ? 'case is' : 'cases are'} waiting</p>
		<p class="card-legend">
			<span class="legend-item"><span class="legend-dot legend-dot-stale" aria-hidden="true"></span> 30 to 89 days</span>
			<span class="legend-item"
				><span class="legend-dot legend-dot-urgent" aria-hidden="true"></span> 90 days or more, never or unknown</span
			>
		</p>
	</div>
	<div class="data-table-wrap" use:reveal>
		<table class="data-table">
			<thead>
				<tr>
					<th scope="col">Name</th>
					<th scope="col">Country</th>
					<th scope="col">Status</th>
					<th scope="col">Health</th>
					<th scope="col">Last report</th>
					<th scope="col">Reports</th>
				</tr>
			</thead>
			<tbody>
				{#each data.persons as person (person.id)}
					{@const last = lastReport(person)}
					<tr>
						<td data-label="Name">
							<a class="person-link" href="{base}/persons/{person.id}"><bdi>{person.name}</bdi></a>
						</td>
						<td data-label="Country">{person.country || '—'}</td>
						<td data-label="Status" class="cell-key"><StatusBadge status={person.current_status} /></td>
						<td data-label="Health" class="cell-labelled">{medicalStatusLabels[person.medical_status] ?? '—'}</td>
						<td data-label="Last report" class="cell-recency cell-{last.tone}">
							<span class="recency-dot" aria-hidden="true"></span>
							<span class="recency-text">{last.text}</span>
						</td>
						<td data-label="Reports" class="cell-labelled">{person.report_count ?? 0}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/if}

<style>
	.summary {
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
	.cell-never .recency-dot,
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
	.cell-never .recency-text,
	.cell-urgent .recency-text {
		color: var(--status-detained);
		font-weight: 700;
	}
</style>
