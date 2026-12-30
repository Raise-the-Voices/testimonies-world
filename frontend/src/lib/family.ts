import type { FamilyRelationshipRow } from './types';

type Kind = FamilyRelationshipRow['relationship_type'];

/** The same link seen from the other side: your parent has you as a child. */
export function inverse(kind: Kind): Kind {
	return kind === 'parent' ? 'child' : kind === 'child' ? 'parent' : kind;
}

/**
 * The other person in a link, and what they are to `personId`. The stored type
 * says what person_b is to person_a.
 */
export function relativeOf(row: FamilyRelationshipRow, personId: number) {
	return row.person_a === personId
		? { id: row.person_b, name: row.person_b_name, kind: row.relationship_type }
		: { id: row.person_a, name: row.person_a_name, kind: inverse(row.relationship_type) };
}
