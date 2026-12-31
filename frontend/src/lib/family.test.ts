import { describe, expect, it } from 'vitest';
import { relativeOf } from './family';

// Yusuf (2) is the parent of Ahmad (1).
const row = {
	id: 7, person_a: 1, person_b: 2, person_a_name: 'Ahmad', person_b_name: 'Yusuf',
	relationship_type: 'parent' as const, notes: '',
};

describe('relativeOf', () => {
	it('names the relative the right way round on both pages', () => {
		expect(relativeOf(row, 1)).toEqual({ id: 2, name: 'Yusuf', kind: 'parent' });
		expect(relativeOf(row, 2)).toEqual({ id: 1, name: 'Ahmad', kind: 'child' });
	});

	it('leaves equal relations alone', () => {
		expect(relativeOf({ ...row, relationship_type: 'sibling' }, 2).kind).toBe('sibling');
	});
});
