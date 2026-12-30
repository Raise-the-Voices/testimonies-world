/**
 * Loads the case on the server, so a shared link carries its title and a case
 * that is missing or private answers 404. Media and family links follow in the
 * browser. Dates stay the plain strings the API sends.
 */
import { error } from '@sveltejs/kit';
import { ApiError, request } from '$lib/api';
import type { Person } from '$lib/types';
import type { PageLoad } from './$types';

/** A person with the fields that say what the public does not see. */
export type CasePerson = Person & {
	withheld?: string[];
	/** The untouched portrait, for Advocates, when the shown one is a cleaned copy. */
	profile_image_original_url?: string | null;
};

const MISSING = 'There is no public case at this address. It may be private, or the address may be wrong.';

export const load: PageLoad = async ({ params, fetch }) => {
	if (!/^\d+$/.test(params.id)) error(404, MISSING);
	try {
		return { person: await request<CasePerson>(`/persons/${params.id}/`, { fetch }) };
	} catch (e) {
		if (!(e instanceof ApiError)) throw e;
		if ([401, 403, 404].includes(e.status)) error(404, MISSING);
		error(e.status >= 400 ? e.status : 503, e.message);
	}
};
