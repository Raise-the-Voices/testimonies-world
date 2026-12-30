<!--
  Shown for every page that fails to load: a 404 says so, a server failure can
  be tried again, and both offer a way out.
-->
<script lang="ts">
	import { page } from '$app/stores';
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import ErrorCard from '$lib/ErrorCard.svelte';

	// SvelteKit attaches a `status` to the page store on error.
	// 5xx → likely transient (retry makes sense). 4xx → unlikely to
	// resolve on retry; show back-link + skip retry button so the
	// user doesn't bang their head against a permanent failure.
	const status = $derived(($page.status as number) ?? 500);
	const isTransient = $derived(status >= 500);

	const title = $derived(
		status === 404
			? "We couldn't find that page"
			: status === 403
				? "You don't have access to this page"
				: status === 401
					? 'Please sign in to continue'
					: 'Something went wrong loading this page'
	);

	const kind = $derived(
		status === 401 || status === 403
			? 'auth'
			: status >= 500
				? 'server'
				: 'generic'
	);

	// Our own load functions explain themselves; "Not Found" is SvelteKit's.
	const message = $derived.by(() => {
		const given = $page.error?.message;
		if (status === 404) {
			return given && !given.startsWith('Not')
				? given
				: 'The address may be wrong, or the page may have moved.';
		}
		return given ?? 'The page hit an unexpected error.';
	});

	function retry() {
		// Re-run the chain. invalidateAll re-runs every load function
		// for the current page — the closest we can get to a "retry
		// the request" button on a server-rendered page.
		void invalidateAll();
	}
</script>

<svelte:head>
	<title>{title} — Testimonies.world</title>
</svelte:head>

<div class="error-page">
	<ErrorCard
		{title}
		{message}
		{kind}
		headingLevel={1}
		retry={isTransient ? retry : undefined}
		back={{ href: `${base}/`, label: 'Back to home' }}
	/>
</div>

<style>
	.error-page {
		max-width: 560px;
		margin: 4rem auto;
		padding: 0 var(--page-px);
	}
</style>