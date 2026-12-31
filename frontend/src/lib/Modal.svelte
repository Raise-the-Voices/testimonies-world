<!--
	A dialog over the page: keeps the focus inside, locks scrolling, closes with
	Escape or a click beside it, and gives the focus back.

	`variant="poster"` is a large centred surface for the case card, which brings
	its own frame; name it with `ariaLabel`.
-->
<script lang="ts">
	import { tick, type Snippet } from 'svelte';
	import { fade, panel } from '$lib/motion';

	interface Props {
		open: boolean;
		title?: string;
		role?: 'dialog' | 'alertdialog';
		dismissable?: boolean;
		/** Layout of the dialog. See the note at the top of the file. */
		variant?: 'default' | 'poster';
		/** Accessible name for the dialog, used when there is no
		    `title` (i.e. when a custom `header` snippet is supplied). */
		ariaLabel?: string;
		onClose: () => void;
		/** Asked before Escape, × or a click beside it closes the dialog. */
		canClose?: () => boolean;
		children?: Snippet;
		header?: Snippet;
		footer?: Snippet;
	}

	let {
		open,
		title,
		role = 'dialog',
		dismissable = true,
		variant = 'default',
		ariaLabel,
		onClose,
		canClose = () => true,
		children,
		header,
		footer,
	}: Props = $props();

	const titleId = `modal-title-${Math.random().toString(36).slice(2, 9)}`;
	let dialogEl: HTMLDivElement | null = $state(null);

	/**
	 * Back to where the dialog was opened. When that row was deleted, the list
	 * it was in takes the focus, so Tab goes on from there.
	 */
	async function giveFocusBack(path: HTMLElement[]) {
		await tick();
		const next = path.find((el) => el.isConnected);
		if (!next) return;
		if (next !== path[0] && next.tabIndex < 0) next.tabIndex = -1;
		next.focus({ preventScroll: next !== path[0] });
	}

	function close() {
		if (dismissable && canClose()) onClose();
	}

	// Open-side effects: lock body scroll, remember the trigger so we
	// can return focus on close, focus the first focusable inside.
	$effect(() => {
		if (!open) return;
		if (typeof document === 'undefined') return;
		const path: HTMLElement[] = [];
		for (let el = document.activeElement; el instanceof HTMLElement && el !== document.body; el = el.parentElement)
			path.push(el);
		const prevOverflow = document.body.style.overflow;
		document.body.style.overflow = 'hidden';
		// Defer focus until the dialog is rendered.
		queueMicrotask(() => {
			const first = dialogEl?.querySelector<HTMLElement>(
				'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
			);
			first?.focus();
		});

		const onKey = (e: KeyboardEvent) => {
			if (e.key === 'Escape' && dismissable) {
				e.preventDefault();
				close();
				return;
			}
			if (e.key === 'Tab' && dialogEl) {
				// Trap Tab inside the dialog.
				const focusables = Array.from(
					dialogEl.querySelectorAll<HTMLElement>(
						'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
					),
				).filter((el) => el.offsetParent !== null);
				if (focusables.length === 0) {
					e.preventDefault();
					return;
				}
				const first = focusables[0];
				const last = focusables[focusables.length - 1];
				const active = document.activeElement as HTMLElement | null;
				if (e.shiftKey && active === first) {
					e.preventDefault();
					last.focus();
				} else if (!e.shiftKey && active === last) {
					e.preventDefault();
					first.focus();
				}
			}
		};
		document.addEventListener('keydown', onKey);
		return () => {
			document.removeEventListener('keydown', onKey);
			document.body.style.overflow = prevOverflow;
			void giveFocusBack(path);
		};
	});

</script>

{#if open}
	<!-- Backdrop -->
	<div
		class="modal-overlay"
		class:modal-overlay--poster={variant === 'poster'}
		onclick={close}
		role="presentation"
		transition:fade
	></div>

	<!-- Dialog -->
	<div
		bind:this={dialogEl}
		class="modal"
		class:modal--poster={variant === 'poster'}
		role={role}
		aria-modal="true"
		aria-labelledby={title ? titleId : undefined}
		aria-label={!title && ariaLabel ? ariaLabel : undefined}
		transition:panel={{ direction: variant === 'poster' ? 'up' : 'down' }}
	>
		{#if header}
			{@render header()}
		{:else if title}
			<header class="modal-header">
				<h2 id={titleId}>{title}</h2>
				{#if dismissable}
					<button
						type="button"
						class="modal-close"
						aria-label="Close"
						onclick={close}
					>×</button>
				{/if}
			</header>
		{/if}

		{#if children}
			{@render children()}
		{/if}

		{#if footer}
			{@render footer()}
		{/if}
	</div>
{/if}

<style>

	/* Poster variant — a full-page artefact needs a deeper scrim and a
	   heavier blur, so the card reads as a separate surface rather than
	   as another panel on the page. */
	.modal-overlay--poster {
		background: var(--color-overlay-deep);
		backdrop-filter: blur(8px);
		-webkit-backdrop-filter: blur(8px);
	}

	/* Poster variant — centred on the viewport, and the artefact inside
	   carries its own frame and shadow, so the dialog contributes no
	   chrome of its own. The top padding reserves room for a close
	   control that hangs on the artefact's top-right corner.

	   The width holds the 720px sheet plus the padding around it; the
	   sheet itself is capped at its own width, so on a narrow screen
	   the dialog shrinks and the sheet follows it down. */
	.modal--poster {
		top: 50%;
		transform: translate(-50%, -50%);
		max-width: 800px;
		max-height: calc(100vh - 2rem);
		padding: 3.25rem 2rem 1.5rem;
		background: transparent;
		border: none;
		border-left: none;
		border-radius: 0;
		box-shadow: none;
	}

	@media (max-width: 560px) {
		.modal--poster {
			padding: 3rem 1rem 1.25rem;
		}
	}
</style>