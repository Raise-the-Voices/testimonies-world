<!--
  StatusTransitionBanner — prominent banner on /persons/{id} showing the
  most recent `current_status` flip.

  Reads the same `status_history` array that StatusHistoryTimeline
  consumes. The timeline is the full chronological feed; this banner
  is the headline — a single, prominent row that answers "what
  changed?" without scrolling.

  Sibling component to StatusHistoryTimeline. Splitting them keeps the
  banner's markup small (it only ever renders 0 or 1 row) while the
  timeline handles the unbounded list.

  Empty state: the banner does NOT render when there's no current_status
  history. The StatusHistoryTimeline still shows medical_status / date /
  source / verification changes (with the empty-state copy if there's
  nothing at all). This is intentional — we don't want a "no status
  changes yet" banner for the entire detail page.
-->
<script lang="ts">
	import StatusBadge, { statusLabels } from '$lib/StatusBadge.svelte';
	import type { StatusHistoryEntry } from '$lib/types';

	interface Props {
		events: StatusHistoryEntry[];
	}
	let { events }: Props = $props();

	/** Same parser the timeline uses. We only care about rows that
	 *  match the "<field>: <prev> → <current>" shape AND where the
	 *  field is `current_status` (the headline field volunteers
	 *  scan for). Medical_status etc. live in the timeline. */
	interface ParsedChange {
		field: string;
		prev: string;
		current: string;
	}
	function parseChange(description: unknown): ParsedChange | null {
		// Defensive: see StatusHistoryTimeline.parseChange — null-safe
		// AND safe against truthy non-string values.
		if (typeof description !== 'string' || !description) return null;
		const m = description.match(/^([^:]+):\s*(.+?)\s*→\s*(.+)$/);
		if (!m) return null;
		return { field: m[1].trim(), prev: m[2].trim(), current: m[3].trim() };
	}

	/** Find the most recent `current_status` flip. `events` is the
	 *  raw array from the backend (already newest-first by the
	 *  status_history prefetch + filter, but we re-sort defensively
	 *  in case a future migration changes the ordering). */
	const latestStatusFlip = $derived.by(() => {
		const sorted = [...events].sort((a, b) => {
			const aTime = a.created_at ?? a.event_date ?? '';
			const bTime = b.created_at ?? b.event_date ?? '';
			return bTime.localeCompare(aTime);
		});
		for (const event of sorted) {
			const parsed = parseChange(event.description);
			if (parsed && parsed.field === 'current_status') {
				return { event, parsed };
			}
		}
		return null;
	});

	function formatEventDate(iso: string | null): string {
		if (!iso) return '';
		const d = new Date(iso);
		if (Number.isNaN(d.getTime())) return iso;
		return d.toLocaleDateString(undefined, {
			year: 'numeric',
			month: 'short',
			day: 'numeric',
		});
	}

	/** Human label for a status slug. Falls back to the slug with
	 *  underscores replaced (matches StatusBadge.statusLabels behavior). */
	function labelFor(status: string): string {
		return statusLabels[status] ?? status.replace(/_/g, ' ');
	}
</script>

{#if latestStatusFlip}
	{@const { event, parsed } = latestStatusFlip}
	<aside class="status-transition-banner" role="status" aria-live="polite">
		<div class="status-transition-headline">
			<span class="status-transition-prefix">Status changed from</span>
			<StatusBadge status={parsed.prev} />
			<span class="status-transition-arrow" aria-hidden="true">→</span>
			<StatusBadge status={parsed.current} />
		</div>
		<div class="status-transition-meta">
			{#if event.event_date}
				<time datetime={event.event_date}>{formatEventDate(event.event_date)}</time>
			{/if}
			{#if event.created_by_username}
				<span class="status-transition-actor">by {event.created_by_username}</span>
			{/if}
		</div>
	</aside>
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
