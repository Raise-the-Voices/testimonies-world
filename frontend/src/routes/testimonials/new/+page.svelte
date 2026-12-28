<script lang="ts">
	import { base } from '$app/paths';
	import { isVolunteer, user } from '$lib/session';
	import TestimonialForm from '$lib/TestimonialForm.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let currentUser = $derived(data.user ?? $user);
	let canSubmit = $derived(isVolunteer(currentUser));
</script>

<svelte:head>
	<title>New testimonial — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div>
	<header class="form-header">
		<a href="{base}/testimonials" class="back-link">← Back to testimonials</a>
		<h1>New testimonial</h1>
		<p class="form-intro">
			{#if !currentUser.authenticated}
				You need to be signed in to submit a testimonial.
				<a href={data.anonHref}>Sign in with Google</a> to continue.
			{:else if !canSubmit}
				Your account can read published testimonials. To submit one, ask
				a coordinator for the Volunteer role.
			{:else if currentUser.is_staff || (currentUser.groups ?? []).includes('Advocate')}
				You can publish directly. The default status is
				<strong>draft</strong>; the buttons below let you submit it for
				review (recommended for transparency) or publish immediately.
			{:else}
				Your draft is private to you until a reviewer approves it. Choose
				<em>Submit for review</em> when you're done — you'll see it
				under "My drafts" with its current status.
			{/if}
		</p>
	</header>

	{#if canSubmit || !currentUser.authenticated}
		<TestimonialForm
			mode="create"
			pageUser={currentUser}
			anonHref={data.anonHref}
		/>
	{/if}
</div>
