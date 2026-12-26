<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { getStatistics } from '$lib/api';
	import { handleApiError } from '$lib/api/handleError';
	import MediaImage from '$lib/MediaImage.svelte';
	import PersonCard from '$lib/PersonCard.svelte';
	import { reveal } from '$lib/motion';
	import type { PageData } from './$types';
	import type { Statistics } from '$lib/types';

	let { data }: { data: PageData } = $props();

	// Initial paint comes from +page.ts universal load.
	let stats: Statistics | null = $state(untrack(() => data.statistics));
	let statsLoading = $state(false);
	let statsError: string | null = $state(untrack(() => data.error));

	// The opening sentence is built from the same totals the statistics
	// page shows; a part whose count is zero is left out.
	let countryCount = $derived(Object.keys(stats?.by_country ?? {}).length);
	let missing = $derived(stats?.by_status?.disappeared ?? 0);
	let detained = $derived(stats?.by_status?.detained ?? 0);
	let released = $derived(stats?.by_status?.released ?? 0);

	let recent = $derived(data.recent.slice(0, 4));
	// Photographs lead the page. Cases without one are shown by name.
	let portraits = $derived(
		[...data.recent]
			.sort((a, b) => Number(Boolean(b.profile_image_url)) - Number(Boolean(a.profile_image_url)))
			.slice(0, 3),
	);

	const helpItems: { title: string; description: string }[] = [
		{
			title: 'Submit a case',
			description:
				'If you know of someone facing oppression, log in and submit their story.',
		},
		{
			title: 'Update existing cases',
			description: 'Add new reports with updated information as situations evolve.',
		},
		{
			title: 'Advocate',
			description:
				'Contact us to join as a casework volunteer and amplify documented cases.',
		},
		{
			title: 'Journalists and NGOs',
			description: 'Data exports available upon request for reporting and analysis.',
		},
	];

	async function loadStats() {
		statsLoading = true;
		statsError = null;
		try {
			stats = await getStatistics();
		} catch (e) {
			// Inline UI keeps its short, friendly copy. The toast
			// surfaces the actual server/network reason for diagnosis
			// — visible even if the user has scrolled past the
			// stats-bar.
			statsError = 'Could not load platform statistics.';
			handleApiError(e);
		} finally {
			statsLoading = false;
		}
	}

	// Initial paint comes from +page.ts universal load; no onMount refetch
	// needed for the landing page (read-only). loadStats() is kept available
	// for the Retry button.
</script>

<svelte:head>
	<title>Cases — RaisetheVoices.org</title>
	<meta
		name="description"
		content="Document and amplify the stories of people facing enforced disappearances, arbitrary detention, and statelessness. Person-centered casework for human rights volunteers."
	/>
	<meta property="og:title" content="Cases — Testimonies.world" />
	<meta
		property="og:description"
		content="Document and amplify the stories of people facing enforced disappearances, arbitrary detention, and statelessness."
	/>
	<meta property="og:type" content="website" />
</svelte:head>

<div class="home">
	<section class="hero full-bleed">
		<div class="hero-text">
			<h1>So that no one is forgotten</h1>
			<p class="hero-lead">
				We document people facing enforced disappearance, arbitrary detention, restricted rights
				and statelessness, and others who cannot turn to their own government for protection.
			</p>
			<div class="actions">
				<a href="{base}/persons" class="btn">Browse cases</a>
				<a href="{base}/submit" class="btn btn-secondary">Submit a case</a>
			</div>
		</div>
		{#if portraits.length === 3}
			<ul class="portraits" aria-label="People on record">
				{#each portraits as person (person.id)}
					<li>
						<a href="{base}/persons/{person.id}" class="portrait" aria-label={person.name}>
							<span class="portrait-name" aria-hidden="true">{person.name}</span>
							{#if person.profile_image_url}
								<MediaImage src={person.profile_image_url} alt="" loading="eager" width="480" height="480" />
							{/if}
						</a>
					</li>
				{/each}
			</ul>
		{/if}
	</section>

	{#if statsLoading}
		<p class="totals muted" role="status">Loading the latest numbers</p>
	{:else if statsError}
		<div class="totals-error" role="alert">
			<p>Could not load the latest numbers.</p>
			<button type="button" class="link-btn" onclick={loadStats}>Try again</button>
		</div>
	{:else if stats && stats.total > 0}
		<section class="totals-section" aria-label="Cases on record">
			<p class="totals">
				There are <strong>{stats.total} cases</strong> on record from {countryCount}
				{countryCount === 1 ? 'country' : 'countries'}.{#if missing > 0}{' '}<strong
						class="is-missing">{missing} {missing === 1 ? 'person has' : 'people have'} disappeared</strong
					>{/if}{#if detained > 0}{missing > 0 ? ', ' : ' '}{detained}
					{detained === 1 ? 'is' : 'are'} in detention{/if}{#if released > 0}{missing + detained > 0 ? ', and ' : ' '}<strong
						class="is-released">{released} {released === 1 ? 'has' : 'have'} been released</strong
					>{/if}{#if missing + detained + released > 0}.{/if}
				<a href="{base}/statistics">See the statistics</a>
			</p>
		</section>
	{/if}

	{#if recent.length > 0}
		<section class="recent">
			<div class="section-head">
				<h2>Recently updated</h2>
				<a href="{base}/persons" class="section-link">All cases</a>
			</div>
			<div class="cases-grid">
				{#each recent as person, i (person.id)}
					<PersonCard {person} index={i} />
				{/each}
			</div>
		</section>
	{/if}

	<section class="help full-bleed" use:reveal>
		<div class="help-intro">
			<h2>How you can help</h2>
			<p class="muted">
				Reports can be entered even in uncertain or incomplete form. The goal is a record that can
				grow over time as more becomes known.
			</p>
		</div>
		<dl class="help-list">
			{#each helpItems as item (item.title)}
				<div class="help-item">
					<dt>{item.title}</dt>
					<dd>{item.description}</dd>
				</div>
			{/each}
		</dl>
		<p class="principle">
			Freedom and due process are universal human rights, regardless of birthplace, race, religion,
			gender or language.
		</p>
	</section>
</div>

<style>
	/* The page starts and ends with a band, so it cancels main's padding. */
	.home {
		margin-block: calc(-1 * clamp(1.75rem, 4vw, 2.5rem)) calc(-1 * clamp(3rem, 6vw, 4.5rem));
	}

	.hero {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 2.5rem 3.5rem;
		padding-block: clamp(2rem, 5vw, 3rem);
		background: var(--color-bg-white);
		border-bottom: 1px solid var(--color-border-light);
	}
	.hero-text {
		flex: 1 1 340px;
		min-width: 0;
	}
	.hero h1 {
		margin: 0;
		font-size: clamp(2.4rem, 5vw, 3.5rem);
		line-height: 1.06;
	}
	.hero-lead {
		max-width: 520px;
		margin: 1.35rem 0 1.5rem;
		font-size: 1.1875rem;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
	}
	.portraits {
		flex: 1 1 340px;
		min-width: 0;
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 0.625rem;
	}
	.portraits li:first-child {
		grid-column: span 2;
		grid-row: span 2;
	}
	.portraits a {
		height: 100%;
		aspect-ratio: 1 / 1;
		border-radius: var(--radius-card);
	}
	.portraits .portrait-name {
		font-size: clamp(1rem, 1.7vw, 1.35rem);
	}
	.portraits li:first-child .portrait-name {
		padding: 1.25rem;
		font-size: clamp(1.6rem, 3.6vw, 2.6rem);
	}

	.totals-section,
	.totals-error,
	p.totals {
		padding-block: clamp(2.25rem, 5vw, 3.25rem);
	}
	.totals {
		margin: 0;
		max-width: 940px;
		font-family: var(--font-serif);
		font-size: clamp(1.4rem, 3vw, 2.1rem);
		line-height: 1.4;
	}
	.totals-section .totals {
		padding: 0;
	}
	.totals strong { color: var(--color-primary); }
	.totals .is-missing { color: var(--status-disappeared); }
	.totals .is-released { color: var(--status-released); }
	.totals a {
		font-family: 'PT Sans', sans-serif;
		font-size: 1.125rem;
		font-weight: 700;
		white-space: nowrap;
	}
	.totals-error p { margin: 0; }

	.recent {
		padding-bottom: clamp(2.5rem, 6vw, 4rem);
	}
	.help h2 {
		margin: 0;
		font-size: 1.75rem;
	}

	.help {
		display: flex;
		flex-wrap: wrap;
		gap: 1.75rem 4rem;
		padding-block: clamp(2.5rem, 6vw, 3.75rem);
		background: var(--color-bg-white);
		border-top: 1px solid var(--color-border-light);
	}
	.help-intro {
		flex: 1 1 280px;
		min-width: 0;
	}
	.help-intro p {
		max-width: 340px;
		margin: 0.75rem 0 0;
	}
	.help-list {
		flex: 2 1 460px;
		min-width: 0;
		margin: 0;
	}
	.help-item {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 1.5rem;
		padding: 1.1rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.help-item dt {
		flex: 1 1 180px;
		font-size: 1.125rem;
		font-weight: 700;
	}
	.help-item dd {
		flex: 2 1 280px;
		margin: 0;
	}
	.principle {
		flex: 1 0 100%;
		margin: 0;
		padding-top: 1.75rem;
		border-top: 1px solid var(--color-border-light);
		font-family: var(--font-serif);
		font-size: 1.25rem;
		line-height: 1.5;
	}
</style>
