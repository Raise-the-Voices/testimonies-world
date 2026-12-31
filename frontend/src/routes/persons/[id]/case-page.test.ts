// @vitest-environment jsdom
/**
 * The case page: what a visitor and each team role see, with only the network
 * stubbed.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import CasePage from './+page.svelte';
import { load, type CasePerson } from './+page';
import type { FamilyRelationshipRow, Media, Report, User } from '$lib/types';

const visitor: User = { authenticated: false };
const volunteer = { id: 7, authenticated: true, username: 'vera', groups: ['Volunteer'] } as User;
const advocate = { id: 8, authenticated: true, username: 'adam', groups: ['Advocate'] } as User;
const admin = { id: 9, authenticated: true, username: 'boss', groups: [], is_staff: true } as User;

const report: Report = {
	id: 11, person: 1, source_type: 'firsthand', source_attribution: 'Family', narrative: 'Age <18 at the time.',
	date_start: '2026-02-02', created_by: 99, created_at: '2026-02-03T10:00:00Z', updated_at: '2026-02-03T10:00:00Z',
};
const upload: Media = {
	id: 21, person: 1, report: 11, media_type: 'document', visibility: 'public', url: '', uploaded_by: 99,
	file: '/media/evidence/letter.pdf', description: 'Court letter', created_at: '2026-02-03T10:00:00Z',
};
const person: CasePerson = {
	id: 1, name: 'Ahmad Al-Yusuf', legal_name: 'Ahmad Yusuf Karim', country: 'Syria', current_status: 'detained',
	medical_status: 'unknown', date_of_birth: '1990-03-01', summary_narrative: 'Taken from his home.',
	is_published: true, reports: [report], withheld: [], created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-02T00:00:00Z',
};

let media: Record<string, Media[]>;
let links: FamilyRelationshipRow[];
let hold: Record<string, Promise<void>>;

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
}
const api = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
	const url = new URL(String(input), 'http://localhost');
	const id = url.searchParams.get('person') ?? '';
	if (init?.method === 'PATCH') return json({ ...links[0], ...JSON.parse(String(init.body)) });
	if (url.pathname === '/api/media/') {
		await hold[id];
		return json({ count: 0, next: null, previous: null, results: media[id] ?? [] });
	}
	if (url.pathname === '/api/relationships/') {
		const page = Number(url.searchParams.get('page') ?? 1);
		return json({
			count: links.length, previous: null, results: links.slice((page - 1) * 10, page * 10),
			next: links.length > page * 10 ? 'more' : null,
		});
	}
	return json({ results: [], count: 0, next: null });
});

beforeEach(() => {
	Element.prototype.animate ??= () => ({ cancel() {}, finish() {} }) as unknown as Animation;
	media = {};
	links = [];
	hold = {};
	api.mockClear();
	vi.stubGlobal('fetch', api);
});
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

function show(user: User, changes: Partial<CasePerson> = {}) {
	return render(CasePage, { props: { data: { user, error: null, person: { ...person, ...changes } } as never } });
}

describe('loading a case', () => {
	const open = (id: string, answer: () => Response) =>
		load({ params: { id }, fetch: async () => answer() } as unknown as Parameters<typeof load>[0]);

	it('answers 404 for a case that is missing, private or not a number', async () => {
		await expect(open('5', () => json({ detail: 'No Person matches the given query.' }, 404))).rejects.toMatchObject({
			status: 404, body: { message: expect.stringMatching(/no public case/) },
		});
		await expect(open('abc', () => json({}))).rejects.toMatchObject({ status: 404 });
	});

	it('keeps the status of a server failure', async () => {
		await expect(open('5', () => json({ detail: 'down' }, 502))).rejects.toMatchObject({ status: 502 });
		// Too many requests is not "case not found" either.
		await expect(open('5', () => json({ detail: 'slow down' }, 429))).rejects.toMatchObject({ status: 429 });
		await expect(open('5', () => new Response(null, { status: 301 }))).rejects.toMatchObject({ status: 503 });
	});
});

describe('the head of the page', () => {
	it('names the case for shared links', async () => {
		show(visitor);
		await waitFor(() => expect(document.title).toContain('Ahmad Al-Yusuf'));
	});

	it('never carries a name that is withheld from the public', async () => {
		show(advocate, { withheld: ['identity'], public_reference: 'ED-2026-0042' });
		await waitFor(() => expect(document.title).toContain('ED-2026-0042'));
		expect(document.head.innerHTML).not.toContain('Ahmad');
		expect(document.head.innerHTML).not.toContain('Taken from');
		cleanup();
		show(advocate, { public_identity_level: 'partial' });
		await waitFor(() => expect(document.title).toContain('Case 1'));
		expect(document.head.innerHTML).not.toContain('Ahmad');
	});
});

describe('what a visitor sees', () => {
	it('is not the legal name, even if the server sent it', () => {
		const { container } = show(visitor);
		expect(container.textContent).not.toContain('Ahmad Yusuf Karim');
		cleanup();
		expect(show(volunteer).container.textContent).toContain('Ahmad Yusuf Karim');
	});

	it('says what is withheld and never "undefined"', () => {
		const { container } = show(visitor, {
			name: 'Identity withheld', legal_name: undefined, aliases: '', country: '', date_of_birth: null,
			summary_narrative: '', withheld: ['identity', 'photograph'], reports: [{ ...report, narrative: '', source_attribution: '' }],
		});
		expect(container.textContent!.replace(/\s+/g, ' ')).toContain(
			'Withheld to protect the person and the family: identity, photograph.',
		);
		expect(container.textContent).not.toMatch(/undefined|null|Country/);
	});

	it('shows the date of birth of the record in every time zone', () => {
		const zone = process.env.TZ;
		process.env.TZ = 'America/New_York';
		try {
			expect(show(visitor).container.textContent).toContain('1 Mar 1990');
		} finally {
			if (zone === undefined) delete process.env.TZ;
			else process.env.TZ = zone;
		}
	});
});

describe('files', () => {
	it('open from the gallery and from their report', async () => {
		media = { '1': [upload] };
		show(visitor, { reports: [{ ...report, media_files: [upload] }] });
		await fireEvent.click(screen.getByRole('button', { name: /Family/ }));
		await waitFor(() => expect(screen.getAllByRole('link', { name: /Court letter/ })).toHaveLength(2));
		for (const link of screen.getAllByRole('link', { name: /Court letter/ })) {
			expect(link.getAttribute('href')).toBe('/media/evidence/letter.pdf');
		}
		expect(screen.getByText(/Age <18 at the time/)).toBeTruthy();
	});

	it('of the case left behind do not appear in the next one', async () => {
		let release = () => {};
		hold['1'] = new Promise((done) => (release = done));
		media = { '1': [upload], '2': [] };
		const { rerender } = show(visitor);
		await rerender({ data: { user: visitor, error: null, person: { ...person, id: 2, name: 'Someone else' } } as never });
		await screen.findByText('No media attached yet.');
		release();
		await new Promise((r) => setTimeout(r, 20));
		expect(screen.queryByText('Court letter')).toBeNull();
		expect(screen.getByText('No media attached yet.')).toBeTruthy();
	});
});

describe('family links', () => {
	const parentOfOpenCase: FamilyRelationshipRow = {
		id: 31, person_a: 2, person_b: 1, person_a_name: 'Lina', person_b_name: 'Ahmad',
		relationship_type: 'parent', notes: '',
	};

	it('are shown and saved the right way round when this person is the second one', async () => {
		links = [parentOfOpenCase]; // Ahmad is the parent of Lina.
		show(volunteer);
		const row = (await screen.findByRole('link', { name: 'Lina' })).closest('li')!;
		expect(row.textContent).toContain('Child');
		await fireEvent.click(screen.getByRole('button', { name: 'Edit relationship with Lina' }));
		expect((document.getElementById('rel-type') as HTMLSelectElement).value).toBe('child');
		await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
		await waitFor(() => expect(api.mock.calls.some(([, init]) => init?.method === 'PATCH')).toBe(true));
		const patch = api.mock.calls.find(([, init]) => init?.method === 'PATCH')!;
		expect(JSON.parse(String(patch[1]!.body)).relationship_type).toBe('parent');
	});

	it('are all listed, not only the first ten', async () => {
		links = Array.from({ length: 12 }, (_, i) => ({
			...parentOfOpenCase, id: i + 1, person_a: 100 + i, person_a_name: `Relative ${i + 1}`,
		}));
		show(visitor);
		expect(await screen.findByRole('link', { name: 'Relative 12' })).toBeTruthy();
	});
});

describe('facts and sources', () => {
	const source = { id: 5, source_type: 'news' as const, source_attribution: 'Daily', narrative: 'Saw the arrest.', is_private: true, created_at: '' };

	it('shows age and occupation when the API sends them, an age of 0 included', () => {
		const { container } = show(visitor, { age_at_incident: 0, occupation: 'Teacher' });
		expect(container.textContent).toMatch(/Age at the time\s*0\s*Occupation\s*Teacher/);
		cleanup();
		const masked = show(visitor, { age_at_incident: null, occupation: '' }).container;
		expect(masked.textContent).not.toMatch(/Age at the time|Occupation/);
	});

	it('lists the sources of an opened report, and marks private ones for the team', async () => {
		show(volunteer, { reports: [{ ...report, sources: [source] }] });
		await fireEvent.click(screen.getByRole('button', { name: /Family/ }));
		const item = screen.getByText('Daily').closest('li')!;
		expect(item.textContent).toMatch(/News.*Daily.*Private.*Saw the arrest\./s);
	});
});

describe('controls follow what the role may do', () => {
	beforeEach(() => {
		media = { '1': [upload] };
		links = [{ id: 1, person_a: 1, person_b: 2, person_a_name: 'A', person_b_name: 'Lina', relationship_type: 'child', notes: '' }];
	});
	const names = async (user: User) => {
		show(user);
		await screen.findByRole('link', { name: 'Lina' });
		await screen.findByRole('link', { name: /Court letter/ });
		return screen.queryAllByRole('button').map((b) => b.getAttribute('aria-label') ?? b.textContent?.trim());
	};

	it('volunteer: no deleting of cases, family links or the work of others', async () => {
		const buttons = await names(volunteer);
		expect(buttons).not.toContain('Delete case');
		expect(buttons.filter((b) => b?.startsWith('Delete'))).toEqual([]);
		expect(buttons).not.toContain('Edit Court letter');
	});

	it('volunteer: their own upload', async () => {
		media = { '1': [{ ...upload, uploaded_by: 7 }] };
		expect(await names(volunteer)).toContain('Delete Court letter');
	});

	it('advocate: everything but the case; admin: the case too', async () => {
		const buttons = await names(advocate);
		expect(buttons).toEqual(expect.arrayContaining(['Delete Court letter', 'Delete relationship with Lina', 'Delete report: Family']));
		expect(buttons).not.toContain('Delete case');
		cleanup();
		expect(await names(admin)).toContain('Delete case');
	});

	it('marks a private report', () => {
		const { container } = show(volunteer, { reports: [{ ...report, is_private: true }] });
		expect(container.querySelector('.report .private-mark')?.textContent).toContain('Private');
	});
});
