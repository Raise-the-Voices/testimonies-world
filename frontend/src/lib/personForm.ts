/**
 * What the submit and edit forms hold about a person, and how it is sent.
 * Keys are the API's own names, so its errors match without translation.
 */
import { isoToMonthYear, monthYearToIsoDate } from './dateFormat';
import { validatePersonWriteRequest } from './schemas/personForm';
import type { Person } from './types';

export interface PersonForm {
	name: string;
	legal_name: string;
	aliases: string[];
	country: string;
	occupation: string;
	current_status: string;
	medical_status: string;
	rough_location: string;
	precise_location: string;
	/** `YYYY-MM`: the exact day is rarely known. */
	last_known_month: string;
	ethnicity: string;
	gender: string;
	age_at_incident: number | null;
	quality_tier: number | null;
	medical_notes: string;
	authoritative_source: string;
	authoritative_url: string;
	is_published: boolean;
	summary_narrative: string;
	category_ids: number[];
}

/** The portrait is a file, so it is kept apart from the values above. */
export interface Portrait {
	file: File | null;
	/** Take the stored portrait away. */
	removed: boolean;
}

export const PERSON_LIMITS = {
	name: 255,
	legal_name: 255,
	aliases: 500,
	country: 100,
	occupation: 255,
	rough_location: 255,
	precise_location: 500,
	ethnicity: 100,
	medical_notes: 5000,
	authoritative_source: 255,
	authoritative_url: 1000,
	summary_narrative: 10_000,
} as const;

/** Left out of drafts kept in the browser: only the team may see these. */
export const PRIVATE_PERSON_FIELDS = ['legal_name', 'precise_location', 'medical_notes'] as const;

/** Every key that has a place for its error in <PersonFields>. */
export const PERSON_FIELD_KEYS = [
	...Object.keys(PERSON_LIMITS),
	'current_status',
	'medical_status',
	'last_known_date',
	'gender',
	'age_at_incident',
	'quality_tier',
	'profile_image',
];

export function emptyPerson(): PersonForm {
	return {
		name: '',
		legal_name: '',
		aliases: [],
		country: '',
		occupation: '',
		current_status: 'unknown',
		medical_status: 'unknown',
		rough_location: '',
		precise_location: '',
		last_known_month: '',
		ethnicity: '',
		gender: '',
		age_at_incident: null,
		quality_tier: null,
		medical_notes: '',
		authoritative_source: '',
		authoritative_url: '',
		is_published: true,
		summary_narrative: '',
		category_ids: [],
	};
}

/** Split typed or stored aliases, once each. Arabic text uses its own comma. */
export function splitAliases(text: string): string[] {
	return [...new Set(text.split(/[,،]/).map((part) => part.trim()).filter(Boolean))];
}

/**
 * Whether the answer holds the private fields. They are left out for anyone
 * without a role, and a form filled from such an answer would erase them.
 */
export const hasPrivateFields = (person: Person): boolean => 'medical_notes' in person;

export function personFromApi(person: Person): PersonForm {
	return {
		name: person.name ?? '',
		legal_name: person.legal_name ?? '',
		aliases: splitAliases(person.aliases ?? ''),
		country: person.country ?? '',
		occupation: person.occupation ?? '',
		current_status: person.current_status || 'unknown',
		medical_status: person.medical_status || 'unknown',
		rough_location: person.rough_location ?? '',
		precise_location: person.precise_location ?? '',
		last_known_month: isoToMonthYear(person.last_known_date),
		ethnicity: person.ethnicity ?? '',
		gender: person.gender ?? '',
		age_at_incident: person.age_at_incident ?? null,
		quality_tier: person.quality_tier ?? null,
		medical_notes: person.medical_notes ?? '',
		authoritative_source: person.authoritative_source ?? '',
		authoritative_url: person.authoritative_url ?? '',
		is_published: person.is_published ?? true,
		summary_narrative: person.summary_narrative ?? '',
		category_ids: (person.categories ?? []).map((category) => category.id),
	};
}

type Wire = Record<string, unknown>;

function toWire(form: PersonForm): Wire {
	const { aliases, last_known_month, ...rest } = form;
	const wire: Wire = {
		...rest,
		aliases: aliases.join(', '),
		last_known_date: monthYearToIsoDate(last_known_month) || null,
	};
	for (const [key, value] of Object.entries(wire))
		if (typeof value === 'string') wire[key] = value.trim();
	return wire;
}

/** A new case: only what was answered. */
export function newPersonPayload(form: PersonForm): Wire {
	return Object.fromEntries(
		Object.entries(toWire(form)).filter(([, value]) => value !== '' && value !== null),
	);
}

/**
 * An edit: only what this person changed, so a colleague's edit made in the
 * meantime stays, and so does a stored day the month picker cannot show.
 */
export function changedPersonFields(form: PersonForm, loaded: PersonForm): Wire {
	const before = toWire(loaded);
	return Object.fromEntries(
		Object.entries(toWire(form)).filter(
			([key, value]) => JSON.stringify(value) !== JSON.stringify(before[key]),
		),
	);
}

/** Problems to fix before sending; `only` limits the check to changed fields. */
export function personProblems(form: PersonForm, only?: string[]): Record<string, string> {
	const answered = Object.entries(toWire(form)).filter(([, value]) => value !== null);
	const result = validatePersonWriteRequest(Object.fromEntries(answered));
	if (result.ok) return {};
	return Object.fromEntries(
		Object.entries(result.errors).filter(([key]) => !only || only.includes(key)),
	);
}
