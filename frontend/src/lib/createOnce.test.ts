import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './api/errors';
import { createOnce } from './createOnce';

const lost = () => new ApiError('no answer', 0, 'network');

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
		expect(update).toHaveBeenCalledWith({ id: 7 }, { name: 'B' });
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
});
