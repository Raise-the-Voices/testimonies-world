<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { user } from '$lib/session';
	import { safeText, isEmptyAfterSanitization } from '$lib/testimonial-sanitize';
	import { sanitizeText } from '$lib/sanitize';
	import { reveal } from '$lib/motion';
	import WorkflowActions from '$lib/WorkflowActions.svelte';
	import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let currentUser = $derived(data.user ?? $user);

	// Live testimonial state — seeded from SSR but mutable so
	// WorkflowActions can hand back a refreshed row via onUpdated().
	// The derived `t` mirrors this state for the rest of the page.
	type WorkflowFields = {
		readonly created_by?: number | null;
		readonly submitted_at?: string | null;
		readonly reviewed_at?: string | null;
		readonly approved_at?: string | null;
		readonly archived_at?: string | null;
	};
	type TestimonialWithWorkflow = TestimonialPublic & WorkflowFields;
	let liveTestimonial = $state(untrack(() =>
		data.testimonial as unknown as TestimonialWithWorkflow | null,
	));
	$effect(() => {
		// Re-sync if SSR re-runs (cross-route nav back to this id).
		liveTestimonial = data.testimonial as unknown as TestimonialWithWorkflow | null;
	});

	const t = $derived(liveTestimonial);

	// Sanitise every text field at the boundary. A row whose
	// `title` is literal git conflict text would otherwise render
	// that text on the public detail page; safeText() strips
	// conflict markers and returns '' if the field is wholly corrupt.
	// The page then shows a clear 'not available' panel instead of
	// misleading content.
	//
	// `sanitizeText()` is run AFTER `safeText()` as defence-in-depth
	// against stored XSS (audit item M14): any HTML / script that
	// sneaks past server-side validation is stripped here. Svelte's
	// `{value}` interpolation already escapes, so this layer is
	// belt-and-braces — but it pins the safety contract at the
	// rendering boundary and survives a future migration to
	// `{@html}` or Markdown rendering.
	const safeTitle = $derived(sanitizeText(safeText(t?.title)));
	const safeSummary = $derived(sanitizeText(safeText(t?.summary)));
	const safeNarrative = $derived(sanitizeText(safeText(t?.narrative)));
	const safeOutcome = $derived(sanitizeText(safeText(t?.outcome)));
	const safeCountry = $derived(sanitizeText(safeText(t?.country)));
	const safeRegion = $derived(sanitizeText(safeText(t?.region)));
	const safeLocationDisplay = $derived(sanitizeText(safeText(t?.public_location_display)));
	const safeSourceLabel = $derived(sanitizeText(safeText(t?.public_source_label)));
	const isRowCorrupt = $derived(
		!!t && isEmptyAfterSanitization({
			title: t.title,
			summary: t.summary,
			country: t.country,
			public_location_display: t.public_location_display,
		})
	);

	function formatDate(iso: string | null | undefined): string {
		if (!iso) return '';
		return new Date(iso).toLocaleDateString(undefined, {
			year: 'numeric',
			month: 'long',
			day: 'numeric',
		});
	}
</script>

<svelte:head>
	{#if t && !isRowCorrupt}
		<title>{safeTitle || 'Testimonial'} — Testimonies.world</title>
		<meta name="description" content={safeSummary || 'A documented testimonial.'} />
	{:else}
		<title>Testimonial — Testimonies.world</title>
	{/if}
</svelte:head>

<div class="testimonial-detail">
	<a href="{base}/testimonials" class="back-link">← Back to testimonials</a>

	{#if data.error || !t || isRowCorrupt}
		<div class="error-state" role="alert">
			<h1>Testimonial not available</h1>
			<p>
				{data.error
					? data.error
					: isRowCorrupt
						? 'This testimonial record appears to be corrupted or empty. Please contact the audit team to investigate.'
						: 'This testimonial could not be loaded.'}
			</p>
			<a class="btn btn-secondary" href="{base}/testimonials">Return to list</a>
		</div>
	{:else}
		<article class="testimonial-text">
			<header class="testimonial-header" use:reveal={{ index: 0 }}>
				{#if safeLocationDisplay || safeCountry}
					<p class="muted">
						{safeLocationDisplay || safeCountry}{#if safeCountry && safeRegion && safeRegion !== safeLocationDisplay}, {safeRegion}{/if}
					</p>
				{/if}
				<h1>{safeTitle || 'Untitled testimonial'}</h1>
				{#if t.incident_date}
					<p class="muted">
						Incident on
						<time datetime={t.incident_date}>{formatDate(t.incident_date)}</time>
					</p>
				{/if}
			</header>

			{#if safeSummary}
				<section use:reveal={{ index: 1 }}>
					<h2>Summary</h2>
					<p class="testimonial-summary">{safeSummary}</p>
				</section>
			{/if}

			{#if safeNarrative}
				<section use:reveal={{ index: 2 }}>
					<h2>Narrative</h2>
					<p class="testimonial-narrative">{safeNarrative}</p>
				</section>
			{/if}

			{#if safeOutcome}
				<section use:reveal={{ index: 3 }}>
					<h2>Outcome</h2>
					<p class="testimonial-narrative">{safeOutcome}</p>
				</section>
			{/if}

			<dl class="testimonial-meta" use:reveal={{ index: 4 }}>
				{#if t.source_visible && safeSourceLabel}
					<dt>Source</dt>
					<dd>{safeSourceLabel}</dd>
				{/if}
				{#if t.verification_level}
					<dt>Verification</dt>
					<dd class="first-capital">{(t.verification_level ?? '').replace(/level_/g, '').replace(/_/g, ' ')}</dd>
				{/if}
				{#if t.published_at}
					<dt>Published</dt>
					<dd>{formatDate(t.published_at)}</dd>
				{/if}
				{#if t.language && t.language !== 'en'}
					<dt>Language</dt>
					<dd>{t.language}</dd>
				{/if}
				{#if t.tags && t.tags.length > 0}
					<dt>Tags</dt>
					<dd>
						<ul class="testimonial-tags-list">
							{#each t.tags as tag (tag.id)}
								<li>{safeText(tag.name)}</li>
							{/each}
						</ul>
					</dd>
				{/if}
			</dl>

			<!-- Workflow action bar — role-aware state-machine
			     controls. Rendered just above the privacy aside per
			     the design proposal. The component self-hides when
			     there's nothing actionable for the current viewer. -->
			<WorkflowActions
				testimonial={t}
				currentUser={currentUser}
				onUpdated={(row) => {
					liveTestimonial = row;
				}}
			/>

			{#if t.family_protected || t.contact_protected}
				<aside class="testimonial-privacy" aria-label="Privacy protections in effect" use:reveal={{ index: 5 }}>
					<h3>Privacy protections</h3>
					<ul>
						{#if t.family_protected}
							<li>Family member identities are replaced with role labels throughout.</li>
						{/if}
						{#if t.contact_protected}
							<li>Contact details are withheld.</li>
						{/if}
					</ul>
				</aside>
			{/if}
		</article>
	{/if}
</div>

<style>
	.testimonial-header {
		margin-bottom: 1.75rem;
	}
	.testimonial-header h1 {
		max-width: 760px;
		margin: 0;
		font-size: clamp(2.2rem, 5vw, 3.5rem);
		line-height: 1.08;
	}
	.testimonial-header p {
		margin: 0.5rem 0;
	}
	.testimonial-text {
		max-width: 680px;
	}
	.testimonial-summary,
	.testimonial-narrative {
		margin: 0;
		font-family: var(--font-serif);
		white-space: pre-line;
		overflow-wrap: anywhere;
	}
	.testimonial-summary {
		font-size: 1.375rem;
		line-height: 1.5;
	}
	.testimonial-narrative {
		font-size: 1.1875rem;
		line-height: 1.65;
	}
	.testimonial-text h2 {
		margin: 2rem 0 0.6rem;
	}
	.testimonial-meta {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		gap: 0.5rem 1.75rem;
		margin: 2rem 0;
		padding-top: 1.25rem;
		border-top: 1px solid var(--color-border-light);
	}
	.testimonial-meta dt {
		color: var(--color-text-muted);
	}
	.testimonial-meta dd {
		margin: 0;
	}
	.testimonial-tags-list {
		display: flex;
		flex-wrap: wrap;
		gap: 0 1rem;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.first-capital::first-letter {
		text-transform: uppercase;
	}
	.testimonial-privacy {
		padding: 0.9rem 1.1rem;
		border-radius: var(--radius-card);
		background: var(--color-surface);
	}
	.testimonial-privacy h3 {
		margin: 0 0 0.4rem;
		font-size: 1.125rem;
	}
	.testimonial-privacy ul {
		margin: 0;
		padding-left: 1.2rem;
		list-style: disc;
	}
</style>
