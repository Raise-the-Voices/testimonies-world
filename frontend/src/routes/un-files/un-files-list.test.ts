// @vitest-environment jsdom
/** The UN files list: a refusal or a Non-State case is never counted as complete. */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { cleanup, render, screen, fireEvent } from '@testing-library/svelte';

import ListPage from './+page.svelte';

const advocate = { authenticated: true, groups: ['Advocate'], is_staff: false };

function row(id: number, name: string, extra: Record<string, unknown> = {}) {
	return {
		person_id: id, name, country: 'X', current_status: 'disappeared',
		missing: [], missing_fields: [], missing_groups: [], ready: false, blocker: '',
		warnings: [], urgent: false, ...extra,
	};
}

const rows = [
	row(1, 'Complete Case', { ready: true }),
	row(2, 'Missing Case', { missing: ['Full name'] }),
	row(3, 'Refused Case', { blocker: 'family_refused', warnings: ['The family refused.'] }),
	row(4, 'Refused Org Case', {
		missing: ['Family consent'], blocker: 'family_refused', warnings: ['The family refused.'],
	}),
	row(5, 'Non State Case', { blocker: 'non_state', warnings: ['different form'] }),
];

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

async function open() {
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => new Response(JSON.stringify(rows), { status: 200, headers: { 'content-type': 'application/json' } })),
	);
	render(ListPage, { props: { data: { user: advocate } } as any });
	await screen.findByText('Complete Case');
}

const shown = () => [...document.querySelectorAll('.card strong a, .card a strong')].map((e) => e.textContent);

describe('UN files list', () => {
	it('counts only downloadable cases as complete', async () => {
		await open();
		expect(document.body.textContent).toContain('1 of 5 cases have all required information.');
	});

	it('says "All required information is present" only on the ready case', async () => {
		await open();
		expect(document.body.textContent!.match(/All required information is present/g)).toHaveLength(1);
	});

	it('the "All information present" filter shows only the ready case', async () => {
		await open();
		await fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'complete' } });
		expect(shown()).toEqual(['Complete Case']);
	});

	it('the "Something missing" filter leaves out refusals and Non-State cases', async () => {
		await open();
		await fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'incomplete' } });
		expect(shown()).toEqual(['Missing Case']);
	});

	it('a refusal says so and does not list its consent as missing', async () => {
		await open();
		const card = screen.getByText('Refused Org Case').closest('.card')!;
		expect(card.textContent).toContain('The family refused.');
		expect(card.textContent).not.toContain('Missing:');
	});
});
