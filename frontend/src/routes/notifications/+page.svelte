<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { allPages } from '$lib/allPages';
	import {
		NOTIFICATION_MAX_PAGES,
		getNotifications,
		markOneRead,
		markAllRead,
		type Notification,
	} from '$lib/notification';
	import Skeleton from '$lib/Skeleton.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let filter = $state<'all' | 'unread'>('all');
	// SSR has populated `items` (or set `error`). `loading` starts
	// false so there is no skeleton flash on the first paint.
	let loading = $state(false);
	let error = $state<string>(untrack(() => data.error ?? ''));
	let items = $state<Notification[]>(untrack(() => data.notifications ?? []));

	async function load() {
		loading = true;
		error = '';
		try {
			items = await allPages(
				(page) => getNotifications({ unread: filter === 'unread', page }),
				NOTIFICATION_MAX_PAGES,
			);
		} catch (e: unknown) {
			error = e instanceof Error ? e.message : "Couldn't load notifications.";
			items = [];
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		// Recovery: if SSR returned an error (anonymous SSR hitting
		// the endpoint before the layout's session hydrated, since the
		// /api/notifications/ viewset requires auth), retry once now
		// that the session cookie is in scope. If SSR succeeded,
		// skip — the data is already in `items`.
		if (data.error) void load();
	});

	// Re-fetch on filter change. The pre-migration code did this in
	// both `onMount(load)` AND `$effect(() => { filter; load(); })`,
	// which fired `load()` twice on first paint. With SSR having
	// populated `items`, an additional unconditional first fetch is
	// redundant. The `initialized` guard suppresses the very first
	// $effect run (which always fires once after mount in Svelte 5)
	// so subsequent effect runs correspond to actual filter changes.
	let initialized = false;
	$effect(() => {
		filter; // track dependency
		if (!initialized) {
			initialized = true;
			return;
		}
		void load();
	});

	async function onItem(n: Notification) {
		if (!n.is_read) {
			try {
				await markOneRead(n.id);
				n.is_read = true;
			} catch {
				/* ignore */
			}
		}
		if (n.casework) goto(`${base}/casework/?id=${n.casework}`);
	}

	async function onMarkAll() {
		try {
			await markAllRead();
			items = items.map((n) => ({ ...n, is_read: true }));
		} catch {
			/* ignore */
		}
	}

	function summary(n: Notification): string {
		const actor = n.actor_name || 'Someone';
		const persons = (n.casework_persons && n.casework_persons.length > 0)
			? n.casework_persons.slice(0, 3).join(', ')
			: 'a case';
		switch (n.kind) {
		case 'record_created':
			return `${actor} logged a new ${n.casework_action_type ?? 'record'} on ${persons}`;
		case 'status_done':
			return `${actor} marked a record done for ${persons}`;
		case 'record_seen':
			return `${actor} opened your casework record`;
		default:
			return `${actor} updated casework on ${persons}`;
		}
	}

	function formatTime(iso: string): string {
		try {
			return new Date(iso).toLocaleString(undefined, {
				year: 'numeric',
				month: 'short',
				day: 'numeric',
				hour: '2-digit',
				minute: '2-digit',
			});
		} catch {
			return iso;
		}
	}

	const hasUnread = $derived(items.some((n) => !n.is_read));
</script>

<svelte:head>
	<title>Notifications — Testimonies.world</title>
	<meta name="description" content="Your notification feed — casework events from teammates, mentions, and platform updates." />
	<meta property="og:description" content="Your notification feed — casework events from teammates, mentions, and platform updates." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Your notification feed — casework events from teammates, mentions, and platform updates." />
</svelte:head>

<div>
	<header class="page-header">
		<h1>Notifications</h1>
		{#if hasUnread}
			<button type="button" class="btn btn-secondary" onclick={onMarkAll}>
				Mark all read
			</button>
		{/if}
	</header>

	<div class="text-tabs" role="tablist" aria-label="Filter notifications">
		<button
			type="button"
			role="tab"
			aria-selected={filter === 'all'}
			onclick={() => (filter = 'all')}
		>All</button>
		<button
			type="button"
			role="tab"
			aria-selected={filter === 'unread'}
			onclick={() => (filter = 'unread')}
		>Unread</button>
	</div>

	{#if loading}
		<div class="notif-skeleton" aria-busy="true" role="status" aria-label="Loading notifications">
			<Skeleton variant="rect" height="3.2rem" />
			<Skeleton variant="rect" height="3.2rem" />
			<Skeleton variant="rect" height="3.2rem" />
		</div>
	{:else if error}
		<div class="state-card state-error" role="alert">
			<div class="state-icon state-icon-error" aria-hidden="true">!</div>
			<h2 class="state-title">Couldn't load notifications</h2>
			<p class="state-body">{error}</p>
			<button type="button" class="btn btn-primary" onclick={load}>Try again</button>
		</div>
	{:else if items.length === 0}
		<div class="state-card state-empty">
			<div class="state-icon state-icon-empty" aria-hidden="true">✓</div>
			<h2 class="state-title">
				{filter === 'unread' ? 'Nothing unread' : 'No notifications yet'}
			</h2>
			<p class="state-body">
				{filter === 'unread'
					? 'You are caught up. New casework activity will appear here.'
					: 'New casework activity from your teammates will appear here.'}
			</p>
		</div>
	{:else}
		<section class="ruled-list" aria-label="Notifications">
			{#each items as n (n.id)}
				<article class:row-unread={!n.is_read}>
					<button
						type="button"
						class="row-body"
						onclick={() => onItem(n)}
					>
						<span class="row-text">{summary(n)}</span>
						<span class="row-time">
							{#if !n.is_read}Unread,{/if}
							<time datetime={n.created_at}>{formatTime(n.created_at)}</time>
						</span>
					</button>
				</article>
			{/each}
		</section>
	{/if}
</div>

<style>
	.notif-skeleton {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.row-body {
		position: relative;
		display: flex;
		flex-direction: column;
		width: 100%;
		min-height: 44px;
		padding: 0 0 0 1.5rem;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.row-body:hover .row-text {
		text-decoration: underline;
	}
	.row-unread .row-text {
		font-weight: 700;
	}
	.row-unread .row-body::before {
		content: '';
		position: absolute;
		top: 0.55rem;
		left: 0;
		width: 9px;
		height: 9px;
		border-radius: 50%;
		background: var(--color-primary);
	}
	.row-time {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
</style>
