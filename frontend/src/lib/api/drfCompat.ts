import type { Paginated } from '$lib/types';

/** The generated client returns the page itself; this only names its type. */
export function asPaginated<T>(res: unknown): Paginated<T> {
	return res as Paginated<T>;
}
