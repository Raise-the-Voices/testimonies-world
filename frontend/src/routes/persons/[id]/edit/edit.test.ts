// @vitest-environment jsdom
/**
 * Editing a case must not lose anything the editor did not touch. The page and
 * the API client are the real ones; only the network is stubbed.
 */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { cleanup, render, waitFor, fireEvent } from '@testing-library/svelte';
import EditCase from './+page.svelte';
import { page } from '../../../../test-stubs/app-state';
import { navigationCalls } from '../../../../test-stubs/app-navigation';
import { stubServer, volunteer, type Sent } from '../../../../test-stubs/server';

/** One case as the API sends it to the team. */
const wirePerson = {
	id: 1,
	name: 'Yawar Habib',
	country: 'Afghanistan',
	legal_name: '',
	aliases: '',
	ethnicity: 'Pashtun',
	gender: 'F',
	current_status: 'disappeared',
	medical_status: 'unknown',
	medical_notes: '',
	rough_location: 'Kabul',
	precise_location: '',
	last_known_date: '2026-01-15',
	summary_narrative: 'Last seen on the way to the office.',
	occupation: 'Teacher',
	age_at_incident: 42,
	authoritative_source: 'ACGT',
	authoritative_url: 'https://example.org/case/12345',
	quality_tier: 2,
	is_published: true,
	date_of_birth: null,
	case_received_date: null,
	profile_image_url: null,
	profile_image: null,
	consent_public_publication: 'pending',
	public_identity_level: 'anonymous',
	photograph_public: 'pending',
	categories: [],
	reports: [],
	media_files: [],
	family: [],
	father_name: null,
	days_since_last_report: null,
	status_history: [],
	created_by: 10,
	created_at: '2026-10-05T16:16:59.657486Z',
	updated_at: '2026-10-05T16:16:59.657486Z'
};

let person: Record<string, unknown>;
let calls: Sent[];
const patches = () => calls.filter((c) => c.method === 'PATCH').map((c) => c.body);

beforeEach(() => {
	person = { ...wirePerson };
	page.params = { id: '1' };
	calls = stubServer({
		'GET /categories/': [],
		'PATCH /persons/1/': () => person,
		'GET /persons/1/': () => person,
	});
});

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
	navigationCalls.length = 0;
});

/** Open the edit form for the case and wait for it to load. */
async function openEditForm() {
	const { container } = render(EditCase, {
		props: { data: { user: volunteer, error: null } }
	});
	await waitFor(() => {
		expect(container.querySelector('#last_known_date')).not.toBeNull();
	}, { timeout: 5000 });
	return container;
}

const type = (container: HTMLElement, id: string, value: string) =>
	fireEvent.input(container.querySelector(`#${id}`)!, { target: { value } });
const save = (container: HTMLElement) => fireEvent.submit(container.querySelector('form')!);
const fieldValue = (container: HTMLElement, id: string) =>
	container.querySelector<HTMLInputElement>(`#${id}`)?.value;

describe('editing a case', () => {
	it('shows what the case holds', async () => {
		const container = await openEditForm();
		expect(fieldValue(container, 'last_known_date')).toBe('2026-01');
		expect(fieldValue(container, 'age_at_incident')).toBe('42');
		expect(fieldValue(container, 'gender')).toBe('F');
		expect(fieldValue(container, 'authoritative_url')).toBe('https://example.org/case/12345');
	});

	it('sends only the changed answers and returns to the case', async () => {
		const container = await openEditForm();
		await type(container, 'occupation', 'Nurse');
		await save(container);
		await waitFor(() => expect(patches()).toEqual([{ occupation: 'Nurse' }]));
		await waitFor(() => expect(navigationCalls).toContain('/persons/1'));
	});

	it('empties an answer that was cleared', async () => {
		const container = await openEditForm();
		await type(container, 'last_known_date', '');
		await type(container, 'age_at_incident', '');
		await save(container);
		await waitFor(() => expect(patches()).toEqual([{ last_known_date: null, age_at_incident: null }]));
	});

	it('shows no form when the private answers did not arrive', async () => {
		for (const key of ['legal_name', 'medical_notes', 'precise_location']) delete person[key];
		const { container } = render(EditCase, { props: { data: { user: volunteer, error: null } } });
		await waitFor(() => expect(container.textContent).toContain('signed out'));
		expect(container.querySelector('form')).toBeNull();
	});

	it('shows no form when the case could not be read', async () => {
		calls = stubServer({ 'GET /categories/': [], 'GET /persons/1/': null });
		const { container } = render(EditCase, { props: { data: { user: volunteer, error: null } } });
		await waitFor(() => expect(container.querySelector('[role="alert"]')).not.toBeNull());
		expect(container.querySelector('form')).toBeNull();
	});

	it('removes the photo by sending null', async () => {
		person.profile_image_url = '/public-media/x.jpg';
		const container = await openEditForm();
		const remove = [...container.querySelectorAll('button')].find((b) => /remove photo/i.test(b.textContent!))!;
		await fireEvent.click(remove);
		await save(container);
		await waitFor(() => expect(patches()).toEqual([{ profile_image: null }]));
	});
});
