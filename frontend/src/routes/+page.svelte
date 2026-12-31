<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { getPersons, getStatistics } from '$lib/api';
	import { handleApiError } from '$lib/api/handleError';
	import MediaImage from '$lib/MediaImage.svelte';
	import StatsBar from '$lib/StatsBar.svelte';
	import { reveal } from '$lib/motion';
	import { isVolunteer } from '$lib/session';
	import type { PageData } from './$types';
	import type { Person, Statistics } from '$lib/types';

	let { data }: { data: PageData } = $props();

	// Initial paint comes from +page.ts universal load.
	let stats: Statistics | null = $state(untrack(() => data.statistics));
	let statsLoading = $state(false);
	let statsError: string | null = $state(untrack(() => data.error));

	type Counter = {
		label: string;
		value: () => number;
	};
	const counters: Counter[] = [
		{ label: 'Cases', value: () => stats?.total ?? 0 },
		{
			label: 'Countries',
			value: () => Object.keys(stats?.by_country ?? {}).length,
		},
		{
			label: 'Detained',
			value: () => stats?.by_status?.detained ?? 0,
		},
		{
			label: 'Disappeared, incl. alleged',
			value: () =>
				(stats?.by_status?.disappeared ?? 0) +
				(stats?.by_status?.ongoing_enforced_disappearance ?? 0),
		},
	];

	// Loaded after the page is on screen, so a slow case list never holds the
	// page back. `null` means still loading; the space is reserved meanwhile.
	let latest = $state<Person[] | null>(null);
	// Photographs lead the page. Cases without one are shown by name.
	let portraits = $derived(
		[...(latest ?? [])]
			.sort((a, b) => Number(Boolean(b.profile_image_url)) - Number(Boolean(a.profile_image_url)))
			.slice(0, 3),
	);

	const team = $derived(isVolunteer(data.user));
	const CONTACT = { href: 'https://raisethevoices.org', label: 'Contact us at RaisetheVoices.org' };
	const helpItems = $derived([
		{
			title: 'Submit a case',
			description: 'If you know of someone facing oppression, a volunteer can record their story.',
			link: team ? { href: `${base}/submit`, label: 'Submit a case' } : CONTACT,
		},
		{
			title: 'Update existing cases',
			description: 'Volunteers add new reports as situations evolve.',
			link: team ? { href: `${base}/watchdog`, label: 'See cases that need news' } : null,
		},
		{
			title: 'Advocate',
			description: 'Join as a casework volunteer and amplify documented cases.',
			link: team ? null : CONTACT,
		},
		{
			title: 'Journalists and NGOs',
			description: 'Data exports are available upon request for reporting and analysis.',
			link: CONTACT,
		},
	]);

	onMount(async () => {
		try {
			latest = (await getPersons({ ordering: '-updated_at' })).results ?? [];
		} catch {
			// The portraits are an extra: the page is complete without them.
			latest = [];
		}
	});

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
	// needed for the totals. loadStats() is kept available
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
			<h1>Testimonies.world — person-centered casework for people facing oppression</h1>
			<p>
				Documenting cases of people facing oppression — enforced disappearances, arbitrary
				detention, restricted rights, statelessness, and other situations where people cannot
				turn to their own government for protection.
			</p>
			<p>
				We anchor reports, track cases, and coordinate advocacy so that no one is forgotten.
				Reports can be entered even in uncertain or incomplete form — the goal is to create a
				record that can grow over time as more information becomes available.
			</p>
			<p>
				Based on the principle that freedom and due process are universal human rights,
				regardless of birthplace, race, religion, gender, or language.
			</p>
			<div class="actions">
				<a href="{base}/persons" class="btn">Browse Cases</a>
				<a href="{base}/statistics" class="btn btn-secondary">View Statistics</a>
			</div>
		</div>
		{#if portraits.length === 3}
			<ul class="portraits" aria-label="People on record">
				{#each portraits as person (person.id)}
					<li>
						<a href="{base}/persons/{person.id}" class="portrait" aria-label={person.name}>
							<span class="portrait-name" aria-hidden="true" dir="auto">{person.name}</span>
							{#if person.profile_image_url}
								<MediaImage src={person.profile_image_url} alt="" loading="eager" width="480" height="480" />
							{/if}
						</a>
					</li>
				{/each}
			</ul>
		{:else if latest === null}
			<ul class="portraits" aria-hidden="true">
				{#each [0, 1, 2] as i (i)}<li><span class="portrait portrait-waiting"></span></li>{/each}
			</ul>
		{/if}
	</section>

	{#if statsLoading || statsError || (stats && stats.total > 0)}
		<StatsBar items={counters} loading={statsLoading} error={statsError} onRetry={loadStats} />
	{/if}

	<section class="help full-bleed" use:reveal>
		<div class="help-intro">
			<h2>How to help</h2>
			<p class="muted">Four ways to contribute to the record of human rights documentation.</p>
		</div>
		<div class="help-list">
			{#each helpItems as item (item.title)}
				<div class="help-item">
					<h3>{item.title}</h3>
					<p>
						{item.description}
						{#if item.link}<a href={item.link.href}>{item.link.label}</a>{/if}
					</p>
				</div>
			{/each}
		</div>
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
		font-size: clamp(1.8rem, 3.4vw, 2.5rem);
		line-height: 1.15;
	}
	.hero-text p {
		max-width: 600px;
		margin: 1rem 0 0;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
		margin-top: 1.5rem;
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
	.portraits .portrait {
		height: 100%;
		aspect-ratio: 1 / 1;
		border-radius: var(--radius-card);
	}
	.portraits .portrait-waiting { background: var(--color-border-light); }
	.portraits .portrait-name {
		font-size: clamp(1rem, 1.7vw, 1.35rem);
	}
	.portraits li:first-child .portrait-name {
		padding: 1.25rem;
		font-size: clamp(1.6rem, 3.6vw, 2.6rem);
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
	}
	.help-item {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 1.5rem;
		padding: 1.1rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.help-item h3 {
		flex: 1 1 180px;
		margin: 0;
		font-family: inherit;
		font-size: 1.125rem;
		font-weight: 700;
	}
	.help-item p {
		flex: 2 1 280px;
		margin: 0;
	}
</style>
