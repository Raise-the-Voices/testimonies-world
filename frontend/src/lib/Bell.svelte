<script lang="ts">
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { user, isAdvocate } from '$lib/session';
	import Icon from '$lib/Icon.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import { drop } from '$lib/motion';
	import {
		getUnreadCount,
		getNotifications,
		markOneRead,
		markAllRead,
		type Notification,
	} from '$lib/notification';

	let unread = $state(0);
	let items = $state<Notification[]>([]);
	let open = $state(false);
	let loading = $state(false);
	let failed = $state(false);
	let buttonRef = $state<HTMLButtonElement | null>(null);
	let panelRef = $state<HTMLElement | null>(null);

	async function refresh() {
		if (!$user.authenticated) {
			unread = 0;
			items = [];
			return;
		}
		// The bell keeps what it had when a request fails, and says so.
		try {
			const [count, page] = await Promise.all([getUnreadCount(), getNotifications({})]);
			unread = count.count;
			items = Array.isArray(page) ? (page as Notification[]) : (page.results ?? []);
			failed = false;
		} catch (e) {
			console.error('Bell: loading notifications failed', e);
			failed = true;
		}
	}

	onMount(() => {
		refresh();
		// Re-poll every 60s while mounted — cheap, keeps the bell roughly
	// fresh without websockets.
		const id = setInterval(refresh, 60_000);
		return () => clearInterval(id);
	});

	function onDocClick(e: MouseEvent) {
		if (!panelRef) return;
		if (open && !panelRef.contains(e.target as Node)) {
			open = false;
		}
	}

	$effect(() => {
		if (!open) return;
		document.addEventListener('mousedown', onDocClick);
		return () => document.removeEventListener('mousedown', onDocClick);
	});

	function onKeydown(e: KeyboardEvent) {
		if (e.key !== 'Escape' || !open) return;
		open = false;
		buttonRef?.focus();
	}

	async function toggle() {
		open = !open;
		if (!open) return;
		loading = items.length === 0;
		await refresh();
		loading = false;
	}

	async function onItemClick(n: Notification) {
		open = false;
		if (n.casework) void goto(`${base}/casework/new?id=${n.casework}`);
		if (n.is_read) return;
		try {
			await markOneRead(n.id);
			items = items.map((item) => (item.id === n.id ? { ...item, is_read: true } : item));
			unread = Math.max(0, unread - 1);
		} catch (e) {
			console.error('Bell: markOneRead failed', e);
		}
	}

	async function onMarkAll(e: MouseEvent) {
		e.stopPropagation();
		try {
			await markAllRead();
			unread = 0;
			items = items.map((n) => ({ ...n, is_read: true }));
		} catch (e) {
			console.error('Bell: markAllRead failed', e);
		}
	}

	function summary(n: Notification): string {
		const actor = n.actor_name || 'Someone';
		const persons = (n.casework_persons && n.casework_persons.length > 0)
			? n.casework_persons.slice(0, 2).join(', ')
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

	function timeAgo(iso: string): string {
		try {
			const d = new Date(iso);
			const diff = (Date.now() - d.getTime()) / 1000;
			if (diff < 60) return 'just now';
			if (diff < 3600) return `${Math.floor(diff / 60)}m`;
			if (diff < 86400) return `${Math.floor(diff / 3600)}h`;
			return `${Math.floor(diff / 86400)}d`;
		} catch {
			return '';
		}
	}
</script>

<svelte:window onkeydown={onKeydown} />

{#if isAdvocate($user)}
	<div class="bell-wrap" bind:this={panelRef}>
		<button
			type="button"
			class="bell-btn"
			bind:this={buttonRef}
			aria-label={unread > 0 ? `Notifications, ${unread} unread` : 'Notifications'}
			aria-expanded={open}
			onclick={toggle}
		>
			<span class="bell-icon" aria-hidden="true">
				<Icon name="bell" size={20} />
			</span>
			{#if unread > 0}
				<span class="bell-badge" aria-hidden="true">{unread}</span>
			{/if}
		</button>

		{#if open}
			<div class="bell-panel" role="dialog" aria-label="Notifications" transition:drop>
				<header class="bell-header">
					<span>Notifications</span>
					{#if unread > 0}
						<button type="button" class="bell-link" onclick={onMarkAll}>Mark all read</button>
					{/if}
				</header>
				<div class="bell-body">
					{#if loading}
						<div class="bell-skeleton" role="status" aria-label="Loading notifications">
							<Skeleton variant="rect" width="100%" height="3.2rem" />
							<Skeleton variant="rect" width="100%" height="3.2rem" />
						</div>
					{:else if failed}
						<p class="bell-empty" role="alert">
							Could not load your notifications.
							<button type="button" class="bell-link" onclick={refresh}>Try again</button>
						</p>
					{:else if items.length === 0}
						<p class="bell-empty">No notifications yet.</p>
					{:else}
						<ul class="bell-list">
							{#each items.slice(0, 5) as n (n.id)}
								<li>
									<button
										type="button"
										class="bell-item"
										class:bell-item-unread={!n.is_read}
										onclick={() => onItemClick(n)}
									>
										<span class="bell-item-text">{summary(n)}</span>
										<span class="bell-item-time">{timeAgo(n.created_at)}</span>
									</button>
								</li>
							{/each}
						</ul>
						<footer class="bell-footer">
							<a href="{base}/notifications" onclick={() => (open = false)}>View all</a>
						</footer>
					{/if}
				</div>
			</div>
		{/if}
	</div>
{/if}

<style>
	.bell-wrap {
		position: relative;
		display: inline-flex;
		align-items: center;
		margin: 0 4px;
	}
	.bell-btn {
		position: relative;
		background: transparent;
		border: 0;
		color: var(--color-text-light);
		width: 44px;
		height: 44px;
		border-radius: 50%;
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		transition: background var(--motion-duration-fast) var(--motion-ease-overlay);
	}
	.bell-btn:hover {
		background: var(--color-primary-deep);
	}
	.bell-icon {
		display: inline-flex;
		align-items: center;
		justify-content: center;
	}
	.bell-badge {
		position: absolute;
		top: 3px;
		right: 1px;
		min-width: 19px;
		height: 19px;
		padding: 0 4px;
		border-radius: 10px;
		background: var(--color-bg-white);
		color: var(--color-primary-deep);
		font-size: 0.82rem;
		font-weight: 700;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		font-variant-numeric: tabular-nums;
	}
	.bell-panel {
		position: absolute;
		top: calc(100% + 8px);
		right: 0;
		width: min(380px, calc(100vw - 2rem));
		background: var(--color-bg-white);
		color: var(--color-text);
		border: 1px solid var(--color-border-subtle);
		border-radius: var(--radius-card-lg);
		box-shadow: var(--shadow-card-lg);
		z-index: 100;
	}
	.bell-header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 0.7rem 0.9rem;
		border-bottom: 1px solid var(--color-border-subtle);
		font-weight: 600;
		font-size: 1rem;
	}
	.bell-link {
		background: transparent;
		border: 0;
		color: var(--color-primary);
		font-size: 0.94rem;
		font-weight: 500;
		cursor: pointer;
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	.bell-link:hover {
		color: var(--color-primary);
	}
	.bell-body {
		max-height: 360px;
		overflow-y: auto;
	}
	.bell-empty {
		margin: 0;
		padding: 1rem 0.9rem;
		color: var(--color-text-muted);
		font-size: 0.94rem;
	}
	.bell-list {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.bell-item {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
		width: 100%;
		text-align: left;
		background: transparent;
		border: 0;
		border-top: 1px solid var(--color-border-subtle);
		padding: 0.7rem 0.9rem;
		cursor: pointer;
		font: inherit;
		color: inherit;
	}
	.bell-item:hover {
		background: var(--color-surface);
	}
	.bell-item-unread {
		background: var(--color-primary-tint);
	}
	.bell-item-unread:hover {
		background: var(--color-primary-tint);
		filter: brightness(0.97);
	}
	.bell-item-text {
		font-size: 0.94rem;
		line-height: 1.4;
		color: var(--color-text);
	}
	.bell-item-time {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.bell-footer {
		padding: 0.55rem 0.9rem;
		text-align: center;
		border-top: 1px solid var(--color-border-subtle);
	}
	.bell-footer a {
		font-size: 0.94rem;
		color: var(--color-primary);
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	.bell-footer a:hover {
		color: var(--color-primary);
	}

	/* On a phone the panel hangs from the header, not from the button. */
	@media (max-width: 767px) {
		.bell-wrap {
			position: static;
		}
		.bell-panel {
			top: 100%;
			right: 1rem;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.bell-btn {
			transition: none;
		}
	}
</style>