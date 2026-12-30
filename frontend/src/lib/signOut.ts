/**
 * The end of a session: private pages go away, and what this browser keeps
 * about a person goes with the sign-out or with the next user. A session that
 * only expired takes nothing that was typed.
 */
import { writable } from 'svelte/store';
import { getSession } from './api';
import { clearAllDrafts, keepDraftsOf } from './submitDraft';
import type { User } from './types';
import { hasUnsavedChanges } from './unsavedChanges';

/**
 * Set while a page with unsaved text stays open although its session is gone:
 * the user who is signed in now, or a visitor. Drafts are not written then.
 */
export const sessionChanged = writable<User | null>(null);

/** `submit` handler of the sign-out form: Django needs its CSRF token. */
export function prepareSignOut(event: Event): void {
	const form = event.currentTarget as HTMLFormElement;
	const field = form.elements.namedItem('csrfmiddlewaretoken') as HTMLInputElement;
	field.value = decodeURIComponent(/(?:^|;\s*)csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '');
	clearAllDrafts();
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
