/**
 * Signing out: what this browser keeps about the person goes away with the
 * session, and private pages do not come back.
 */
import { getSession } from './api';
import { clearAllDrafts } from './submitDraft';
import type { User } from './types';

/** `submit` handler of the sign-out form: Django needs its CSRF token. */
export function prepareSignOut(event: Event): void {
	const form = event.currentTarget as HTMLFormElement;
	const field = form.elements.namedItem('csrfmiddlewaretoken') as HTMLInputElement;
	field.value = decodeURIComponent(/(?:^|;\s*)csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '');
	clearAllDrafts();
}

/**
 * Notice a sign-out that happened elsewhere: in another tab, or on a page the
 * browser restores with Back. `current` gives the user the page was drawn for;
 * `reload` draws it again without the private data.
 */
export function watchSession(current: () => User, reload: () => void): () => void {
	const onPageShow = (event: PageTransitionEvent) => {
		if (event.persisted && current().authenticated) reload();
	};
	const onVisible = async () => {
		if (document.visibilityState !== 'visible' || !current().authenticated) return;
		let now: User;
		try {
			now = await getSession();
		} catch {
			return; // Offline is not signed out.
		}
		if (now.authenticated && now.username === current().username) return;
		if (!now.authenticated) clearAllDrafts();
		reload();
	};
	window.addEventListener('pageshow', onPageShow);
	document.addEventListener('visibilitychange', onVisible);
	return () => {
		window.removeEventListener('pageshow', onPageShow);
		document.removeEventListener('visibilitychange', onVisible);
	};
}
