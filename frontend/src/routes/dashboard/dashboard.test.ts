// @vitest-environment jsdom
/** Who gets the dashboard and the audit log, and how activity is worded. */
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/svelte';
import Dashboard from './+page.svelte';
import AuditLog from './audit-logs/+page.svelte';
import { load } from './audit-logs/+page';
import { page } from '../../test-stubs/app-state';

const activity = [
	{ id: 1, timestamp: '2026-02-01T10:00:00Z', user: 'vera', action: 'viewed', target_type: 'person', target_id: 2, target_label: 'Ahmad', details: '' },
	{ id: 2, timestamp: '2026-02-01T10:00:00Z', user: 'vera', action: 'deleted', target_type: 'person', target_id: 3, details: '' },
	{ id: 3, timestamp: '2026-02-01T10:00:00Z', user: 'vera', action: 'viewed', target_type: 'person', target_id: 0, target_label: '', details: 'list: 1, 2' },
];
const payload = {
	scope: 'volunteer',
	summary: { open_cases: 9, my_open_casework: 0, unread_notifications: 0, stale_cases: 4 },
	recent_persons: [], recent_reports: [], recent_casework: [], activity, by_status: { detained: 3 },
};
const volunteer = { authenticated: true, username: 'vera', groups: ['Volunteer'] };
const nobody = { authenticated: true, username: 'paul', groups: [] };

function open(component: typeof Dashboard | typeof AuditLog, user: object, rest: object) {
	page.data = { user };
	return render(component as typeof Dashboard, { props: { data: { user, error: null, ...rest } as never } });
}
beforeEach(() => {
	Element.prototype.animate ??= () => ({ cancel() {}, finish() {} }) as unknown as Animation;
});
afterEach(() => {
	cleanup();
	page.data = {};
});

describe('the dashboard', () => {
	it('names the person in an activity row and links to the case', () => {
		const { container } = open(Dashboard, volunteer, { data: payload });
		expect(screen.getByRole('link', { name: 'case Ahmad' }).getAttribute('href')).toBe('/persons/2');
		expect(container.textContent).not.toContain('#');
		expect(container.textContent).toContain('case list');
		expect(container.querySelector('a[href="/persons/0"]')).toBeNull();
		// A deleted case has no page to open.
		expect(screen.queryByRole('link', { name: 'case 3' })).toBeNull();
	});

	it('counts unread notifications only for those who have the bell', () => {
		open(Dashboard, volunteer, { data: payload });
		expect(screen.queryByText('Unread notifications')).toBeNull();
		cleanup();
		open(Dashboard, { ...volunteer, groups: ['Advocate'] }, { data: payload });
		expect(screen.getByText('Unread notifications')).toBeTruthy();
	});

	it('offers visitors a way to log in and never calls an account without a role a volunteer', () => {
		open(Dashboard, { authenticated: false }, { data: null, error: 'x' });
		expect(screen.getByRole('link', { name: 'Log in' })).toBeTruthy();
		cleanup();
		const { container } = open(Dashboard, nobody, { data: payload });
		expect(container.textContent).not.toContain('Volunteer');
		expect(container.textContent).toContain('This page is for the team');
	});
});

describe('the audit log', () => {
	it('does not tell a visitor that they are signed in', () => {
		const { container } = open(AuditLog, { authenticated: false }, { logs: null, requestParams: {} });
		expect(container.textContent).not.toMatch(/signed in/);
		expect(screen.getByRole('link', { name: 'Log in' })).toBeTruthy();
	});

	it('is asked for with the fetch that carries the session on the server', async () => {
		let asked = '';
		const data = await load({
			url: new URL('http://localhost/dashboard/audit-logs?action=viewed&search='),
			fetch: async (url: string) => {
				asked = url;
				return new Response(JSON.stringify({ count: 0, results: [], next: null, previous: null }));
			},
		} as never);
		expect(asked).toBe('/api/audit-logs/?action=viewed');
		expect(data).toMatchObject({ error: null });
	});
});
