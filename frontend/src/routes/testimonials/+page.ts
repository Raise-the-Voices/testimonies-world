import { base } from '$app/paths';
import { request } from '$lib/api';
import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';
import type { Paginated } from '$lib/types';

/** Link to the previous or next page of published rows, keeping other params. */
function pageHref(url: URL, step: number): string {
	const params = new URLSearchParams(url.searchParams);
	params.set('page', String((Number(params.get('page')) || 1) + step));
	return `${base}/testimonials?${params}`;
}

/** The published list. The page loads the team's tabs itself. */
export async function load({ fetch, url }) {
	// Always asked for: the team would otherwise get every status here.
	const params = new URLSearchParams({ status: 'published' });
	const page = url.searchParams.get('page');
	if (page) params.set('page', page);
	try {
		const data = await request<Paginated<TestimonialPublic>>(`/testimonials/?${params}`, { fetch });
		return {
			testimonials: data.results,
			count: data.count,
			prevHref: data.previous ? pageHref(url, -1) : null,
			nextHref: data.next ? pageHref(url, 1) : null,
			error: null,
		};
	} catch (e) {
		return { testimonials: [], count: 0, prevHref: null, nextHref: null, error: (e as Error).message };
	}
}
