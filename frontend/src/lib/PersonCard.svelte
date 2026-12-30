<script lang="ts">
	/**
	 * PersonCard, used on /persons (cards view): photo with the status over
	 * it, name, one line of facts, and a "View details" link.
	 *
	 * The card arrives by scrolling into view (the `reveal` action), not
	 * by a load-time animation — see $lib/motion.ts.
	 */
	import { base } from '$app/paths';
	import Icon from './Icon.svelte';
	import StatusBadge, { statusLabels } from './StatusBadge.svelte';
	import MediaImage from './MediaImage.svelte';
	import { formatMonthYear } from './dateFormat';
	import { reveal } from './motion';
	import type { Person } from '$lib/types';

	let {
		person,
		index = 0,
	}: {
		person: Person;
		/** Position in the grid. Drives the reveal stagger. */
		index?: number;
	} = $props();

	let href = $derived(`${base}/persons/${person.id}`);
	// The accessible name must contain the visible status text (WCAG 2.5.3).
	let statusText = $derived(
		person.current_status
			? (statusLabels[person.current_status] ?? person.current_status)
			: '',
	);
	let formattedLastSeen = $derived(formatMonthYear(person.last_known_date));
	let hasReportCount = $derived(Number(person.report_count) > 0);

	// The line under the name: "Country · Last seen DATE · N reports"
	let metaLine = $derived.by(() => {
		const parts: string[] = [];
		if (person.country) parts.push(person.country);
		if (formattedLastSeen) parts.push(`Last seen ${formattedLastSeen}`);
		if (hasReportCount) {
			parts.push(
				`${person.report_count} report${person.report_count === 1 ? '' : 's'}`,
			);
		}
		return parts;
	});
</script>

<article class="person-card" use:reveal={{ index }}>
	<a class="portrait card-media" {href} aria-label="View details for {person.name}{statusText ? `, ${statusText}` : ''}">
		{#if person.profile_image_url}
			<MediaImage
				src={person.profile_image_url}
				alt={person.name}
				loading="lazy"
				decoding="async"
				width="400"
				height="400"
			/>
		{:else}
			<div class="card-media-placeholder" aria-hidden="true">
				<Icon name="people" size={36} />
			</div>
		{/if}
		{#if person.current_status}
			<span class="card-media-overlay">
				<StatusBadge status={person.current_status} />
			</span>
		{/if}
	</a>

	<div class="card-body">
		<h2 class="card-name"><a {href} dir="auto">{person.name}</a></h2>

		{#if metaLine.length > 0}
			<p class="card-meta">
				{#each metaLine as part, i (i)}{#if i > 0}<span aria-hidden="true">{" · "}</span>{/if}<bdi>{part}</bdi>{/each}
			</p>
		{/if}

		<a class="card-cta" {href}>
			<span>View details</span>
			<span class="card-cta-arrow"><Icon name="arrow-right" size={16} /></span>
		</a>
	</div>
</article>

<style>
	.person-card {
		position: relative;
		display: flex;
		flex-direction: column;
		min-width: 0;
		background: var(--color-bg-white);
		border: 1px solid var(--color-border-light);
		border-radius: var(--radius-card);
		overflow: hidden;
		/* Perf: keep layout, style and paint work inside this card, and
		   skip cards below the fold until they are near the viewport. */
		contain: layout style paint;
		content-visibility: auto;
		contain-intrinsic-size: auto 380px;
		transition: border-color var(--transition-card);
	}
	.person-card:hover {
		border-color: var(--color-primary);
	}
	.card-media {
		aspect-ratio: 1 / 1;
	}
	.card-media-placeholder {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		color: var(--color-text-light);
	}
	.card-media-overlay {
		position: absolute;
		left: 0.5rem;
		bottom: 0.5rem;
		padding: 0.15rem 0.6rem;
		border-radius: var(--radius-control);
		background: var(--color-bg-white);
	}
	.card-body {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 0.2rem;
		padding: 0.9rem 1rem 1.1rem;
	}
	.card-name {
		margin: 0;
		max-width: 100%;
		font-family: var(--font-serif);
		font-size: 1.25rem;
		line-height: 1.25;
		overflow-wrap: anywhere;
	}
	.card-name a {
		color: var(--color-text);
		text-decoration: none;
	}
	.card-name a:hover {
		text-decoration: underline;
		text-decoration-thickness: 2px;
	}
	.card-cta {
		display: inline-flex;
		align-items: center;
		gap: 0.4rem;
		min-height: 44px;
		margin-top: auto;
		font-weight: 700;
	}
	.card-cta-arrow {
		display: inline-flex;
	}
	.card-meta {
		margin: 0;
		font-size: 0.94rem;
		line-height: 1.45;
		color: var(--color-text-muted);
		overflow-wrap: anywhere;
	}

	@media (prefers-reduced-motion: reduce) {
		.person-card {
			transition: none;
		}
	}
</style>
