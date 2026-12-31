<!-- One testimonial in the lists. -->
<script lang="ts">
	import { base } from '$app/paths';
	import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';
	import DateText from '$lib/DateText.svelte';
	import { reveal } from '$lib/motion';
	import { statusLabel } from '$lib/statusPresentation';
	import { isEmptyAfterSanitization, safeText } from '$lib/testimonial-sanitize';

	interface Props {
		testimonial: TestimonialPublic;
		showStatus?: boolean;
		/** Position in the list, for the order of appearing. */
		index?: number;
	}
	let { testimonial: t, showStatus = false, index = 0 }: Props = $props();

	// A damaged row must not put raw merge markers in front of readers.
	let title = $derived(safeText(t.title));
	let summary = $derived(safeText(t.summary));
</script>

{#if !isEmptyAfterSanitization(t)}
<a class="testimonial-card" href="{base}/testimonials/{t.id}" use:reveal={{ index }}>
	{#if t.public_location_display || t.country}
		<p class="testimonial-card-location">
			{#if t.public_location_display}
				{t.public_location_display}
			{:else if t.country}
				{t.country}{#if t.region}, {t.region}{/if}
			{/if}
		</p>
	{/if}

	<h2 class="testimonial-card-title" dir="auto">
		{#if title}
			{title}
		{:else}
			{t.country || 'Untitled'} case
		{/if}
	</h2>

	{#if summary}
		<p class="testimonial-card-summary" dir="auto">{summary}</p>
	{/if}

	<dl class="testimonial-card-meta">
		{#if t.source_visible && t.public_source_label}
			<dt>Source</dt>
			<dd>{t.public_source_label}</dd>
		{/if}
		{#if t.incident_date}
			<dt>Incident</dt>
			<dd>
				<DateText value={t.incident_date} />
			</dd>
		{/if}
		{#if t.verification_level}
			<dt>Verification</dt>
			<dd class="testimonial-card-verification">{(t.verification_level ?? '').replace(/_/g, ' ').replace('level ', 'Level ')}</dd>
		{/if}
	</dl>

	{#if t.tags && t.tags.length > 0}
		<ul class="testimonial-card-tags" aria-label="Tags">
			{#each t.tags as tag (tag.id)}
				<li>{tag.name}</li>
			{/each}
		</ul>
	{/if}

	<footer class="testimonial-card-footer">
		{#if t.published_at}
			<span>Published <DateText value={t.published_at} /></span>
		{/if}
		{#if showStatus}
			<span class="badge badge-{t.status}">
				{statusLabel(t.status)}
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
