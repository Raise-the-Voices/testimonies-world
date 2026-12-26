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
	import { STATUS_VALUES, type StatusValue } from './StatusBadge.svelte';

	interface Props {
		/** Map of status -> count. Missing keys are treated as 0. */
		counts: Partial<Record<StatusValue, number>>;
		/** A tall bar with large numbers, for the statistics page. */
		large?: boolean;
	}

	let { counts, large = false }: Props = $props();

	// Order and labels. The order is locked so the bar reads the same across
	// reloads, with `unknown` last: it is the catch-all, not the story. The
	// colours are the same --status-* tokens the status labels use, so a
	// status has one colour everywhere.
	const SEGMENTS: Array<{
		key: StatusValue;
		label: string;
		color: string;
	}> = [
		{ key: 'detained',           label: 'Detained',           color: 'var(--status-detained)' },
		{ key: 'disappeared',        label: 'Disappeared',        color: 'var(--status-disappeared)' },
		{ key: 'restricted_movement', label: 'Restricted movement', color: 'var(--status-restricted_movement)' },
		{ key: 'rights_restricted',   label: 'Rights restricted',   color: 'var(--status-rights_restricted)' },
		{ key: 'stateless',          label: 'Stateless',          color: 'var(--status-stateless)' },
		{ key: 'released',           label: 'Released',           color: 'var(--status-released)' },
		{ key: 'deceased',           label: 'Deceased',           color: 'var(--status-deceased)' },
		{ key: 'unknown',            label: 'Unknown',            color: 'var(--status-unknown)' },
	];
	// Silence the "unused import" lint for STATUS_VALUES - we use it as
	// a type-source via StatusValue, but the explicit reference keeps
	// the dependency honest if anyone reorders the segments list.
	void STATUS_VALUES;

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
	<div class="chart-wrap" class:large role="img" aria-label="Case status breakdown: {total} total cases">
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

	.large .chart-svg {
		height: clamp(44px, 7vw, 72px);
	}
	.large .chart-legend {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
		gap: 1rem 1.25rem;
	}
	.large .legend-item {
		flex-wrap: wrap;
		align-content: flex-start;
		gap: 0 0.5rem;
		padding: 0;
		border: 0;
	}
	.large .legend-count {
		order: -1;
		flex: 1 0 100%;
		font-family: var(--font-serif);
		font-size: 2.1rem;
		line-height: 1.25;
	}
</style>
