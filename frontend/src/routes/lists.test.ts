// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import WorkflowActions from '$lib/WorkflowActions.svelte';
import Casework from './casework/+page.svelte';
import Notifications from './notifications/+page.svelte';
import Reports from './reports/+page.svelte';
import Settings from './settings/+page.svelte';
import Watchdog from './watchdog/+page.svelte';
import { load as loadReports } from './reports/+page';
import { navigationCalls } from '../test-stubs/app-navigation';
import { page } from '../test-stubs/app-state';
import { advocate, refuse, stubServer, volunteer } from '../test-stubs/server';

beforeEach(() => {
	page.url = new URL('http://localhost/');
});
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
	navigationCalls.length = 0;
});
const open = (component: unknown, data: unknown) =>
	render(component as typeof Reports, { props: { data: data as never } });

const report = (id: number, created_by: number) => ({
	id,
	person: 100 + id,
	created_by,
	source_type: 'news',
	narrative: `Text ${id}`,
	created_at: '2026-10-05T16:16:59Z',
	updated_at: '2026-10-05T16:16:59Z',
});

it('reports name their case and offer changes only on own reports', async () => {
	const calls = stubServer({});
	const reports = [{ ...report(1, 5), person_name: 'Layla' }, report(2, 99)];
	open(Reports, { user: volunteer, reports, count: 2, error: null });
	expect(await screen.findByRole('link', { name: 'Layla' })).toBeTruthy();
	const edits = screen.getAllByRole('link', { name: 'Edit' });
	expect(edits.map((a) => a.getAttribute('href'))).toEqual(['/persons/101/report?id=1']);
	expect(calls).toEqual([]);
});

it('reports keep their filters in the address', async () => {
	stubServer({});
	page.url = new URL('http://localhost/reports?page=3&source_type=news');
	open(Reports, { user: volunteer, reports: [], count: 0, error: null });
	await fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-01-02' } });
	expect(navigationCalls).toEqual(['/reports?source_type=news&date_from=2026-01-02']);

	const fetch = vi.fn(async (_url: string) => Response.json({ results: [], count: 0 }));
	await loadReports({ fetch, url: page.url } as never);
	expect(fetch.mock.calls[0][0]).toContain('page=3&source_type=news&ordering=-created_at');
});

it('casework names the people it is about', async () => {
	const record = { id: 1, action_type: 'advocacy', status: 'open', description: 'Call', date: '2026-10-05', persons: [201], person_names: [{ id: 201, name: 'Sara' }] };
	open(Casework, { user: advocate, records: [record], error: null });
	expect((await screen.findByRole('link', { name: 'Sara' })).getAttribute('href')).toBe('/persons/201');
});

it('tells the reviewer what nobody checked yet', () => {
	stubServer({});
	const row = { id: 1, status: 'under_review', title: 'T', family_protected: true, contact_protected: false };
	const show = (testimonial: object, currentUser: object) =>
		render(WorkflowActions as never, { props: { testimonial, currentUser, onUpdated: () => {} } as never });
	show(row, advocate);
	expect(screen.getByText(/Nothing is removed automatically/).textContent).toMatch(/only by their role/);
	expect(screen.queryByText(/phone number/)).toBeNull();
	cleanup();
	show({ ...row, status: 'published' }, advocate);
	expect(screen.queryByText(/Nothing is removed automatically/)).toBeNull();
});

const notification = { id: 1, kind: 'record_created', casework: 12, is_read: false, created_at: '2026-10-05T16:16:59Z' };

it('a notification opens its casework record', () => {
	stubServer({});
	open(Notifications, { user: advocate, notifications: [notification], error: null });
	const link = screen.getByRole('link', { name: /added casework/ });
	expect(link.getAttribute('href')).toBe('/casework/new?id=12');
});

it('says so when "Mark all as read" fails', async () => {
	stubServer({ 'POST /notifications/read-all/': () => refuse(500, {}) });
	const { toast } = await import('$lib/toast');
	let message = '';
	toast.subscribe((t) => (message = t?.message ?? ''));
	open(Notifications, { user: advocate, notifications: [notification], error: null });
	await fireEvent.click(screen.getByRole('button', { name: 'Mark all as read' }));
	await waitFor(() => expect(message).toContain('Not marked as read'));
	expect(screen.getByRole('button', { name: 'Mark all as read' })).toBeTruthy();
});

it('settings that did not load are not shown as if they were real', async () => {
	stubServer({ 'GET /preferences/': null });
	open(Settings, { user: volunteer });
	await screen.findByText('Your settings could not be loaded');
	expect(document.querySelector('input')).toBeNull();
});

it('the watchdog counts from the last report, not from the last known date', () => {
	stubServer({});
	const person = { country: 'Iraq', current_status: 'detained', medical_status: 'unknown', last_known_date: '2001-01-01' };
	open(Watchdog, {
		user: volunteer,
		error: null,
		persons: [
			{ ...person, id: 1, name: 'A', days_since_last_report: null },
			{ ...person, id: 3, name: 'C', days_since_last_report: null, report_count: 1 },
			{ ...person, id: 2, name: 'B', days_since_last_report: 31 },
		],
	});
	const cells = [...document.querySelectorAll('.cell-recency')].map((c) => c.textContent!.trim());
	expect(cells).toEqual(['Never', 'Date unknown', '31 days ago']);
});
