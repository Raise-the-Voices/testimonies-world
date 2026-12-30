import { SvelteMap } from 'svelte/reactivity';
import { getPerson } from './api';

export interface PersonBrief {
	id: number;
	name: string;
	country?: string | null;
	current_status?: string | null;
}

/**
 * Names for the case ids that reports and casework carry. Each case is asked
 * for once per visit. Read `personNames.get(id)`; call `needNames` from an
 * effect.
 */
export const personNames = new SvelteMap<number, PersonBrief>();
const asked = new Set<number>();

export function needNames(ids: number[]): void {
	for (const id of ids) {
		if (asked.has(id) || personNames.has(id)) continue;
		asked.add(id);
		getPerson(id)
			.then(({ name, country, current_status }) => personNames.set(id, { id, name, country, current_status }))
			// Asked again next time; until then the page shows the case number.
			.catch(() => asked.delete(id));
	}
}

/** Remember a person already on screen, for example one picked from a search. */
export function rememberName(person: PersonBrief): void {
	personNames.set(person.id, person);
}
