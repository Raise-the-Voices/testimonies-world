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

/** Written when a sign-out starts. The page Django shows afterwards (`account/logged_out.html`) clears the drafts too. */
const SIGNING_OUT = 'sign_out_started';

/** `submit` handler of the sign-out form: Django needs its CSRF token. */
export function prepareSignOut(event: Event): void {
	const form = event.currentTarget as HTMLFormElement;
	const field = form.elements.namedItem('csrfmiddlewaretoken') as HTMLInputElement;
	field.value = decodeURIComponent(/(?:^|;\s*)csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '');
	// Nothing is deleted yet: the request may fail, or the person may cancel the
	// prompt about unsaved text. The drafts go once the sign-out has happened.
	try {
		window.localStorage.setItem(SIGNING_OUT, '1');
	} catch {
		// Storage is blocked, so there is nothing saved either.
	}
}

/**
 * A page of the app opens. If a sign-out was started here: when it happened,
 * every draft on this device goes; when the person is still signed in, it did
 * not happen and nothing is deleted. Call it only when the session is known.
 */
export function finishSignOut(user: User): void {
	try {
		if (window.localStorage.getItem(SIGNING_OUT) === null) return;
		if (!user.authenticated) clearAllDrafts();
		window.localStorage.removeItem(SIGNING_OUT);
	} catch {
		// Storage is blocked, so there is nothing saved either.
	}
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
