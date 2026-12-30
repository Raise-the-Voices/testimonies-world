/**
 * Server hooks.
 *
 * Sentry was previously wired here but is now intentionally not used.
 * The `testimonies.world` site handles sensitive human-rights PII; we
 * don't ship telemetry to a third-party service unless an operator
 * makes a deliberate, documented decision to opt in. When that
 * decision is made, restore the wiring here with the same
 * dynamic-import + DSN-presence gate documented in `docs/sentry.md`
 * (so a missing DSN can't hang Node 22's top-level await — the
 * `@sentry/sveltekit` SDK's module-load side effects register an
 * OpenTelemetry task that keeps the event loop unsettled).
 */
// Import nothing from $app here: in the adapter-node build that makes a circular
// import, and the server exits at start ("unsettled top-level await").
import { sendRequest } from '$lib/server/sendRequest';
import type { Handle, HandleFetch, HandleServerError } from '@sveltejs/kit';

// adapter-node emits `sveltekit:shutdown` after the HTTP server fully
// closes during SIGTERM/SIGINT/SHUTDOWN_TIMEOUT-driven shutdown
// (see node_modules/@sveltejs/adapter-node/files/index.js:272, emitted
// at build/index.js:280). Listening here gives operators a single,
// grep-able journald line that says "we shut down cleanly and why".
// When Sentry is re-wired per docs/sentry.md, Sentry.flush(2000) slots
// into this same listener with no further plumbing.
process.on('sveltekit:shutdown', (reason) => {
    console.info(`sveltekit:shutdown reason=${reason ?? 'unknown'}`);
});

/** Sent with every response, so they do not depend on the proxy in front. */
const SECURITY_HEADERS: Record<string, string> = {
	'X-Content-Type-Options': 'nosniff',
	'X-Frame-Options': 'DENY',
	'Referrer-Policy': 'strict-origin-when-cross-origin',
	'Permissions-Policy': 'geolocation=(), microphone=(), camera=()',
};

export const handle: Handle = async ({ event, resolve }) => {
	const response = await resolve(event, {
		// The API client reads this header of an error answer.
		filterSerializedResponseHeaders: (name) => name === 'content-type',
	});
	for (const cookie of event.locals.apiCookies?.values() ?? []) {
		response.headers.append('set-cookie', cookie);
	}
	for (const [name, value] of Object.entries(SECURITY_HEADERS)) response.headers.set(name, value);
	if (response.headers.get('content-type')?.startsWith('text/html')) {
		// A page made for someone signed in is kept nowhere, so Back after
		// signing out asks the server again. Other pages are only revalidated.
		const signedIn = Boolean(event.cookies.get('sessionid'));
		response.headers.set(
			'Cache-Control',
			signedIn ? 'private, no-store' : 'private, no-cache, must-revalidate',
		);
	}
	return response;
};

/**
 * What the API needs from the visitor's own request: the address chain written
 * by the proxies (request limits count per visitor), the public host and scheme
 * (Django checks and builds addresses from them) and the session.
 */
const FORWARDED = [
	'accept-language',
	'cookie',
	'host',
	'referer',
	'x-forwarded-for',
	'x-forwarded-proto',
	'x-real-ip',
];

/**
 * With INTERNAL_API_URL set (e.g. http://127.0.0.1:8040), pages rendered here
 * ask the API directly instead of going out through the public address, where
 * all visitors together would look like one.
 */
export const handleFetch: HandleFetch = async ({ event, request, fetch: publicFetch }) => {
	const internal = process.env.INTERNAL_API_URL?.replace(/\/+$/, '');
	const url = new URL(request.url);
	// The part before /api/ is the base path, which the page's own address shares.
	const base = url.pathname.slice(0, Math.max(0, url.pathname.indexOf('/api/')));
	const isApi =
		url.origin === event.url.origin &&
		url.pathname.startsWith(`${base}/api/`) &&
		(event.url.pathname === base || event.url.pathname.startsWith(`${base}/`));
	if (!internal || !isApi) return publicFetch(request);

	const headers = new Headers(request.headers);
	// Nothing here unpacks a compressed answer.
	headers.delete('accept-encoding');
	for (const name of FORWARDED) {
		const value = event.request.headers.get(name);
		if (value === null || headers.has(name)) continue;
		if (name === 'cookie' && request.credentials === 'omit') continue;
		headers.set(name, value);
	}
	if (!headers.has('x-forwarded-proto')) {
		headers.set('x-forwarded-proto', event.url.protocol.replace(':', ''));
	}
	if (request.method !== 'GET' && request.method !== 'HEAD' && !headers.has('origin')) {
		headers.set('origin', event.url.origin);
	}

	const target = internal + url.pathname.slice(base.length) + url.search;
	// It follows no redirect: these headers go to the API and nowhere else.
	const response = await sendRequest(target, request, headers);
	// SvelteKit hands cookies on to the browser only for its own address.
	for (const cookie of response.headers.getSetCookie()) {
		(event.locals.apiCookies ??= new Map()).set(cookie.split('=', 1)[0], cookie);
	}
	return response;
};

export const handleError: HandleServerError = ({ error }) => {
	console.error(error);
};
