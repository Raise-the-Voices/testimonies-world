import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { handle, handleFetch } from './hooks.server';

/** Run the hook for a page, with or without a session cookie. */
async function visit(sessionid?: string, contentType = 'text/html') {
	return handle({
		event: { locals: {}, cookies: { get: (name: string) => (name === 'sessionid' ? sessionid : undefined) } },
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

describe('API requests of pages rendered on the server', () => {
	const PUBLIC = 'https://cases.example.org';
	const visitorHeaders = {
		host: 'cases.example.org',
		cookie: 'sessionid=mine; csrftoken=t',
		'x-forwarded-for': '203.0.113.7, 10.0.0.1',
		'x-forwarded-proto': 'https',
		'x-real-ip': '10.0.0.1',
		referer: `${PUBLIC}/persons`,
		authorization: 'Basic c2VjcmV0',
	};
	// A real server, because Node's fetch drops a Host header without a word.
	let sent: { url: string; method: string; headers: http.IncomingHttpHeaders; body: string } | null;
	let redirect = false;
	const api = http.createServer(async (req, res) => {
		let body = '';
		for await (const chunk of req) body += chunk;
		sent = { url: req.url!, method: req.method!, headers: req.headers, body };
		res.setHeader('Set-Cookie', ['csrftoken=new; Path=/; SameSite=Lax']);
		if (redirect) res.writeHead(302, { Location: '/elsewhere/' });
		res.end('{"ok":true}');
	});
	beforeAll(() => new Promise<void>((done) => void api.listen(0, '127.0.0.1', done)));
	afterAll(() => new Promise((done) => api.close(done)));
	const publicFetch = vi.fn(async () => new Response('public'));

	beforeEach(() => {
		sent = null;
		redirect = false;
		publicFetch.mockClear();
		vi.stubEnv('INTERNAL_API_URL', `http://127.0.0.1:${(api.address() as AddressInfo).port}/`);
	});
	afterEach(() => vi.unstubAllEnvs());

	const event = () => ({
		url: new URL(`${PUBLIC}/persons/2`),
		request: new Request(`${PUBLIC}/persons/2`, { headers: visitorHeaders }),
		locals: {} as App.Locals,
		cookies: { get: () => 'mine' },
	});
	const ask = (url: string, init?: RequestInit, from = event()) =>
		handleFetch({ event: from, request: new Request(url, init), fetch: publicFetch } as never);

	it('go straight to the API as the visitor who opened the page', async () => {
		const answer = await ask(`${PUBLIC}/api/persons/?page=2&search=%D8%A3`, { headers: { Accept: 'application/json' } });
		expect(await answer.json()).toEqual({ ok: true });
		expect(sent!.url).toBe('/api/persons/?page=2&search=%D8%A3');
		expect(publicFetch).not.toHaveBeenCalled();
		for (const name of ['host', 'cookie', 'x-forwarded-for', 'x-forwarded-proto', 'x-real-ip', 'referer'] as const) {
			expect(sent!.headers[name], name).toBe(visitorHeaders[name]);
		}
		expect(sent!.headers.accept).toBe('application/json');
		expect(sent!.headers.authorization).toBeUndefined();
	});

	it('lose the base path, which the API does not know', async () => {
		const from = event();
		from.url = new URL(`${PUBLIC}/testimonies/persons/2`);
		await ask(`${PUBLIC}/testimonies/api/session/`, undefined, from);
		expect(sent!.url).toBe('/api/session/');
	});

	it('keep their method, body, CSRF token and origin', async () => {
		await ask(`${PUBLIC}/api/reports/`, { method: 'POST', body: '{"a":1}', headers: { 'X-CSRFToken': 't' } });
		expect(sent!.method).toBe('POST');
		expect(sent!.body).toBe('{"a":1}');
		expect(sent!.headers['x-csrftoken']).toBe('t');
		expect(sent!.headers.origin).toBe(PUBLIC);
	});

	it('take nothing of the visitor to another host or another path', async () => {
		const other = [`https://example.net/api/x/`, `${PUBLIC}/robots.txt`, `${PUBLIC}/apiary/`, `${PUBLIC}/other/api/`];
		for (const url of other) await ask(url);
		expect(sent).toBeNull();
		expect(publicFetch).toHaveBeenCalledTimes(4);
		for (const [request] of publicFetch.mock.calls as unknown as [Request][]) {
			expect(request.headers.get('cookie')).toBeNull();
			expect(request.headers.get('x-forwarded-for')).toBeNull();
		}
	});

	it('do not follow a redirect', async () => {
		redirect = true;
		expect((await ask(`${PUBLIC}/api/session/`)).status).toBe(302);
		expect(sent!.url).toBe('/api/session/');
	});

	it('fail like fetch when the API is down', async () => {
		vi.stubEnv('INTERNAL_API_URL', 'http://127.0.0.1:1');
		await expect(ask(`${PUBLIC}/api/session/`)).rejects.toThrow(TypeError);
	});

	it('use the public address when no internal one is set', async () => {
		vi.stubEnv('INTERNAL_API_URL', '');
		await ask(`${PUBLIC}/api/session/`);
		expect(sent).toBeNull();
		expect(publicFetch).toHaveBeenCalledOnce();
	});

	it('hand the cookies of the API on to the browser, once each', async () => {
		const from = event();
		await ask(`${PUBLIC}/api/session/`, undefined, from);
		await ask(`${PUBLIC}/api/persons/`, undefined, from);
		const page = await handle({ event: from, resolve: async () => new Response('') } as never);
		expect(page.headers.getSetCookie()).toEqual(['csrftoken=new; Path=/; SameSite=Lax']);
	});
});
