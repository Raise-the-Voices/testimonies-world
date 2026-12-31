/**
 * Turn a refused or failed API request into an `ApiError` with messages a
 * person can read. No SvelteKit imports, so it runs in plain unit tests.
 */

export type FieldErrors = Record<string, string[]>;

/** Used when the answer holds no message of its own. */
export const STATUS_FALLBACK: Record<number, string> = {
	400: 'Some fields look off — please review and try again.',
	401: 'You need to log in to do that.',
	403: "You don't have permission to do that.",
	404: "We couldn't find what you were looking for.",
	500: 'The server hit a snag. Please try again in a moment.',
	502: 'The server is temporarily unreachable. Please try again.',
	503: 'The server is temporarily unreachable. Please try again.',
	504: 'The server took too long to respond. Please try again.',
};

/** `status` 0 means that no answer arrived. `message` is the best single line. */
export class ApiError extends Error {
	status: number;
	statusText: string;
	fieldErrors: FieldErrors;
	body: unknown;
	/** Every individual error message we pulled out of the body. */
	messages: string[];
	/** Response Content-Type header, or '' when no response was received. */
	contentType: string;

	constructor(
		message: string,
		status: number,
		statusText: string,
		fieldErrors: FieldErrors = {},
		body: unknown = null,
		messages: string[] = [],
		contentType: string = '',
	) {
		super(message);
		this.name = 'ApiError';
		this.status = status;
		this.statusText = statusText;
		this.fieldErrors = fieldErrors;
		this.body = body;
		this.messages = messages.length > 0 ? messages : message ? [message] : [];
		this.contentType = contentType;
	}

	get isUnauthorized(): boolean {
		return this.status === 401 || this.status === 403;
	}
	get isServer(): boolean {
		return this.status >= 500;
	}
	get isValidation(): boolean {
		return this.status === 400 || this.status === 422;
	}
	/** Server-assigned request id (returned in the 500 envelope by
	 * `testimonies.urls.json_500`). Operators grep journalctl by it
	 * to find the matching traceback. Null on non-500 responses. */
	get requestId(): string | null {
		if (
			this.body &&
			typeof this.body === 'object' &&
			!Array.isArray(this.body) &&
			typeof (this.body as Record<string, unknown>).request_id === 'string'
		) {
			return ((this.body as Record<string, unknown>).request_id as string) || null;
		}
		return null;
	}
}

/** Every text in the body, in order. */
export function collectMessages(value: unknown): string[] {
	if (typeof value === 'string') return value.trim() ? [value.trim()] : [];
	if (value === null || typeof value !== 'object') return [];
	return Object.values(value).flatMap(collectMessages);
}

/**
 * The field errors of a DRF answer, first level or nested: an error on the
 * second source of a nested report is keyed `report.sources.1.date_start`.
 */
export function extractFieldErrors(body: unknown, prefix = ''): FieldErrors {
	if (!body || typeof body !== 'object') return {};
	if (Array.isArray(body) && !prefix) return {};
	const out: FieldErrors = {};
	for (const [name, value] of Object.entries(body as Record<string, unknown>)) {
		const key = prefix + name;
		if (typeof value === 'string' && Array.isArray(body)) continue;
		if (typeof value === 'string') out[key] = [value];
		else if (Array.isArray(value) && value.length > 0 && value.every((v) => typeof v === 'string'))
			out[key] = value as string[];
		else Object.assign(out, extractFieldErrors(value, `${key}.`));
	}
	return out;
}

/** `report.rough_location` as a reader sees it: `Rough location`. */
export function fieldLabel(key: string): string {
	const words = (key.split('.').pop() ?? key).replace(/_/g, ' ');
	return words.charAt(0).toUpperCase() + words.slice(1);
}

/** A message about the whole request first, then the first field, then any text. */
function pickPrimaryMessage(body: unknown, fieldErrors: FieldErrors): string | null {
	if (body && typeof body === 'object' && !Array.isArray(body)) {
		const obj = body as Record<string, unknown>;
		for (const key of ['detail', 'message', 'error'] as const) {
			const v = obj[key];
			if (typeof v === 'string' && v.trim()) return v.trim();
			if (
				Array.isArray(v) &&
				v.length > 0 &&
				typeof v[0] === 'string' &&
				(v[0] as string).trim()
			) {
				return (v[0] as string).trim();
			}
		}
		const nfe = (fieldErrors as FieldErrors).non_field_errors;
		if (nfe && nfe.length > 0 && nfe[0].trim()) return nfe[0].trim();
	}

	const fieldKeys = Object.keys(fieldErrors);
	if (fieldKeys.length > 0) {
		const firstField = fieldKeys[0];
		const firstMsg = fieldErrors[firstField][0];
		if (firstMsg) return `${fieldLabel(firstField)}: ${firstMsg}`;
	}

	// Last resort: any string anywhere in the body.
	const all = collectMessages(body);
	return all.length > 0 ? all[0] : null;
}

/** `body` is the parsed answer, or null when it was not JSON. */
export function parseApiErrorBody(
	body: unknown,
	status: number,
	statusText: string,
): {
	message: string;
	fieldErrors: FieldErrors;
	messages: string[];
} {
	const fieldErrors = extractFieldErrors(body);
	const primary = pickPrimaryMessage(body, fieldErrors);
	const messages = collectMessages(body);
	const message =
		primary ?? STATUS_FALLBACK[status] ?? `Request failed (${status} ${statusText}).`;
	return { message, fieldErrors, messages };
}

/**
 * Read an error answer. Only JSON is kept: anything else is a proxy or debug
 * page, never a message for the reader, so the status fallback is used.
 */
export async function readErrorBody(res: Response): Promise<{
	body: unknown;
	contentType: string;
}> {
	const contentType = res.headers.get('content-type') ?? '';
	const rawText = await res.text();
	if (!rawText || !/[/+]json\b/.test(contentType)) return { body: null, contentType };
	try {
		return { body: JSON.parse(rawText), contentType };
	} catch {
		return { body: null, contentType };
	}
}
