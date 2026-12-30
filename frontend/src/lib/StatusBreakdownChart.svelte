<!--
  StatusBreakdownChart - horizontal stacked-bar visualization of the
  platform's case status counts.

  Pure SVG, no animation beyond the parent card entrance (per the
  "human-first & practical" brief - the data is the story, not the
  motion). Each segment is a <rect> with a <title> for screen-reader
  text; the whole chart has role="img" + aria-label so AT users get
  a single label describing what's shown.
-->
<script lang="ts">
	import { STATUS_VALUES, statusLabels, type StatusValue } from './StatusBadge.svelte';

	interface Props {
		/** Map of status -> count. Missing keys are treated as 0. */
		counts: Partial<Record<StatusValue, number>>;
	}

	let { counts }: Props = $props();

	// The colours of the status labels. Statuses that share one keep their own
	// row in the legend.
	const COLORS: Partial<Record<StatusValue, StatusValue>> = {
		ongoing_enforced_disappearance: 'disappeared',
		found_alive: 'released',
		found_dead: 'deceased',
		case_closed: 'unknown',
		other: 'unknown',
	};
	const SEGMENTS = STATUS_VALUES.map((key) => ({
		key,
		label: statusLabels[key],
		color: `var(--status-${COLORS[key] ?? key})`,
	}));

	const total = $derived(
		Object.values(counts).reduce<number>((sum, n) => sum + (n ?? 0), 0),
	);

	// Each segment width is (count / total) * 100, expressed as a
	// percentage of the bar's full viewBox width (100 units).
	type SegmentLayout = { key: StatusValue; label: string; color: string; count: number; width: number; offset: number };
	const segments = $derived.by<SegmentLayout[]>(() => {
		if (total === 0) return [];
		let offset = 0;
		const layout: SegmentLayout[] = [];
		for (const seg of SEGMENTS) {
			const count = counts[seg.key] ?? 0;
			if (count === 0) continue;
			const width = (count / total) * 100;
			layout.push({ ...seg, count, width, offset });
			offset += width;
		}
		return layout;
	});
</script>

{#if total === 0}
	<p class="chart-empty">No published cases yet.</p>
{:else}
	<div class="chart-wrap" role="img" aria-label="Case status breakdown: {total} total cases">
		<svg
			class="chart-svg"
			viewBox="0 0 100 12"
			preserveAspectRatio="none"
			xmlns="http://www.w3.org/2000/svg"
		>
			{#each segments as seg (seg.key)}
				<rect
					x={seg.offset}
					y="0"
					width={seg.width}
					height="12"
					style="fill: {seg.color}"
				>
					<title>{seg.count} {seg.label.toLowerCase()} ({Math.round(seg.width)}%)</title>
				</rect>
			{/each}
		</svg>

		<ul class="chart-legend">
			{#each segments as seg (seg.key)}
				<li class="legend-item">
					<span class="legend-swatch" style="background: {seg.color}" aria-hidden="true"></span>
					<span class="legend-label">{seg.label}</span>
					<span class="legend-count">{seg.count}</span>
				</li>
			{/each}
		</ul>
	</div>
{/if}

<style>
	.chart-wrap {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}
	.chart-svg {
		width: 100%;
		height: 14px;
		display: block;
		border-radius: 2px;
		overflow: hidden;
	}
	/* A hairline between segments, so neighbours never merge. */
	.chart-svg rect {
		stroke: var(--color-bg-white);
		stroke-width: 2px;
		vector-effect: non-scaling-stroke;
	}
	.chart-empty {
		margin: 0;
		color: var(--color-text-muted);
	}
	.chart-legend {
		margin: 0;
		padding: 0;
	}
	.legend-item {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		padding: 0.5rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.legend-swatch {
		flex: none;
		width: 12px;
		height: 12px;
		border-radius: 2px;
	}
	.legend-label {
		flex: 1;
		min-width: 0;
	}
	.legend-count {
		font-weight: 700;
		font-variant-numeric: tabular-nums;
	}
</style>
