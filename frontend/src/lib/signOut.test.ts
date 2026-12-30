// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';

vi.mock('$lib/api', () => ({ getSession: vi.fn() }));

import { getSession } from '$lib/api';
import AccountMenu from './AccountMenu.svelte';
import { watchSession } from './signOut';
import type { User } from './types';

const DRAFT = 'submit_form_draft_ada';
const ada: User = { authenticated: true, username: 'ada' };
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
	it('names the user and offers settings and a sign-out that clears the drafts', async () => {
		render(AccountMenu, { props: { username: 'ada' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Account: ada' }));
		expect(screen.getByRole('link', { name: 'Settings' }).getAttribute('href')).toBe('/settings');
		const form = screen.getByRole('button', { name: 'Sign out' }).closest('form')!;
		expect(form.getAttribute('action')).toBe('/accounts/logout/');
		expect(form.method).toBe('post');
		form.addEventListener('submit', (e) => e.preventDefault());
		await fireEvent.submit(form);
		expect(new FormData(form).get('csrfmiddlewaretoken')).toBe('tok=1');
		expect(localStorage.getItem(DRAFT)).toBeNull();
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

	it('follows a sign-out in another tab', async () => {
		vi.mocked(getSession).mockResolvedValue({ authenticated: false });
		const reload = watch(ada);
		await tabShownAgain();
		expect(reload).toHaveBeenCalledOnce();
		expect(localStorage.getItem(DRAFT)).toBeNull();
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
