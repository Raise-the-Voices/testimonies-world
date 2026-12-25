// @vitest-environment jsdom
/**
 * The UN file page: what the team sees after saving, and what links to what.
 *
 * Only the network is stubbed (fetch). The page is the real one.
 */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { cleanup, render, waitFor, fireEvent, screen } from '@testing-library/svelte';

let guard: ((nav: { cancel: () => void; type: string }) => void) | undefined;
vi.mock('$app/navigation', () => ({
	beforeNavigate: (fn: typeof guard) => {
		guard = fn;
	},
	goto: async () => {},
	invalidateAll: async () => {},
}));

import UnFilePage from './+page.svelte';
import { page } from '../../../test-stubs/app-state';

const advocate = { authenticated: true, groups: ['Advocate'], is_staff: false };

// The API returns every answer box, empty ones as '' (dates and age as null)
const blank: Record<string, unknown> = Object.fromEntries([
	...[
		'given_names', 'family_names', 'name_original_language', 'aliases', 'gender', 'occupation',
		'father_name', 'mother_name', 'place_of_birth', 'id_type', 'id_number', 'id_issue_place',
		'nationality', 'address', 'other_address', 'marital_status', 'indigenous', 'pregnant',
		'disappearance_place', 'seen_after', 'last_seen_date', 'last_seen_place', 'circumstances',
		'perpetrator_type', 'perpetrator_details', 'witnesses', 'additional_information',
		'complaints', 'other_steps', 'no_action_reason', 'submitter_role', 'submitter_given_name',
		'submitter_family_name', 'submitter_relationship', 'submitter_contact', 'organization_name',
		'organization_contact', 'family_consent', 'consent_given_by', 'can_follow_up',
		'keep_name_confidential', 'internal_notes',
	].map((k) => [k, '']),
	...['date_of_birth', 'age', 'id_issue_date', 'disappearance_date', 'consent_date'].map((k) => [k, null]),
	['date_is_approximate', false],
]);

function wire(fileOverrides: Record<string, unknown>, groups: { label: string; fields: string[] }[], extra = {}) {
	return {
		person_id: 7,
		name: 'Test Person',
		country: 'X',
		current_status: 'disappeared',
		missing: groups.map((g) => g.label),
		missing_fields: groups.flatMap((g) => g.fields),
		missing_groups: groups,
		ready: false,
		warnings: [],
		urgent: false,
		suggestions: {},
		last_submitter: null,
		file: { ...blank, given_names: 'Test Person', updated_at: '2026-12-25T10:00:00Z', ...fileOverrides },
		...extra,
	};
}

const threeMissing = [
	{ label: 'Place of disappearance', fields: ['disappearance_place'] },
	{ label: 'Who is submitting', fields: ['submitter_contact'] },
	{ label: 'Follow-up with the family', fields: ['can_follow_up'] },
];

function stubApi(first: unknown, afterSave?: unknown) {
	const calls: { method: string; body?: string }[] = [];
	let n = 0;
	vi.stubGlobal(
		'fetch',
		vi.fn(async (_url: string, init?: RequestInit) => {
			calls.push({ method: init?.method ?? 'GET', body: init?.body as string | undefined });
			const body = n++ === 0 ? first : (afterSave ?? first);
			return new Response(JSON.stringify(body), {
				status: 200,
				headers: { 'content-type': 'application/json' },
			});
		}),
	);
	return calls;
}

beforeEach(() => {
	page.params = { id: '7' };
	guard = undefined;
	// jsdom does not implement scrolling
	Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

async function open() {
	render(UnFilePage, { props: { data: { user: advocate } } as any });
	await screen.findByText('Still missing');
}

describe('UN file page', () => {
	it('links each missing item to its exact box and marks the box as required', async () => {
		stubApi(wire({}, threeMissing));
		await open();
		const link = screen.getByRole('link', { name: 'Who is submitting' });
		await fireEvent.click(link);
		expect(document.activeElement?.id).toBe('submitter_contact');
		const field = document.getElementById('submitter_contact')!.closest('.field')!;
		expect(field.textContent).toContain('Required. Not answered yet.');
		// A box that is not missing carries no such note
		expect(document.getElementById('given_names')!.closest('.field')!.textContent).not.toContain(
			'Not answered yet',
		);
	});

	it('after a save, says how many are missing and links to the first', async () => {
		const saved = wire({ given_names: 'Changed', updated_at: '2026-12-25T11:30:00Z' }, threeMissing);
		stubApi(wire({}, threeMissing), saved);
		await open();
		await fireEvent.input(document.getElementById('given_names')!, { target: { value: 'Changed' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
		const status = await screen.findByRole('status');
		await waitFor(() =>
			expect(status.textContent).toContain('Saved. 3 required answers are still missing.'),
		);
		expect(status.querySelector('a')?.textContent).toBe('Place of disappearance');
		expect(document.body.textContent).toContain('Last saved');
	});

	it('says "All required information is present" only when nothing is missing', async () => {
		stubApi(wire({}, threeMissing), wire({ updated_at: '2026-12-25T11:30:00Z' }, [], { ready: true }));
		await open();
		await fireEvent.input(document.getElementById('given_names')!, { target: { value: 'X Y' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
		await waitFor(() =>
			expect(screen.getByRole('status').textContent).toContain(
				'Saved. All required information is present.',
			),
		);
	});

	it('never says everything is present for a Non-State case', async () => {
		stubApi(wire({ perpetrator_type: 'non_state' }, [], { warnings: ['different form'] }));
		render(UnFilePage, { props: { data: { user: advocate } } as any });
		await screen.findByText('different form');
		expect(document.body.textContent).not.toContain('All required information is present');
	});

	it('treats a refusal as an answer, not a missing item', async () => {
		const groups = [
			{ label: 'Family consent', fields: ['family_consent'] },
			{ label: 'Who is submitting', fields: ['submitter_contact'] },
		];
		stubApi(wire({ family_consent: 'no' }, groups));
		await open();
		const items = document.querySelectorAll('ul.missing li');
		expect([...items].map((li) => li.textContent?.trim())).toEqual(['Who is submitting']);
	});

	it('asks before leaving with unsaved answers, not otherwise', async () => {
		stubApi(wire({}, threeMissing));
		await open();
		const confirmSpy = vi.fn(() => false);
		vi.stubGlobal('confirm', confirmSpy);
		const cancel = vi.fn();
		guard!({ cancel, type: 'link' });
		expect(confirmSpy).not.toHaveBeenCalled();
		await fireEvent.input(document.getElementById('given_names')!, { target: { value: 'Edited' } });
		guard!({ cancel, type: 'link' });
		expect(confirmSpy).toHaveBeenCalledOnce();
		expect(cancel).toHaveBeenCalledOnce();
		confirmSpy.mockReturnValue(true);
		cancel.mockClear();
		guard!({ cancel, type: 'link' });
		expect(cancel).not.toHaveBeenCalled();
	});
});
