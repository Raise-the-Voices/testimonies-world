<!--
  StatsBar — inline platform-statistics row on the home page.

  Replaces the previous three-state block (loading / error / success)
  + ~70 lines of CSS that lived inline on +page.svelte. Owns the
  number/label geometry, the divider rules, the error state and the
  mobile breakpoint.

  Values render raw via item.value(); no toLocaleString.
-->
<script lang="ts">
	import Icon from './Icon.svelte';
	import StatisticsCard from './StatisticsCard.svelte';
	import { countUp } from './motion';

	export type StatItem = {
		label: string;
		value: () => number;
	};

	let {
		items,
		loading,
		error,
		onRetry,
	}: {
		items: StatItem[];
		loading: boolean;
		error: string | null;
		onRetry: () => void;
	} = $props();
</script>

{#if loading}
	<section class="stats-bar" aria-busy="true" aria-label="Loading platform statistics">
		{#each items as it (it.label)}
			<StatisticsCard variant="skeleton" />
		{/each}
	</section>
{:else if error}
	<section class="stats-bar stats-bar-error" role="alert" aria-label="Statistics unavailable">
		<div class="stats-error-content">
			<Icon name="help" size={18} />
			<span
				>Could not load platform statistics.
				<button type="button" class="stats-retry" onclick={onRetry}>Retry</button></span
			>
		</div>
	</section>
{:else}
	<section class="stats-bar" aria-label="Platform statistics">
		{#each items as it, i (it.label)}
			{#if i > 0}<span class="stat-divider" aria-hidden="true"></span>{/if}
			<div class="stat-item">
				<!-- The count-up writes into .stat-number-digits. The static
				     fallback carries the number for readers without
				     scripting; .sr-only carries it for screen readers, so
				     the value is announced once either way. -->
				<span class="stat-number">
					<span
						class="stat-number-digits"
						aria-hidden="true"
						style="min-width: {String(it.value()).length}ch"
						use:countUp={{ value: it.value(), when: 'visible' }}
					></span>
					<span class="stat-number-fallback" aria-hidden="true">{it.value()}</span>
					<span class="sr-only">{it.value()}</span>
				</span>
				<span class="stat-label">{it.label}</span>
			</div>
		{/each}
	</section>
{/if}

<style>
	.stats-bar {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 1rem 2rem;
		padding-block: 1.5rem;
	}
	.stat-item {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.stat-number {
		font-family: var(--font-serif);
		font-size: 2.25rem;
		font-weight: 700;
		line-height: 1.1;
		color: var(--color-primary);
		font-variant-numeric: tabular-nums;
	}
	/* The count-up writes into .stat-number-digits. Until scripting runs,
	   the static fallback shows the number. The slot reserves the final
	   width (min-width, set inline from the value) so the count causes no
	   layout shift. */
	.stat-number-digits {
		display: none;
	}
	@media (scripting: enabled) {
		.stat-number-fallback {
			display: none;
		}
		.stat-number-digits {
			display: inline-block;
		}
	}
	.stat-label {
		color: var(--color-text-muted);
	}
	.stat-divider {
		width: 1px;
		align-self: stretch;
		background: var(--color-border-light);
	}
	.stats-error-content {
		display: flex;
		align-items: center;
		gap: 0.5rem;
	}
	.stats-error-content :global(svg) {
		color: var(--color-danger);
	}
	.stats-retry {
		min-height: 44px;
		padding: 0 0.25rem;
		border: 0;
		background: none;
		color: var(--color-primary);
		font: inherit;
		font-weight: 700;
		text-decoration: underline;
		cursor: pointer;
	}

	@media (max-width: 640px) {
		.stats-bar {
			display: grid;
			grid-template-columns: 1fr 1fr;
		}
		.stat-divider {
			display: none;
		}
	}
</style>
