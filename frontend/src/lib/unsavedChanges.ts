import { onMount } from 'svelte';
import { beforeNavigate } from '$app/navigation';

const checks = new Set<() => boolean>();

/** Is there text on this page that a reload would lose? */
export const hasUnsavedChanges = () => [...checks].some((isDirty) => isDirty());

/** Count this part of the page in `hasUnsavedChanges` while it is mounted. */
export function trackUnsaved(isDirty: () => boolean): void {
	onMount(() => {
		checks.add(isDirty);
		return () => checks.delete(isDirty);
	});
}

/**
 * Ask before a page with unsaved text is left, by a link or by closing the
 * tab. Call it while the component is being set up.
 */
export function warnBeforeLeaving(isDirty: () => boolean): void {
	trackUnsaved(isDirty);
	beforeNavigate(({ cancel, type }) => {
		if (!isDirty()) return;
		// The browser asks by itself when the tab closes; `cancel` is the request.
		if (type === 'leave' || !confirm('You have unsaved changes. Leave anyway?')) cancel();
	});
}
