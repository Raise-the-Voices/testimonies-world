<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { allPages } from '$lib/allPages';
	import { testimonialsList } from '$lib/api/generated/endpoints';
	import DateText from '$lib/DateText.svelte';
	import { fade } from '$lib/motion';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import TestimonialCard from '$lib/TestimonialCard.svelte';
	import type { Testimonial } from '$lib/testimonials';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let canReview = $derived(isAdvocate(currentUser));
	// Signing up is open to anyone, so an account alone is not a role.
	let canSubmit = $derived(isVolunteer(currentUser));

	type TabKey = 'mine' | 'review' | 'rejected';
	interface Tab {
		key: TabKey;
		label: string;
		status: 'draft' | 'under_review' | 'rejected';
		visible: boolean;
		errorMessage: string;
		emptyMessage: string;
		emptyAction?: { label: string; href: string };
	}
	const CLIENT_TABS: Tab[] = $derived([
		{
			key: 'mine',
			label: canReview ? 'Drafts' : 'My drafts',
			status: 'draft',
			visible: canSubmit,
			errorMessage: 'Could not load the drafts',
			emptyMessage: 'There are no drafts.',
			emptyAction: { label: 'Start one', href: `${base}/testimonials/new` },
		},
		{
			key: 'review',
			label: canReview ? 'Review queue' : 'In review',
			status: 'under_review',
			visible: canSubmit,
			errorMessage: 'Could not load the testimonials in review',
			emptyMessage: 'Nothing is waiting for review.',
		},
		{
			key: 'rejected',
			label: 'Rejected',
			status: 'rejected',
			visible: canSubmit,
			errorMessage: 'Could not load rejected testimonials',
			emptyMessage: 'Nothing has been rejected.',
		},
	]);

	let activeTab = $derived.by(() => {
		const asked = page.url.searchParams.get('tab');
		return CLIENT_TABS.find((tab) => tab.key === asked)?.key ?? 'published';
	});
	function openTab(key: TabKey | 'published') {
		void goto(key === 'published' ? `${base}/testimonials` : `?tab=${key}`, {
			keepFocus: true,
			noScroll: true,
			replaceState: true,
		});
	}

	interface TabState {
		list: Testimonial[];
		loading: boolean;
		error: string;
	}
	const newTabState = (): TabState => ({ list: [], loading: false, error: '' });
	let tabState = $state<Record<TabKey, TabState>>({
		mine: newTabState(),
		review: newTabState(),
		rejected: newTabState(),
	});

	async function loadTab(tab: Tab) {
		const state = tabState[tab.key];
		state.loading = true;
		state.error = '';
		try {
			state.list = await allPages(
				async (number) => await testimonialsList({ status: tab.status, page: number }),
			);
		} catch (e) {
			state.error = (e as Error).message;
		} finally {
			state.loading = false;
		}
	}

	// Loaded at once, because every tab shows how many it holds.
	$effect(() => {
		void currentUser.username;
		const visible = CLIENT_TABS.filter((tab) => tab.visible);
		untrack(() => visible.forEach(loadTab));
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

{#snippet rejectedCard(t: Testimonial)}
	<div class="rejected-card-wrap">
		<TestimonialCard testimonial={t} showStatus />
		{#if t.review_notes}
			<aside class="rejection-reason" aria-label="Rejection reason">
				<header class="rejection-reason-header">
					<span class="rejection-reason-label">Rejection reason</span>
					{#if t.reviewed_at}
						<DateText value={t.reviewed_at} />
					{/if}
				</header>
				<p class="rejection-reason-text" dir="auto">{t.review_notes}</p>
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
					onclick={() => openTab(tab.key)}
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
			onclick={() => openTab('published')}
		>
			Published
			<span class="count-pill">{data.count}</span>
		</button>
	</div>

	<div
		class="testimonials-panel"
		role="tabpanel"
		id="testimonials-panel"
		aria-labelledby={`testimonials-tab-${activeTab}`}
	>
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
			<div class="testimonials-grid ruled-list">
				{#each data.testimonials as t, i (t.id)}
					<TestimonialCard testimonial={t} index={i} />
				{/each}
			</div>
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
						onclick={() => loadTab(tab)}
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
