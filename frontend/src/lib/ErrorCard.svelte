<!--
	Shared error UI for read-only load failures. Used on list pages
	that can't render their primary content because the API call
	failed. Forms keep their inline `.form-error` callouts; this
	component is for the "the whole list is gone" case.

	Before this, six list pages re-implemented the same icon +
	title + message + (optional) Try-again button markup. They used
	different class names (`.error-banner-inline`, `.state-card
	.state-error`, `.contacts-error`, `.watchdog-card-error`, the
	DashboardCard variant='error', etc.) and the same icon never
	looked the same twice. ErrorCard is the single source of
	truth for that shape.

	Behavior:
	  - `kind` picks the icon + palette (network/auth/server/validation/generic).
	    Each kind has a distinct copy-and-icon combo so a quick
	    glance tells the user what's wrong and what to do.
	  - `retry` adds a "Try again" button (matches the prior inline
	    patterns' behavior). Optional — some pages have no useful
	    retry (e.g. a 4xx validation error should be fixed, not
	    re-tried blind).
	  - `back` adds a "Back" link next to the retry button for
	    pages where the right move is to leave (auth failures,
	    404s, etc.).
	  - role="alert" + aria-live="polite" so screen readers
	    announce the failure as soon as the page renders.
-->
<script lang="ts">
	type Kind = 'generic' | 'network' | 'auth' | 'server' | 'validation';

	interface Props {
		title: string;
		message?: string;
		kind?: Kind;
		retry?: () => void;
		back?: { href: string; label?: string };
		compact?: boolean;
		/** Heading level of the title; the full-page error route uses 1. */
		headingLevel?: 1 | 2 | 3;
	}

	let {
		title,
		message,
		kind = 'generic',
		retry,
		back,
		compact = false,
		headingLevel = 3,
	}: Props = $props();

	const tones: Record<Kind, string> = {
		generic: 'notice-error',
		network: 'notice-warning',
		auth: 'notice',
		server: 'notice-error',
		validation: 'notice-error',
	};
</script>

<div
	class="error-card {tones[kind]}"
	class:error-card-compact={compact}
	role="alert"
	aria-live="polite"
>
	<div class="error-card-body">
		<svelte:element this={`h${headingLevel}`} class="error-card-title">{title}</svelte:element>
		{#if message}
			<p class="error-card-message">{message}</p>
		{/if}
		{#if retry || back}
			<div class="state-actions">
				{#if retry}
					<button type="button" class="btn" onclick={retry}>
						Try again
					</button>
				{/if}
				{#if back}
					<a class="btn btn-secondary" href={back.href}>
						{back.label ?? 'Back'}
					</a>
				{/if}
			</div>
		{/if}
	</div>
</div>

<style>
	.error-card-title,
	.error-card-message {
		margin: 0;
		color: inherit;
	}
	.error-card-title {
		font-size: 1.25rem;
	}
	.state-actions {
		margin-top: 1rem;
	}
	.error-card-compact .error-card-title {
		font-size: 1.0625rem;
	}
</style>
