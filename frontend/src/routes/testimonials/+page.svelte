<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import { allPages } from '$lib/allPages';
	import { base } from '$app/paths';
	import { testimonialsList } from '$lib/api/generated/endpoints';
	import {
		TestimonialsListStatus,
		type TestimonialPublic,
	} from '$lib/api/generated/endpoints.schemas';
	import { asPaginated } from '$lib/api/drfCompat';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import { sanitizeText } from '$lib/sanitize';
	import TestimonialCard from '$lib/TestimonialCard.svelte';
	import { fade } from '$lib/motion';
	import type { Paginated } from '$lib/types';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth — see +layout.svelte for the full rationale.
	let currentUser = $derived(data.user ?? $user);
	let canReview = $derived(isAdvocate(currentUser));
	// Being signed in is not a role: sign-up is open to anyone.
	let canSubmit = $derived(isVolunteer(currentUser));

	// Read ?tab=<key> on mount so the post-action redirect from
	// /testimonials/[id] lands on the matching tab (e.g. after a
	// Reviewer approves, ?tab=published opens the published surface).
	// Falls back to 'published' for any invalid value.
	const VALID_TABS = ['published', 'mine', 'review', 'rejected'] as const;
	type TabKey = (typeof VALID_TABS)[number];
	function tabFromUrl(): TabKey {
		const raw = page.url.searchParams.get('tab');
		if (raw && (VALID_TABS as readonly string[]).includes(raw)) {
			return raw as TabKey;
		}
		return 'published';
	}
	let activeTab = $state<TabKey>(tabFromUrl());
	// Re-derive on URL change (afterNavigate covers cross-route; this
	// effect handles in-page ?tab= shifts).
	$effect(() => {
		activeTab = tabFromUrl();
	});

	/* ---------------------------------------------------------------------------
	   Tab model

	   Each tab is one row in `CLIENT_TABS`. The config carries everything the
	   template needs to render it (visibility, copy, status filter, empty-state
	   CTA) so the markup can be a single {#each} / state-machine render rather
	   than a cascade of per-tab branches. Adding a fourth tab is one row.

	   The `published` tab is special: its data is SSR-baked into `data.testimonials`
	   and so it doesn't share the client-tab state machine — it has its own
	   short render branch.
	   --------------------------------------------------------------------------- */
	type ClientTabKey = Exclude<TabKey, 'published'>;
	type ClientTabStatus =
		| typeof TestimonialsListStatus.draft
		| typeof TestimonialsListStatus.under_review
		| typeof TestimonialsListStatus.rejected;

	type TestimonialWithWorkflow = TestimonialPublic & {
		readonly review_notes?: string;
		readonly reviewed_at?: string | null;
	};

	// Defence-in-depth: reviewer notes are user-authored free text
	// rendered with `white-space: pre-line` on the rejected tab. Svelte
	// text-interpolation already escapes HTML, but we still funnel the
	// value through the project's output sanitiser at the rendering
	// boundary — a future migration to `{@html}` or Markdown rendering
	// keeps the same safety guarantee. Per-row sanitisation (inside the
	// `rejectedCard` snippet) so a rejected row never sees another row's
	// notes by accident.
	const safeReviewNotes = (t: TestimonialWithWorkflow): string =>
		sanitizeText(t.review_notes);

	type EmptyAction = { label: string; href: string };

	type ClientTab = {
		key: ClientTabKey;
		label: string;
		status: ClientTabStatus;
		visible: boolean;
		errorMessage: string;
		emptyMessage: string;
		emptyAction?: EmptyAction;
	};

	const CLIENT_TABS = $derived<ClientTab[]>([
		{
			key: 'mine',
			label: 'My drafts',
			status: TestimonialsListStatus.draft,
			visible: canSubmit,
			errorMessage: 'Could not load your drafts',
			emptyMessage: "You don't have any drafts yet.",
			emptyAction: { label: 'Start one', href: `${base}/testimonials/new` },
		},
		{
			key: 'review',
			label: 'Review queue',
			status: TestimonialsListStatus.under_review,
			visible: canReview,
			errorMessage: 'Could not load the review queue',
			emptyMessage: 'The queue is empty. Nothing pending review.',
		},
		{
			key: 'rejected',
			label: 'Rejected',
			status: TestimonialsListStatus.rejected,
			visible: canSubmit,
			errorMessage: 'Could not load rejected testimonials',
			emptyMessage: 'Nothing has been rejected yet.',
		},
	]);

	/* ---------------------------------------------------------------------------
	   Per-tab fetch state

	   One state record replaces three sets of (list / loading / error / attempted)
       state. Svelte 5 makes nested `$state` properties reactive, so
       `tabState.mine.loading = true` propagates to badge counts and the render
       branch without explicit invalidation.

       The `attempted` sentinel gates re-fetches: the first call flips it true,
       subsequent calls become no-ops. `afterNavigate` re-arms it on cross-route
       nav so badges re-sync after, e.g., creating a new draft and returning.
	   --------------------------------------------------------------------------- */
	type TabState = {
		list: TestimonialWithWorkflow[];
		loading: boolean;
		error: string | null;
		attempted: boolean;
	};
	const newTabState = (): TabState => ({
		list: [],
		loading: false,
		error: null,
		attempted: false,
	});
	let tabState = $state<Record<ClientTabKey, TabState>>({
		mine: newTabState(),
		review: newTabState(),
		rejected: newTabState(),
	});

	async function loadTab(key: ClientTabKey): Promise<void> {
		const tab = CLIENT_TABS.find((t) => t.key === key);
		if (!tab?.visible) return;
		const s = tabState[key];
		s.loading = true;
		s.error = null;
		try {
			// orval-vs-DRF shape mismatch handled in drfCompat —
			// see $lib/api/drfCompat.ts for the rationale.
			s.list = await allPages(async (page) =>
				asPaginated<TestimonialWithWorkflow>(
					await testimonialsList({ status: tab.status, page }),
				),
			);
		} catch (e) {
			s.error = e instanceof Error ? e.message : `${tab.errorMessage}.`;
		} finally {
			s.loading = false;
		}
	}

	/* ---------------------------------------------------------------------------
	   Fetch orchestration

	   Eagerly kick off fetchers for every visible client-tab as soon as auth
	   is known so badge counts populate before the user ever clicks a tab.
	   On logout, reset state so a fresh login refetches.
	   --------------------------------------------------------------------------- */
	$effect(() => {
		void currentUser.authenticated;

		if (!currentUser.authenticated) {
			for (const key of Object.keys(tabState) as ClientTabKey[]) {
				const s = tabState[key];
				s.list = [];
				s.error = null;
				s.attempted = false;
			}
			return;
		}

		for (const tab of CLIENT_TABS) {
			if (!tab.visible) continue;
			const s = tabState[tab.key];
			if (s.attempted || s.loading) continue;
			s.attempted = true;
			loadTab(tab.key);
		}
	});

	// Re-arm the one-shot sentinels on cross-route nav so cache refetches
	// after, e.g., creating a new draft. Defense-in-depth: SvelteKit usually
	// re-mounts +page.svelte on cross-route nav.
	afterNavigate(({ from, to }) => {
		if (from?.url.pathname !== to?.url.pathname) {
			for (const key of Object.keys(tabState) as ClientTabKey[]) {
				tabState[key].attempted = false;
			}
		}
	});
</script>

<svelte:head>
	<title>Testimonials — Testimonies.world</title>
	<meta
		name="description"
		content="Published testimonial accounts — human rights cases documented for the public record."
	/>
	<meta property="og:type" content="website" />
</svelte:head>

{#snippet cardGrid(items: TestimonialPublic[], showStatus: boolean)}
	<div class="testimonials-grid ruled-list">
		{#each items as t, i (t.id)}
			<TestimonialCard testimonial={t} {showStatus} index={i} />
		{/each}
	</div>
{/snippet}

{#snippet rejectedCard(t: TestimonialWithWorkflow)}
	<div class="rejected-card-wrap">
		<TestimonialCard testimonial={t} showStatus />
		{#if t.review_notes}
			<aside class="rejection-reason" aria-label="Rejection reason">
				<header class="rejection-reason-header">
					<span class="rejection-reason-label">Rejection reason</span>
					{#if t.reviewed_at}
						<time class="rejection-reason-date" datetime={t.reviewed_at}>
							{new Date(t.reviewed_at).toLocaleDateString(undefined, {
								year: 'numeric',
								month: 'short',
								day: 'numeric',
							})}
						</time>
					{/if}
				</header>
				<p class="rejection-reason-text">{safeReviewNotes(t)}</p>
			</aside>
		{/if}
	</div>
{/snippet}

<div class="testimonials-page">
	<header class="page-header">
		<div>
			<h1>Testimonials</h1>
			<p class="page-subtitle">
				Published accounts of cases documented through the platform. Sensitive source identities
				are protected; only roles that need to verify sources can read them.
			</p>
		</div>
		{#if canSubmit}
			<a class="btn btn-primary" href="{base}/testimonials/new">
				New testimonial
			</a>
		{:else if !currentUser.authenticated}
			<a
				class="btn btn-secondary"
				href="{base}/accounts/google/login/?next={base}/testimonials"
			>
				Sign in to submit
			</a>
		{/if}
	</header>

	<div class="text-tabs" role="tablist" aria-label="Testimonials sections">
		{#each CLIENT_TABS as tab (tab.key)}
			{#if tab.visible}
				<button
					type="button"
					role="tab"
					aria-selected={activeTab === tab.key}
					aria-controls="testimonials-panel"
					id="testimonials-tab-{tab.key}"
					onclick={() => (activeTab = tab.key)}
				>
					{tab.label}
					<span class="count-pill">{tabState[tab.key].list.length}</span>
				</button>
			{/if}
		{/each}

		<button
			type="button"
			role="tab"
			aria-selected={activeTab === 'published'}
			aria-controls="testimonials-panel"
			id="testimonials-tab-published"
			onclick={() => (activeTab = 'published')}
		>
			Published
			<span class="count-pill">{data.count ?? data.testimonials.length}</span>
		</button>
	</div>

	<div
		class="testimonials-panel"
		role="tabpanel"
		id="testimonials-panel"
		aria-labelledby={`testimonials-tab-${activeTab}`}
	>
		<!-- Keyed on the tab so switching sections crossfades the panel
		     instead of snapping to the new content. -->
		{#key activeTab}
			<div class="testimonials-panel-body" in:fade>
	{#if activeTab === 'published'}
		{#if data.error}
			<div class="error-state" role="alert">
				<p>Could not load testimonials: {data.error}</p>
			</div>
		{:else if data.testimonials.length === 0}
			<div class="empty-state">
				<p>No published testimonials yet.</p>
				{#if canSubmit}
					<a class="btn btn-primary" href="{base}/testimonials/new">
						Submit the first testimonial →
					</a>
				{:else if !currentUser.authenticated}
					<a class="btn btn-primary" href="{base}/accounts/google/login/?next={base}/testimonials/new">
						Sign in to contribute
					</a>
				{/if}
			</div>
		{:else}
			{@render cardGrid(data.testimonials, false)}
			{#if data.prevHref || data.nextHref}
				<nav class="pagination" aria-label="Pagination">
					{#if data.prevHref}
						<a class="btn btn-secondary" href={data.prevHref}>‹ Prev</a>
					{/if}
					{#if data.nextHref}
						<a class="btn btn-secondary" href={data.nextHref}>Next ›</a>
					{/if}
				</nav>
			{/if}
		{/if}
	{:else}
		{@const tab = CLIENT_TABS.find((t) => t.key === activeTab)}
		{#if !tab || !tab.visible}
			<div class="empty-state">
				<p>This section isn't available for your role.</p>
			</div>
		{:else}
			{@const state = tabState[tab.key]}
			{#if state.loading}
				<div class="testimonials-grid ruled-list" aria-busy="true">
					<Skeleton variant="card" />
					<Skeleton variant="card" />
					<Skeleton variant="card" />
				</div>
			{:else if state.error}
				<div class="error-state" role="alert">
					<p>{tab.errorMessage}: {state.error}</p>
					<button
						type="button"
						class="btn btn-secondary"
						onclick={() => {
							state.attempted = false;
							loadTab(tab.key);
						}}
					>
						Retry
					</button>
				</div>
			{:else if state.list.length === 0}
				<div class="empty-state">
					<p>{tab.emptyMessage}</p>
					{#if tab.emptyAction}
						<a class="btn btn-primary" href={tab.emptyAction.href}>{tab.emptyAction.label}</a>
					{/if}
				</div>
			{:else}
				<div class="testimonials-grid ruled-list">
					{#each state.list as t, i (t.id)}
						{#if tab.key === 'rejected'}
							{@render rejectedCard(t)}
						{:else}
							<TestimonialCard testimonial={t} showStatus index={i} />
						{/if}
					{/each}
				</div>
			{/if}
		{/if}
	{/if}
			</div>
		{/key}
	</div>
</div>

<style>
	.rejected-card-wrap {
		display: flex;
		flex-direction: column;
		gap: 0.9rem;
	}
	.rejection-reason {
		padding: 0.9rem 1.1rem;
		border-radius: var(--radius-card);
		background: var(--color-danger-bg);
		color: var(--color-danger-text);
	}
	.rejection-reason-header {
		display: flex;
		flex-wrap: wrap;
		gap: 0 0.6rem;
		font-weight: 700;
	}
	.rejection-reason-text {
		margin: 0.2rem 0 0;
		white-space: pre-line;
	}
	@media (min-width: 721px) {
		.rejection-reason {
			margin-left: calc((100% - 1.75rem) * 0.294 + 1.75rem);
		}
	}
</style>
