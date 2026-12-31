import { allPages } from '$lib/allPages';
import { request } from '$lib/api';
import type { CaseworkRecord, Paginated } from '$lib/types';
import { apiParams } from '$lib/urlFilters';

export async function load({ fetch, url }) {
	const params = apiParams(url, ['status', 'action_type']);
	try {
		const records = await allPages((page) =>
			request<Paginated<CaseworkRecord>>(`/casework/?${params}&page=${page}`, { fetch }),
		);
		return { records, error: null };
	} catch (e) {
		return { records: [] as CaseworkRecord[], error: (e as Error).message };
	}
}
