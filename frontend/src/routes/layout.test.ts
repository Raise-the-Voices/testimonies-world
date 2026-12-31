// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';

const getSession = vi.fn();
vi.mock('$lib/api', async (original) => ({ ...(await original<object>()), getSession }));

const volunteer = { authenticated: true, id: 7, username: 'nadia', groups: ['Volunteer'] };
const visitor = { authenticated: false };

async function freshLoad() {
	vi.resetModules();
	return (await import('./+layout')).load;
}
const run = (load: Awaited<ReturnType<typeof freshLoad>>) => load({ fetch } as never);

beforeEach(() => getSession.mockReset());

describe('the session the layout shows', () => {
	it('stays signed in when the session cannot be read for a moment', async () => {
		for (const failure of [new TypeError('Failed to fetch'), new ApiError('Server error', 503, 'x'), new ApiError('Network error', 0, '')]) {
			const load = await freshLoad();
			getSession.mockResolvedValueOnce(volunteer);
			await run(load);
			getSession.mockRejectedValueOnce(failure);
			const data = await run(load);
			expect(data.user).toEqual(volunteer);
			expect(data.error).toBeTruthy();
		}
	});

	it('is signed out when the server says so', async () => {
		const load = await freshLoad();
		getSession.mockResolvedValueOnce(volunteer);
		await run(load);
		getSession.mockResolvedValueOnce(visitor);
		expect((await run(load)).user).toEqual(visitor);
		getSession.mockResolvedValueOnce(volunteer);
		await run(load);
		getSession.mockRejectedValueOnce(new ApiError('Not signed in', 401, 'x'));
		expect((await run(load)).user.authenticated).toBe(false);
	});

	it('does not invent a user when none was known', async () => {
		const load = await freshLoad();
		getSession.mockRejectedValueOnce(new TypeError('Failed to fetch'));
		const data = await run(load);
		expect(data.user.authenticated).toBe(false);
	});

	it('does not bring back a user after a sign-out', async () => {
		const load = await freshLoad();
		getSession.mockResolvedValueOnce(volunteer);
		await run(load);
		getSession.mockResolvedValueOnce(visitor);
		await run(load);
		getSession.mockRejectedValueOnce(new TypeError('Failed to fetch'));
		expect((await run(load)).user.authenticated).toBe(false);
	});
});
