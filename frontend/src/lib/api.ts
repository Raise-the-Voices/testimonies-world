import { base } from '$app/paths';
import type { CaseCardPayload } from './api/generated/endpoints.schemas';
import type {
	CaseworkRecord,
	Contact,
	DashboardData,
	FamilyRelationshipRow,
	Media,
	Paginated,
	Person,
	PersonCategory,
	Report,
	Statistics,
	User,
} from './types';

export type {
	CaseworkRecord,
	Contact,
	DashboardData,
	FamilyRelationshipRow,
	Person,
	PersonCategory,
	Report,
	User,
	Paginated,
} from './types';

const API_BASE = `${base}/api`;

/** A request that hangs is stopped and reported; uploads get longer. */
const DEFAULT_REQUEST_TIMEOUT_MS = 30_000;
const UPLOAD_TIMEOUT_MS = 120_000;

// Error parsing is pure and SvelteKit-free — it lives in `api/errors.ts`
// so vitest can import it in node mode and the orval `fetcher()` in
// `api/mutator.ts` can share it. Re-exported here for callers that
// import `ApiError` from `$lib/api` directly (every existing call site
// does — don't break that).
export {
	ApiError,
	STATUS_FALLBACK,
	parseApiErrorBody,
	readErrorBody,
	collectMessages,
	extractFieldErrors,
	type FieldErrors,
} from './api/errors';

import {
	ApiError,
	parseApiErrorBody,
	readErrorBody,
} from './api/errors';

/**
 * Read Django's `csrftoken` cookie. Django sets it on the first safe
 * request (e.g. /api/session/) and expects it back as `X-CSRFToken`
 * on POST / PUT / PATCH / DELETE when using SessionAuthentication.
 *
 * Without this, every state-changing request fails Django's CSRF
 * check and returns 403 — even for fully-authenticated users.
 */
function getCsrfToken(): string {
	if (typeof document === 'undefined') return '';
	// Defensive null-guard: `document.cookie` is a string per the DOM
	// spec, but in sandboxed iframes or cookie-disabled contexts the
	// getter can return null/empty; `.match` on null throws
	// "t.match is not a function" at runtime.
	const cookie = document.cookie ?? '';
	const match = typeof cookie === 'string' && cookie ? cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/) : null;
	return match ? decodeURIComponent(match[1]) : '';
}

/**
 * Send one API request and return the parsed body.
 *
 * Failures throw `ApiError`; status 0 means no answer arrived (network or
 * timeout), so for a POST the server may still have saved the data. When the
 * caller's own `signal` aborts, the browser's `AbortError` is thrown instead.
 */
export async function request<T>(
	path: string,
	options: RequestInit & {
		/** SvelteKit's `fetch`, which forwards cookies during SSR. */
		fetch?: typeof globalThis.fetch;
		/** 0 turns the time limit off. */
		timeoutMs?: number;
	} = {},
): Promise<T> {
	const {
		fetch: injectedFetch,
		timeoutMs: customTimeout,
		signal: callerSignal,
		headers: callerHeaders,
		...init
	} = options;
	const method = (init.method ?? 'GET').toUpperCase();
	// The browser must set the multipart boundary itself.
	const isFormData = typeof FormData !== 'undefined' && init.body instanceof FormData;

	const headers = new Headers(callerHeaders);
	if (!isFormData && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
	if (method !== 'GET' && method !== 'HEAD') {
		const csrf = getCsrfToken();
		if (csrf) headers.set('X-CSRFToken', csrf);
	}

	const timeoutMs = customTimeout ?? (isFormData ? UPLOAD_TIMEOUT_MS : DEFAULT_REQUEST_TIMEOUT_MS);
	const controller = new AbortController();
	let timedOut = false;
	const timer =
		timeoutMs > 0
			? setTimeout(() => {
					timedOut = true;
					controller.abort();
				}, timeoutMs)
			: null;
	const cancel = () => controller.abort();
	if (callerSignal?.aborted) cancel();
	else callerSignal?.addEventListener('abort', cancel);

	try {
		const doFetch = injectedFetch ?? globalThis.fetch.bind(globalThis);
		const res = await doFetch(`${API_BASE}${path}`, {
			credentials: 'include',
			...init,
			headers,
			signal: controller.signal,
		});
		if (res.ok) {
			// A DELETE answers 204 with an empty body.
			const text = await res.text();
			return (text ? JSON.parse(text) : undefined) as T;
		}
		const { body, contentType } = await readErrorBody(res);
		const { message, fieldErrors, messages } = parseApiErrorBody(body, res.status, res.statusText);
		throw new ApiError(
			message,
			res.status,
			res.statusText,
			fieldErrors,
			body,
			messages,
			contentType,
		);
	} catch (e) {
		if (e instanceof ApiError) throw e;
		if (callerSignal?.aborted) throw e;
		if (timedOut) {
			throw new ApiError('The server took too long to answer. Please try again.', 0, 'timeout');
		}
		if (e instanceof SyntaxError) {
			throw new ApiError("The server's answer could not be read. Please try again.", 0, 'unreadable');
		}
		throw new ApiError(
			"Couldn't reach the server — check your connection and try again.",
			0,
			'network',
		);
	} finally {
		if (timer) clearTimeout(timer);
		callerSignal?.removeEventListener('abort', cancel);
	}
}

export async function getSession(
	injectedFetch?: typeof globalThis.fetch,
): Promise<User> {
	return request<User>('/session/', { fetch: injectedFetch });
}

export async function getPersons(
	params: Record<string, string> = {},
	opts: { signal?: AbortSignal } = {},
): Promise<Paginated<Person>> {
	const qs = new URLSearchParams(params).toString();
	return request<Paginated<Person>>(`/persons/${qs ? '?' + qs : ''}`, { signal: opts.signal });
}

export async function getPerson(
	id: number | string,
	opts: { signal?: AbortSignal } = {},
): Promise<Person> {
	return request<Person>(`/persons/${id}/`, { signal: opts.signal });
}

export async function getWatchdog(): Promise<Person[]> {
	return request<Person[]>('/persons/watchdog/');
}

/**
 * The masked, publication-facing projection of one case.
 *
 * `GET /api/persons/{id}/card/` answers with what the public case
 * page publishes — the headline, the identity fields, the incident,
 * the photograph, the hashtags — plus the `exportable` verdict and the
 * list of what was withheld. The server decides what a poster may
 * show; the browser only lays it out.
 *
 * Not parsed through a Zod overlay: the payload's own schema is
 * pinned by the backend (`backend/cases/card/export_schema.json`) and
 * the card's shape is fixed by the export contract, not by this
 * screen's needs.
 */
export async function getCaseCard(
	id: number | string,
	opts: { signal?: AbortSignal } = {},
): Promise<CaseCardPayload> {
	return request<CaseCardPayload>(`/persons/${id}/card/`, { signal: opts.signal });
}

/**
 * `injectedFetch` mirrors the `getDashboard()` pattern: SvelteKit's
 * universal load functions pass a wrapped `fetch` that forwards cookies
 * during SSR. The global fetch does NOT. Pass it explicitly from
 * `+page.ts` so the SSR call to `/persons/statistics/` is authenticated
 * when the user has a session cookie set.
 */
export async function getStatistics(
	injectedFetch?: typeof globalThis.fetch,
): Promise<Statistics> {
	return request<Statistics>('/persons/statistics/', { fetch: injectedFetch });
}

/**
 * Dashboard aggregator — the SvelteKit /dashboard page consumes this
 * as a single cohesive payload (no parallel fetches, no client-side
 * composition). The backend scopes the response by role (see
 * backend/cases/dashboard.py for the scoping rules).
 *
 * Accepts an optional `injectedFetch` so the SvelteKit universal load
 * can pass its wrapped `fetch` — the global fetch does NOT forward
 * cookies during SSR, so without this, /dashboard SSR fails on hard
 * refresh with an anonymous call to a 401-protected endpoint.
 */
export async function getDashboard(
	injectedFetch?: typeof globalThis.fetch,
): Promise<DashboardData> {
	return request<DashboardData>('/dashboard/', { fetch: injectedFetch });
}

export async function getCountries(
	params: Record<string, string> = {},
): Promise<Array<{ country: string; count: number }>> {
	const qs = new URLSearchParams(params).toString();
	return request<Array<{ country: string; count: number }>>(
		`/persons/countries/${qs ? '?' + qs : ''}`,
	);
}

export async function getCategories(): Promise<Paginated<PersonCategory> | PersonCategory[]> {
	return request<Paginated<PersonCategory> | PersonCategory[]>('/categories/');
}

export async function createPerson(data: Record<string, unknown> | FormData): Promise<Person> {
	return request<Person>('/persons/', {
		method: 'POST',
		body: data instanceof FormData ? data : JSON.stringify(data),
	});
}

export async function updatePerson(
	id: number | string,
	data: Record<string, unknown> | FormData,
): Promise<Person> {
	return request<Person>(`/persons/${id}/`, {
		method: 'PATCH',
		body: data instanceof FormData ? data : JSON.stringify(data),
	});
}

export async function deletePerson(id: number | string): Promise<void> {
	await request<null>(`/persons/${id}/`, {
		method: 'DELETE',
	});
}

/* --- Case adoption -------------------------------------------------------
   "I am responsible for following this case". The same three fields come
   back from every call; `adoption_expires_on` is given to the adopter only.
   Adopting a case someone else holds is a 409 ApiError.
*/
export interface CaseAdoptionState {
	adopted_by_me: boolean;
	adopter_name: string | null;
	adoption_expires_on: string | null;
}

export async function getCaseAdoption(id: number | string): Promise<CaseAdoptionState> {
	return request<CaseAdoptionState>(`/persons/${id}/adopt/`);
}

export async function adoptCase(id: number | string): Promise<CaseAdoptionState> {
	return request<CaseAdoptionState>(`/persons/${id}/adopt/`, { method: 'POST' });
}

export async function releaseCase(id: number | string): Promise<void> {
	await request<null>(`/persons/${id}/adopt/`, { method: 'DELETE' });
}

/* --- UN disappearance files -----------------------------------------------
   Private answers for the UN enforced disappearance form, addressed by
   person id. Advocates and staff only. See backend/cases/un_files/.
*/
export interface DisappearanceSummary {
	person_id: number;
	name: string;
	country: string;
	current_status: string;
	/** Required answers still open, as labels. */
	missing: string[];
	/** Names of the exact fields that are empty, in form order. */
	missing_fields: string[];
	/** The same, grouped under the label shown in `missing`. */
	missing_groups: { label: string; fields: string[] }[];
	/** Why this case is not sent, when it is not a missing answer. */
	blocker: '' | 'family_refused' | 'non_state';
	/** True when the Word form can be downloaded. */
	ready: boolean;
	warnings: string[];
	/** Within the UN's three-month urgent procedure. */
	urgent: boolean;
}

export type DisappearanceAnswers = Record<string, string | number | boolean | null>;

export interface DisappearanceFile extends DisappearanceSummary {
	/** Values already on the case page, for the team to check and accept. */
	suggestions: Record<string, string | number | null>;
	last_submitter: Record<string, string> | null;
	file: DisappearanceAnswers;
}

export async function getDisappearanceFiles(): Promise<DisappearanceSummary[]> {
	return request<DisappearanceSummary[]>('/disappearance-files/');
}

export async function getDisappearanceFile(personId: number | string): Promise<DisappearanceFile> {
	return request<DisappearanceFile>(`/disappearance-files/${personId}/`);
}

export async function updateDisappearanceFile(
	personId: number | string,
	changes: DisappearanceAnswers,
): Promise<DisappearanceFile> {
	return request<DisappearanceFile>(`/disappearance-files/${personId}/`, {
		method: 'PATCH',
		body: JSON.stringify(changes),
	});
}

export function disappearanceFormUrl(personId: number | string): string {
	return `${API_BASE}/disappearance-files/${personId}/document/`;
}

/* --- Family Relationships ------------------------------------------------
   The CRUD UI on the person-detail page reads/writes through
   `/api/relationships/`. The endpoint accepts `?person=X` to filter by
   either side (see FamilyRelationshipFilter in cases/views.py), and
   returns rows with `person_a_name` / `person_b_name` already denormalised.
*/

export async function getRelationships(
	params: { person?: string } = {},
	opts: { signal?: AbortSignal } = {},
): Promise<Paginated<FamilyRelationshipRow> | FamilyRelationshipRow[]> {
	const qs = new URLSearchParams(params).toString();
	return request<Paginated<FamilyRelationshipRow> | FamilyRelationshipRow[]>(
		`/relationships/${qs ? '?' + qs : ''}`,
		{ signal: opts.signal },
	);
}

export async function createRelationship(
	data: Partial<FamilyRelationshipRow>,
): Promise<FamilyRelationshipRow> {
	return request<FamilyRelationshipRow>('/relationships/', {
		method: 'POST',
		body: JSON.stringify(data),
	});
}

export async function updateRelationship(
	id: number,
	data: Partial<FamilyRelationshipRow>,
): Promise<FamilyRelationshipRow> {
	return request<FamilyRelationshipRow>(`/relationships/${id}/`, {
		method: 'PATCH',
		body: JSON.stringify(data),
	});
}

export async function deleteRelationship(id: number): Promise<void> {
	await request<null>(`/relationships/${id}/`, {
		method: 'DELETE',
	});
}

export async function createReport(data: Record<string, unknown>): Promise<Report> {
	return request<Report>('/reports/', {
		method: 'POST',
		body: JSON.stringify(data),
	});
}

export async function getReports(
	params: Record<string, string> = {},
): Promise<Paginated<Report> | Report[]> {
	const qs = new URLSearchParams(params).toString();
	return request<Paginated<Report> | Report[]>(`/reports/${qs ? '?' + qs : ''}`);
}

export async function getReport(id: number | string): Promise<Report> {
	return request<Report>(`/reports/${id}/`);
}

export async function updateReport(
	id: number | string,
	data: Record<string, unknown>,
): Promise<Report> {
	return request<Report>(`/reports/${id}/`, {
		method: 'PATCH',
		body: JSON.stringify(data),
	});
}

export async function deleteReport(id: number | string): Promise<void> {
	await request<null>(`/reports/${id}/`, {
		method: 'DELETE',
	});
}

export async function getCasework(
	params: Record<string, string> = {},
): Promise<Paginated<CaseworkRecord> | CaseworkRecord[]> {
	const qs = new URLSearchParams(params).toString();
	return request<Paginated<CaseworkRecord> | CaseworkRecord[]>(
		`/casework/${qs ? '?' + qs : ''}`,
	);
}

export async function createCasework(data: Record<string, unknown>): Promise<CaseworkRecord> {
	return request<CaseworkRecord>('/casework/', {
		method: 'POST',
		body: JSON.stringify(data),
	});
}

export async function getCaseworkRecord(id: number | string): Promise<CaseworkRecord> {
	return request<CaseworkRecord>(`/casework/${id}/`);
}

export async function updateCasework(
	id: number | string,
	data: Record<string, unknown>,
): Promise<CaseworkRecord> {
	return request<CaseworkRecord>(`/casework/${id}/`, {
		method: 'PATCH',
		body: JSON.stringify(data),
	});
}

export async function deleteCasework(id: number | string): Promise<void> {
	await request<null>(`/casework/${id}/`, {
		method: 'DELETE',
	});
}

export async function getContacts(
	params: Record<string, string> = {},
): Promise<Paginated<Contact> | Contact[]> {
	const qs = new URLSearchParams(params).toString();
	return request<Paginated<Contact> | Contact[]>(`/contacts/${qs ? '?' + qs : ''}`);
}

export async function getContact(id: number | string): Promise<Contact> {
	return request<Contact>(`/contacts/${id}/`);
}

export async function createContact(data: Partial<Contact>): Promise<Contact> {
	return request<Contact>('/contacts/', {
		method: 'POST',
		body: JSON.stringify(data),
	});
}

export async function updateContact(
	id: number | string,
	data: Partial<Contact>,
): Promise<Contact> {
	return request<Contact>(`/contacts/${id}/`, {
		method: 'PATCH',
		body: JSON.stringify(data),
	});
}

export async function deleteContact(id: number | string): Promise<void> {
	await request<null>(`/contacts/${id}/`, {
		method: 'DELETE',
	});
}

/* --- Media ---------------------------------------------------------------- */

export async function getMedia(
	params: Record<string, string> = {},
	opts: { signal?: AbortSignal } = {},
): Promise<Paginated<Media> | Media[]> {
	const qs = new URLSearchParams(params).toString();
	return request<Paginated<Media> | Media[]>(`/media/${qs ? '?' + qs : ''}`, { signal: opts.signal });
}

/** Media the forms create is a link, so it travels as JSON. */
export async function uploadMediaJson(payload: MediaPayloadJson): Promise<Media> {
	return request<Media>('/media/', {
		method: 'POST',
		body: JSON.stringify(payload),
	});
}

export async function updateMediaJson(
	id: number | string,
	payload: Partial<MediaPayloadJson>,
): Promise<Media> {
	return request<Media>(`/media/${id}/`, {
		method: 'PATCH',
		body: JSON.stringify(payload),
	});
}

export interface MediaPayloadJson {
	media_type: 'photo' | 'video' | 'document' | 'link';
	visibility: 'public' | 'restricted' | 'sensitive';
	description?: string;
	url?: string;
	person?: number;
	report?: number;
}

export async function deleteMedia(id: number | string): Promise<void> {
	await request<null>(`/media/${id}/`, {
		method: 'DELETE',
	});
}
