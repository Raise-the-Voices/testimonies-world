<script lang="ts">
	import { base } from '$app/paths';
	import { user } from '$lib/session';
	import TestimonialForm from '$lib/TestimonialForm.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let currentUser = $derived(data.user ?? $user);
	const t = $derived(data.testimonial);

	const locked = $derived(
		!!t && (t.status === 'published' || t.status === 'archived'),
	);
</script>

<svelte:head>
	<title>Edit testimonial — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div>
	<header class="form-header">
		<a href="{base}/testimonials/{t?.id}" class="back-link">← Back to testimonial</a>
		<h1>Edit testimonial</h1>
		{#if locked}
			<p class="form-error" role="alert">
				This testimonial is {t?.status} and cannot be edited. The state machine is the only way
				forward — contact an Advocate if a correction is required.
			</p>
		{:else if data.error}
			<p class="form-error" role="alert">{data.error}</p>
		{/if}
	</header>

	{#if !locked && t}
		<TestimonialForm
			mode="edit"
			testimonial={t}
			pageUser={currentUser}
			anonHref={data.anonHref}
		/>
	{/if}
</div>
