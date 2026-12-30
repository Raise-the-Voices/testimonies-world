import { beforeNavigate } from '$app/navigation';

/**
 * Ask before a page with unsaved text is left, by a link or by closing the
 * tab. Call it while the component is being set up.
 */
export function warnBeforeLeaving(isDirty: () => boolean): void {
	beforeNavigate(({ cancel, type }) => {
		if (!isDirty()) return;
		// The browser asks by itself when the tab closes; `cancel` is the request.
		if (type === 'leave' || !confirm('You have unsaved changes. Leave anyway?')) cancel();
	});
}
