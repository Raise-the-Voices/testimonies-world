import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./api', () => ({ getSession: vi.fn() }));

import { getSession } from './api';
import { ApiError } from './api/errors';
import { createOnce, lookAgain } from './createOnce';

const lost = () => new ApiError('no answer', 0, 'network');
const refused = () => new ApiError('Authentication credentials were not provided.', 403, '');
const signedIn = (authenticated: boolean) => vi.mocked(getSession).mockResolvedValue({ authenticated });

beforeEach(() => {
	lookAgain.afterMs = 0;
	signedIn(true);
});

describe('createOnce', () => {
	it('sends one request however often it is asked', async () => {
		const send = vi.fn(async () => ({ id: 1 }));
		const once = createOnce(send, async () => undefined);
		await once.create({});
		expect(await once.create({})).toEqual({ id: 1 });
		expect(send).toHaveBeenCalledTimes(1);
	});

	it('finds the row again when the answer was lost', async () => {
		const send = vi.fn().mockRejectedValue(lost());
		const find = vi.fn(async () => ({ id: 7 }));
		const update = vi.fn(async () => {});
		const once = createOnce(send, find, update);
		await expect(once.create({ name: 'A' })).rejects.toThrow();
		expect(await once.create({ name: 'B' })).toEqual({ id: 7 });
		expect(find).toHaveBeenCalledWith({ name: 'A' });
		expect(update).toHaveBeenCalledWith({ id: 7 }, { name: 'B' }, { name: 'A' });
		expect(send).toHaveBeenCalledTimes(1);
	});

	it('sends again when the lost attempt saved nothing', async () => {
		const send = vi.fn().mockRejectedValueOnce(lost()).mockResolvedValue({ id: 2 });
		const once = createOnce(send, async () => undefined);
		await expect(once.create({})).rejects.toThrow();
		expect(await once.create({})).toEqual({ id: 2 });
	});

	it('does not search after a plain refusal', async () => {
		const send = vi.fn().mockRejectedValue(new ApiError('bad', 400, ''));
		const find = vi.fn(async () => undefined);
		const once = createOnce(send, find);
		await expect(once.create({})).rejects.toThrow();
		await expect(once.create({})).rejects.toThrow();
		expect(find).not.toHaveBeenCalled();
	});

	it('still searches after the search itself failed', async () => {
		const send = vi.fn().mockRejectedValue(lost());
		const find = vi.fn().mockRejectedValueOnce(lost()).mockResolvedValue({ id: 3 });
		const once = createOnce(send, find);
		await expect(once.create({})).rejects.toThrow();
		await expect(once.create({})).rejects.toThrow();
		expect(await once.create({})).toEqual({ id: 3 });
		expect(send).toHaveBeenCalledTimes(1);
	});

	it('neither looks nor sends while signed out, and still knows about the lost row after the login', async () => {
		const send = vi.fn().mockRejectedValue(lost());
		const find = vi.fn(async () => ({ id: 4 }));
		const once = createOnce(send, find);
		await expect(once.create({})).rejects.toThrow();
		signedIn(false);
		await expect(once.create({})).rejects.toMatchObject({ status: 401 });
		expect(find).not.toHaveBeenCalled();
		signedIn(true);
		expect(await once.create({})).toEqual({ id: 4 });
		expect(send).toHaveBeenCalledTimes(1);
	});

	it('keeps looking when the session ends between the search and the second attempt', async () => {
		const send = vi.fn().mockRejectedValueOnce(lost()).mockRejectedValue(refused());
		let hidden = true;
		const once = createOnce(send, async () => (hidden ? undefined : { id: 5 }));
		await expect(once.create({})).rejects.toThrow();
		await expect(once.create({})).rejects.toMatchObject({ status: 403 });
		hidden = false;
		expect(await once.create({})).toEqual({ id: 5 });
		expect(send).toHaveBeenCalledTimes(2);
	});

	it('looks a second time, since the server may still be saving the lost request', async () => {
		const send = vi.fn().mockRejectedValue(lost());
		const find = vi.fn().mockResolvedValueOnce(undefined).mockResolvedValue({ id: 6 });
		const once = createOnce(send, find);
		await expect(once.create({})).rejects.toThrow();
		expect(await once.create({})).toEqual({ id: 6 });
		expect(send).toHaveBeenCalledTimes(1);
	});

	it('looks for every lost attempt, not only the last one', async () => {
		const send = vi.fn().mockRejectedValue(lost());
		let saved = '';
		const once = createOnce(send, async (body: { name: string }) => (body.name === saved ? { id: 8 } : undefined));
		await expect(once.create({ name: 'A' })).rejects.toThrow();
		await expect(once.create({ name: 'B' })).rejects.toThrow();
		saved = 'A';
		expect(await once.create({ name: 'C' })).toEqual({ id: 8 });
	});

	it('notices a changed file', async () => {
		const photo = (name: string) => new File(['x'], name, { lastModified: 1 });
		const update = vi.fn(async () => {});
		const once = createOnce(vi.fn().mockRejectedValue(lost()), async () => ({ id: 9 }), update);
		await expect(once.create({ photo: photo('a.jpg') })).rejects.toThrow();
		await once.create({ photo: photo('b.jpg') });
		expect(update).toHaveBeenCalledOnce();
	});

	it('repeats an update that failed half way, whatever is typed next', async () => {
		const update = vi.fn().mockRejectedValueOnce(lost()).mockResolvedValue(undefined);
		const once = createOnce(vi.fn().mockRejectedValue(lost()), async () => ({ id: 1 }), update);
		await expect(once.create({ name: 'A' })).rejects.toThrow();
		await expect(once.create({ name: 'B' })).rejects.toThrow();
		await once.create({ name: 'A' });
		expect(update).toHaveBeenLastCalledWith({ id: 1 }, { name: 'A' }, undefined);
	});
});
