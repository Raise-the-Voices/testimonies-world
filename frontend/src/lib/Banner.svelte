<!--
	Top-of-page banner — success / error / info. Replaces the duplicated
	`.banner-success` / `.banner-error` markup across /persons,
	/contacts, /casework. All styling is design-system tokens.

	Behavior:
	  - Renders as `role="status"` (live region, polite) for transient
	    notifications so screen readers announce changes.
	  - Auto-dismisses after `ttlMs` (default 3500ms). Set `ttlMs={0}`
	    to disable auto-dismiss (caller owns lifetime via `onDismiss`).
	  - Optional × button when `dismissable={true}`.
-->
<script lang="ts">
	import { drop } from '$lib/motion';

	interface Props {
		kind: 'success' | 'error' | 'info';
		message: string;
		dismissable?: boolean;
		ttlMs?: number;
		onDismiss?: () => void;
	}

	let {
		kind,
		message,
		dismissable = true,
		ttlMs = 3500,
		onDismiss,
	}: Props = $props();

	const tones = { success: 'notice-success', error: 'notice-error', info: 'notice' };

	function dismiss() {
		onDismiss?.();
	}

	$effect(() => {
		// Touch reactive deps so the effect re-runs when message/kind
		// change (auto-dismiss timer resets on a new banner).
		void message;
		void kind;
		if (ttlMs <= 0) return;
		const id = setTimeout(dismiss, ttlMs);
		return () => clearTimeout(id);
	});
</script>

{#if message}
	<!-- role="alert" for errors so screen readers interrupt current
	     speech to announce them; role="status" for success/info —
	     polite, announces after current speech finishes. -->
	<div
		class="banner {tones[kind]}"
		role={kind === 'error' ? 'alert' : 'status'}
		aria-live={kind === 'error' ? 'assertive' : 'polite'}
		transition:drop
	>
		<span class="banner-text">{message}</span>
		{#if dismissable}
			<button
				type="button"
				class="form-error-dismiss"
				aria-label="Dismiss"
				onclick={dismiss}
			>×</button>
		{/if}
	</div>
{/if}

<style>
	.banner {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
		margin-bottom: 1.25rem;
	}
</style>
