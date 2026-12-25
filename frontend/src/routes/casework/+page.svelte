<!--
  /casework - the advocacy action log for advocates.

  Anti-flicker design
  -------------------
  - Auth derives from `data.user` (SSR-hydrated) instead of the
    global `$user` store. Without this, the SSR HTML would render
    the "must be logged in" prompt and the client hydration would
    snap to the records list.
  - The page-level `!$ready` skeleton gate is gone — it was causing
    a one-frame skeleton flash on hard refresh. Each section now
    owns its own skeleton with a fixed `min-height`.
  - `transition:fade` from `$lib/motion` on every skeleton →
    content swap so the handoff is a soft crossfade, not a hard cut.
    Reduced motion turns them off entirely.

  Section layout:
    +-------------------------------------------------+
    | Header (title + new-record CTA)                 |
    +-------------------------------------------------+
    | Banner / delete modal (transient, no skeleton)  |
    +-------------------------------------------------+
    | Filters section                                 |
    +-------------------------------------------------+
    | Records section (records, empty, error, skel)   |
    +-------------------------------------------------+
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { onMount, untrack } from 'svelte';
	import { page } from '$app/stores';
	import { replaceState } from '$app/navigation';
	import { fade } from '$lib/motion';
	import { isAdvocate, user } from '$lib/session';
	import { allPages } from '$lib/allPages';
	import { getCasework, deleteCasework } from '$lib/api';
	import Banner from '$lib/Banner.svelte';
	import ConfirmModal from '$lib/ConfirmModal.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { sanitizeText } from '$lib/sanitize';
	import type { PageData } from './$types';
	import type { CaseworkRecord } from '$lib/types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth. See +layout.svelte for the full rationale.
	// Reading from `data.user ?? $user` keeps SSR HTML identical to
	// post-hydration HTML — the layout-level `currentUser` is the
	// same expression, so the nav chrome and this gate agree.
	const currentUser = $derived(data.user ?? $user);

	// Records are seeded from the +page.ts SSR load. SSR uses the
	// wrapped `fetch`, so on hard refresh the records are already
	// in the SSR HTML — no skeleton, no flicker.
	//
	// `loading` only flips to true during CLIENT-side loads (filter
	// change, retry after SSR error). It's distinct from SSR-load
	// errors, which surface via `loadError` and the ErrorCard path.
	let records = $state<CaseworkRecord[]>(untrack(() => data.records ?? []));
	let loading = $state(false);
	let loadError = $state<string>(untrack(() => data.error ?? ''));
	let filterStatus = $state('');
	let filterAction = $state('');

	// Top-of-page delete toast state.
	// Stages: 'confirming' (Cancel + Confirm), 'deleting' (request in flight,
	// button shows spinner), 'success' (auto-dismiss after 2s), 'error' (sticky
	// until user closes). Carries enough of the record to render the toast text.
	type DeleteStage = 'confirming' | 'deleting' | 'success' | 'error';
	interface DeleteToast {
		id: number;
		actionType: string;
		date: string;
		stage: DeleteStage;
		errorMessage?: string;
	}
	let deleteToast = $state<DeleteToast | null>(null);
	let toastTimer: ReturnType<typeof setTimeout> | null = null;

	// Banner state — sourced from URL on mount, can be set directly too.
	// Auto-dismiss is handled by <Banner>.
	let bannerMsg = $state('');
	let bannerKind = $state<'success' | 'error'>('success');

	const actionLabels: Record<string, string> = {
		outreach: 'Outreach',
		legal_filing: 'Legal Filing',
		media: 'Media',
		advocacy: 'Advocacy',
		investigation: 'Investigation',
		other: 'Other',
	};

	const statusLabels: Record<string, string> = {
		open: 'Open',
		in_progress: 'In Progress',
		done: 'Done',
	};

	const statusKind: Record<string, 'detained' | 'unknown' | 'released'> = {
		open: 'detained',
		in_progress: 'unknown',
		done: 'released',
	};

	async function consumeUrlBanner() {
		const url = $page.url;
		const saved = url.searchParams.get('saved');
		const deleted = url.searchParams.get('deleted');
		const err = url.searchParams.get('error');
		if (saved === '1') {
			bannerKind = 'success';
			bannerMsg = 'Record saved.';
		} else if (deleted === '1') {
			bannerKind = 'success';
			bannerMsg = 'Record deleted.';
		} else if (err) {
			bannerKind = 'error';
			bannerMsg = err;
		}
		if (saved || deleted || err) {
			const clean = new URL(url);
			clean.searchParams.delete('saved');
			clean.searchParams.delete('deleted');
			clean.searchParams.delete('error');
			// $app/navigation's replaceState preserves SvelteKit's internal
			// history.state by API contract; direct history.replaceState
			// could silently drop it if a future refactor strips the arg.
			await replaceState(clean.pathname + clean.search, {});
		}
	}

	onMount(() => {
		void consumeUrlBanner();
		// Recovery: if SSR returned an error (anonymous SSR returned 401
		// before the layout's session is hydrated), retry once now that
		// the session cookie is in scope on the client.
		if (data.error) void loadRecords();
	});

	async function loadRecords() {
		loading = true;
		loadError = '';
		try {
			const params: Record<string, string> = {};
			if (filterStatus) params.status = filterStatus;
			if (filterAction) params.action_type = filterAction;
			records = await allPages((page) => getCasework({ ...params, page: String(page) }));
		} catch (e: unknown) {
			loadError =
				e instanceof Error
					? e.message
					: "Couldn't load casework records. Check your connection and try again.";
			records = [];
		} finally {
			loading = false;
		}
	}

	function formatDate(d: string): string {
		try {
			return new Date(d).toLocaleDateString(undefined, {
				year: 'numeric',
				month: 'short',
				day: 'numeric',
			});
		} catch {
			return d;
		}
	}

	function clearToastTimer() {
		if (toastTimer) {
			clearTimeout(toastTimer);
			toastTimer = null;
		}
	}

	function startDelete(id: number, actionType: string, date: string) {
		clearToastTimer();
		deleteToast = { id, actionType, date, stage: 'confirming' };
		bannerMsg = '';
	}

	function cancelDelete() {
		clearToastTimer();
		deleteToast = null;
	}

	async function performDelete() {
		if (!deleteToast) return;
		const target = deleteToast;
		// If we're already mid-delete or done, don't restart. The only
		// valid restart is from `error` (Retry button).
		if (target.stage !== 'confirming' && target.stage !== 'error') return;
		deleteToast = { ...target, stage: 'deleting' };
		try {
			await deleteCasework(target.id);
			records = records.filter((r) => r.id !== target.id);
			deleteToast = { ...target, stage: 'success' };
			// Auto-dismiss the success toast after 2s.
			clearToastTimer();
			toastTimer = setTimeout(() => {
				if (deleteToast?.id === target.id) deleteToast = null;
			}, 2000);
		} catch (e: unknown) {
			deleteToast = {
				...target,
				stage: 'error',
				errorMessage:
					e instanceof Error ? e.message : "Couldn't delete that record. Please try again.",
			};
		}
	}

	function clearFilters() {
		filterStatus = '';
		filterAction = '';
		loadRecords();
	}

	const hasActiveFilters = $derived(!!filterStatus || !!filterAction);

	// Per-section loading state for the records section.
	// `records.length === 0 && !loading && !loadError` means SSR
	// returned an empty result set (legitimately empty, not loading).
	// We only want the skeleton when data is genuinely loading.
	const recordsLoading = $derived(
		loading || (records.length === 0 && !!loadError === false && !data.records?.length && !data.error),
	);
</script>

<svelte:head>
	<title>Casework — Testimonies.world</title>
	<meta name="description" content="Track advocacy actions and follow-ups across cases — calls, filings, meetings. Log every action so the next advocate can pick up where you left off." />
	<meta property="og:description" content="Track advocacy actions and follow-ups across cases — calls, filings, meetings. Log every action so the next advocate can pick up where you left off." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Track advocacy actions and follow-ups across cases — calls, filings, meetings. Log every action so the next advocate can pick up where you left off." />
</svelte:head>

<div class="casework-page">
	{#if !isAdvocate(currentUser)}
		<p class="muted">
			You must be logged in as an advocate to view casework.
			<a href="{base}/accounts/google/login/?next={base}/casework">Login</a>
		</p>
	{:else}
		<header class="page-header">
			<h1 class="page-title">
				Casework
				{#if !loading && records.length > 0 && !loadError}
					<span class="page-title-count" aria-label="{records.length} records">· {records.length}</span>
				{/if}
			</h1>
			<a href="{base}/casework/new" class="btn btn-primary header-cta">+ New record</a>
		</header>

		{#if bannerMsg}
			<Banner
				kind={bannerKind}
				message={bannerMsg}
				onDismiss={() => (bannerMsg = '')}
			/>
		{/if}

		{#if deleteToast}
			<ConfirmModal
				open
				stage={deleteToast.stage === 'deleting' ? 'pending' : deleteToast.stage}
				title={deleteToast.stage === 'deleting'
					? 'Deleting record…'
					: deleteToast.stage === 'success'
						? 'Record deleted'
						: deleteToast.stage === 'error'
							? "Couldn't delete this record"
							: 'Delete this record?'}
				body={deleteToast.stage === 'deleting'
					? 'Please wait while the record is removed.'
					: deleteToast.stage === 'success'
						? 'The record has been removed from your list.'
						: deleteToast.stage === 'error'
							? (deleteToast.errorMessage ?? 'Something went wrong.')
							: `This ${actionLabels[deleteToast.actionType] || deleteToast.actionType} from ${formatDate(deleteToast.date)} will be permanently removed. This action cannot be undone.`}
				confirmLabel="Delete"
				cancelLabel="Cancel"
				destructive
				errorMessage={deleteToast.errorMessage}
				onConfirm={performDelete}
				onCancel={cancelDelete}
			/>
		{/if}

		<!-- === SECTION: Filters ===
		     Filters are part of the persistent chrome — they stay
		     rendered across data-load transitions so the user never
		     loses their selection. min-height matches the filter row. -->
		<div class="casework-section filters-section">
			<div class="filters" in:fade>
				<div class="filter-group">
					<label for="filter-status">Status</label>
					<select id="filter-status" bind:value={filterStatus} onchange={loadRecords}>
						<option value="">All</option>
						<option value="open">Open</option>
						<option value="in_progress">In progress</option>
						<option value="done">Done</option>
					</select>
				</div>
				<div class="filter-group">
					<label for="filter-action">Action type</label>
					<select id="filter-action" bind:value={filterAction} onchange={loadRecords}>
						<option value="">All</option>
						{#each Object.entries(actionLabels) as [value, label]}
							<option {value}>{label}</option>
						{/each}
					</select>
				</div>
				{#if hasActiveFilters}
					<button type="button" class="filter-clear" onclick={clearFilters}>
						Clear filters
					</button>
				{/if}
			</div>
		</div>

		<!-- === SECTION: Records / Empty / Error / Skeleton ===
		     min-height accommodates 3 typical record cards so the
		     skeleton → content swap doesn't reflow. The list grows
		     naturally once real records load; the min-height is just
		     the floor. -->
		<div class="casework-section records-section">
			{#if loading}
				<div class="section-inner" transition:fade aria-busy="true" role="status" aria-label="Loading casework records">
					<div class="records-skel" aria-hidden="true">
						{#each Array(3) as _, i (i)}
							<div class="record-card-skel">
								<div class="record-skel-row">
									<Skeleton variant="badge" width="6rem" />
									<Skeleton variant="badge" width="5rem" />
									<Skeleton variant="text" width="6rem" />
								</div>
								<Skeleton variant="text" width="90%" />
								<Skeleton variant="text" width="60%" />
							</div>
						{/each}
					</div>
				</div>
			{:else if loadError}
				<div class="section-inner" transition:fade>
					<ErrorCard
						title="Couldn't load casework"
						message={loadError}
						kind="network"
						retry={loadRecords}
					/>
				</div>
			{:else if records.length === 0}
				<div class="section-inner" transition:fade>
					<div class="state-card state-empty">
						<div class="state-icon state-icon-empty" aria-hidden="true">✓</div>
						{#if hasActiveFilters}
							<h2 class="state-title">No records match these filters</h2>
							<p class="state-body">Try clearing the filters, or log a new advocacy action.</p>
							<div class="state-actions">
								<button type="button" class="btn btn-secondary" onclick={clearFilters}>Clear filters</button>
								<a href="{base}/casework/new" class="btn btn-primary">+ New Record</a>
							</div>
						{:else}
							<h2 class="state-title">No casework yet</h2>
							<p class="state-body">
								Nothing logged yet. When you take an advocacy action — a call, a filing,
								a meeting — log it here so the next advocate can pick up where you left off.
							</p>
							<div class="state-actions">
								<a href="{base}/casework/new" class="btn btn-primary">+ Log first record</a>
							</div>
						{/if}
					</div>
				</div>
			{:else}
				<div class="section-inner" transition:fade>
					<section class="records-list" aria-label="Casework records">
						{#each records as record (record.id)}
							<article class="record-card">
								<div class="record-main">
									<div class="record-head">
										<div class="record-badges">
											<span class="badge badge-action">
												{actionLabels[record.action_type] || record.action_type}
											</span>
											<span class="badge badge-status badge-{statusKind[record.status] || 'unknown'}">
												{statusLabels[record.status] || record.status}
											</span>
											<span class="record-date">— {formatDate(record.date)}</span>
										</div>
										<div class="record-actions">
											<a href="{base}/casework/new?id={record.id}" class="btn btn-secondary btn-sm">
												Edit
											</a>
											<button
												type="button"
												class="btn btn-danger-soft btn-sm"
												onclick={() => startDelete(record.id, record.action_type, record.date)}
												aria-label="Delete this record"
											>Delete</button>
										</div>
									</div>

									<p class="record-description">{sanitizeText(record.description)}</p>

									{#if record.next_steps}
										<p class="record-meta">
											<strong>Next steps:</strong> {sanitizeText(record.next_steps)}
										</p>
									{/if}

									{#if record.notes}
										<details class="record-notes">
											<summary>Internal notes</summary>
											<p>{sanitizeText(record.notes)}</p>
										</details>
									{/if}

									{#if record.performed_by_name}
										<footer class="record-footer">
											<span class="record-author"><span class="record-author-mark" aria-hidden="true">·</span> By {record.performed_by_name}</span>
											{#if record.seen_by && record.seen_by.length > 0}
												<span class="record-seen" aria-label="Seen by {record.seen_by.length} advocate{record.seen_by.length === 1 ? '' : 's'}">
													· Seen by {record.seen_by.slice(0, 3).map((s: { name: string }) => s.name).join(', ')}{record.seen_by.length > 3 ? ` +${record.seen_by.length - 3}` : ''}
												</span>
											{/if}
										</footer>
									{/if}
								</div>
							</article>
						{/each}
					</section>
				</div>
			{/if}
		</div>
	{/if}
</div>

<style>
	/* === Page outer wrapper ===
	   Standardized rhythm: full-width up to --max-w-page (1100px) with
	   --page-px horizontal gutter, --space-section between sections.
	   Replaces the legacy global .container (85% width, 1140px max)
	   so all authenticated pages share the same vertical / horizontal
	   grid lines. */
	.casework-page {
		width: 100%;
		max-width: var(--max-w-page);
		padding: 0 var(--page-px);
		margin: 0 auto;
		display: flex;
		flex-direction: column;
		gap: var(--space-section);
	}

	.page-header {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 1rem;
		margin-bottom: var(--space-section);
		flex-wrap: wrap;
	}
	.page-title {
		margin: 0;
		color: var(--color-primary);
		font-size: 1.85rem;
		font-weight: 700;
		letter-spacing: -0.01em;
		line-height: 1.2;
	}
	.page-title-count {
		color: var(--color-text-muted);
		font-weight: 500;
		font-size: 1.05rem;
		margin-left: 0.4rem;
		font-variant-numeric: tabular-nums;
	}
	.header-cta {
		flex: 0 0 auto;
		white-space: nowrap;
		align-self: center;
	}

	/* Each section gets a fixed min-height matching its real content
	   so the swap never reflows. */
	.casework-section {
		display: block;
	}
	.filters-section {
		min-height: 5.5rem;
	}
	.records-section {
		/* Floor for ~3 record cards; grows naturally with more records. */
		min-height: 18rem;
	}
	.section-inner {
		display: block;
		width: 100%;
	}

	.filters {
		display: flex;
		gap: 1rem;
		align-items: flex-end;
		flex-wrap: wrap;
		margin-bottom: var(--space-section);
		padding: var(--card-padding);
		background: var(--color-bg-white);
		border: 1px solid var(--color-border-subtle);
		border-radius: var(--radius-card-lg);
		box-shadow: var(--shadow-card);
	}
	.filter-group {
		display: flex;
		flex-direction: column;
		gap: 0.3rem;
		min-width: 180px;
		flex: 0 1 auto;
	}
	.filter-group label {
		font-size: 0.78rem;
		font-weight: 600;
		color: var(--color-primary);
		text-transform: uppercase;
		letter-spacing: 0.03em;
	}
	.filter-group select {
		appearance: none;
		-webkit-appearance: none;
		padding: 0.5rem 2rem 0.5rem 0.75rem;
		border: 1px solid var(--color-border-light);
		border-radius: var(--radius-input);
		background: var(--color-bg-white);
		color: var(--color-text);
		font-family: inherit;
		font-size: 0.92rem;
		background-image: url("data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%2325646a' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E");
		background-repeat: no-repeat;
		background-position: right 0.7rem center;
		background-size: 11px 11px;
		transition:
			border-color var(--motion-duration-fast) var(--motion-ease-overlay),
			box-shadow var(--motion-duration-fast) var(--motion-ease-overlay);
	}
	.filter-group select:focus {
		outline: none;
		border-color: var(--color-primary);
		box-shadow: 0 0 0 3px var(--color-primary-tint);
	}
	.filter-clear {
		background: transparent;
		border: 0;
		color: var(--color-primary-light);
		font-size: 0.88rem;
		font-weight: 500;
		cursor: pointer;
		padding: 0.55rem 0.4rem;
		text-decoration: underline;
		text-underline-offset: 2px;
		margin-bottom: 2px;
	}
	.filter-clear:hover { color: var(--color-primary); }

	.records-list {
		display: flex;
		flex-direction: column;
		gap: var(--space-card);
	}
	.record-card {
		background: var(--color-bg-white);
		border: 1px solid var(--color-border-subtle);
		border-radius: var(--radius-card-lg);
		box-shadow: var(--shadow-card);
		padding: var(--card-padding);
		/* Smooth hover lift — shadow + border tint together so the card
		   feels responsive without being noisy. */
		transition:
			box-shadow 0.18s ease,
			border-color 0.18s ease,
			transform 0.18s ease;
	}
	.record-card:hover {
		box-shadow: var(--shadow-card-hover);
		border-color: var(--color-primary-light, var(--color-border-subtle));
	}

	.record-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		margin-bottom: 0.55rem;
		flex-wrap: wrap;
	}
	.record-badges {
		display: flex;
		align-items: center;
		gap: 0.45rem;
		flex-wrap: wrap;
	}
	.badge {
		display: inline-flex;
		align-items: center;
		padding: 0.18rem 0.5rem;
		font-size: 0.74rem;
		font-weight: 600;
		border-radius: 4px;
		letter-spacing: 0.02em;
	}
	.badge-action {
		background: var(--color-primary-tint);
		color: var(--color-primary);
	}
	.badge-status { color: white; }
	.badge-detained { background: var(--color-danger); }
	.badge-released { background: var(--color-success); }
	.badge-unknown { background: #9a5b08; }

	/* Date inside the badge row — plain, muted, prefixed with an em-dash so
	   it reads as metadata, not as a separate status pill. */
	.record-date {
		font-size: 0.82rem;
		color: var(--color-text-muted);
		font-weight: 500;
		letter-spacing: 0.01em;
	}

	.record-actions {
		display: flex;
		gap: 0.4rem;
		flex: 0 0 auto;
	}
	.btn-sm {
		padding: 0.35rem 0.8rem;
		font-size: 0.82rem;
		min-width: 0;
	}
	:global(.btn.btn-danger-soft) {
		background: transparent;
		color: var(--color-danger);
		border: 1px solid var(--color-border-light);
	}
	:global(.btn.btn-danger-soft:hover) {
		background: rgba(217, 22, 22, 0.08);
		border-color: var(--color-danger);
	}
	:global(.btn.btn-danger) {
		background: var(--color-danger);
		color: var(--color-text-light);
		border: 1px solid var(--color-danger);
	}
	:global(.btn.btn-danger:hover:not(:disabled)) {
		background: #b51313;
		border-color: #b51313;
	}
	:global(.btn.btn-danger:disabled) {
		opacity: 0.7;
		cursor: not-allowed;
	}
	.spinner-inline {
		display: inline-block;
		width: 11px;
		height: 11px;
		border: 2px solid currentColor;
		border-right-color: transparent;
		border-radius: 50%;
		animation: spin var(--motion-duration-spin) var(--motion-ease-spin) infinite;
		vertical-align: middle;
		margin-right: 0.2rem;
	}

	.record-description {
		margin: 0 0 0.45rem 0;
		color: var(--color-text);
		font-size: 0.95rem;
		line-height: 1.55;
		/* Long pasted descriptions (or runs of dashes / paths with no
		   spaces) would otherwise blow out the card and hide the
		   Edit/Delete buttons. Wrap aggressively and cap the height
		   with a scroll affordance for very long records. */
		overflow-wrap: anywhere;
		word-break: break-word;
		max-height: 150px;
		overflow-y: auto;
		padding-right: 0.4rem;
		/* Tabular scrollbar in Firefox; thin, neutral color in WebKit so
		   it doesn't fight with the card border. */
		scrollbar-width: thin;
		scrollbar-color: var(--color-border-light) transparent;
	}
	.record-description::-webkit-scrollbar {
		width: 6px;
	}
	.record-description::-webkit-scrollbar-thumb {
		background: var(--color-border-light);
		border-radius: 3px;
	}
	.record-description::-webkit-scrollbar-track {
		background: transparent;
	}
	.record-meta {
		margin: 0.3rem 0 0;
		color: var(--color-text);
		font-size: 0.88rem;
		line-height: 1.5;
	}
	.record-notes {
		margin-top: 0.4rem;
		font-size: 0.85rem;
	}
	.record-notes summary {
		cursor: pointer;
		color: var(--color-text-muted);
		font-weight: 500;
		padding: 0.25rem 0;
	}
	.record-notes summary:hover { color: var(--color-primary); }
	.record-notes p {
		margin: 0.4rem 0 0;
		padding: 0.6rem 0.8rem;
		background: var(--color-surface);
		border-radius: var(--radius-input);
		color: var(--color-text);
		line-height: 1.5;
		white-space: pre-wrap;
	}
	/* Byline at the bottom of the card — far right, plenty of breathing room
	   above so it sits clearly as metadata, not part of the description. */
	.record-footer {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 0.25rem 0.6rem;
		margin-top: 1rem;
		padding-top: 0.6rem;
		border-top: 1px solid var(--color-border-subtle);
	}
	.record-author {
		font-size: 0.78rem;
		color: var(--color-text-muted);
		font-weight: 500;
		letter-spacing: 0.01em;
	}
	.record-author-mark {
		margin-right: 0.35rem;
		opacity: 0.6;
	}
	.record-seen {
		font-size: 0.78rem;
		color: var(--color-text-muted);
		font-weight: 500;
		letter-spacing: 0.01em;
	}

	/* Records skeleton: same outer shape as a real record-card so the
	   swap doesn't reflow. */
	.records-skel {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}
	.record-card-skel {
		background: var(--color-bg-white);
		border: 1px solid var(--color-border-subtle);
		border-radius: var(--radius-card-lg);
		box-shadow: var(--shadow-card);
		padding: 1rem 1.25rem 1.1rem;
		display: flex;
		flex-direction: column;
		gap: 0.6rem;
	}
	.record-skel-row {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		flex-wrap: wrap;
	}

	.state-card {
		background: var(--color-bg-white);
		border: 1px solid var(--color-border-subtle);
		border-radius: var(--radius-card-lg);
		padding: 2.5rem 2rem;
		text-align: center;
		box-shadow: var(--shadow-card);
		max-width: 540px;
		margin: 1.5rem auto;
	}
	.state-icon {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 48px;
		height: 48px;
		border-radius: 50%;
		font-family: 'Georgia', serif;
		font-style: italic;
		font-weight: 700;
		font-size: 1.4rem;
		color: white;
		margin-bottom: 1rem;
	}
	.state-icon-empty { background: var(--color-success); }
	.state-icon-error { background: var(--color-danger); }
	.state-title {
		margin: 0 0 0.5rem 0;
		color: var(--color-text);
		font-size: 1.15rem;
		font-weight: 700;
	}
	.state-body {
		margin: 0 0 1.25rem 0;
		color: var(--color-text-muted);
		font-size: 0.95rem;
		line-height: 1.55;
	}
	.state-actions {
		display: flex;
		justify-content: center;
		gap: 0.5rem;
		flex-wrap: wrap;
	}

	@media (max-width: 720px) {
		.page-header {
			flex-direction: column;
			align-items: stretch;
		}
		.header-cta { width: 100%; }
		.filter-group { min-width: 100%; }
		.record-head {
			flex-direction: column;
			align-items: stretch;
		}
		.record-actions { justify-content: flex-end; flex-wrap: wrap; }
		.delete-toast {
			top: 0.75rem;
			padding: 0.95rem 1rem;
			gap: 0.7rem;
		}
		.delete-toast-actions { width: 100%; }
		.delete-toast-actions :global(.btn) { flex: 1 1 0; }
	}

	@media (prefers-reduced-motion: reduce) {
		.record-card,
		.spinner-inline {
			transition: none;
			animation: none;
		}
	}
</style>
