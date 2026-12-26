<!--
  /reports — Global Reports List Page.

  Cross-case investigation surface for the Advocacy team. Lists every
  report in the system chronologically (newest first), with filters
  for source type, date range, and free-text search.

  Role gate: page-level, like `/contacts` — only Volunteers / Advocates /
  staff see the table; everyone else gets a muted message + Login link.

  Filters are kept in component state (NOT URL state) — matches the
  existing pattern at `/contacts` and `/casework`. Bookmarkability of
  "report lists" isn't a stated need for an authenticated advocacy
  dashboard.

  The "Add Report" entry point opens a Modal containing the shared
  ReportForm component (same component used by the per-case page at
  /persons/{id}/report). Both entry points produce identical report
  payloads — single source of truth, zero drift risk.
-->
<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { getReports } from '$lib/api';
	import { user, isVolunteer } from '$lib/session';
	import Icon from '$lib/Icon.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import Modal from '$lib/Modal.svelte';
	import ReportForm from '$lib/ReportForm.svelte';
	import { showToast } from '$lib/toast';
	import type { PageData } from './$types';
	import type { Paginated, Report } from '$lib/types';

	const PAGE_SIZE = 10;
	const SEARCH_DEBOUNCE_MS = 300;

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);

	// Filter state — all local, never written to the URL.
	let searchText = $state('');
	let filterSource = $state<'' | Report['source_type']>('');
	let dateFrom = $state(''); // YYYY-MM-DD
	let dateTo = $state('');   // YYYY-MM-DD
	let currentPage = $state(1);

	// Data state — seeded from the +page.ts universal load. SSR has
	// populated this before first paint, so `loading` defaults to
	// false (no skeleton flash). If the SSR load returned an error
	// (e.g. anonymous user hitting the endpoint before the layout's
	// session is hydrated), `onMount` retries once via loadReports().
	let reports = $state<Report[]>(untrack(() => data.reports ?? []));
	let totalCount = $state(untrack(() => data.reportCount ?? 0));
	let loading = $state(false);
	let error: string | null = $state<string | null>(untrack(() => data.error ?? null));

	// Modal open/close — the form's state lives inside ReportForm.
	let formOpen = $state(false);
	function openAddForm() {
		formOpen = true;
	}
	function closeAddForm() {
		formOpen = false;
	}

	// Partial-failure banner: the report itself saves, but if any media
	// item failed to attach, surface which ones so the volunteer can
	// retry on the case page.
	let mediaFailures = $state<string[]>([]);
	function dismissMediaFailures() {
		mediaFailures = [];
	}

	// After a successful save, close the modal, reset to page 1, and
	// re-fetch so the new report shows up at the top (newest-first).
	// Also fires a success toast carrying the full server response so
	// the operator sees the new id, FK to the case, and created_at
	// timestamp — visual confirmation that the row landed.
	function onFormSuccess(detail: { report: Report; mediaFailures: string[] }) {
		formOpen = false;
		mediaFailures = detail.mediaFailures;
		currentPage = 1;
		showToast('Report saved.', {
			variant: 'success',
			details: detail.report as unknown as Record<string, unknown>,
		});
		void loadReports();
	}

	// Source type labels — mirror backend `Report.SourceType.choices`.
	// Kept here (not in api.ts) so the source-of-truth for display stays
	// next to the column that renders them.
	const sourceTypeLabels: Record<Report['source_type'], string> = {
		firsthand: 'Firsthand',
		secondhand: 'Secondhand',
		news: 'News',
		document: 'Document',
	};

	const hasActiveFilters = $derived(
		Boolean(searchText || filterSource || dateFrom || dateTo),
	);

	// Derived pagination.
	const totalPages = $derived(Math.max(1, Math.ceil(totalCount / PAGE_SIZE)));
	const pageStart = $derived(((currentPage - 1) * PAGE_SIZE) + 1);
	const pageEnd = $derived(Math.min(currentPage * PAGE_SIZE, totalCount));
	const canPrev = $derived(currentPage > 1);
	const canNext = $derived(currentPage < totalPages);

	// --- Data loading ----------------------------------------------------
	async function loadReports() {
		loading = true;
		error = null;
		try {
			const params: Record<string, string> = { page: String(currentPage) };
			if (searchText.trim()) params.search = searchText.trim();
			if (filterSource) params.source_type = filterSource;
			if (dateFrom) params.date_from = dateFrom;
			if (dateTo) params.date_to = dateTo;
			const data = (await getReports(params)) as Paginated<Report>;
			reports = data.results ?? [];
			totalCount = data.count ?? 0;
		} catch (e: unknown) {
			console.error(e);
			error = e instanceof Error ? e.message : 'Failed to load reports.';
			reports = [];
			totalCount = 0;
		} finally {
			loading = false;
		}
	}

	// Debounced search — applies the textbox value after 300ms of idle
	// typing, then resets to page 1. Falls back to "Enter key" so
	// keyboard users can submit immediately.
	let searchTimer: ReturnType<typeof setTimeout> | null = null;
	function onSearchInput() {
		if (searchTimer) clearTimeout(searchTimer);
		searchTimer = setTimeout(() => {
			currentPage = 1;
			void loadReports();
		}, SEARCH_DEBOUNCE_MS);
	}
	function onSearchSubmit(e: Event) {
		e.preventDefault();
		if (searchTimer) clearTimeout(searchTimer);
		currentPage = 1;
		void loadReports();
	}

	// Dropdown / date filter changes apply immediately and reset to page 1.
	function onSourceChange() {
		currentPage = 1;
		void loadReports();
	}
	function onDateFromChange() {
		currentPage = 1;
		void loadReports();
	}
	function onDateToChange() {
		currentPage = 1;
		void loadReports();
	}

	function clearFilters() {
		searchText = '';
		filterSource = '';
		dateFrom = '';
		dateTo = '';
		currentPage = 1;
		void loadReports();
	}

	async function goToPage(page: number) {
		if (page < 1 || page > totalPages || page === currentPage) return;
		currentPage = page;
		await loadReports();
	}

	// Row title: prefer the public `source_attribution` (e.g. "BBC
	// report", "family member") since it's the most specific text the
	// report carries. Fall back to the source_type label, then the
	// narrative's first line.
	function titleFor(r: Report): string {
		if (r.source_attribution && r.source_attribution.trim()) return r.source_attribution;
		return sourceTypeLabels[r.source_type] ?? r.source_type;
	}

	function formatDate(iso: string | null | undefined): string {
		if (!iso) return '—';
		// YYYY-MM-DD → render as-is (no timezone shift). Matches the
		// date inputs used by the filter row, so visual diffs read
		// consistently.
		return iso;
	}

	// Narrative snippet: first ~200 chars of the narrative, collapsed
	// on whitespace so we don't cut mid-word. Returns a structured
	// { snippet, hasMore } so the template can render a "Show more"
	// affordance when the full text would overflow.
	const SNIPPET_MAX = 200;
	function narrativeSnippet(r: Report): { text: string; hasMore: boolean } {
		const full = (r.narrative ?? '').trim().replace(/\s+/g, ' ');
		if (full.length <= SNIPPET_MAX) return { text: full, hasMore: false };
		// Find a word boundary at or before SNIPPET_MAX.
		const cut = full.lastIndexOf(' ', SNIPPET_MAX);
		const idx = cut > 80 ? cut : SNIPPET_MAX;
		return { text: full.slice(0, idx) + '…', hasMore: true };
	}

	// Media count: media_files is included on the list response via
	// ReportSerializer.media_files (prefetched on the queryset).
	function mediaCount(r: Report): number {
		return r.media_files?.length ?? 0;
	}
	// Source count: sources is included on the list response via
	// ReportSerializer.sources (prefetched on the queryset).
	function sourceCount(r: Report): number {
		return r.sources?.length ?? 0;
	}

	onMount(() => {
		// The SSR load has already populated `reports` / `totalCount`
		// (or set `error`). Only retry if the SSR fetch failed —
		// otherwise this would duplicate the on-paint request.
		if (data.error) void loadReports();
	});
</script>

<svelte:head>
	<title>Reports — Testimonies.world</title>
	<meta name="description" content="Every report across every case, newest first. Use the filters to narrow by source, date, or free-text search." />
	<meta property="og:description" content="Every report across every case, newest first. Use the filters to narrow by source, date, or free-text search." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Every report across every case, newest first. Use the filters to narrow by source, date, or free-text search." />
</svelte:head>

<div class="reports-page">
	{#if !isVolunteer(currentUser)}
		<LoginRequired
			message="You must be logged in as a volunteer to view the global reports feed."
			next="/reports"
		/>
	{:else}
		<header class="page-header">
			<div>
				<h1>Reports</h1>
				<p class="page-subtitle">
					Every report across every case, newest first. Use the filters to
					narrow by source, date, or free-text search.
				</p>
			</div>
			<button type="button" class="btn" onclick={openAddForm}>Add Report</button>
		</header>

		<!-- Partial-failure banner: shown when the report itself saved
		     but one or more media items failed. -->
		{#if mediaFailures.length > 0}
			<div class="form-error-banner" role="alert">
				<div class="form-error-message">
					<strong>Report saved, but {mediaFailures.length} media item(s) failed to attach:</strong>
				</div>
				<ul class="failures-list">
					{#each mediaFailures as msg (msg)}
						<li>{msg}</li>
					{/each}
				</ul>
				<div>
					<button type="button" class="link-btn" onclick={dismissMediaFailures}>
						Dismiss
					</button>
				</div>
			</div>
		{/if}

		<!-- Filter row: search + source dropdown + date range + clear -->
		<section class="filter-bar reports-filters" aria-label="Filters">
			<form class="field wide" onsubmit={onSearchSubmit}>
				<label for="reports-search" class="form-label">Search</label>
				<input
					id="reports-search"
					type="search"
					placeholder="Search narrative or attribution…"
					bind:value={searchText}
					oninput={onSearchInput}
				/>
			</form>
			<label class="field" for="reports-source">
				<span class="form-label">Source</span>
				<select
					id="reports-source"
					bind:value={filterSource}
					onchange={onSourceChange}
				>
					<option value="">All sources</option>
					<option value="firsthand">{sourceTypeLabels.firsthand}</option>
					<option value="secondhand">{sourceTypeLabels.secondhand}</option>
					<option value="news">{sourceTypeLabels.news}</option>
					<option value="document">{sourceTypeLabels.document}</option>
				</select>
			</label>
			<label class="field" for="reports-date-from">
				<span class="form-label">From</span>
				<input
					id="reports-date-from"
					type="date"
					bind:value={dateFrom}
					onchange={onDateFromChange}
				/>
			</label>
			<label class="field" for="reports-date-to">
				<span class="form-label">To</span>
				<input
					id="reports-date-to"
					type="date"
					bind:value={dateTo}
					onchange={onDateToChange}
				/>
			</label>
			{#if hasActiveFilters}
				<button
					type="button"
					class="link-btn"
					onclick={clearFilters}
				>Clear filters</button>
			{/if}
		</section>

		<section aria-label="Reports list">
			{#if loading}
				<div class="reports-skeleton" aria-busy="true" role="status" aria-label="Loading reports">
					{#each Array.from({ length: 8 }, (_, i) => i) as i (i)}
						<Skeleton variant="table-row" cols={6} />
					{/each}
				</div>
			{:else if error}
				<ErrorCard
					title="Could not load reports"
					message={error}
					kind="network"
					retry={loadReports}
				/>
			{:else if reports.length === 0}
				<div class="state-card">
					<header class="empty-header">
						<span class="empty-icon" aria-hidden="true">○</span>
						<h2>
							{#if hasActiveFilters}
								No reports match these filters
							{:else}
								No reports yet
							{/if}
						</h2>
					</header>
					<p class="empty-message">
						{#if hasActiveFilters}
							Try widening the date range or
							<button type="button" class="link-btn" onclick={clearFilters}>
								clear the filters
							</button>.
						{:else}
							Once volunteers start logging reports on cases, they'll
							appear here in chronological order.
						{/if}
					</p>
				</div>
			{:else}
				<ul class="ruled-list" aria-label="Reports">
					{#each reports as r (r.id)}
						{@const title = titleFor(r)}
						{@const snippet = narrativeSnippet(r)}
						{@const mc = mediaCount(r)}
						{@const sc = sourceCount(r)}
						<li>
							<a class="record report-link" href="{base}/persons/{r.person}">
								<div class="record-side">
									{#if r.date_start}
										<strong>
											<time datetime={r.date_start}>{formatDate(r.date_start)}</time>
											{#if r.date_end && r.date_end !== r.date_start}
												— <time datetime={r.date_end}>{formatDate(r.date_end)}</time>
											{/if}
										</strong>
									{:else}
										<strong>
											<time datetime={r.created_at}>{new Date(r.created_at).toLocaleDateString()}</time>
										</strong>
									{/if}
									<span class="muted">{sourceTypeLabels[r.source_type] ?? r.source_type}</span>
									{#if r.is_private}
										<span class="private-mark"><Icon name="lock" size={15} /> Private</span>
									{:else}
										<span class="muted">Public</span>
									{/if}
								</div>

								<div class="record-main">
									<h3 class="report-title">{title}</h3>
									{#if snippet.text}<p>{snippet.text}</p>{/if}
									{#if mc > 0 || sc > 0 || r.rough_location}
										<p class="report-facts">
											{#if mc > 0}<span>{mc} media{mc === 1 ? '' : 's'}</span>{/if}
											{#if sc > 0}<span>{sc} {sc === 1 ? 'source' : 'sources'}</span>{/if}
											{#if r.rough_location}<span>{r.rough_location}</span>{/if}
										</p>
									{/if}
								</div>
							</a>
						</li>
					{/each}
				</ul>

				{#if totalPages > 1}
					<nav class="pagination" aria-label="Pagination">
						<button
							type="button"
							class="btn btn-secondary"
							disabled={!canPrev}
							onclick={() => goToPage(currentPage - 1)}
						>‹ Prev</button>
						<span class="page-indicator">
							Page <strong>{currentPage}</strong> of {totalPages}
							<span class="muted">— {pageStart}–{pageEnd} of {totalCount}</span>
						</span>
						<button
							type="button"
							class="btn btn-secondary"
							disabled={!canNext}
							onclick={() => goToPage(currentPage + 1)}
						>Next ›</button>
					</nav>
				{:else}
					<div class="pagination">
						<span class="muted small">
							{totalCount} report{totalCount === 1 ? '' : 's'}
						</span>
					</div>
				{/if}
			{/if}
		</section>
	{/if}

	<!-- "Add Report" modal — wraps the shared ReportForm so /reports
	     and /persons/{id}/report use the EXACT same form. The form's
	     own state lives inside ReportForm; we only own the modal chrome. -->
	<Modal
		open={formOpen}
		title="Add a report"
		onClose={closeAddForm}
	>
		<div class="report-form-modal-wrapper">
			<ReportForm
				onSuccess={onFormSuccess}
				onCancel={closeAddForm}
			/>
		</div>
	</Modal>
</div>

<style>
	.reports-filters {
		margin-bottom: 1.75rem;
	}
	.reports-filters form {
		margin: 0;
	}
	@media (min-width: 900px) {
		.reports-filters {
			grid-template-columns: 2fr repeat(3, 1fr);
		}
	}
	.report-link {
		color: inherit;
		text-decoration: none;
	}
	.report-title {
		margin: 0;
		font-family: inherit;
		font-size: 1.125rem;
		color: var(--color-primary);
		text-decoration: underline;
		text-underline-offset: 0.18em;
	}
	.report-link:hover .report-title {
		color: var(--color-primary-deep);
	}
	.report-facts {
		display: flex;
		flex-wrap: wrap;
		gap: 0 1rem;
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.failures-list {
		flex: 1 0 100%;
		padding-left: 1.2rem;
		list-style: disc;
	}
</style>
