import { request } from '$lib/api';
import type { Paginated, Report } from '$lib/types';
import { apiParams } from '$lib/urlFilters';

export async function load({ fetch, url }) {
	const params = apiParams(url, ['page', 'search', 'source_type', 'date_from', 'date_to']);
	params.set('ordering', '-created_at');
	try {
		const answer = await request<Paginated<Report>>(`/reports/?${params}`, { fetch });
		return { reports: answer.results, count: answer.count, error: null };
	} catch (e) {
		return { reports: [] as Report[], count: 0, error: (e as Error).message };
	}
}
