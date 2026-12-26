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
	import LoginRequired from '$lib/LoginRequired.svelte';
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
		legal_filing: 'Legal filing',
		media: 'Media',
		advocacy: 'Advocacy',
		investigation: 'Investigation',
		other: 'Other',
	};

	const statusLabels: Record<string, string> = {
		open: 'Open',
		in_progress: 'In progress',
		done: 'Done',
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
		<LoginRequired
			title="Casework"
			message="Casework is only for advocates. Log in to continue."
			next="/casework"
		/>
	{:else}
		<header class="page-header">
			<div>
				<h1>Casework</h1>
				<p class="page-subtitle">
					What the team has done for each person, and what comes next.
					{#if !loading && records.length > 0 && !loadError}
						{records.length} record{records.length === 1 ? '' : 's'}.
					{/if}
				</p>
			</div>
			<a href="{base}/casework/new" class="btn">New record</a>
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
			<div class="filter-bar" in:fade>
				<div class="field">
					<label for="filter-status">Status</label>
					<select id="filter-status" bind:value={filterStatus} onchange={loadRecords}>
						<option value="">All</option>
						<option value="open">Open</option>
						<option value="in_progress">In progress</option>
						<option value="done">Done</option>
					</select>
				</div>
				<div class="field">
					<label for="filter-action">Action type</label>
					<select id="filter-action" bind:value={filterAction} onchange={loadRecords}>
						<option value="">All</option>
						{#each Object.entries(actionLabels) as [value, label]}
							<option {value}>{label}</option>
						{/each}
					</select>
				</div>
				{#if hasActiveFilters}
					<button type="button" class="link-btn" onclick={clearFilters}>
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
							<div >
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
								<a href="{base}/casework/new" class="btn btn-primary">New record</a>
							</div>
						{:else}
							<h2 class="state-title">No casework yet</h2>
							<p class="state-body">
								Nothing logged yet. When you take an advocacy action — a call, a filing,
								a meeting — log it here so the next advocate can pick up where you left off.
							</p>
							<div class="state-actions">
								<a href="{base}/casework/new" class="btn btn-primary">Log the first record</a>
							</div>
						{/if}
					</div>
				</div>
			{:else}
				<div class="section-inner" transition:fade>
					<section class="ruled-list" aria-label="Casework records">
						{#each records as record (record.id)}
							<article class="record">
								<div class="record-side">
									<strong>{actionLabels[record.action_type] || record.action_type}</strong>
									<span class="badge badge-{record.status}">
										{statusLabels[record.status] || record.status}
									</span>
									<span class="muted">{formatDate(record.date)}</span>
								</div>
								<div class="record-main">
									<p>{sanitizeText(record.description)}</p>
									{#if record.next_steps}
										<p><strong>Next steps:</strong> {sanitizeText(record.next_steps)}</p>
									{/if}
									{#if record.notes}
										<details class="record-notes">
											<summary>Internal notes</summary>
											<p>{sanitizeText(record.notes)}</p>
										</details>
									{/if}
									{#if record.performed_by_name}
										<p class="small muted">
											By {record.performed_by_name}.
											{#if record.seen_by && record.seen_by.length > 0}
												<span aria-label="Seen by {record.seen_by.length} advocate{record.seen_by.length === 1 ? '' : 's'}">
													Seen by {record.seen_by.slice(0, 3).map((s: { name: string }) => s.name).join(', ')}{record.seen_by.length > 3 ? ` +${record.seen_by.length - 3}` : ''}
												</span>
											{/if}
										</p>
									{/if}
									<div class="record-actions">
										<a href="{base}/casework/new?id={record.id}" class="row-action">Edit</a>
										<button
											type="button"
											class="row-action row-action-danger"
											onclick={() => startDelete(record.id, record.action_type, record.date)}
											aria-label="Delete this record">Delete</button
										>
									</div>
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
	.filters-section {
		margin-bottom: 1.75rem;
	}
	.filters-section .filter-bar {
		max-width: 520px;
	}
	.records-skel {
		display: flex;
		flex-direction: column;
		gap: 2rem;
	}
	.record-skel-row {
		display: flex;
		gap: 1rem;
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
