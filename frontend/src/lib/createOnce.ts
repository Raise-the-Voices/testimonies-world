import { ApiError } from './api/errors';

export interface CreateOnce<Body, Row> {
	/** The saved row. A second call never creates a second one. */
	create(body: Body): Promise<Row>;
}

/**
 * Create a record at most once, however often the person presses the button.
 *
 * When no answer arrives, the server may still have saved the row. The next
 * attempt therefore first looks for it with `findSaved`, which gets the body of
 * the lost attempt. If the person changed something in between, `update` brings
 * the found row up to date.
 */
export function createOnce<Body, Row>(
	send: (body: Body) => Promise<Row>,
	findSaved: (body: Body) => Promise<Row | undefined>,
	update?: (row: Row, body: Body) => Promise<unknown>,
): CreateOnce<Body, Row> {
	let saved: Row | undefined;
	let unanswered: { body: Body } | null = null;
	return {
		async create(body) {
			if (saved !== undefined) return saved;
			if (unanswered) {
				const found = await findSaved(unanswered.body);
				if (found !== undefined) {
					if (JSON.stringify(body) !== JSON.stringify(unanswered.body)) await update?.(found, body);
					saved = found;
					return found;
				}
				unanswered = null;
			}
			try {
				saved = await send(body);
				return saved;
			} catch (e) {
				if (e instanceof ApiError && (e.status === 0 || e.isServer)) unanswered = { body };
				throw e;
			}
		},
	};
}
