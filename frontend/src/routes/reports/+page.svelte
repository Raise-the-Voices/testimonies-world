<!-- Every report of every case, newest first. -->
<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import { deleteReport } from '$lib/api';
	import DateText from '$lib/DateText.svelte';
	import { debounce } from '$lib/debounce';
	import DeleteDialog from '$lib/DeleteDialog.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import Icon from '$lib/Icon.svelte';
	import { sourceTypeLabels } from '$lib/labels';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import Modal from '$lib/Modal.svelte';
	import { canChange } from '$lib/ownership';
	import { needNames, personNames } from '$lib/personNames.svelte';
	import ReportForm from '$lib/ReportForm.svelte';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import { showToast } from '$lib/toast';
	import type { Report } from '$lib/types';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	import { setFilters } from '$lib/urlFilters';
	import type { PageData } from './$types';

	/** The API's page size; it cannot be chosen. */
	const PAGE_SIZE = 10;
	const SNIPPET = 200;

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let allowed = $derived(isVolunteer(currentUser));

	const filter = (name: string) => page.url.searchParams.get(name) ?? '';
	let filtered = $derived(['search', 'source_type', 'date_from', 'date_to'].some(filter));
	let pageNumber = $derived(Number(filter('page')) || 1);
	let pageCount = $derived(Math.max(1, Math.ceil(data.count / PAGE_SIZE)));
	const clearFilters = () => setFilters({ search: '', source_type: '', date_from: '', date_to: '' });

	let search = $state(untrack(() => filter('search')));
	let applied = untrack(() => search);
	const applySearch = debounce(() => {
		applied = search.trim();
		void setFilters({ search: applied });
	}, 300);
	onDestroy(applySearch.cancel);
	// Back, Forward and "Clear filters" change the box; an answer to older typing does not.
	$effect(() => {
		const inAddress = filter('search');
		if (inAddress === applied) return;
		applySearch.cancel();
		applied = search = inAddress;
	});

	$effect(() => {
		if (allowed) needNames(data.reports.map((report) => report.person));
	});
	const caseName = (id: number) => personNames.get(id)?.name ?? `Case ${id}`;

	let adding = $state(false);
	let dirty = $state(false);
	warnBeforeLeaving(() => adding && dirty);

	async function added() {
		adding = false;
		dirty = false;
		showToast('The report is saved.', { variant: 'success' });
		if (pageNumber > 1 || filtered) await clearFilters();
		await invalidateAll();
	}

	function snippet(report: Report): string {
		const text = report.narrative.trim().replace(/\s+/g, ' ');
		if (text.length <= SNIPPET) return text;
		const space = text.lastIndexOf(' ', SNIPPET);
		return `${text.slice(0, space > 80 ? space : SNIPPET)}…`;
	}

	let deleting = $state<Report | null>(null);
	let target = $derived.by(() => {
		const report = deleting;
		if (!report) return null;
		return {
			text: `The report on ${caseName(report.person)} will be removed, with its sources and media. This cannot be undone.`,
			remove: async () => {
				await deleteReport(report.id);
				await invalidateAll();
			},
		};
	});
</script>

<svelte:head>
	<title>Reports — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !allowed}
	<LoginRequired message="You must be logged in as a volunteer to see all reports." next="/reports" />
{:else}
	<header class="page-header">
		<div>
			<h1>Reports</h1>
			<p class="page-subtitle">Every report of every case, newest first.</p>
		</div>
		<button type="button" class="btn" onclick={() => (adding = true)}>Add a report</button>
	</header>

	<div class="filter-bar reports-filters">
		<div class="field wide">
			<label for="reports-search">Search</label>
			<input
				id="reports-search"
				type="search"
				dir="auto"
				placeholder="Words in the report or its source"
				bind:value={search}
				oninput={applySearch}
			/>
		</div>
		<div class="field">
			<label for="reports-source">Source</label>
			<select
				id="reports-source"
				value={filter('source_type')}
				onchange={(e) => setFilters({ source_type: e.currentTarget.value })}
			>
				<option value="">All sources</option>
				{#each Object.entries(sourceTypeLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
			</select>
		</div>
		<div class="field">
			<label for="reports-date-from">From</label>
			<input
				id="reports-date-from"
				type="date"
				value={filter('date_from')}
				onchange={(e) => setFilters({ date_from: e.currentTarget.value })}
			/>
		</div>
		<div class="field">
			<label for="reports-date-to">To</label>
			<input
				id="reports-date-to"
				type="date"
				value={filter('date_to')}
				onchange={(e) => setFilters({ date_to: e.currentTarget.value })}
			/>
		</div>
		{#if filtered}<button type="button" class="link-btn" onclick={clearFilters}>Clear filters</button>{/if}
	</div>

	{#if data.error}
		<ErrorCard title="The reports could not be loaded" message={data.error} retry={invalidateAll} headingLevel={2} />
	{:else if data.reports.length === 0}
		<div class="state-card state-empty">
			<h2 class="state-title">{filtered ? 'No reports match these filters' : 'No reports yet'}</h2>
			{#if filtered}
				<p class="state-body">The dates look at when the event happened; reports without a date are left out.</p>
			{/if}
		</div>
	{:else}
		<ul class="ruled-list" aria-label="Reports">
			{#each data.reports as r (r.id)}
				{@const media = r.media_files?.length ?? 0}
				{@const sources = r.sources?.length ?? 0}
				<li class="record">
					<div class="record-side">
						<strong>
							{#if r.date_start}
								<DateText value={r.date_start} />
								{#if r.date_end && r.date_end !== r.date_start}– <DateText value={r.date_end} />{/if}
							{:else}
								No event date
							{/if}
						</strong>
						<span class="muted">{sourceTypeLabels[r.source_type] ?? r.source_type}</span>
						{#if r.is_private}
							<span class="private-mark"><Icon name="lock" size={15} /> Private</span>
						{:else}
							<span class="muted">Public</span>
						{/if}
					</div>
					<div class="record-main">
						{#if canChange(currentUser, r.created_by)}
							<div class="record-actions">
								<a class="row-action" href="{base}/persons/{r.person}/report?id={r.id}">Edit</a>
								<button type="button" class="row-action row-action-danger" onclick={() => (deleting = r)}>Delete</button>
							</div>
						{/if}
						<h2 class="report-title">
							<a href="{base}/persons/{r.person}"><bdi>{caseName(r.person)}</bdi></a>
						</h2>
						<p class="snippet" dir="auto">{snippet(r)}</p>
						<p class="report-facts">
							{#if r.source_attribution}<span>Source: <bdi>{r.source_attribution}</bdi></span>{/if}
							{#if r.rough_location}<span><bdi>{r.rough_location}</bdi></span>{/if}
							{#if media > 0}<span>{media} media {media === 1 ? 'item' : 'items'}</span>{/if}
							{#if sources > 0}<span>{sources} more {sources === 1 ? 'source' : 'sources'}</span>{/if}
							<span>Added <DateText value={r.created_at} /></span>
						</p>
					</div>
				</li>
			{/each}
		</ul>

		<nav class="pagination" aria-label="Pages">
			{#if pageCount > 1}
				<button
					type="button"
					class="btn btn-secondary"
					disabled={pageNumber <= 1}
					onclick={() => setFilters({ page: pageNumber > 2 ? String(pageNumber - 1) : '' })}>Previous</button
				>
			{/if}
			<span role="status">
				{data.count} {data.count === 1 ? 'report' : 'reports'}{#if pageCount > 1}, page {pageNumber} of {pageCount}{/if}
			</span>
			{#if pageCount > 1}
				<button
					type="button"
					class="btn btn-secondary"
					disabled={pageNumber >= pageCount}
					onclick={() => setFilters({ page: String(pageNumber + 1) })}>Next</button
				>
			{/if}
		</nav>
	{/if}

	<Modal
		open={adding}
		title="Add a report"
		canClose={() => !dirty || confirm('Close and lose what you wrote?')}
		onClose={() => {
			adding = false;
			dirty = false;
		}}
	>
		<div class="modal-body">
			<ReportForm
				canMarkSensitive={isAdvocate(currentUser)}
				bind:dirty
				onSuccess={added}
				onCancel={() => {
					if (dirty && !confirm('Close and lose what you wrote?')) return;
					adding = false;
					dirty = false;
				}}
			/>
		</div>
	</Modal>

	<DeleteDialog what="report" {target} onClose={() => (deleting = null)} />
{/if}

<style>
	.reports-filters {
		margin-bottom: 1.75rem;
	}
	@media (min-width: 900px) {
		.reports-filters {
			grid-template-columns: 2fr repeat(3, 1fr);
		}
	}
	.report-title {
		margin: 0;
		font-family: inherit;
		font-size: 1.125rem;
	}
	.report-facts {
		display: flex;
		flex-wrap: wrap;
		gap: 0 1rem;
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.snippet {
		overflow-wrap: anywhere;
	}
</style>
