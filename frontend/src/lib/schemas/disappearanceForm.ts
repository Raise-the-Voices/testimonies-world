/**
 * Validation for the UN file page (/un-files/[id]).
 *
 * Two different things are kept apart on purpose:
 *
 *  1. Wrong values (this file). A box that holds something that cannot be
 *     right: too long, not in the list, a bad or future date, an age that is
 *     not 0-120, dates in the wrong order, a name that is only symbols.
 *     These stop the save.
 *
 *  2. Missing answers (NOT here). Which required answers are still empty
 *     comes from `missing_fields` in the API response. The rule lives in
 *     `DisappearanceFile.requirements()` on the backend and is not repeated
 *     here. They never stop a save: the team fills the file in stages.
 *
 * The backend (`cases/un_files/serializers.py`) enforces the same rules and
 * is the source of truth. Lengths and choices come from
 * `disappearanceFields.json`, which a backend test keeps equal to the model.
 *
 * Text is never run through a sanitizer: "&" must stay "&" because it is
 * printed into the Word file.
 */
import { z } from 'zod';

import fields from './disappearanceFields.json';
import { zodToFieldErrors } from './formErrors';

const limits: Record<string, number> = fields.limits;
const choices: Record<string, string[]> = fields.choices;

/** Field keys in the order they appear on the page, for focus-first-error. */
export const fieldOrder = [
	'given_names',
	'family_names',
	'name_original_language',
	'aliases',
	'gender',
	'nationality',
	'occupation',
	'father_name',
	'mother_name',
	'date_of_birth',
	'age',
	'place_of_birth',
	'address',
	'other_address',
	'marital_status',
	'id_type',
	'id_number',
	'id_issue_date',
	'id_issue_place',
	'indigenous',
	'pregnant',
	'disappearance_date',
	'disappearance_place',
	'seen_after',
	'last_seen_date',
	'last_seen_place',
	'circumstances',
	'perpetrator_type',
	'perpetrator_details',
	'witnesses',
	'additional_information',
	'complaints',
	'other_steps',
	'no_action_reason',
	'submitter_role',
	'submitter_given_name',
	'submitter_family_name',
	'submitter_relationship',
	'submitter_contact',
	'organization_name',
	'organization_contact',
	'family_consent',
	'consent_given_by',
	'consent_date',
	'can_follow_up',
	'keep_name_confidential',
	'internal_notes',
];

/** Boxes holding a name or a place. Same list as the backend. */
export const nameAndPlaceFields = [
	'given_names',
	'family_names',
	'name_original_language',
	'aliases',
	'father_name',
	'mother_name',
	'place_of_birth',
	'id_issue_place',
	'address',
	'other_address',
	'disappearance_place',
	'last_seen_place',
	'submitter_given_name',
	'submitter_family_name',
	'consent_given_by',
	'organization_name',
];

/** A date error belongs to the later box, but changes in either box can cause it. */
export const dateErrorPartners: Record<string, string[]> = {
	date_of_birth: ['disappearance_date'],
	id_issue_date: ['date_of_birth'],
};

/** Text with no letter or digit in any script ("???", "---"), or one
 *  character repeated ("aaaaa"). One-word names, Arabic, Urdu, apostrophes
 *  and hyphens all pass. Whether a name is real is the reviewer's call. */
export function isGibberish(text: string): boolean {
	const s = text.trim();
	if (!s) return false;
	return !/[\p{L}\p{N}]/u.test(s) || /^(.)\1{4,}$/su.test(s);
}

export const gibberishMessage = 'This does not look like a real name or place. Please write it out.';

function localToday(): string {
	const now = new Date();
	const pad = (n: number) => String(n).padStart(2, '0');
	return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function isRealDate(value: string): boolean {
	const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
	if (!match) return false;
	const [year, month, day] = match.slice(1).map(Number);
	const date = new Date(Date.UTC(year, month - 1, day));
	return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
}

const text = (field: string) =>
	z
		.string()
		.trim()
		.max(limits[field], `Too long. The most is ${limits[field]} characters.`);

const place = (field: string) => text(field).refine((v) => !isGibberish(v), gibberishMessage);

/** A box that is empty or one of the listed answers. */
const choice = (field: string) =>
	z
		.string()
		.refine((v) => v === '' || choices[field].includes(v), 'Choose one of the answers in the list.');

/** An empty box is fine here (missing answers are the backend's call). */
const date = z
	.union([z.literal(''), z.null(), z.string()])
	.optional()
	.superRefine((value, ctx) => {
		if (!value) return;
		if (!isRealDate(value)) {
			ctx.addIssue({ code: 'custom', message: 'This is not a real date.' });
		} else if (value > localToday()) {
			ctx.addIssue({ code: 'custom', message: 'This date is in the future.' });
		}
	});

const age = z
	.union([z.literal(''), z.null(), z.number()])
	.optional()
	.refine(
		(v) => v === '' || v == null || (Number.isInteger(v) && v >= 0 && v <= 120),
		'Age must be a whole number from 0 to 120.',
	);

const free = z.string().optional();

export const disappearanceFormSchema = z
	.object({
		given_names: place('given_names'),
		family_names: place('family_names'),
		name_original_language: place('name_original_language'),
		aliases: place('aliases'),
		gender: choice('gender'),
		nationality: text('nationality'),
		occupation: text('occupation'),
		father_name: place('father_name'),
		mother_name: place('mother_name'),
		date_of_birth: date,
		age,
		place_of_birth: place('place_of_birth'),
		address: place('address'),
		other_address: place('other_address'),
		marital_status: text('marital_status'),
		id_type: text('id_type'),
		id_number: text('id_number'),
		id_issue_date: date,
		id_issue_place: place('id_issue_place'),
		indigenous: choice('indigenous'),
		pregnant: choice('pregnant'),
		disappearance_date: date,
		disappearance_place: place('disappearance_place'),
		seen_after: choice('seen_after'),
		last_seen_date: text('last_seen_date'),
		last_seen_place: z.string().trim().refine((v) => !isGibberish(v), gibberishMessage),
		circumstances: free,
		perpetrator_type: choice('perpetrator_type'),
		perpetrator_details: free,
		witnesses: free,
		additional_information: free,
		complaints: free,
		other_steps: free,
		no_action_reason: free,
		submitter_role: choice('submitter_role'),
		submitter_given_name: place('submitter_given_name'),
		submitter_family_name: place('submitter_family_name'),
		submitter_relationship: text('submitter_relationship'),
		submitter_contact: free,
		organization_name: place('organization_name'),
		organization_contact: free,
		family_consent: choice('family_consent'),
		consent_given_by: place('consent_given_by'),
		consent_date: date,
		can_follow_up: choice('can_follow_up'),
		keep_name_confidential: choice('keep_name_confidential'),
		internal_notes: free,
	})
	.partial()
	.superRefine((data, ctx) => {
		// Only compared when both are real dates; a bad date already has its own message.
		const ok = (v: unknown): v is string => typeof v === 'string' && isRealDate(v);
		const { date_of_birth: born, disappearance_date: gone, id_issue_date: issued } = data;
		if (ok(born) && ok(gone) && born > gone) {
			ctx.addIssue({
				code: 'custom',
				path: ['date_of_birth'],
				message: 'The date of birth is after the day they disappeared.',
			});
		}
		if (ok(born) && ok(issued) && issued < born) {
			ctx.addIssue({
				code: 'custom',
				path: ['id_issue_date'],
				message: 'The identity document was issued before the date of birth.',
			});
		}
	});

/** `errors` has one message per box that holds a wrong value. Empty means it can be saved. */
export function validateDisappearanceForm(form: Record<string, unknown>): Record<string, string> {
	const result = disappearanceFormSchema.safeParse(form);
	return result.success ? {} : zodToFieldErrors(result.error);
}
