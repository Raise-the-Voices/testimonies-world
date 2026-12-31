import http from 'node:http';
import https from 'node:https';

/** Statuses that a Response may not give a body. */
const EMPTY = [204, 205, 304];
const TIMEOUT_MS = 30_000;

/**
 * `fetch` for one request of our own, with the Host header it is given: Node's
 * fetch replaces that header without a word. Redirects are not followed. Like
 * fetch, it fails with a TypeError when there is no answer.
 */
export async function sendRequest(target: string, request: Request, headers: Headers): Promise<Response> {
	const body = request.body ? Buffer.from(await request.arrayBuffer()) : null;
	if (body) headers.set('content-length', String(body.length));
	const { request: open } = target.startsWith('https:') ? https : http;

	return new Promise((resolve, reject) => {
		const fail = (cause: unknown) =>
			reject(request.signal.aborted ? request.signal.reason : new TypeError('fetch failed', { cause }));
		const outgoing = open(
			target,
			{
				method: request.method,
				headers: Object.fromEntries(headers),
				signal: request.signal,
				// A new connection each time: a kept one may be closed by the API
				// at the moment it is used again.
				agent: false,
				timeout: TIMEOUT_MS,
			},
			(incoming) => {
				const chunks: Buffer[] = [];
				incoming.on('data', (chunk: Buffer) => chunks.push(chunk));
				incoming.on('error', fail);
				incoming.on('end', () => {
					const status = incoming.statusCode ?? 502;
					const answer = new Headers();
					for (let i = 0; i < incoming.rawHeaders.length; i += 2) {
						answer.append(incoming.rawHeaders[i], incoming.rawHeaders[i + 1]);
					}
					resolve(
						new Response(EMPTY.includes(status) ? null : Buffer.concat(chunks), {
							status,
							statusText: incoming.statusMessage,
							headers: answer,
						}),
					);
				});
			},
		);
		outgoing.on('timeout', () => outgoing.destroy(new Error('The API did not answer in time')));
		outgoing.on('error', fail);
		outgoing.end(body ?? undefined);
	});
}
