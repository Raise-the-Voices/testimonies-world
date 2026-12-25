import type { Paginated } from './types';

/**
 * Collect every row of a paginated list endpoint.
 *
 * DRF returns 10 rows per page, so a list that reads only the first
 * response silently hides everything after row 10. Pages are requested by
 * number rather than by the absolute `next` URL, so each call keeps going
 * through the caller's own client (base path, cookies, error shape).
 *
 * Rows are de-duplicated by id: a row added or re-ordered between two
 * requests can appear on both pages, and a duplicate key breaks `{#each}`.
 */
export async function allPages<T extends { id?: number | string }>(
	getPage: (page: number) => Promise<Paginated<T> | T[]>,
	maxPages = Infinity,
): Promise<T[]> {
	const rows = new Map<number | string | undefined, T>();
	for (let page = 1; page <= maxPages; page += 1) {
		const data = await getPage(page);
		if (Array.isArray(data)) return data;
		const batch = data.results ?? [];
		for (const row of batch) if (!rows.has(row.id)) rows.set(row.id, row);
		if (!data.next || batch.length === 0) break;
	}
	return [...rows.values()];
}
