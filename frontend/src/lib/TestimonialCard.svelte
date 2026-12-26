<script lang="ts">
	import { base } from '$app/paths';
	import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';
	import { isEmptyAfterSanitization, safeText, safeTextOr } from '$lib/testimonial-sanitize';
	import { sanitizeText } from '$lib/sanitize';
	import { statusLabel } from '$lib/statusPresentation';
	import { reveal } from '$lib/motion';

	/**
	 * One-testimonial card for the public list and the "My drafts"
	 * and "Review queue" tabs. Renders only fields from the
	 * `TestimonialPublic` serializer — the backend never sends
	 * `source_encrypted` / `precise_location_encrypted` to the public
	 * surface, so we don't have to worry about accidentally rendering
	 * ciphertext here. The `source_visible` boolean is the server-
	 * computed mask: when `false` (the row's `source_visibility`
	 * is `hidden`) the source descriptor is omitted entirely.
	 *
	 * Defensive text rendering (see lib/testimonial-sanitize.ts):
	 * every text field is run through `safeText()` so a row containing
	 * raw Git conflict markers (<<<<<<< / ======= / >>>>>>>) or other
	 * corruption never renders that text verbatim. If the row is so
	 * corrupted that EVERY display field is empty after sanitisation,
	 * the card renders nothing at all — the list page hides it via
	 * `{#if !isEmpty}`. This is the post-validation safety net for
	 * rows that pre-date the client-side form validation gate.
	 */

	interface Props {
		testimonial: TestimonialPublic;
		showStatus?: boolean;
		/** Position in the grid. Drives the reveal stagger. */
		index?: number;
	}

	let { testimonial, showStatus = false, index = 0 }: Props = $props();

	const safeTitle = $derived(sanitizeText(safeText(testimonial.title)));
	const safeSummary = $derived(sanitizeText(safeText(testimonial.summary)));
	const safeCountry = $derived(sanitizeText(safeText(testimonial.country)));
	const safeRegion = $derived(sanitizeText(safeText(testimonial.region)));
	const safeLocationDisplay = $derived(sanitizeText(safeText(testimonial.public_location_display)));
	const safeSourceLabel = $derived(sanitizeText(safeText(testimonial.public_source_label)));

	const isEmpty = $derived(
		isEmptyAfterSanitization({
			title: testimonial.title,
			summary: testimonial.summary,
			country: testimonial.country,
			public_location_display: testimonial.public_location_display,
		})
	);

	const publishedLabel = $derived(
		testimonial.published_at
			? new Date(testimonial.published_at).toLocaleDateString(undefined, {
					year: 'numeric',
					month: 'short',
					day: 'numeric',
				})
			: ''
	);
</script>

{#if !isEmpty}
	<a class="testimonial-card record" href="{base}/testimonials/{testimonial.id}" use:reveal={{ index }}>
		<div class="record-side muted">
			{#if safeLocationDisplay}
				<span>{safeLocationDisplay}</span>
			{:else if safeCountry}
				<span>{safeCountry}{#if safeRegion}, {safeRegion}{/if}</span>
			{/if}
			{#if testimonial.incident_date}
				<time datetime={testimonial.incident_date ?? ''}>
					{new Date(testimonial.incident_date ?? '').toLocaleDateString(undefined, {
						year: 'numeric',
						month: 'short',
						day: 'numeric',
					})}
				</time>
			{/if}
			{#if showStatus}
				<span class="badge badge-{testimonial.status}">{statusLabel(testimonial.status)}</span>
			{/if}
		</div>

		<div class="record-main">
			<h2 class="testimonial-card-title">
				{#if safeTitle}
					{safeTitle}
				{:else}
					{safeCountry || 'Untitled'} case
				{/if}
			</h2>
			{#if safeSummary}
				<p class="testimonial-card-summary">{safeSummary}</p>
			{/if}
			<p class="testimonial-card-facts">
				{#if testimonial.source_visible && safeSourceLabel}<span>{safeSourceLabel}</span>{/if}
				{#if testimonial.verification_level}
					<span class="testimonial-card-verification"
						>{(testimonial.verification_level ?? '').replace(/_/g, ' ').replace('level ', 'Level ')}</span
					>
				{/if}
				{#if publishedLabel}
					<time datetime={testimonial.published_at ?? ''}>Published {publishedLabel}</time>
				{/if}
				{#each testimonial.tags ?? [] as tag (tag.id)}
					<span>{sanitizeText(safeText(tag.name))}</span>
				{/each}
			</p>
		</div>
	</a>
{/if}

<style>
	.testimonial-card {
		color: inherit;
		text-decoration: none;
		/* Keep layout, style and paint work inside this entry. */
		contain: layout style;
	}
	.testimonial-card-title {
		margin: 0;
		font-size: 1.5rem;
		text-decoration: underline;
		text-decoration-thickness: 1px;
		text-underline-offset: 0.18em;
	}
	.testimonial-card:hover .testimonial-card-title {
		color: var(--color-primary);
	}
	.testimonial-card-summary {
		max-width: 660px;
		font-family: var(--font-serif);
		font-size: 1.125rem;
		line-height: 1.55;
		display: -webkit-box;
		-webkit-line-clamp: 4;
		line-clamp: 4;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.testimonial-card-facts {
		display: flex;
		flex-wrap: wrap;
		gap: 0 1rem;
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.testimonial-card-verification::first-letter {
		text-transform: uppercase;
	}
</style>
