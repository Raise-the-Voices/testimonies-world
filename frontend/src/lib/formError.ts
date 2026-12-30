/**
 * One way for every form to turn a failed request into something the person
 * can act on. Field messages go to their fields; the rest goes to
 * <FormErrorBanner>.
 */
import { getSession } from './api';
import { ApiError } from './api/errors';

export type FormErrorKind =
	| 'validation'
	| 'session'
	| 'permission'
	| 'network'
	| 'server'
	| 'generic';

export interface FormFailure {
	kind: FormErrorKind;
	message: string;
	/** First message per field; a nested field is keyed `report.narrative`. */
	fieldErrors: Record<string, string>;
}

/** Keys DRF uses for messages about the whole request. */
const WHOLE_FORM = ['detail', 'non_field_errors', 'message', 'error'];

/** Field messages found in the form itself, before anything was sent. */
export function invalidForm(fieldErrors: Record<string, string>): FormFailure {
	const count = Object.keys(fieldErrors).length;
	return {
		kind: 'validation',
		message: `Not saved yet: ${count} ${count === 1 ? 'answer needs' : 'answers need'} attention.`,
		fieldErrors,
	};
}

type Doing = 'save' | 'delete' | 'load';

/** What the person was doing decides the wording: only a save has text to lose. */
export async function describeFailure(e: unknown, doing: Doing = 'save'): Promise<FormFailure> {
	const failure = (kind: FormErrorKind, message: string): FormFailure => ({
		kind,
		message,
		fieldErrors: {},
	});
	const before = { save: 'Not saved. Your answers are still on this page. ', delete: 'Nothing was deleted. ', load: '' }[doing];

	if (!(e instanceof ApiError)) return failure('generic', `${before}Something went wrong. Please try again.`);
	if (e.status === 0) return failure('network', before + e.message);
	if (e.isServer) return failure('server', `${before}The server has a problem. Please try again in a moment.`);

	if (e.isUnauthorized) {
		// A lost session and a missing permission both answer 403.
		const session = await getSession().catch(() => null);
		if (session && !session.authenticated) return failure('session', `${before}You have been signed out.`);
		if (/csrf/i.test(e.message))
			return failure('session', `${before}Your sign-in changed since you opened this page. Please try again.`);
		return failure('permission', e.message);
	}

	const fields = Object.entries(e.fieldErrors).filter(([key]) => !WHOLE_FORM.includes(key));
	if (e.isValidation && fields.length > 0)
		return invalidForm(Object.fromEntries(fields.map(([key, messages]) => [key, messages[0]])));
	return failure('generic', e.message);
}
