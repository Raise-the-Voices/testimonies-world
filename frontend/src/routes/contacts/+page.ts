import { allPages } from '$lib/allPages';
import { request } from '$lib/api';
import type { Contact, Paginated } from '$lib/types';
import { apiParams } from '$lib/urlFilters';

export async function load({ fetch, url }) {
	const params = apiParams(url, ['role']);
	try {
		const contacts = await allPages((page) =>
			request<Paginated<Contact>>(`/contacts/?${params}&page=${page}`, { fetch }),
		);
		return { contacts, error: null };
	} catch (e) {
		return { contacts: [] as Contact[], error: (e as Error).message };
	}
}
