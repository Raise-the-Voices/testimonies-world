import { onMount } from 'svelte';

/**
 * Stub for `$app/navigation`.
 *
 * See `app-paths.ts` for why these stubs exist.
 *
 * `goto` records where the app asked to go, so a test can assert the
 * end of a journey ("save the case → land back on the case page")
 * instead of only the request that was sent.
 */
export const navigationCalls: string[] = [];

export async function goto(url: string): Promise<void> {
	navigationCalls.push(url);
}

export async function invalidate(): Promise<void> {}
export async function invalidateAll(): Promise<void> {}
export async function preloadData(): Promise<void> {}
export function beforeNavigate(): void {}

/** False until the first `afterNavigate`, as in a page that is still starting. */
export const router = { ready: true };
type Arrival = { from: { url: URL } | null; to: { url: URL } | null };
export function afterNavigate(done: (arrival: Arrival) => void): void {
	onMount(() => {
		setTimeout(() => {
			router.ready = true;
			done({ from: null, to: { url: new URL(window.location.href) } });
		});
	});
}
export function pushState(): void {}
/** Addresses the app put in the bar without navigating, in order. */
export const replacedUrls: string[] = [];
export function replaceState(url?: string | URL): void {
	if (!router.ready) throw new Error('Cannot call replaceState(...) before router is initialized');
	if (!url) return;
	replacedUrls.push(String(url));
	// The bar changes; `page.url` does not, as in SvelteKit.
	window.history.replaceState(null, '', url);
}
