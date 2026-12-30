<script lang="ts">
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import DateText from '$lib/DateText.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { caseworkActionLabels } from '$lib/labels';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { markAllRead, markOneRead, type Notification } from '$lib/notification';
	import { user } from '$lib/session';
	import { showToast } from '$lib/toast';
	import type { CaseworkActionType } from '$lib/types';
	import { setFilters } from '$lib/urlFilters';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let unreadOnly = $derived(page.url.searchParams.get('show') === 'unread');
	// Rows read on this page, until the next load.
	let items = $derived(data.notifications);
	let hasUnread = $derived(items.some((n) => !n.is_read));
	let marking = $state(false);

	const failed = (e: unknown) =>
		showToast(`Not marked as read. ${(e as Error).message}`, { variant: 'error' });

	async function read(n: Notification) {
		if (n.is_read) return;
		try {
			await markOneRead(n.id);
			items = items.map((row) => (row.id === n.id ? { ...row, is_read: true } : row));
		} catch (e) {
			failed(e);
		}
	}

	async function readAll() {
		marking = true;
		try {
			await markAllRead();
			items = items.map((row) => ({ ...row, is_read: true }));
		} catch (e) {
			failed(e);
		} finally {
			marking = false;
		}
	}

	function summary(n: Notification): string {
		const actor = n.actor_name || 'Someone';
		const cases = n.casework_persons?.length ? n.casework_persons.slice(0, 3).join(', ') : 'a case';
		const action = caseworkActionLabels[n.casework_action_type as CaseworkActionType]?.toLowerCase();
		switch (n.kind) {
			case 'record_created':
				return `${actor} added casework${action ? ` (${action})` : ''} for ${cases}`;
			case 'status_done':
				return `${actor} finished casework for ${cases}`;
			case 'record_seen':
				return `${actor} read your casework record`;
			default:
				return `${actor} updated casework for ${cases}`;
		}
	}
</script>

<svelte:head>
	<title>Notifications — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !(data.user ?? $user).authenticated}
	<LoginRequired message="Log in to see your notifications." next="/notifications" />
{:else}
	<header class="page-header">
		<h1>Notifications</h1>
		{#if hasUnread}
			<button type="button" class="btn btn-secondary" disabled={marking} onclick={readAll}>Mark all as read</button>
		{/if}
	</header>

	<div class="text-tabs" role="group" aria-label="Show">
		<button type="button" aria-pressed={!unreadOnly} onclick={() => setFilters({ show: '' })}>All</button>
		<button type="button" aria-pressed={unreadOnly} onclick={() => setFilters({ show: 'unread' })}>Unread</button>
	</div>

	{#if data.error}
		<ErrorCard title="The notifications could not be loaded" message={data.error} retry={invalidateAll} headingLevel={2} />
	{:else if items.length === 0}
		<div class="state-card state-empty">
			<h2 class="state-title">{unreadOnly ? 'Nothing unread' : 'No notifications yet'}</h2>
			<p class="state-body">
				News about casework appears here, unless you turned it off in
				<a href="{base}/settings">your settings</a>.
			</p>
		</div>
	{:else}
		<ul class="ruled-list" aria-label="Notifications">
			{#each items as n (n.id)}
				<li class:row-unread={!n.is_read}>
					{#snippet content()}
						<span class="row-text" dir="auto">
							{#if !n.is_read}<span class="sr-only">Unread:</span>{/if}
							{summary(n)}
						</span>
						<span class="row-time"><DateText value={n.created_at} precision="time" /></span>
					{/snippet}
					{#if n.casework}
						<a class="row-body" href="{base}/casework/new?id={n.casework}" onclick={() => read(n)}>{@render content()}</a>
					{:else}
						<button type="button" class="row-body" onclick={() => read(n)}>{@render content()}</button>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
{/if}

<style>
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
		text-align: start;
		text-decoration: none;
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
