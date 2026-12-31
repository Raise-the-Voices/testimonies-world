import { request } from '$lib/api';
import type { Testimonial } from '$lib/testimonials';

export async function load({ fetch, params }) {
	try {
		return {
			testimonial: await request<Testimonial>(`/testimonials/${encodeURIComponent(params.id)}/`, { fetch }),
			error: null,
		};
	} catch (e) {
		return { testimonial: null, error: (e as Error).message };
	}
}
