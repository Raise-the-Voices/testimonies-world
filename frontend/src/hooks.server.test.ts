import { describe, expect, it } from 'vitest';
import { handle } from './hooks.server';

/** Run the hook for a page, with or without a session cookie. */
async function visit(sessionid?: string, contentType = 'text/html') {
	return handle({
		event: { cookies: { get: (name: string) => (name === 'sessionid' ? sessionid : undefined) } },
		resolve: async () => new Response('', { headers: { 'content-type': contentType } }),
	} as unknown as Parameters<typeof handle>[0]);
}

describe('page responses', () => {
	it('are never stored for someone signed in, so Back shows nothing after signing out', async () => {
		expect((await visit('abc')).headers.get('cache-control')).toBe('private, no-store');
	});

	it('are only revalidated for a visitor', async () => {
		expect((await visit()).headers.get('cache-control')).toBe('private, no-cache, must-revalidate');
	});

	it('carry the security headers', async () => {
		const { headers } = await visit();
		expect(headers.get('x-content-type-options')).toBe('nosniff');
		expect(headers.get('x-frame-options')).toBe('DENY');
		expect(headers.get('referrer-policy')).toBe('strict-origin-when-cross-origin');
	});
});
