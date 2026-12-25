// Universal load for the public testimonials list. SSR-renders with
// published testimonials so the first paint has content (no skeleton
// flash on hard refresh). Authenticated users get the same payload
// here; the page itself shows role-aware "My drafts" and "Review
// queue" tabs that fetch through authenticated APIs on the client
// (those tabs' content isn't in the public surface anyway, so SSR
// can't pre-fill them — they fetch on mount + on tab activation).
import { base } from '$app/paths';
import type { Paginated } from '$lib/types';

import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';

/** Link to the previous / next page of published rows, keeping other params. */
function pageHref(url: URL, step: number): string {
	const params = new URLSearchParams(url.searchParams);
	params.set('page', String((Number(params.get('page')) || 1) + step));
	return `${base}/testimonials?${params}`;
}

export async function load({ fetch, url }) {
	const searchParams = url.searchParams;
	const params: Record<string, string> = { status: 'published' };
	// ?status=published pins the SSR payload to published rows for
	// EVERY viewer, including authenticated users — without this,
	// the backend's `get_queryset` (which only filters for anon)
	// would hand the list page a mixed bag of drafts + published +
	// archived rows, all displayed under the "Published" tab. The
	// "My drafts" / "Review queue" tabs are client-side and can
	// fetch whatever they need.
	const ordering = searchParams.get('ordering');
	if (ordering) params.ordering = ordering;
	const page = searchParams.get('page');
	if (page) params.page = page;

	try {
		const qs = new URLSearchParams(params).toString();
		const res = await fetch(`${base}/api/testimonials/${qs ? '?' + qs : ''}`);
		const data = res.ok
			? ((await res.json()) as Paginated<TestimonialPublic>)
			: ({ results: [], count: 0, next: null, previous: null } as unknown as Paginated<TestimonialPublic>);
		return {
			testimonials: data.results ?? [],
			count: data.count ?? 0,
			prevHref: data.previous ? pageHref(url, -1) : null,
			nextHref: data.next ? pageHref(url, 1) : null,
			error: res.ok ? null : `HTTP ${res.status}`,
		};
	} catch (e) {
		return {
			testimonials: [],
			count: 0,
			prevHref: null,
			nextHref: null,
			error: e instanceof Error ? e.message : 'Could not load testimonials.',
		};
	}
}
