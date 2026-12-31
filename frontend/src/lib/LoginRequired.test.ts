// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/svelte';
import { page } from '../test-stubs/app-state';
import LoginRequired from './LoginRequired.svelte';

const props = { message: 'You must be logged in as a volunteer to submit cases.' };

afterEach(() => {
	cleanup();
	page.data = {};
});

describe('LoginRequired', () => {
	it('offers a visitor the login, back to this very address', () => {
		page.url = new URL('http://localhost/persons/4/report?id=7');
		render(LoginRequired, { props });
		expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Please log in');
		expect(screen.getByRole('link', { name: 'Log in' }).getAttribute('href')).toContain('next=%2Fpersons%2F4%2Freport%3Fid%3D7');
	});

	it('tells someone signed in that the account lacks the role, not to log in', () => {
		page.data = { user: { authenticated: true, username: 'sami', groups: [] } };
		const { container } = render(LoginRequired, { props });
		expect(container.textContent).toContain('signed in as sami');
		expect(container.textContent).not.toMatch(/log in|logged in/i);
	});
});
