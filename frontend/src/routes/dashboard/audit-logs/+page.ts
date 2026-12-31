/**
 * Loads one page of the audit log; the filters live in the address. Only staff
 * may read it, and the page explains a refusal. SvelteKit's fetch forwards the
 * session cookie while the page is rendered on the server.
 */
import { ApiError, request } from '$lib/api';
import type { AuditLog } from '$lib/api/generated/endpoints.schemas';
import type { Paginated } from '$lib/types';
import type { PageLoad } from './$types';

/** A row with the names the server adds to the numbers. */
export type AuditRow = AuditLog & { user_name?: string | null; target_label?: string };

export const load: PageLoad = async ({ url, fetch }) => {
	const requestParams: Record<string, string> = {};
	for (const [key, value] of url.searchParams) {
		if (value) requestParams[key] = value;
	}
	const query = new URLSearchParams(requestParams).toString();
	try {
		const logs = await request<Paginated<AuditRow>>(`/audit-logs/${query ? '?' + query : ''}`, { fetch });
		return { logs, requestParams, error: null as string | null };
	} catch (e) {
		const error =
			e instanceof ApiError && e.status
				? `Could not load the audit log (HTTP ${e.status}).`
				: 'Could not reach the server.';
		return { logs: null, requestParams, error };
	}
};
