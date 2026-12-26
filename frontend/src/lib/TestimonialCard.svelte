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
	<a class="testimonial-card" href="{base}/testimonials/{testimonial.id}" use:reveal={{ index }}>
		{#if safeLocationDisplay || safeCountry}
			<p class="testimonial-card-location">
				{#if safeLocationDisplay}
					{safeLocationDisplay}
				{:else if safeCountry}
					{safeCountry}{#if safeRegion}, {safeRegion}{/if}
				{/if}
			</p>
		{/if}

		<h3 class="testimonial-card-title">
			{#if safeTitle}
				{safeTitle}
			{:else}
				{safeCountry || 'Untitled'} case
			{/if}
		</h3>

		{#if safeSummary}
			<p class="testimonial-card-summary">{safeSummary}</p>
		{/if}

		<dl class="testimonial-card-meta">
			{#if testimonial.source_visible && safeSourceLabel}
				<dt>Source</dt>
				<dd>{safeSourceLabel}</dd>
			{/if}
			{#if testimonial.incident_date}
				<dt>Incident</dt>
				<dd>
					<time datetime={testimonial.incident_date ?? ''}>
						{new Date(testimonial.incident_date ?? '').toLocaleDateString(undefined, {
							year: 'numeric',
							month: 'short',
							day: 'numeric',
						})}
					</time>
				</dd>
			{/if}
			{#if testimonial.verification_level}
				<dt>Verification</dt>
				<dd class="testimonial-card-verification">{(testimonial.verification_level ?? '').replace(/_/g, ' ').replace('level ', 'Level ')}</dd>
			{/if}
		</dl>

		{#if testimonial.tags && testimonial.tags.length > 0}
			<ul class="testimonial-card-tags" aria-label="Tags">
				{#each testimonial.tags as tag (tag.id)}
					<li>{sanitizeText(safeText(tag.name))}</li>
				{/each}
			</ul>
		{/if}

		<footer class="testimonial-card-footer">
			{#if publishedLabel}
				<time datetime={testimonial.published_at ?? ''}>Published {publishedLabel}</time>
			{/if}
			{#if showStatus}
				<span class="badge badge-{testimonial.status}">
					{statusLabel(testimonial.status)}
				</span>
			{/if}
		</footer>
	</a>
{/if}

<style>
	.testimonial-card {
		display: flex;
		flex-direction: column;
		gap: 0.6rem;
		color: inherit;
		text-decoration: none;
		/* Keep layout, style and paint work inside this entry. */
		contain: layout style;
	}
	.testimonial-card-location {
		margin: 0;
		color: var(--color-text-muted);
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
		margin: 0;
		font-family: var(--font-serif);
		font-size: 1.125rem;
		line-height: 1.55;
		display: -webkit-box;
		-webkit-line-clamp: 4;
		line-clamp: 4;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.testimonial-card-meta {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		gap: 0.15rem 1.25rem;
		margin: 0;
	}
	.testimonial-card-meta dt {
		font-weight: 400;
		color: var(--color-text-muted);
	}
	.testimonial-card-meta dd {
		margin: 0;
	}
	.testimonial-card-verification::first-letter {
		text-transform: uppercase;
	}
	.testimonial-card-tags,
	.testimonial-card-footer {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.25rem 1rem;
		margin: 0;
		padding: 0;
		list-style: none;
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
</style>
