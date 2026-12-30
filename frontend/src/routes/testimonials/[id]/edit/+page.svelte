<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import TestimonialForm from '$lib/TestimonialForm.svelte';
	import { canEdit } from '$lib/testimonials';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let currentUser = $derived(data.user ?? $user);
	let testimonial = $derived(data.testimonial);
	let back = $derived(`${base}/testimonials/${page.params.id}`);
</script>

<svelte:head>
	<title>Edit testimonial — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !isVolunteer(currentUser)}
	<LoginRequired
		message="You must be logged in as a volunteer to edit a testimonial."
		next="/testimonials/{page.params.id}/edit"
	/>
{:else}
	<header class="form-header">
		<a href={back} class="back-link">← Back to the testimonial</a>
		<h1>Edit testimonial</h1>
	</header>

	{#if !testimonial}
		<ErrorCard title="The testimonial could not be opened" message={data.error ?? ''} headingLevel={2} />
	{:else if !canEdit(testimonial, currentUser)}
		<p class="notice-warning">
			{testimonial.status === 'under_review'
				? 'This testimonial is being reviewed, so it cannot be changed now. Ask an advocate if something must be corrected.'
				: 'You cannot change this testimonial. Ask an advocate if something must be corrected.'}
		</p>
	{:else}
		{#key testimonial.id}
			<TestimonialForm {testimonial} canNameSource={isAdvocate(currentUser)} />
		{/key}
	{/if}
{/if}
