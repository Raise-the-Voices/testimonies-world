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
		blocker: '',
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

	it('shows no download button for a refusal or a Non-State case, only when ready', async () => {
		const refusal = wire({ family_consent: 'no' }, [{ label: 'Family consent', fields: ['family_consent'] }], {
			blocker: 'family_refused',
			warnings: ['The family refused.'],
		});
		const nonState = wire({ perpetrator_type: 'non_state' }, [], {
			blocker: 'non_state',
			warnings: ['different form'],
		});
		for (const body of [refusal, nonState]) {
			stubApi(body);
			render(UnFilePage, { props: { data: { user: advocate } } as any });
			await screen.findByRole('heading', { name: 'UN file: Test Person' });
			expect(screen.queryByText(/Download UN form/)).toBeNull();
			expect(document.body.textContent).not.toContain('All required information is present');
			cleanup();
		}
		stubApi(wire({}, [], { ready: true }));
		render(UnFilePage, { props: { data: { user: advocate } } as any });
		expect(await screen.findByText(/Download UN form/)).toBeTruthy();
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

	describe('wrong values', () => {
		type Step = { status?: number; body?: unknown; fail?: boolean; gate?: Promise<void> };
		function stubSequence(steps: Step[]) {
			const calls: { method: string; body?: string }[] = [];
			let n = 0;
			vi.stubGlobal(
				'fetch',
				vi.fn(async (_url: string, init?: RequestInit) => {
					calls.push({ method: init?.method ?? 'GET', body: init?.body as string | undefined });
					const step = steps[Math.min(n++, steps.length - 1)];
					if (step.gate) await step.gate;
					if (step.fail) throw new TypeError('Failed to fetch');
					return new Response(JSON.stringify(step.body), {
						status: step.status ?? 200,
						headers: { 'content-type': 'application/json' },
					});
				}),
			);
			return calls;
		}
		const type = (id: string, value: string) =>
			fireEvent.input(document.getElementById(id)!, { target: { value } });
		const future = () => {
			const d = new Date();
			d.setDate(d.getDate() + 3);
			return d.toISOString().slice(0, 10);
		};
		const errorOf = (id: string) => document.getElementById(`${id}-error`)?.textContent ?? '';

		it('turns off the browser messages so ours show', async () => {
			stubApi(wire({}, threeMissing));
			await open();
			expect(document.querySelector('form')!.noValidate).toBe(true);
		});

		it('shows the error when the person leaves the box, and removes it when fixed', async () => {
			stubApi(wire({}, threeMissing));
			await open();
			await type('disappearance_date', future());
			expect(errorOf('disappearance_date')).toBe('');
			await fireEvent.blur(document.getElementById('disappearance_date')!);
			expect(errorOf('disappearance_date')).toContain('future');
			const box = document.getElementById('disappearance_date')!;
			expect(box.getAttribute('aria-invalid')).toBe('true');
			expect(box.getAttribute('aria-describedby')).toBe('disappearance_date-error');
			expect(document.getElementById('disappearance_date-error')!.getAttribute('role')).toBe('alert');
			await type('disappearance_date', '2020-01-02');
			expect(errorOf('disappearance_date')).toBe('');
			expect(box.getAttribute('aria-invalid')).toBe('false');
		});

		it('shows a birth after the disappearance under the date of birth', async () => {
			stubApi(wire({}, threeMissing));
			await open();
			await type('disappearance_date', '2020-01-02');
			await type('date_of_birth', '2021-01-01');
			await fireEvent.blur(document.getElementById('date_of_birth')!);
			expect(errorOf('date_of_birth')).toContain('after the day they disappeared');
		});

		it('a long text and a text of symbols show their own message', async () => {
			stubApi(wire({}, threeMissing));
			await open();
			await type('given_names', 'x y'.repeat(100));
			await fireEvent.blur(document.getElementById('given_names')!);
			expect(errorOf('given_names')).toContain('255');
			await type('place_of_birth', '????');
			await fireEvent.blur(document.getElementById('place_of_birth')!);
			expect(errorOf('place_of_birth')).toContain('real name or place');
			await type('given_names', 'محمد');
			expect(errorOf('given_names')).toBe('');
		});

		it('sends nothing when a value is wrong, goes to the first wrong box and says how many', async () => {
			const calls = stubSequence([{ body: wire({}, threeMissing) }]);
			await open();
			await type('disappearance_date', future());
			await type('given_names', '?????');
			await type('age', '500');
			await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
			const status = await screen.findByRole('status');
			await waitFor(() => expect(status.textContent).toContain('Not saved. Fix 3 answers.'));
			expect(calls.map((c) => c.method)).toEqual(['GET']);
			expect(document.activeElement?.id).toBe('given_names');
			expect(errorOf('age')).toContain('0 to 120');
			// what was typed is still there
			expect((document.getElementById('given_names') as HTMLInputElement).value).toBe('?????');
			// the count goes down as boxes are fixed, then the note goes
			await type('given_names', 'Ali');
			expect(status.textContent).toContain('Fix 2 answers.');
			await type('age', '30');
			expect(status.textContent).toContain('Fix 1 answer.');
			await type('disappearance_date', '2020-01-02');
			expect(status.textContent).not.toContain('Not saved');
		});

		it('missing answers do not stop a save', async () => {
			const calls = stubSequence([
				{ body: wire({}, threeMissing) },
				{ body: wire({ given_names: 'Ali' }, threeMissing) },
			]);
			await open();
			await type('given_names', 'Ali');
			await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
			await waitFor(() => expect(calls.map((c) => c.method)).toEqual(['GET', 'PATCH']));
			expect(JSON.parse(calls[1].body!)).toEqual({ given_names: 'Ali' });
		});

		it('shows a server 400 under its own box and keeps what was typed', async () => {
			stubSequence([
				{ body: wire({}, threeMissing) },
				{ status: 400, body: { given_names: ['The server says no.'], occupation: ['Nope too.'] } },
			]);
			await open();
			await type('given_names', 'Ali');
			await type('occupation', 'Teacher');
			await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
			await waitFor(() => expect(errorOf('given_names')).toBe('The server says no.'));
			expect(errorOf('occupation')).toBe('Nope too.');
			expect(document.activeElement?.id).toBe('given_names');
			expect(screen.getByRole('status').textContent).toContain('Not saved. Fix 2 answers.');
			expect((document.getElementById('given_names') as HTMLInputElement).value).toBe('Ali');
			expect((document.getElementById('occupation') as HTMLInputElement).value).toBe('Teacher');
			// editing the box removes the server message
			await type('given_names', 'Ali B');
			expect(errorOf('given_names')).toBe('');
			expect(errorOf('occupation')).toBe('Nope too.');
		});

		it('keeps everything typed when the network fails, and can save again', async () => {
			const calls = stubSequence([
				{ body: wire({}, threeMissing) },
				{ fail: true },
				{ body: wire({ given_names: 'Ali' }, threeMissing) },
			]);
			await open();
			await type('given_names', 'Ali');
			await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
			const banner = await screen.findByRole('alert');
			expect(banner.textContent).toContain('Not saved. Your answers are still on this page.');
			expect((document.getElementById('given_names') as HTMLInputElement).value).toBe('Ali');
			await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
			await waitFor(() => expect(calls.length).toBe(3));
			await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Saved.'));
		});

		it('sends once when Save is pressed twice, and keeps what is typed during the save', async () => {
			let release!: () => void;
			const gate = new Promise<void>((resolve) => (release = resolve));
			const calls = stubSequence([
				{ body: wire({}, threeMissing) },
				{ body: wire({ given_names: 'Ali' }, threeMissing), gate },
			]);
			await open();
			await type('given_names', 'Ali');
			const save = screen.getByRole('button', { name: /Save/ });
			const form = document.querySelector('form')!;
			await fireEvent.click(save);
			await fireEvent.submit(form);
			await fireEvent.submit(form);
			await type('occupation', 'typed while saving');
			release();
			await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeTruthy());
			expect(calls.filter((c) => c.method === 'PATCH').length).toBe(1);
			expect((document.getElementById('occupation') as HTMLInputElement).value).toBe('typed while saving');
			expect((document.getElementById('given_names') as HTMLInputElement).value).toBe('Ali');
			// the typed text is still unsaved
			expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(false);
		});

		it('an old file with a wrong value opens and shows the error on the box', async () => {
			stubApi(wire({ date_of_birth: '2021-01-01', disappearance_date: '2020-01-02' }, threeMissing));
			await open();
			expect(errorOf('date_of_birth')).toContain('after the day they disappeared');
		});
	});
});
