<!-- The audit log, for staff. The filters live in the address. -->
<script lang="ts" module>
	/** Default page size — matches AuditLogPagination.page_size in the
	 *  backend. The dropdown options below are the values the user
	 *  can pick; bump both together if the backend default ever moves. */
	export const PAGE_SIZE = 25;
	/** Page-size choices offered in the dropdown. Capped at 200 to keep
	 *  the table scannable; the backend caps at 500 so any value here
	 *  is honored. */
	const PAGE_SIZE_OPTIONS = [10, 25, 50, 100, 200] as const;
</script>

<script lang="ts">
	import { untrack } from 'svelte';
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import { base } from '$app/paths';
	import { user as userStore, isAdmin } from '$lib/session';
	import type { PageData } from './$types';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { relativeTime } from '$lib/relativeTime';
	import DashboardCard from '$lib/DashboardCard.svelte';
	import ActivityItem from '$lib/ActivityItem.svelte';
	import AuditLogsFilters from '$lib/AuditLogsFilters.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';

	let { data }: { data: PageData } = $props();

	const currentUser = $derived(data.user ?? $userStore);

	// The inputs show the reader's own time, as the list does; the server gets UTC.
	function toLocalInput(iso: string): string {
		const d = new Date(iso);
		if (!iso || Number.isNaN(d.getTime())) return '';
		return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
	}
	const toUtc = (local: string) => new Date(local).toISOString();

	function parsePageSize(raw: string | undefined): number {
		const n = raw ? Number(raw) : NaN;
		if (Number.isFinite(n) && (PAGE_SIZE_OPTIONS as readonly number[]).includes(n)) return n;
		return PAGE_SIZE;
	}

	let username = $state(untrack(() => data.requestParams.user__username ?? ''));
	let action = $state(untrack(() => data.requestParams.action ?? ''));
	let targetType = $state(untrack(() => data.requestParams.target_type ?? ''));
	let search = $state(untrack(() => data.requestParams.search ?? ''));
	let timestampAfter = $state(untrack(() => toLocalInput(data.requestParams.timestamp_after ?? '')));
	let timestampBefore = $state(untrack(() => toLocalInput(data.requestParams.timestamp_before ?? '')));
	// pageSize mirrors ?page_size= in the URL so deep-links survive a
	// reload. Falls back to PAGE_SIZE when the param is absent or invalid.
	let pageSize = $state(untrack(() => parsePageSize(data.requestParams.page_size)));
	let jumpTo = $state<number>(untrack(() => currentPageFromUrl()));

	function currentPageFromUrl(): number {
		const p = page.url.searchParams.get('page');
		const n = p ? Number(p) : 1;
		return Number.isFinite(n) && n >= 1 ? n : 1;
	}

	function buildParams(nextPage = 1): URLSearchParams {
		const params = new URLSearchParams();
		if (username.trim()) params.set('user__username', username.trim());
		if (action) params.set('action', action);
		if (targetType) params.set('target_type', targetType);
		if (search.trim()) params.set('search', search.trim());
		if (timestampAfter) params.set('timestamp_after', toUtc(timestampAfter));
		if (timestampBefore) params.set('timestamp_before', toUtc(timestampBefore));
		// Omit page_size when it's the default — keeps the URL clean
		// and matches the case where the backend itself omits it.
		if (pageSize !== PAGE_SIZE) params.set('page_size', String(pageSize));
		if (nextPage > 1) {
			params.set('page', String(nextPage));
		}
		return params;
	}

	function applyFilters() {
		const params = buildParams();
		// Leaving a field unchanged also lands here: stay on the current page.
		const shown = new URLSearchParams(page.url.searchParams);
		shown.delete('page');
		if (params.toString() === shown.toString()) return;
		const qs = params.toString();
		goto(qs ? `?${qs}` : page.url.pathname, { replaceState: true, noScroll: true });
	}

	function goToPage(pageNum: number) {
		const params = buildParams(pageNum);
		const qs = params.toString();
		goto(qs ? `?${qs}` : page.url.pathname, { replaceState: true, noScroll: true });
	}

	/** Changing page size resets to page 1 — keeping the old page
	 *  number is meaningless once the slice size shifts. */
	function changePageSize() {
		const params = buildParams(1);
		const qs = params.toString();
		goto(qs ? `?${qs}` : page.url.pathname, { replaceState: true, noScroll: true });
	}

	/** Clamp the jump-to input to [1, totalPages] and navigate. No-op
	 *  when the target equals the current page. */
	function jumpToPage() {
		const total = pagesTotal();
		const target = Math.max(1, Math.min(total, Math.floor(jumpTo) || 1));
		if (target !== currentPageFromUrl()) goToPage(target);
	}

	function clearFilters() {
		username = '';
		action = '';
		targetType = '';
		search = '';
		timestampAfter = '';
		timestampBefore = '';
		goto(page.url.pathname, { replaceState: true, noScroll: true });
	}

	/** Only `person` has a known URL pattern today. Other target_types
	 *  (report, media, contact, casework, ...) don't have a dedicated
	 *  detail page yet, so the cell stays a static span instead of a
	 *  dead link. */
	function targetHref(targetType: string, targetId: number): string | null {
		if (targetType === 'person' && targetId > 0) return `${base}/persons/${targetId}`;
		return null;
	}

	/** Build the secondary line that ActivityItem renders under the
	 *  primary meta. Combines details + IP, with a `—` fallback for
	 *  empty fields so the line collapses cleanly when both are blank. */
	function buildSecondary(details: string, ip: string | null | undefined): string {
		const d = details?.trim() ?? '';
		const i = ip?.trim() ?? '';
		if (d && i) return `${d}  ·  IP ${i}`;
		if (d) return d;
		if (i) return `IP ${i}`;
		return '';
	}

	// Derived: total page count used by the pagination strip and the
	// "Go to page" input.
	function pagesTotal(): number {
		const count = data.logs?.count ?? 0;
		return Math.max(1, Math.ceil(count / pageSize));
	}

	/** Scroll the audit-log results card into view. Used after page
	 *  changes so the reader lands at the top of the new slice instead
	 *  of staying parked at the bottom of the previous one. Instant
	 *  (not smooth) because there's no positional context to preserve
	 *  — a smooth 400ms scroll feels laggy on every page click. */
	function scrollToResults() {
		if (typeof document === 'undefined') return;
		document.getElementById('audit-results-top')?.scrollIntoView({
			behavior: 'auto',
			block: 'start',
		});
	}

	/** After every SvelteKit navigation, scroll to the top of the
	 *  results card — but only when the ?page= param actually changed.
	 *  Filter changes keep the same page number, so scrolling there
	 *  would be a jarring surprise (the user is still reading the
	 *  same slice, just narrowed). */
	afterNavigate(({ to, from }) => {
		if (!to) return;
		const toPage = to.url.searchParams.get('page');
		const fromPage = from?.url.searchParams.get('page') ?? null;
		if (toPage !== fromPage) scrollToResults();
	});
</script>

<svelte:head>
	<title>Audit log — Testimonies.world</title>
</svelte:head>

{#if !isAdmin(currentUser)}
	<LoginRequired message="The audit log is open to administrators." next="/dashboard/audit-logs" />
{:else}
<div class="audit-page">
	<header class="page-header">
		<div>
			<h1>Audit log</h1>
			<p class="page-subtitle">Who opened, changed, downloaded or deleted private records, and when.</p>
		</div>
	</header>

	{#if data.error}
		<ErrorCard
			title="Couldn't load the audit log"
			message={data.error}
			kind="network"
		/>
	{:else if data.logs && Array.isArray(data.logs.results)}
		<DashboardCard
			title="Filters"
			subtitle="The address of this page keeps your filters, so you can share it."
		>
			<AuditLogsFilters
				bind:username
				bind:action
				bind:targetType
				bind:search
				bind:timestampAfter
				bind:timestampBefore
				oncommit={applyFilters}
				onclear={clearFilters}
			/>
		</DashboardCard>

		<DashboardCard
			title="Results"
			subtitle="{data.logs.count ?? 0} {(data.logs.count ?? 0) === 1 ? 'entry' : 'entries'}"
		>
			<!-- `audit-results-top` is the scroll anchor used after page
			     changes. The afterNavigate hook in <script> lands here so
			     the reader starts at the top of the new slice instead of
			     staying parked at the bottom of the previous one. -->
			<div id="audit-results-top"></div>
			{#if data.logs.results.length === 0}
				<p class="empty">No entries match your filters.</p>
			{:else}
				<!-- activity-feed + ActivityItem — same shape as the
				     dashboard's Recent activity widget, so this page
				     reads as part of the same product. -->
				<ul class="activity-feed" aria-label="Audit log entries">
					{#each data.logs.results as row (row.id)}
						<ActivityItem
							user={row.user_name || (row.user === null ? 'Visitor or deleted account' : `User ${row.user}`)}
							action={row.action}
							targetType={row.target_type}
							targetId={row.target_id}
							targetLabel={row.target_label}
							targetHref={targetHref(row.target_type, row.target_id)}
							when={relativeTime(row.timestamp)}
							secondary={buildSecondary(row.details, row.ip_address)}
						/>
					{/each}
				</ul>

				<!-- Pagination mirrors /persons and /reports: Prev +
				     page indicator + Next, plus Page size and Go-to-page
				     inputs. The earlier numbered-strip + First/Last +
				     ellipsis layout was overkill for a paginated audit
				     log and crowded the row. The Go-to-page input lets
				     readers jump anywhere they need without a long
				     button strip. -->
				{#if data.logs.next || data.logs.previous || data.logs.count > pageSize}
					{@const totalPages = pagesTotal()}
					{@const currentPage = currentPageFromUrl()}
					{@const showingFrom = (currentPage - 1) * pageSize + 1}
					{@const showingTo = Math.min(currentPage * pageSize, data.logs.count)}
					<nav class="pagination" aria-label="Pagination">
						<button
							type="button"
							class="btn btn-secondary"
							onclick={() => goToPage(currentPage - 1)}
							disabled={!data.logs.previous}
							aria-label="Previous page"
						>
							‹ Prev
						</button>
						<div class="page-indicator">
							Page <strong>{currentPage}</strong> of <strong>{totalPages}</strong>
							<span class="muted">— showing {showingFrom}–{showingTo} of {data.logs.count}</span>
						</div>
						<button
							type="button"
							class="btn btn-secondary"
							onclick={() => goToPage(currentPage + 1)}
							disabled={!data.logs.next}
							aria-label="Next page"
						>
							Next ›
						</button>

						<div class="pagination-extras">
							<label class="pagination-extras-field">
								<span class="pagination-extras-label">Page size</span>
								<select
									class="select"
									bind:value={pageSize}
									onchange={changePageSize}
									aria-label="Results per page"
								>
									{#each PAGE_SIZE_OPTIONS as opt (opt)}
										<option value={opt}>{opt}</option>
									{/each}
								</select>
							</label>
							<label class="pagination-extras-field">
								<span class="pagination-extras-label">Go to page</span>
								<input
									type="number"
									class="input"
									min="1"
									max={totalPages}
									bind:value={jumpTo}
									onkeydown={(e) => e.key === 'Enter' && jumpToPage()}
									aria-label={`Go to page (1–${totalPages})`}
								/>
							</label>
						</div>
					</nav>
				{/if}
			{/if}
		</DashboardCard>
	{/if}
</div>
{/if}

<style>
	.audit-page {
		display: flex;
		flex-direction: column;
		gap: 2rem;
	}
	.audit-page > .page-header {
		margin: 0;
	}
	.empty {
		margin: 0;
		color: var(--color-text-muted);
	}
	.pagination-extras {
		flex: 1 0 100%;
		display: flex;
		flex-wrap: wrap;
		gap: 1rem;
	}
	.pagination-extras-field {
		width: 8.5rem;
		margin: 0;
	}
	.pagination-extras-label {
		display: block;
		margin-bottom: 0.35rem;
	}
</style>
