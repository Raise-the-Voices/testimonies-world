<!--
  AccountMenu: who is signed in, with Settings and Sign out. A disclosure
  button like the bell beside it; Escape and a click outside close it.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { drop } from './motion';
	import SignOutForm from './SignOutForm.svelte';

	let { username }: { username: string } = $props();

	let open = $state(false);
	let wrap = $state<HTMLElement | null>(null);
	let button = $state<HTMLButtonElement | null>(null);

	function onKeydown(e: KeyboardEvent) {
		if (e.key !== 'Escape' || !open) return;
		open = false;
		button?.focus();
	}
	function onOutside(e: Event) {
		if (open && !wrap?.contains(e.target as Node)) open = false;
	}
</script>

<svelte:window onkeydown={onKeydown} onmousedown={onOutside} onfocusin={onOutside} />

<div class="account" bind:this={wrap}>
	<button
		type="button"
		class="account-button"
		aria-label="Account: {username}"
		aria-expanded={open}
		aria-controls="account-panel"
		title={username}
		bind:this={button}
		onclick={() => (open = !open)}
	>
		{username.charAt(0).toUpperCase()}
	</button>
	{#if open}
		<div class="account-panel" id="account-panel" transition:drop>
			<p>Signed in as <strong dir="auto">{username}</strong></p>
			<a href="{base}/settings" onclick={() => (open = false)}>Settings</a>
			<SignOutForm />
		</div>
	{/if}
</div>

<style>
	.account {
		position: relative;
	}
	.account-button {
		width: 44px;
		height: 44px;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: var(--color-primary-deep);
		color: var(--color-text-light);
		font: inherit;
		font-weight: 700;
		cursor: pointer;
	}
	.account-panel {
		position: absolute;
		top: calc(100% + 8px);
		right: 0;
		width: min(260px, calc(100vw - 2rem));
		padding: 0.75rem 1rem;
		background: var(--color-bg-white);
		color: var(--color-text);
		border: 1px solid var(--color-border-subtle);
		border-radius: var(--radius-card-lg);
		box-shadow: var(--shadow-card-lg);
		z-index: 100;
	}
	.account-panel p {
		margin: 0;
		padding-bottom: 0.5rem;
		overflow-wrap: anywhere;
	}
	.account-panel p strong {
		display: block;
	}
	.account-panel a {
		display: flex;
		align-items: center;
		min-height: 44px;
		font-weight: 700;
		border-top: 1px solid var(--color-border-light);
	}
	.account-panel :global(form) {
		border-top: 1px solid var(--color-border-light);
	}
	/* On a phone the panel hangs from the header, not from the button. */
	@media (max-width: 767px) {
		.account {
			position: static;
		}
		.account-panel {
			top: 100%;
			right: 1rem;
		}
	}
</style>
