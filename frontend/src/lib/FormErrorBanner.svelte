<!--
	What went wrong with a form, next to its submit button. It takes the focus
	unless a field with its own message does, and it repeats every message that
	has no field on the page, so no refusal is silent.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { fieldLabel } from '$lib/api/errors';
	import type { FormFailure } from '$lib/formError';

	interface Props {
		failure: FormFailure | null;
		/** Keys of the fields that show their own message. */
		shownFields?: string[];
	}
	let { failure, shownFields = [] }: Props = $props();

	let banner: HTMLElement | null = $state(null);
	let homeless = $derived(
		Object.entries(failure?.fieldErrors ?? {}).filter(([key]) => !shownFields.includes(key)),
	);
	let fieldTakesFocus = $derived(
		Object.keys(failure?.fieldErrors ?? {}).length > homeless.length,
	);

	$effect(() => {
		if (!failure || !banner || fieldTakesFocus) return;
		banner.focus({ preventScroll: true });
		banner.scrollIntoView?.({ block: 'center' });
	});
</script>

{#if failure}
	<div class="form-error-banner" role="alert" tabindex="-1" bind:this={banner}>
		<div class="form-error-body">
			<p class="form-error-message">{failure.message}</p>
			{#if homeless.length > 0}
				<ul>
					{#each homeless as [key, message] (key)}
						<li>{fieldLabel(key)}: {message}</li>
					{/each}
				</ul>
			{/if}
			{#if failure.kind === 'session'}
				<div class="form-error-actions">
					<a
						class="btn btn-secondary"
						href="{base}/accounts/google/login/?next={encodeURIComponent(page.url.pathname)}"
						target="_blank"
						rel="noopener">Log in again in a new tab</a
					>
				</div>
				<p>Then come back to this tab and save again.</p>
			{/if}
		</div>
	</div>
{/if}

<style>
	ul,
	p {
		margin: 0.4rem 0 0;
	}
	ul {
		padding-left: 1.1rem;
	}
	.form-error-message {
		margin: 0;
	}
</style>
