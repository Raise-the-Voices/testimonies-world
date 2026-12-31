<!--
	A picture that may not load: a link to the address takes its place, so
	nobody meets a broken image. Sites known never to serve a picture itself
	are not asked at all.
-->
<script lang="ts">
	import { fade } from '$lib/motion';

	interface Props {
		src: string;
		alt: string;
		/** Shown as the link's title. */
		description?: string;
		class?: string;
		loading?: 'lazy' | 'eager';
		decoding?: 'async' | 'sync' | 'auto';
		fetchpriority?: 'auto' | 'high' | 'low';
		width?: string | number;
		height?: string | number;
	}

	let {
		src,
		alt,
		description,
		class: klass = '',
		loading = 'lazy',
		decoding = 'async',
		fetchpriority,
		width,
		height,
	}: Props = $props();

	/** They answer with a web page, even at an address that ends in "photo". */
	const NEVER_A_PICTURE = ['x.com', 'twitter.com'];

	const hostOf = (url: string): string => {
		try {
			return new URL(url, globalThis.location?.href ?? 'http://localhost').hostname.replace(/^www\./, '');
		} catch {
			return url;
		}
	};
	const host = $derived(hostOf(src));

	let failedSrc = $state('');
	let img = $state<HTMLImageElement | null>(null);

	// Listened to from here: Svelte writes an `onerror` attribute into the
	// server's HTML, which the content policy blocks. The picture may have
	// failed before this runs.
	$effect(() => {
		if (!img) return;
		const element = img;
		const address = src;
		const fail = () => (failedSrc = address);
		if (element.complete && element.naturalWidth === 0) fail();
		element.addEventListener('error', fail);
		return () => element.removeEventListener('error', fail);
	});

	const showFallback = $derived(
		failedSrc === src || NEVER_A_PICTURE.some((h) => host === h || host.endsWith(`.${h}`)),
	);
</script>

{#if showFallback}
	<a
		href={src}
		target="_blank"
		rel="noopener noreferrer"
		class={`media-fallback ${klass}`}
		title={description ?? src}
		data-testid="media-fallback"
		transition:fade
	>
		<span class="media-fallback-domain">{host}</span>
		<span class="media-fallback-icon" aria-hidden="true">↗</span>
	</a>
{:else}
	<img
		bind:this={img}
		{src}
		{alt}
		class={klass}
		{loading}
		{decoding}
		{fetchpriority}
		{width}
		{height}
		data-testid="media-image"
		transition:fade
	/>
{/if}

<style>
	.media-fallback {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 0.4rem;
		padding: 0.5rem 0.75rem;
		background: var(--color-section-bg);
		border: 1px solid var(--color-border-light);
		border-radius: var(--radius-input);
		color: var(--color-text);
		text-decoration: none;
		font-size: 0.94rem;
		font-weight: 600;
		min-height: 2.5rem;
		min-width: 6rem;
		transition:
			background-color var(--motion-duration-fast) var(--motion-ease-overlay),
			border-color var(--motion-duration-fast) var(--motion-ease-overlay);
	}

	.media-fallback:hover {
		background: var(--color-bg-white);
		border-color: var(--color-primary);
	}


	.media-fallback-domain {
		font-variant-numeric: tabular-nums;
	}

	.media-fallback-icon {
		font-size: 1rem;
		line-height: 1;
	}

	@media (prefers-reduced-motion: reduce) {
		.media-fallback {
			transition: none;
		}
	}
</style>
