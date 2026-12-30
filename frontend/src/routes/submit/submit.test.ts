// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import Submit from './+page.svelte';
import { emptyPerson } from '$lib/personForm';
import { emptyReport, newLink } from '$lib/reportForm';
import { loadDraft, saveDraft } from '$lib/submitDraft';
import { navigationCalls } from '../../test-stubs/app-navigation';
import { advocate, refuse, rows, stubServer, volunteer, type Sent } from '../../test-stubs/server';

const answers = () => ({
	person: { ...emptyPerson(), name: 'Layla Test', country: 'Iraq', current_status: 'detained' },
	report: { ...emptyReport(), narrative: 'She was taken from her home at night.', source_type: 'firsthand' },
});
const open = (user: unknown = volunteer) =>
	render(Submit, { props: { data: { user } as never } });
const submit = () => fireEvent.submit(document.querySelector('form')!);

beforeEach(() => window.localStorage.clear());
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
	navigationCalls.length = 0;
});

describe('submitting a case', () => {
	it('sends the case and its first report in one request, then opens the case', async () => {
		saveDraft(volunteer.id, answers());
		const calls = stubServer({ 'GET /categories/': [], 'POST /persons/': { id: 9, report_id: 3 } });
		open();
		await submit();
		await waitFor(() => expect(navigationCalls).toContain('/persons/9'));
		const posts = calls.filter((c) => c.method === 'POST');
		expect(posts).toHaveLength(1);
		expect(posts[0].body).toMatchObject({
			name: 'Layla Test',
			report: { narrative: 'She was taken from her home at night.', source_type: 'firsthand' },
		});
		// A volunteer does not choose; the API decides.
		expect(posts[0].body).not.toHaveProperty('is_published');
		expect(loadDraft(volunteer.id)).toBeNull();
	});

	it('does not create the case again when only the answer was lost', async () => {
		saveDraft(volunteer.id, answers());
		let posts = 0;
		stubServer({
			'GET /categories/': [],
			'POST /persons/': () => (posts++, null),
			'GET /persons/9/': {
				id: 9,
				name: 'Layla Test',
				reports: [{ id: 3, narrative: 'She was taken from her home at night.' }],
			},
			'GET /persons/?name=Layla+Test&ordering=-created_at': rows({ id: 9, name: 'Layla Test' }),
		});
		open();
		await submit();
		const alert = await screen.findByText(/Your answers are still on this page/);
		expect(alert).toBeTruthy();
		await screen.findByRole('button', { name: /Submit|Publish/ });
		await submit();
		await waitFor(() => expect(navigationCalls).toContain('/persons/9'));
		expect(posts).toBe(1);
	});

	it('does not create a private case again when the session ended before the second attempt', async () => {
		const draft = answers();
		saveDraft(volunteer.id, draft);
		let session = true;
		let posts = 0;
		const calls = stubServer({
			'GET /categories/': [],
			'GET /session/': () => ({ authenticated: session }),
			// A visitor finds the case, but not its private report.
			'POST /persons/': () => (posts++, session ? null : refuse(403, { detail: 'Authentication credentials were not provided.' })),
			'GET /persons/9/': () => ({
				id: 9,
				name: 'Layla Test',
				reports: session ? [{ id: 3, narrative: draft.report.narrative, is_private: true }] : [],
			}),
			'GET /persons/?name=Layla+Test&ordering=-created_at': rows({ id: 9, name: 'Layla Test' }),
		});
		open();
		await submit();
		await screen.findByText(/Your answers are still on this page/);
		await screen.findByRole('button', { name: /Submit/ });
		session = false;
		await submit();
		await screen.findByText(/You have been signed out/);
		session = true;
		await screen.findByRole('button', { name: /Submit/ });
		await submit();
		await waitFor(() => expect(navigationCalls).toContain('/persons/9'));
		expect(posts).toBe(1);
		expect(calls.filter((c) => c.method === 'PATCH')).toEqual([]);
	});

	it('sends a photo chosen after the lost answer to the case it finds', async () => {
		const draft = answers();
		saveDraft(volunteer.id, draft);
		const calls = stubServer({
			'GET /categories/': [],
			'POST /persons/': null,
			'GET /persons/9/': { id: 9, name: 'Layla Test', reports: [{ id: 3, narrative: draft.report.narrative }] },
			'GET /persons/?name=': rows({ id: 9, name: 'Layla Test' }),
			'PATCH /persons/9/': { id: 9 },
			'PATCH /reports/3/': { id: 3 },
		});
		URL.createObjectURL ??= () => 'blob:x';
		URL.revokeObjectURL ??= () => {};
		open();
		await submit();
		await screen.findByText(/Your answers are still on this page/);
		const file = new File(['x'], 'layla.jpg', { type: 'image/jpeg' });
		await fireEvent.change(document.querySelector('input[type=file]')!, { target: { files: [file] } });
		await screen.findByRole('button', { name: /Submit/ });
		await submit();
		await waitFor(() => expect(navigationCalls).toContain('/persons/9'));
		const photos = calls.filter((c) => c.method === 'PATCH' && c.body instanceof FormData);
		expect(photos).toHaveLength(1);
		expect(((photos[0].body as FormData).get('profile_image') as File).name).toBe('layla.jpg');
		expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
	});

	it('keeps everything typed when the server refuses, and shows the message at its field', async () => {
		saveDraft(volunteer.id, answers());
		stubServer({
			'GET /categories/': [],
			'POST /persons/': () => refuse(400, { report: { narrative: ['Too short for us.'] } }),
		});
		open();
		await submit();
		await waitFor(() =>
			expect(document.getElementById('narrative-error')?.textContent).toContain('Too short for us.'),
		);
		expect((document.getElementById('name') as HTMLInputElement).value).toBe('Layla Test');
		expect(document.activeElement?.id).toBe('narrative');
	});

	it('restores a draft even while the categories do not load', async () => {
		saveDraft(volunteer.id, answers());
		stubServer({ 'GET /categories/': null });
		open();
		await waitFor(() =>
			expect((document.getElementById('name') as HTMLInputElement).value).toBe('Layla Test'),
		);
		expect(loadDraft(volunteer.id)).not.toBeNull();
	});

	it('ties a link to the person and the report, and shows a link that failed', async () => {
		const draft = answers();
		const good = { ...newLink(), url: 'https://example.org/a', visibility: 'public' as const };
		const bad = { ...newLink(), url: 'https://example.org/b', visibility: 'public' as const };
		saveDraft(advocate.id, { ...draft, report: { ...draft.report, links: [good, bad] } });
		const calls = stubServer({
			'GET /categories/': [],
			'POST /persons/': { id: 9, report_id: 3 },
			'POST /media/': ({ body }: Sent) =>
				(body as { url: string }).url.endsWith('/b') ? refuse(400, { url: ['Not reachable.'] }) : { id: 1 },
		});
		open(advocate);
		await submit();
		await screen.findByText(/Not reachable/);
		const media = calls.filter((c) => c.path === '/media/');
		expect(media[0].body).toMatchObject({ person: 9, report: 3, url: 'https://example.org/a' });
		expect(document.body.textContent).toContain('https://example.org/b');
		expect(document.body.textContent).toContain('Not reachable.');
		expect(navigationCalls).toEqual([]);
	});

	it('asks for the kind of source instead of assuming one', async () => {
		const draft = answers();
		saveDraft(volunteer.id, { ...draft, report: { ...draft.report, source_type: '' } });
		const calls = stubServer({ 'GET /categories/': [] });
		open();
		await submit();
		await waitFor(() => expect(document.getElementById('source_type-error')).not.toBeNull());
		expect(calls.some((c) => c.method === 'POST')).toBe(false);
	});
});
