/**
 * A pretend API for component tests: answers by method and path, and keeps
 * what was sent. Also fills in the browser parts that jsdom lacks.
 */
import { vi } from 'vitest';
import { lookAgain } from '../lib/createOnce';

export interface Sent {
	method: string;
	path: string;
	body: unknown;
}
/** A body for 200, a Response, or null for "no answer arrived". */
type Answer = unknown | Response | null;
type Handler = (sent: Sent) => Answer;

export const refuse = (status: number, body: unknown) => Response.json(body, { status });

/** The first handler whose key ("GET /persons/1/") starts the request wins. */
export function stubServer(handlers: Record<string, Handler | Answer>): Sent[] {
	Element.prototype.scrollIntoView ??= () => {};
	Element.prototype.animate ??= (() => ({
		cancel() {},
		finished: Promise.resolve(),
		set onfinish(done: () => void) {
			queueMicrotask(done);
		},
	})) as unknown as Element['animate'];

	lookAgain.afterMs = 0;
	handlers = { 'GET /session/': { authenticated: true }, ...handlers };
	const calls: Sent[] = [];
	vi.stubGlobal(
		'fetch',
		vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
			const method = (init?.method ?? 'GET').toUpperCase();
			const path = String(input).replace(/^.*\/api(?=\/)/, '');
			const raw = init?.body;
			const body = typeof raw === 'string' ? JSON.parse(raw) : raw;
			const sent = { method, path, body };
			calls.push(sent);
			const key = Object.keys(handlers).find((k) => `${method} ${path}`.startsWith(k));
			if (!key) throw new Error(`No answer prepared for ${method} ${path}`);
			const handler = handlers[key];
			const answer = typeof handler === 'function' ? (handler as Handler)(sent) : handler;
			if (answer === null) throw new TypeError('Failed to fetch');
			return answer instanceof Response ? answer : Response.json(answer);
		}),
	);
	return calls;
}

export const rows = (...results: unknown[]) => ({
	count: results.length,
	next: null,
	previous: null,
	results,
});

export const volunteer = { authenticated: true, id: 5, username: 'vera', groups: ['Volunteer'] };
export const advocate = { authenticated: true, id: 6, username: 'adam', groups: ['Volunteer', 'Advocate'] };
