// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { addLinks, type LinkEntry } from './reportForm';
import { refuse, stubServer, type Sent } from '../test-stubs/server';

const link = (uid: number, url: string): LinkEntry => ({ uid, url, description: '', visibility: 'public' });
const to = { person: 1, report: 3 };

afterEach(() => vi.unstubAllGlobals());

describe('trying the links of a report again', () => {
	it('does not add a link twice when the answer to the first try was lost', async () => {
		const stored: unknown[] = [];
		const calls = stubServer({
			'POST /media/': ({ body }: Sent) => {
				stored.push({ ...(body as object), id: 9 });
				return null; // saved, but the answer never arrived
			},
			'GET /media/?report=3': () => ({ results: stored, next: null }),
		});
		const failed = await addLinks([link(1, 'https://example.org/a')], to);
		expect(failed).toHaveLength(1);
		const again = await addLinks(failed.map((row) => row.link), to, { lookFirst: true });
		expect(again).toEqual([]);
		expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
	});

	it('adds the links that were not saved, and only those', async () => {
		const stored = [{ id: 9, media_type: 'link', url: 'https://example.org/a' }];
		const calls = stubServer({
			'POST /media/': { id: 10 },
			'GET /media/?report=3': () => ({ results: stored, next: null }),
		});
		const again = await addLinks(
			[link(1, ' https://example.org/a '), link(2, 'https://example.org/b')],
			to,
			{ lookFirst: true },
		);
		expect(again).toEqual([]);
		const posts = calls.filter((c) => c.method === 'POST');
		expect(posts.map((c) => (c.body as { url: string }).url)).toEqual(['https://example.org/b']);
	});

	it('sends nothing when the saved links cannot be looked up', async () => {
		const calls = stubServer({
			'POST /media/': { id: 10 },
			'GET /media/?report=3': () => refuse(503, { detail: 'Unavailable' }),
		});
		const again = await addLinks([link(1, 'https://example.org/a')], to, { lookFirst: true });
		expect(again).toHaveLength(1);
		expect(calls.filter((c) => c.method === 'POST')).toEqual([]);
	});

	it('the first try needs no look', async () => {
		const calls = stubServer({ 'POST /media/': { id: 10 } });
		expect(await addLinks([link(1, 'https://example.org/a')], to)).toEqual([]);
		expect(calls.map((c) => c.method)).toEqual(['POST']);
	});
});
