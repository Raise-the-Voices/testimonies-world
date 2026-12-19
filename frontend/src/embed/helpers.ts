import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// Loads one embed file into the global scope, as a page does with
// <script src>: the file runs once and registers its element.
export function loadEmbed(name: string): void {
	// vitest runs from frontend/.
	const path = resolve(process.cwd(), '..', 'backend/testimonies/static/embed', name);
	const source = readFileSync(path, 'utf-8');
	// jsdom does not run inline scripts, so the source is evaluated in the
	// global scope, which is the window in this environment.
	(0, eval)(source);
}

// Mounts the element, answers its one fetch, and waits for it to settle.
export async function mount(
	tag: string,
	attrs: Record<string, string>,
	response: { ok: boolean; status?: number; body?: unknown } | Error
): Promise<{ host: HTMLElement; calls: unknown[][] }> {
	const calls: unknown[][] = [];
	globalThis.fetch = ((...args: unknown[]) => {
		calls.push(args);
		if (response instanceof Error) return Promise.reject(response);
		return Promise.resolve({
			ok: response.ok,
			status: response.status ?? (response.ok ? 200 : 500),
			json: () => Promise.resolve(response.body)
		});
	}) as typeof fetch;
	const host = document.createElement(tag);
	for (const [k, v] of Object.entries(attrs)) host.setAttribute(k, v);
	document.body.appendChild(host);
	await new Promise((r) => setTimeout(r, 0));
	await new Promise((r) => setTimeout(r, 0));
	return { host, calls };
}
