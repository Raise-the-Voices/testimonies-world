import { describe, expect, it, vi } from 'vitest';
import { allPages } from './allPages';

const page = (ids: number[], next: string | null) => ({
	count: 0,
	next,
	previous: null,
	results: ids.map((id) => ({ id })),
});

describe('allPages', () => {
	it('follows next until the last page', async () => {
		const get = vi.fn(async (n: number) => page([n * 10, n * 10 + 1], n < 3 ? 'more' : null));
		expect((await allPages(get)).map((r) => r.id)).toEqual([10, 11, 20, 21, 30, 31]);
		expect(get.mock.calls.map((c) => c[0])).toEqual([1, 2, 3]);
	});

	it('drops a row that appears on two pages', async () => {
		const get = async (n: number) => (n === 1 ? page([1, 2], 'more') : page([2, 3], null));
		expect((await allPages(get)).map((r) => r.id)).toEqual([1, 2, 3]);
	});

	it('stops at an empty page and at maxPages', async () => {
		const empty = vi.fn(async () => page([], 'more'));
		expect(await allPages(empty)).toEqual([]);
		expect(empty).toHaveBeenCalledTimes(1);
		const endless = vi.fn(async (n: number) => page([n], 'more'));
		expect(await allPages(endless, 4)).toHaveLength(4);
	});

	it('accepts an unpaginated array and passes errors through', async () => {
		expect(await allPages(async () => [{ id: 7 }])).toEqual([{ id: 7 }]);
		await expect(allPages(async () => Promise.reject(new Error('HTTP 403')))).rejects.toThrow('HTTP 403');
	});
});
