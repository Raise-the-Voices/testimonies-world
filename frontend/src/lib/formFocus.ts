import { tick } from 'svelte';
import { prefersReducedMotion } from '$lib/motion';

/**
 * Bring the first refused field of a form into view and focus it, once the
 * page shows the errors. Refused controls carry `aria-invalid="true"`.
 */
export async function focusFirstInvalid(form: ParentNode = document): Promise<void> {
	await tick();
	const field = form.querySelector<HTMLElement>('[aria-invalid="true"]');
	if (!field) return;
	field.focus({ preventScroll: true });
	field.scrollIntoView?.({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' });
}
