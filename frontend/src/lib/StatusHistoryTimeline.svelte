<!--
  StatusHistoryTimeline: every recorded status change of a case, newest first.
  Each row arrives by scrolling into view, like the report list beside it.
  Who made a change and its source are sent to the team only.
-->
<script lang="ts">
	import DateText from './DateText.svelte';
	import StatusBadge from './StatusBadge.svelte';
	import { reveal } from './motion';
	import { newestFirst, parseChange } from './statusHistory';
	import type { StatusHistoryEntry } from './types';

	let { events }: { events: StatusHistoryEntry[] } = $props();

	const sortedEvents = $derived(newestFirst(events));

	const FIELD_LABELS: Record<string, string> = {
		current_status_date: 'Status date',
		current_status_source: 'Status source',
		current_status_verification: 'Status verification',
	};
	const readable = (value: string) => value.replace(/_/g, ' ');
</script>

<section class="status-history" aria-labelledby="status-history-heading">
	<h2 id="status-history-heading" class="status-history-heading">Status history</h2>

	{#if sortedEvents.length === 0}
		<p class="status-history-empty">
			No status changes yet — the initial state was recorded when
			the case was created.
		</p>
	{:else}
		<ol class="status-history-list">
			{#each sortedEvents as event, index (event.id)}
				{@const parsed = parseChange(event.description)}
				<li class="status-history-row" use:reveal={{ index }}>
					<div class="status-history-row-meta">
						<span class="status-history-date"><DateText value={event.event_date} /></span>
						{#if event.created_by_username}
							<span class="status-history-actor">by {event.created_by_username}</span>
						{/if}
					</div>

					{#if parsed && (parsed.field === 'current_status' || parsed.field === 'medical_status')}
						<div class="status-history-change">
							<StatusBadge status={parsed.prev} />
							<span class="status-history-arrow" aria-hidden="true">→</span>
							<StatusBadge status={parsed.current} />
						</div>
					{:else if parsed}
						<div class="status-history-text">
							<span class="status-history-field">{FIELD_LABELS[parsed.field] ?? readable(parsed.field)}</span>:
							<bdi>{readable(parsed.prev)}</bdi>
							<span class="status-history-arrow" aria-hidden="true">→</span>
							<bdi>{readable(parsed.current)}</bdi>
						</div>
					{:else}
						<div class="status-history-text" dir="auto">{event.description}</div>
					{/if}
				</li>
			{/each}
		</ol>
	{/if}
</section>

<style>
	.status-history {
		/* The accent border on each row, and the rule that links one row
		   to the next, are the same width. */
		--status-history-spine: 2px;
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.status-history-heading {
		margin: 0;
		font-size: 1rem;
		font-weight: 700;
		color: var(--color-text);
	}
	.status-history-empty {
		margin: 0;
		color: var(--color-text-muted);
		line-height: 1.45;
	}
	.status-history-list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		/* The gap is also the height of the rule that links one event to
		   the next, so the two can never drift apart. */
		--status-history-gap: 0.9rem;
		gap: var(--status-history-gap);
	}
	.status-history-row {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: 0.4rem;
		padding: 0.1rem 0 0.1rem 1rem;
		border-left: var(--status-history-spine) solid var(--color-border-light);
	}
	/* The rule that links one event to the next. It sits in the gap below
	   a row, aligned with that row's accent border, so the accent reads as
	   one continuous line down the history. It draws downward, staggered by
	   the row's position. The last row has no rule: there is nothing below
	   it to connect to. */
	.status-history-row:not(:last-child)::after {
		content: '';
		position: absolute;
		left: 0;
		top: 100%;
		width: var(--status-history-spine);
		height: var(--status-history-gap);
		background: var(--color-border-light);
		transform-origin: top center;
		animation: status-history-rule var(--motion-duration-enter) var(--motion-ease-editorial) both;
		animation-delay: calc(var(--motion-stagger-step) * min(var(--reveal-index, 0), 8));
	}
	@keyframes status-history-rule {
		from {
			transform: scaleY(0);
		}
		to {
			transform: scaleY(1);
		}
	}
	.status-history-row-meta {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 0.75rem;
		flex-wrap: wrap;
	}
	.status-history-date {
		font-size: 0.94rem;
		font-weight: 600;
		color: var(--color-text-muted);
	}
	.status-history-actor {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.status-history-change {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		flex-wrap: wrap;
	}
	.status-history-text {
		font-size: 0.94rem;
		color: var(--color-text);
		line-height: 1.45;
		word-break: break-word;
	}
	.status-history-field {
		font-weight: 600;
		color: var(--color-text);
	}
	.status-history-arrow {
		color: var(--color-text-muted);
		font-size: 1.0625rem;
		margin: 0 0.15rem;
	}

	@media (max-width: 480px) {
		.status-history-row-meta {
			flex-direction: column;
			align-items: flex-start;
			gap: 0.15rem;
		}
	}

	/* Respect the reader's reduced-motion setting: the rule is simply
	   there, full height, from the first paint. */
	@media (prefers-reduced-motion: reduce) {
		.status-history-row:not(:last-child)::after {
			animation: none;
		}
	}
</style>
