/**
 * The end of a session: private pages go away, and what this browser keeps
 * about a person goes with the sign-out or with the next user. A session that
 * only expired takes nothing that was typed.
 */
import { writable } from 'svelte/store';
import { getSession } from './api';
import {
	clearAllDrafts,
	keepDraftsOf,
	markSigningOut,
	unmarkSigningOut,
	wasSigningOut,
} from './submitDraft';
import type { User } from './types';
import { hasUnsavedChanges } from './unsavedChanges';

/**
 * Set while a page with unsaved text stays open although its session is gone:
 * the user who is signed in now, or a visitor. Drafts are not written then.
 */
export const sessionChanged = writable<User | null>(null);

/**
 * How long a page that is still open after the click counts as one where the
 * sign-out did not happen: a real sign-out has left the page long before.
 */
const STILL_HERE_MS = 10_000;

/** `submit` handler of the sign-out form: Django needs its CSRF token. */
export function prepareSignOut(event: Event): void {
	const form = event.currentTarget as HTMLFormElement;
	const field = form.elements.namedItem('csrfmiddlewaretoken') as HTMLInputElement;
	field.value = decodeURIComponent(/(?:^|;\s*)csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '');
	// Nothing is deleted yet: the request may fail, or the person may cancel the
	// prompt about unsaved text. The drafts go once the sign-out has happened.
	markSigningOut();
	// A page that is still here after a while was not left: the sign-out was
	// cancelled or failed, and a session that ends later is only an expiry.
	setTimeout(unmarkSigningOut, STILL_HERE_MS);
}

/**
 * A page of the app opens. If a sign-out was started here: when it happened,
 * every draft on this device goes; when the person is still signed in, it did
 * not happen and nothing is deleted. Call it only when the session is known.
 */
export function finishSignOut(user: User): void {
	if (!wasSigningOut()) return;
	if (!user.authenticated) clearAllDrafts();
	unmarkSigningOut();
}

/**
 * Notice a session that ended elsewhere: in another tab, by expiry, or on a
 * page the browser restores with Back. `current` gives the user the page was
 * drawn for; `reload` draws it again without the private data. Unsaved text is
 * never reloaded away: `sessionChanged` then says what happened.
 */
export function watchSession(current: () => User, reload: () => void): () => void {
	const check = async () => {
		if (document.visibilityState !== 'visible' || !current().authenticated) return;
		let now: User;
		try {
			now = await getSession();
		} catch {
			return; // Offline is not signed out.
		}
		if (now.authenticated && now.username === current().username) return sessionChanged.set(null);
		if (now.authenticated) keepDraftsOf(now.id);
		if (hasUnsavedChanges()) sessionChanged.set(now);
		else reload();
	};
	const onPageShow = (event: PageTransitionEvent) => {
		if (!event.persisted || !current().authenticated) return;
		if (hasUnsavedChanges()) void check();
		else reload();
	};
	window.addEventListener('pageshow', onPageShow);
	document.addEventListener('visibilitychange', check);
	return () => {
		window.removeEventListener('pageshow', onPageShow);
		document.removeEventListener('visibilitychange', check);
	};
}
