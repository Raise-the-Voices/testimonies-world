import { goto } from '$app/navigation';
import { page } from '$app/state';

/**
 * Keep list filters in the address, so Back, reload and a copied link show the
 * same list. An empty value removes the filter; a new filter starts at page 1.
 */
export function setFilters(changes: Record<string, string>): Promise<void> {
	const params = new URLSearchParams(page.url.searchParams);
	if (!('page' in changes)) params.delete('page');
	for (const [key, value] of Object.entries(changes)) {
		if (value) params.set(key, value);
		else params.delete(key);
	}
	return goto(`${page.url.pathname}${params.size ? `?${params}` : ''}`, {
		keepFocus: true,
		noScroll: true,
		replaceState: true,
	});
}

/** The filters the API knows, read from the address of a page. */
export function apiParams(url: URL, names: string[]): URLSearchParams {
	return new URLSearchParams(
		names.flatMap((name) => {
			const value = url.searchParams.get(name)?.trim();
			return value ? [[name, value]] : [];
		}),
	);
}
