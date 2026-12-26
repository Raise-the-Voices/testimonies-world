<!--
  StatisticsCard - the single primitive for every stat surface on the
  platform. Replaces StatCard, StatTile, and SkeletonStatItem with a
  discriminated `variant` prop.

    variant="section"   card chrome + title/meta header + children slot
    variant="kpi"       card chrome + value/label/hint, optional href
    variant="skeleton"  no chrome — centered two-line skeleton for the
                        inline stats-bar loading state

  Chrome (border, shadow, radius, padding, entrance animation,
  hover/focus, reduced-motion fallback) lives once on the `.card`
  class. Section and KPI both compose off it; skeleton does not, by
  design — it has to fit inside a divider-separated inline stats-bar
  on the home page, where card chrome would be wrong.

  The section variant animates in one of two ways, chosen by the
  caller: a load-time fade by default, or the scroll reveal when
  `revealIndex` is passed. The dashboard uses the default; the public
  statistics page opts in.

  All visuals are tokens: --color-*, --radius-card, --shadow-card,
  --transition-card, --skeleton-bg, --skeleton-bg-static. No raw
  hex / spacing / radius values (SYSTEM_RULES §4).
-->
<script lang="ts" module>
	export type StatisticsCardVariant = 'section' | 'kpi' | 'skeleton';

	export interface StatisticsCardSectionProps {
		variant: 'section';
		title: string;
		meta?: string;
		/**
		 * Opt in to the scroll-reveal entrance (the editorial register).
		 * The value is the card's position in the grid and drives the
		 * stagger delay. Leave it undefined and the card keeps the
		 * load-time fade instead — that is what the dashboard wants.
		 */
		revealIndex?: number;
		children?: import('svelte').Snippet;
	}

	export interface StatisticsCardKpiProps {
		variant: 'kpi';
		label: string;
		value: number | null;
		href?: string;
		hint?: string;
		/**
		 * When true, renders a skeleton bar inside the tile instead of
		 * the value. Currently unused by callers — the dashboard renders
		 * its loading state with `<Skeleton variant="rect">` directly —
		 * but kept for API parity with the prior StatTile component.
		 */
		loading?: boolean;
	}

	export interface StatisticsCardSkeletonProps {
		variant: 'skeleton';
	}

	export type StatisticsCardProps =
		| StatisticsCardSectionProps
		| StatisticsCardKpiProps
		| StatisticsCardSkeletonProps;
</script>

<script lang="ts">
	import Skeleton from './Skeleton.svelte';
	import { reveal } from './motion';

	let props: StatisticsCardProps = $props();

	// Localised to the kpi branch, but TS narrows `props` after the
	// discriminator check below so `props.value` is correctly typed
	// when we read it here.
	const displayValue = $derived.by<string | null>(() => {
		if (props.variant !== 'kpi') return null;
		const v = props.value;
		return v === null || v === undefined ? '-' : v.toLocaleString('en-US');
	});
</script>

{#snippet sectionBody(
	title: string,
	meta: string | undefined,
	children: import('svelte').Snippet | undefined
)}
	<header class="section-header">
		<h2>{title}</h2>
		{#if meta}<span class="section-meta">{meta}</span>{/if}
	</header>
	{@render children?.()}
{/snippet}

{#if props.variant === 'section'}
	{#if props.revealIndex !== undefined}
		<!-- The reveal owns the entrance here, so the load-time fade is
		     switched off (`.section-reveal`): a CSS animation outranks
		     the `[data-reveal]` opacity/transform rules and would pin
		     the card visible while it is still meant to be hidden. -->
		<article class="section section-reveal" use:reveal={{ index: props.revealIndex }}>
			{@render sectionBody(props.title, props.meta, props.children)}
		</article>
	{:else}
		<article class="section">
			{@render sectionBody(props.title, props.meta, props.children)}
		</article>
	{/if}
{:else if props.variant === 'kpi'}
	{#if props.href}
		<a
			class="kpi kpi-link"
			href={props.href}
			aria-label="{props.label}: {displayValue}"
		>
			<span class="kpi-value">{displayValue}</span>
			<span class="kpi-label">{props.label}</span>
			{#if props.hint}<span class="kpi-hint">{props.hint}</span>{/if}
		</a>
	{:else}
		<div class="kpi" aria-label="{props.label}: {displayValue}">
			{#if props.loading}
				<span class="kpi-skeleton" aria-hidden="true"></span>
			{:else}
				<span class="kpi-value">{displayValue}</span>
			{/if}
			<span class="kpi-label">{props.label}</span>
			{#if props.hint}<span class="kpi-hint">{props.hint}</span>{/if}
		</div>
	{/if}
{:else}
	<!-- variant === 'skeleton' — no card chrome. Lives inside an
	     inline stats-bar (see +page.svelte) where dividers separate
	     items. Matches the prior SkeletonStatItem geometry. -->
	<div class="skeleton-row" aria-hidden="true">
		<span class="skeleton-number">
			<Skeleton variant="text" width="3rem" />
		</span>
		<span class="skeleton-label">
			<Skeleton variant="text" width="4rem" />
		</span>
	</div>
{/if}

<style>
	/* A section is a heading over a list; a KPI is a number over a link. */
	.section {
		min-width: 0;
		animation: fadeSlideUp var(--motion-duration-enter) var(--motion-ease-editorial) both;
	}
	/* The scroll reveal replaces the load-time fade — see the template. */
	.section-reveal {
		animation: none;
	}
	.section-header {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: space-between;
		gap: 0 0.75rem;
		margin-bottom: 0.75rem;
	}
	.section-header h2 {
		margin: 0;
		font-size: 1.5rem;
	}
	.section-meta {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}

	.kpi {
		display: flex;
		flex-direction: column;
		min-width: 0;
		color: inherit;
		text-decoration: none;
	}
	.kpi-value {
		font-family: var(--font-serif);
		font-size: 2.4rem;
		font-weight: 700;
		line-height: 1.15;
	}
	.kpi-label {
		font-weight: 700;
	}
	.kpi-link .kpi-label {
		color: var(--color-primary);
		text-decoration: underline;
		text-underline-offset: 0.18em;
	}
	.kpi-link:hover .kpi-label {
		color: var(--color-primary-deep);
	}
	.kpi-hint {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.kpi-skeleton {
		display: block;
		width: 60%;
		height: 2.4rem;
		background: var(--skeleton-bg);
		border-radius: var(--radius-card);
		animation: skeleton-shimmer var(--motion-duration-shimmer) var(--motion-ease-loop) infinite;
	}

	.skeleton-row {
		display: flex;
		flex-direction: column;
	}

	@media (prefers-reduced-motion: reduce) {
		.section {
			animation: none;
		}
		.kpi-skeleton {
			animation: none;
			background: var(--skeleton-bg-static);
		}
	}
</style>
