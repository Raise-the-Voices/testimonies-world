import { getSession } from './api';
import { ApiError } from './api/errors';

export interface CreateOnce<Body, Row> {
	/** The saved row. A second call never creates a second one. */
	create(body: Body): Promise<Row>;
}

/** Wait before the second look: the server may still be working on the lost request. */
export const lookAgain = { afterMs: 2000 };

/** Files have no JSON of their own, so a changed one would go unnoticed. */
const fingerprint = (body: unknown) =>
	JSON.stringify(body, (_key, value) =>
		value instanceof File ? [value.name, value.size, value.lastModified] : value,
	);
export const sameBody = (a: unknown, b: unknown) => fingerprint(a) === fingerprint(b);

/**
 * Create a record at most once, however often the person presses the button.
 *
 * When no answer arrives, the server may still have saved the row. Until a
 * request succeeds, every attempt first looks for it with `findSaved`, which
 * gets the body of a lost attempt. A visitor cannot see private rows, so
 * nothing is looked up or sent without a session.
 *
 * If the person changed something in between, `update` brings the found row up
 * to date. `sent` is what the row was created from, or undefined after an
 * earlier update that may have been saved in part.
 */
export function createOnce<Body, Row>(
	send: (body: Body) => Promise<Row>,
	findSaved: (body: Body) => Promise<Row | undefined>,
	update?: (row: Row, body: Body, sent: Body | undefined) => Promise<unknown>,
): CreateOnce<Body, Row> {
	let saved: Row | undefined;
	let found: { row: Row; sent: Body | undefined } | undefined;
	const lost: Body[] = [];

	async function look() {
		for (const wait of [0, lookAgain.afterMs]) {
			if (wait) await new Promise((done) => setTimeout(done, wait));
			if (!(await getSession()).authenticated) throw new ApiError('You have been signed out.', 401, '');
			for (const sent of lost) {
				const row = await findSaved(sent);
				if (row !== undefined) return { row, sent };
			}
		}
		return undefined;
	}

	return {
		async create(body) {
			if (saved !== undefined) return saved;
			if (!found && lost.length > 0) found = await look();
			if (found) {
				const { row, sent } = found;
				if (sent === undefined || !sameBody(body, sent)) {
					found = { row, sent: undefined };
					await update?.(row, body, sent);
				}
				saved = row;
				return row;
			}
			try {
				saved = await send(body);
				return saved;
			} catch (e) {
				if (e instanceof ApiError && (e.status === 0 || e.isServer)) lost.push(body);
				throw e;
			}
		},
	};
}
