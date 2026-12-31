// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import ReportForm from './ReportForm.svelte';
import { refuse, stubServer, type Sent } from '../test-stubs/server';

const report = {
	id: 3,
	person: 1,
	source_type: 'news',
	source_attribution: 'A newspaper',
	reporter_name: 'Private Name',
	reporter_contact: '+1 555 0100',
	narrative: 'Two men in uniform stopped the car.',
	is_private: true,
	sources: [],
	media_files: [],
};
const open = (props = {}) => {
	const onSuccess = vi.fn();
	render(ReportForm, {
		props: { person: { id: 1, name: 'A' }, reportId: 3, canMarkSensitive: false, onSuccess, onCancel: () => {}, ...props },
	});
	return onSuccess;
};

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

const source = { id: 40, source_type: 'news', source_attribution: 'Daily', date_start: null, narrative: 'Saw it', is_private: false, created_at: '' };

describe('the sources of a saved report', () => {
	const press = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }));
	const send = () => fireEvent.submit(document.querySelector('form')!);

	it('are shown, corrected, removed and added, one request each', async () => {
		const other = { ...source, id: 41, source_attribution: 'Neighbour' };
		const calls = stubServer({
			'GET /reports/3/': { ...report, sources: [source, other] },
			'GET /sources/?report=3': { results: [source, other], next: null },
			'PATCH /sources/40/': source,
			'DELETE /sources/41/': new Response(null, { status: 204 }),
			'POST /sources/': { ...source, id: 42 },
		});
		const onSuccess = open();
		await fireEvent.input(await screen.findByDisplayValue('Daily'), { target: { value: 'The Daily' } });
		await press('Remove source 2');
		await press('+ Add another source');
		const types = [...document.querySelectorAll<HTMLSelectElement>('select[id^=source-]')];
		await fireEvent.change(types[1], { target: { value: 'document' } });
		await send();
		await waitFor(() => expect(onSuccess).toHaveBeenCalled());
		expect(calls.filter((c) => c.method !== 'GET').map((c) => `${c.method} ${c.path}`)).toEqual([
			'DELETE /sources/41/', 'PATCH /sources/40/', 'POST /sources/',
		]);
		expect(calls.at(-1)!.body).toMatchObject({ report: 3, source_type: 'document' });
	});

	it('are not added twice when an answer is lost, and errors land on their row', async () => {
		let stored: unknown[] = [];
		const calls = stubServer({
			'GET /reports/3/': report,
			'GET /sources/?report=3': () => ({ results: stored, next: null }),
			'POST /sources/': ({ body }: Sent) => {
				if ((body as { source_type: string }).source_type === 'news')
					return refuse(400, { narrative: ['Too long.'] });
				stored = [{ ...(body as object), id: 50 }];
				return null;
			},
		});
		const onSuccess = open();
		await screen.findByDisplayValue('A newspaper');
		const choose = (value: string) =>
			fireEvent.change(document.querySelector('select[id^=source-]')!, { target: { value } });
		await press('+ Add a source');
		await choose('news');
		await send();
		await screen.findByText('Too long.');
		await screen.findByRole('button', { name: 'Save changes' });
		await choose('document');
		await send();
		await screen.findByText(/Your answers are still on this page/);
		await screen.findByRole('button', { name: 'Save changes' });
		await send();
		await waitFor(() => expect(onSuccess).toHaveBeenCalled());
		expect(calls.filter((c) => c.method === 'POST')).toHaveLength(2);
	});
});

describe('adding a report', () => {
	it('does not add a private one twice when the session ended in between', async () => {
		let session = true;
		let posts = 0;
		const text = 'Two men stopped the car.';
		stubServer({
			'GET /session/': () => ({ authenticated: session }),
			'POST /reports/': () => (posts++, session ? null : refuse(403, { detail: 'no' })),
			'GET /reports/?person=1': () => ({ results: session ? [{ ...report, narrative: text }] : [], next: null }),
		});
		const onSuccess = open({ reportId: null });
		await fireEvent.input(await screen.findByLabelText(/What happened/), { target: { value: text } });
		await fireEvent.change(document.getElementById('source_type')!, { target: { value: 'news' } });
		await fireEvent.click(document.getElementById('report_is_private')!);
		const send = async () => {
			await screen.findByRole('button', { name: 'Add report' });
			await fireEvent.submit(document.querySelector('form')!);
		};
		await send();
		await screen.findByText(/Your answers are still on this page/);
		session = false;
		await send();
		await screen.findByText(/You have been signed out/);
		session = true;
		await send();
		await waitFor(() => expect(onSuccess).toHaveBeenCalled());
		expect(posts).toBe(1);
	});
});

describe('editing a report', () => {
	it('sends only what changed', async () => {
		const calls = stubServer({ 'GET /reports/3/': report, 'PATCH /reports/3/': report });
		const onSuccess = open();
		const box = await screen.findByDisplayValue('A newspaper');
		await fireEvent.input(box, { target: { value: 'Another newspaper' } });
		await fireEvent.submit(document.querySelector('form')!);
		await waitFor(() => expect(onSuccess).toHaveBeenCalled());
		expect(calls.at(-1)!.body).toEqual({ source_attribution: 'Another newspaper' });
	});

	it('opens no form when the private answers did not arrive', async () => {
		const { reporter_name: _n, reporter_contact: _c, ...publicPart } = report;
		stubServer({ 'GET /reports/3/': publicPart });
		open();
		await screen.findByText(/signed out/);
		expect(document.querySelector('form')).toBeNull();
	});

	it('refuses the report of another case', async () => {
		stubServer({ 'GET /reports/3/': { ...report, person: 2 } });
		open();
		await screen.findByText('This report belongs to another case.');
		expect(document.querySelector('form')).toBeNull();
	});
});

describe('the private setting of a saved report', () => {
	it('is fixed with a reason for a volunteer, and free for an advocate', async () => {
		stubServer({ 'GET /reports/3/': report, 'GET /sources/?report=3': { results: [], next: null } });
		open({ canMarkSensitive: false });
		const box = await screen.findByRole('checkbox', { name: /Keep this report private/ });
		expect((box as HTMLInputElement).disabled).toBe(true);
		expect(screen.getByText(/Only an advocate or an administrator can make a private report public again/)).toBeTruthy();
		cleanup();
		open({ canMarkSensitive: true });
		const free = await screen.findByRole('checkbox', { name: /Keep this report private/ });
		expect((free as HTMLInputElement).disabled).toBe(false);
	});

	it('can still be set on a report that is not private yet', async () => {
		stubServer({
			'GET /reports/3/': { ...report, is_private: false },
			'GET /sources/?report=3': { results: [], next: null },
		});
		open({ canMarkSensitive: false });
		const box = await screen.findByRole('checkbox', { name: /Keep this report private/ });
		expect((box as HTMLInputElement).disabled).toBe(false);
	});

	it('shows the server\'s reason when it refuses', async () => {
		stubServer({
			'GET /reports/3/': { ...report, is_private: false },
			'GET /sources/?report=3': { results: [], next: null },
			'PATCH /reports/3/': () => refuse(400, { is_private: ['Only an advocate or an administrator can make this less strict.'] }),
		});
		open({ canMarkSensitive: false });
		await fireEvent.click(await screen.findByRole('checkbox', { name: /Keep this report private/ }));
		await fireEvent.click(await screen.findByRole('checkbox', { name: /Keep this report private/ }));
		await fireEvent.input(await screen.findByDisplayValue('Two men in uniform stopped the car.'), { target: { value: 'Changed.' } });
		await fireEvent.submit(document.querySelector('form')!);
		await screen.findByText(/Only an advocate or an administrator can make this less strict/);
	});
});
