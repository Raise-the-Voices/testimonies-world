<script lang="ts">
	/**
	 * PersonCard: one person in a grid (/persons cards view, the home page).
	 *
	 * The person comes first: their photograph, then their name. When no
	 * photograph has been shared the name itself takes the portrait's
	 * place, set large on deep teal, so nobody is shown as a grey icon.
	 * Status is a coloured dot plus the word, under the name.
	 *
	 * The card arrives by scrolling into view (the `reveal` action), not
	 * by a load-time animation (see $lib/motion.ts).
	 */
	import { base } from '$app/paths';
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
	let reportCount = $derived(Number(person.report_count) || 0);
	let place = $derived([person.rough_location, person.country].filter(Boolean).join(', '));
	let factLine = $derived.by(() => {
		const parts: string[] = [];
		if (formattedLastSeen) parts.push(`Last seen ${formattedLastSeen}`);
		if (reportCount > 0) parts.push(`${reportCount}\u00a0report${reportCount === 1 ? '' : 's'}`);
		return parts.join(', ');
	});
</script>

<article class="person-card" use:reveal={{ index }}>
	<div class="portrait card-portrait">
		<!-- Always underneath: it shows when there is no photo, and also
		     when a photo fails to load. -->
		<span class="portrait-name" aria-hidden="true">{person.name}</span>
		{#if person.profile_image_url}
			<MediaImage
				src={person.profile_image_url}
				alt=""
				loading="lazy"
				decoding="async"
				width="400"
				height="400"
			/>
		{/if}
	</div>

	<div class="card-body">
		<!-- One link per card; it is stretched over the whole card in CSS. -->
		<h3 class="card-name" class:card-name-hidden={!person.profile_image_url}>
			<a {href} aria-label="{person.name}{statusText ? `, ${statusText}` : ''}">{person.name}</a>
		</h3>
		{#if !person.profile_image_url}<p class="card-meta">No photo yet</p>{/if}
		{#if place}<p class="card-meta">{place}</p>{/if}
		{#if person.current_status}<StatusBadge status={person.current_status} />{/if}
		{#if factLine}<p class="card-meta card-facts">{factLine}</p>{/if}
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
	.person-card:focus-within {
		border-color: var(--color-primary);
		box-shadow: inset 0 0 0 3px #e0a13a;
	}

	.card-portrait {
		aspect-ratio: 1 / 1;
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
	/* The name is already the portrait; keep it for screen readers only. */
	.card-name-hidden {
		height: 0;
		overflow: hidden;
	}
	.card-name a {
		color: var(--color-text);
		text-decoration: none;
		outline: none;
	}
	.card-name a::after {
		content: '';
		position: absolute;
		inset: 0;
	}
	.person-card:hover .card-name a {
		text-decoration: underline;
		text-decoration-thickness: 2px;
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
