// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';

vi.mock('$lib/api', () => ({ getSession: vi.fn() }));

import { getSession } from '$lib/api';
import AccountMenu from './AccountMenu.svelte';
import { finishSignOut, sessionChanged, watchSession } from './signOut';
import { saveDraft } from './submitDraft';
import UnsavedText from '../test-stubs/UnsavedText.svelte';
import type { User } from './types';

const DRAFT = 'submit_form_draft_1';
const ada: User = { authenticated: true, id: 1, username: 'ada' };
let stop = () => {};

beforeEach(() => {
	vi.resetAllMocks();
	Element.prototype.animate ??= () => ({ cancel() {}, finish() {} }) as unknown as Animation;
	localStorage.setItem(DRAFT, '{}');
	document.cookie = 'csrftoken=tok%3D1';
});
afterEach(() => {
	stop();
	cleanup();
	localStorage.clear();
	sessionChanged.set(null);
});

function watch(user: User) {
	const reload = vi.fn();
	stop = watchSession(() => user, reload);
	return reload;
}
function restoredFromBack() {
	window.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true }));
}
async function tabShownAgain() {
	document.dispatchEvent(new Event('visibilitychange'));
	await new Promise((r) => setTimeout(r));
}

describe('the account menu', () => {
	it('names the user and offers settings and a sign-out that keeps the drafts until it happened', async () => {
		render(AccountMenu, { props: { username: 'ada' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Account: ada' }));
		expect(screen.getByRole('link', { name: 'Settings' }).getAttribute('href')).toBe('/settings');
		const form = screen.getByRole('button', { name: 'Sign out' }).closest('form')!;
		expect(form.getAttribute('action')).toBe('/accounts/logout/');
		expect(form.method).toBe('post');
		form.addEventListener('submit', (e) => e.preventDefault());
		await fireEvent.submit(form);
		expect(new FormData(form).get('csrfmiddlewaretoken')).toBe('tok=1');
		expect(localStorage.getItem(DRAFT)).toBe('{}');
	});

	it('closes on Escape and gives the focus back', async () => {
		render(AccountMenu, { props: { username: 'ada' } });
		const button = screen.getByRole('button', { name: 'Account: ada' });
		await fireEvent.click(button);
		await fireEvent.keyDown(window, { key: 'Escape' });
		expect(button.getAttribute('aria-expanded')).toBe('false');
		expect(document.activeElement).toBe(button);
	});
});

describe('watchSession', () => {
	it('draws a private page again when Back restores it, and leaves a public one alone', () => {
		const signedIn = watch(ada);
		restoredFromBack();
		expect(signedIn).toHaveBeenCalledOnce();
		stop();
		const visitor = watch({ authenticated: false });
		restoredFromBack();
		expect(visitor).not.toHaveBeenCalled();
	});

	it('takes the private page away when the session has ended, but not the draft', async () => {
		vi.mocked(getSession).mockResolvedValue({ authenticated: false });
		const reload = watch(ada);
		await tabShownAgain();
		expect(reload).toHaveBeenCalledOnce();
		expect(localStorage.getItem(DRAFT)).not.toBeNull();
	});

	it('neither reloads nor drops anything while a form has unsaved text', async () => {
		vi.mocked(getSession).mockResolvedValue({ authenticated: false });
		let dirty = true;
		render(UnsavedText, { props: { isDirty: () => dirty } });
		const reload = watch(ada);
		await tabShownAgain();
		restoredFromBack();
		await new Promise((r) => setTimeout(r));
		expect(reload).not.toHaveBeenCalled();
		expect(get(sessionChanged)).toEqual({ authenticated: false });
		expect(localStorage.getItem(DRAFT)).not.toBeNull();

		vi.mocked(getSession).mockResolvedValue(ada);
		await tabShownAgain();
		expect(get(sessionChanged)).toBeNull();

		vi.mocked(getSession).mockResolvedValue({ authenticated: false });
		dirty = false;
		await tabShownAgain();
		expect(reload).toHaveBeenCalledOnce();
	});

	it('removes the drafts of the first user when someone else signs in', async () => {
		vi.mocked(getSession).mockResolvedValue({ authenticated: true, id: 2, username: 'grace' });
		localStorage.setItem('submit_form_draft_2', '{}');
		const reload = watch(ada);
		await tabShownAgain();
		expect(reload).toHaveBeenCalledOnce();
		expect(Object.keys(localStorage)).toEqual(['submit_form_draft_2']);
	});

	it('keeps the page and the drafts when the session is still there or the network is not', async () => {
		const reload = watch(ada);
		vi.mocked(getSession).mockResolvedValueOnce(ada);
		await tabShownAgain();
		vi.mocked(getSession).mockRejectedValueOnce(new Error('offline'));
		await tabShownAgain();
		expect(reload).not.toHaveBeenCalled();
		expect(localStorage.getItem(DRAFT)).not.toBeNull();
	});
});


describe('the drafts of a sign-out', () => {
	const startSignOut = async () => {
		render(AccountMenu, { props: { username: 'ada' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Account: ada' }));
		const form = screen.getByRole('button', { name: 'Sign out' }).closest('form')!;
		form.addEventListener('submit', (e) => e.preventDefault());
		await fireEvent.submit(form);
	};

	it('go once the person is signed out', async () => {
		await startSignOut();
		finishSignOut({ authenticated: false });
		expect(localStorage.getItem(DRAFT)).toBeNull();
	});

	it('stay when the sign-out did not happen, and the next page does not delete them', async () => {
		await startSignOut();
		finishSignOut(ada);
		expect(localStorage.getItem(DRAFT)).toBe('{}');
		finishSignOut({ authenticated: false });
		expect(localStorage.getItem(DRAFT)).toBe('{}');
	});

	it('stay when a session only expired', () => {
		finishSignOut({ authenticated: false });
		expect(localStorage.getItem(DRAFT)).toBe('{}');
	});

	it('stay when the person goes on working after cancelling, and the session expires later', async () => {
		await startSignOut();
		saveDraft(1, { narrative: 'typed after cancelling' });
		finishSignOut({ authenticated: false });
		expect(localStorage.getItem('submit_form_draft_1')).not.toBeNull();
	});

	it('stay when the page is still there a while after the click, and the session expires later', async () => {
		vi.useFakeTimers();
		try {
			await startSignOut();
			vi.advanceTimersByTime(30_000);
			finishSignOut({ authenticated: false });
			expect(localStorage.getItem(DRAFT)).toBe('{}');
		} finally {
			vi.useRealTimers();
		}
	});

	it('go when the page is gone before the timer runs, as in a real sign-out', async () => {
		vi.useFakeTimers();
		try {
			await startSignOut();
			vi.advanceTimersByTime(1_000);
			finishSignOut({ authenticated: false });
			expect(localStorage.getItem(DRAFT)).toBeNull();
		} finally {
			vi.useRealTimers();
		}
	});
});
