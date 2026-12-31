import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './api/errors';
import { describeFailure } from './formError';

const session = (authenticated: boolean) =>
	vi.stubGlobal('fetch', vi.fn(async () => Response.json({ authenticated })));
afterEach(() => vi.unstubAllGlobals());

describe('describeFailure', () => {
	it('tells a lost session from a missing permission', async () => {
		const refused = new ApiError('You do not have permission.', 403, 'Forbidden');
		session(false);
		expect((await describeFailure(refused)).kind).toBe('session');
		session(true);
		expect(await describeFailure(refused)).toMatchObject({
			kind: 'permission',
			message: 'You do not have permission.',
		});
	});

	it('never shows the text of a program error', async () => {
		const { message } = await describeFailure(new TypeError('x is undefined'));
		expect(message).not.toContain('undefined');
	});

	it('speaks of typed answers only when something was being saved', async () => {
		const down = new ApiError('No answer.', 0, '');
		expect((await describeFailure(down)).message).toContain('Your answers are still on this page');
		expect((await describeFailure(down, 'load')).message).toBe('No answer.');
	});
});
