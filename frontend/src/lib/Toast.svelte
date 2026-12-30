<!-- The short notice of the moment, bottom right. Mounted once by the layout. -->
<script lang="ts">
	import { lift } from '$lib/motion';
	import { dismissToast, toast } from '$lib/toast';
</script>

<!-- The live region is always present: one added together with its text is
     not announced by every screen reader. -->
<div class="toast-container" role="status" aria-live="polite" aria-atomic="true">
	{#if $toast}
		<div class="toast toast-{$toast.variant}" transition:lift>
			<div class="toast-main">
				<span class="toast-message">{$toast.message}</span>
				<button type="button" class="chip-remove" aria-label="Dismiss" onclick={dismissToast}>×</button>
			</div>
		</div>
	{/if}
</div>

<style>
	.toast-container {
		position: fixed;
		right: 1.25rem;
		bottom: 1.25rem;
		z-index: 200;
		max-width: min(420px, calc(100vw - 2.5rem));
		pointer-events: none;
	}
	.toast {
		display: flex;
		flex-direction: column;
		background: var(--color-bg-white);
		border: 1px solid var(--color-border-light);
		border-radius: var(--radius-card);
		box-shadow: var(--shadow-card-lg);
		color: var(--color-text);
		font-size: 1rem;
		line-height: 1.45;
		pointer-events: auto;
		overflow: hidden;
	}

	.toast-main {
		display: flex;
		align-items: flex-start;
		gap: 0.85rem;
		padding: 0.85rem 1rem;
	}

	.toast-message {
		flex: 1 1 auto;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
	}
	.toast-message {
		font-weight: 700;
	}

	.toast-actions {
		flex: 0 0 auto;
		display: inline-flex;
		align-items: center;
		gap: 0.35rem;
	}

	.toast-success .toast-message {
		color: var(--color-success);
	}

	.toast-error .toast-message {
		color: var(--color-danger);
	}

	.toast-warning .toast-message {
		color: var(--color-warn);
	}


	@media (max-width: 480px) {
		.toast-container {
			left: 0.85rem;
			right: 0.85rem;
			max-width: none;
		}
	}
</style>
