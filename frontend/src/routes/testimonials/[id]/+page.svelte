<script lang="ts">
	import { base } from '$app/paths';
	import DateText from '$lib/DateText.svelte';
	import { reveal } from '$lib/motion';
	import { user } from '$lib/session';
	import { isEmptyAfterSanitization, safeText } from '$lib/testimonial-sanitize';
	import WorkflowActions from '$lib/WorkflowActions.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let currentUser = $derived(data.user ?? $user);

	// Replaced by the row a workflow step answers with, until the next load.
	let row = $derived(data.testimonial);
	// A damaged row must not put raw merge markers in front of readers.
	let t = $derived(
		row && {
			...row,
			title: safeText(row.title),
			summary: safeText(row.summary),
			narrative: safeText(row.narrative),
			outcome: safeText(row.outcome),
		},
	);

	const languages: Record<string, string> = {
		ar: 'Arabic',
		fa: 'Farsi',
		es: 'Spanish',
		fr: 'French',
	};
</script>

<svelte:head>
	{#if t}
		<title>{t.title || 'Testimonial'} — Testimonies.world</title>
		<meta name="description" content={t.summary || 'A documented testimonial.'} />
	{:else}
		<title>Testimonial — Testimonies.world</title>
	{/if}
</svelte:head>

<div class="testimonial-detail">
	<a href="{base}/testimonials" class="back-link">← Back to testimonials</a>

	{#if !t || isEmptyAfterSanitization(t)}
		<div class="error-state" role="alert">
			<h1>Testimonial not available</h1>
			<p>{data.error ?? 'This record is damaged. Please tell an administrator.'}</p>
			<a class="btn btn-secondary" href="{base}/testimonials">Return to list</a>
		</div>
	{:else}
		<article class="testimonial-text">
			<header class="testimonial-header" use:reveal={{ index: 0 }}>
				{#if t.public_location_display || t.country}
					<p class="muted">
						{t.public_location_display || t.country}{#if t.country && t.region && t.region !== t.public_location_display}, {t.region}{/if}
					</p>
				{/if}
				<h1 dir="auto">{t.title || 'Untitled testimonial'}</h1>
				{#if t.incident_date}
					<p class="muted">
						Incident on
						<DateText value={t.incident_date} />
					</p>
				{/if}
			</header>

			{#if t.summary}
				<section use:reveal={{ index: 1 }}>
					<h2>Summary</h2>
					<p class="testimonial-summary" dir="auto">{t.summary}</p>
				</section>
			{/if}

			{#if t.narrative}
				<section use:reveal={{ index: 2 }}>
					<h2>Narrative</h2>
					<p class="testimonial-narrative" dir="auto">{t.narrative}</p>
				</section>
			{/if}

			{#if t.outcome}
				<section use:reveal={{ index: 3 }}>
					<h2>Outcome</h2>
					<p class="testimonial-narrative" dir="auto">{t.outcome}</p>
				</section>
			{/if}

			<dl class="testimonial-meta" use:reveal={{ index: 4 }}>
				{#if t.source_visible && t.public_source_label}
					<dt>Source</dt>
					<dd dir="auto">{t.public_source_label}</dd>
				{/if}
				{#if t.verification_level}
					<dt>Verification</dt>
					<dd class="first-capital">{(t.verification_level ?? '').replace(/level_/g, '').replace(/_/g, ' ')}</dd>
				{/if}
				{#if t.published_at}
					<dt>Published</dt>
					<dd><DateText value={t.published_at} /></dd>
				{/if}
				{#if t.language && t.language !== 'en'}
					<dt>Language</dt>
					<dd>{languages[t.language] ?? t.language}</dd>
				{/if}
				{#if t.tags && t.tags.length > 0}
					<dt>Tags</dt>
					<dd>
						<ul class="testimonial-tags-list">
							{#each t.tags as tag (tag.id)}
								<li>{tag.name}</li>
							{/each}
						</ul>
					</dd>
				{/if}
			</dl>

			<WorkflowActions
				testimonial={t}
				currentUser={currentUser}
				onUpdated={(updated) => (row = updated)}
			/>

			{#if t.family_protected || t.contact_protected}
				<aside class="testimonial-privacy" aria-label="Privacy protections in effect" use:reveal={{ index: 5 }}>
					<h2>Privacy protections</h2>
					<ul>
						{#if t.family_protected}
							<li>
								Relatives should appear only by their role, such as “his sister”. Nothing replaces names automatically:
								a reviewer checks this before publication.
							</li>
						{/if}
						{#if t.contact_protected}
							<li>Contact details should not appear. A reviewer checks this too.</li>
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
	.testimonial-privacy h2 {
		margin: 0 0 0.4rem;
		font-size: 1.125rem;
	}
	.testimonial-privacy ul {
		margin: 0;
		padding-left: 1.2rem;
		list-style: disc;
	}
</style>
