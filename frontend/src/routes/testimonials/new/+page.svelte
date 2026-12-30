<script lang="ts">
	import { base } from '$app/paths';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import TestimonialForm from '$lib/TestimonialForm.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let currentUser = $derived(data.user ?? $user);
</script>

<svelte:head>
	<title>New testimonial — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if isVolunteer(currentUser)}
	<header class="form-header">
		<a href="{base}/testimonials" class="back-link">← Back to testimonials</a>
		<h1>New testimonial</h1>
	</header>
	<TestimonialForm canNameSource={isAdvocate(currentUser)} />
{:else}
	<LoginRequired message="You must be logged in as a volunteer to write a testimonial." next="/testimonials/new" />
{/if}
