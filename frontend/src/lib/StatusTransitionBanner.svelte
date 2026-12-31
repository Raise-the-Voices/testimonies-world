<!--
  StatusTransitionBanner: the latest change of a case's status, in one line.
  Nothing is shown for a case whose status never changed.
-->
<script lang="ts">
	import DateText from './DateText.svelte';
	import StatusBadge from './StatusBadge.svelte';
	import { newestFirst, parseChange } from './statusHistory';
	import type { StatusHistoryEntry } from './types';

	let { events }: { events: StatusHistoryEntry[] } = $props();

	const latest = $derived(
		newestFirst(events)
			.map((event) => ({ event, parsed: parseChange(event.description) }))
			.find((row) => row.parsed?.field === 'current_status'),
	);
</script>

{#if latest?.parsed}
	{@const { event, parsed } = latest}
	<div class="status-transition-banner">
		<div class="status-transition-headline">
			<span class="status-transition-prefix">Status changed from</span>
			<StatusBadge status={parsed.prev} />
			<span class="status-transition-arrow" aria-hidden="true">➔</span>
			<StatusBadge status={parsed.current} />
		</div>
		<div class="status-transition-meta">
			<DateText value={event.event_date} />
			{#if event.created_by_username}
				<span class="status-transition-actor">by {event.created_by_username}</span>
			{/if}
		</div>
	</div>
{/if}

<style>
	.status-transition-banner {
		padding: 0.9rem 1.1rem;
		background: var(--color-surface);
		border-radius: var(--radius-card);
	}
	.status-transition-headline,
	.status-transition-meta {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.25rem 0.6rem;
	}
	.status-transition-prefix {
		font-weight: 700;
	}
	.status-transition-meta {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
</style>
