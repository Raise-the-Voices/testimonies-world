// @vitest-environment jsdom
/**
 * The case-page adoption control: which control each state shows, and
 * that a holder's name is shown as text, never as markup.
 */
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest';
import { cleanup, render, screen, fireEvent, waitFor } from '@testing-library/svelte';

vi.mock('$lib/api', () => ({
	getCaseAdoption: vi.fn(),
	adoptCase: vi.fn(),
	releaseCase: vi.fn(),
}));

import * as api from '$lib/api';
import { ApiError } from '$lib/api/errors';
import CaseAdoption from './CaseAdoption.svelte';

const free = { adopted_by_me: false, adopter_name: null, adoption_expires_on: null };
const mine = { adopted_by_me: true, adopter_name: 'Nadia Haddad', adoption_expires_on: '2027-01-18' };

beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);

describe('CaseAdoption', () => {
	it('offers "Adopt this case" when nobody holds it, and shows mine after', async () => {
		vi.mocked(api.getCaseAdoption).mockResolvedValue(free);
		vi.mocked(api.adoptCase).mockResolvedValue(mine);
		render(CaseAdoption, { props: { personId: 7 } });
		await fireEvent.click(await screen.findByRole('button', { name: 'Adopt this case' }));
		expect(api.adoptCase).toHaveBeenCalledWith(7);
		expect(await screen.findByRole('button', { name: 'Still on it' })).toBeTruthy();
		expect(screen.getByRole('button', { name: 'Let go' })).toBeTruthy();
	});

	it('"Still on it" renews', async () => {
		vi.mocked(api.getCaseAdoption).mockResolvedValue(mine);
		vi.mocked(api.adoptCase).mockResolvedValue(mine);
		render(CaseAdoption, { props: { personId: 7 } });
		await fireEvent.click(await screen.findByRole('button', { name: 'Still on it' }));
		expect(api.adoptCase).toHaveBeenCalledWith(7);
	});

	it('"Let go" releases and goes back to "Adopt this case"', async () => {
		vi.mocked(api.getCaseAdoption).mockResolvedValue(mine);
		vi.mocked(api.releaseCase).mockResolvedValue(undefined);
		render(CaseAdoption, { props: { personId: 7 } });
		await fireEvent.click(await screen.findByRole('button', { name: 'Let go' }));
		expect(api.releaseCase).toHaveBeenCalledWith(7);
		expect(await screen.findByRole('button', { name: 'Adopt this case' })).toBeTruthy();
	});

	it('shows the holder\'s name and no button when someone else holds it', async () => {
		vi.mocked(api.getCaseAdoption).mockResolvedValue({
			adopted_by_me: false, adopter_name: 'Omar', adoption_expires_on: null,
		});
		render(CaseAdoption, { props: { personId: 7 } });
		expect(await screen.findByText('Omar is following this case')).toBeTruthy();
		expect(screen.queryByRole('button')).toBeNull();
	});

	it('renders a name that looks like markup as text', async () => {
		vi.mocked(api.getCaseAdoption).mockResolvedValue({
			adopted_by_me: false, adopter_name: '<img src=x onerror=alert(1)>', adoption_expires_on: null,
		});
		const { container } = render(CaseAdoption, { props: { personId: 7 } });
		await screen.findByText('<img src=x onerror=alert(1)> is following this case');
		expect(container.querySelector('img')).toBeNull();
	});

	it('a 409 switches to the holder and says so', async () => {
		vi.mocked(api.getCaseAdoption).mockResolvedValue(free);
		const body = { adopted_by_me: false, adopter_name: 'Omar', adoption_expires_on: null };
		vi.mocked(api.adoptCase).mockRejectedValue(
			new ApiError('Someone else is following this case.', 409, 'Conflict', {}, body, [], 'application/json'),
		);
		render(CaseAdoption, { props: { personId: 7 } });
		await fireEvent.click(await screen.findByRole('button', { name: 'Adopt this case' }));
		await waitFor(() => expect(screen.getByText('Omar is following this case')).toBeTruthy());
		expect(screen.getByRole('alert').textContent).toContain('already following');
	});

	it('shows nothing when the state cannot be read', async () => {
		vi.mocked(api.getCaseAdoption).mockRejectedValue(new Error('boom'));
		const { container } = render(CaseAdoption, { props: { personId: 7 } });
		await waitFor(() => expect(api.getCaseAdoption).toHaveBeenCalled());
		expect(container.querySelector('.case-adoption')).toBeNull();
	});
});
