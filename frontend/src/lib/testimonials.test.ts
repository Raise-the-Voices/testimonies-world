import { describe, expect, it } from 'vitest';
import { canEdit, lastStep, transitionsFor, type Testimonial } from './testimonials';

const author = { authenticated: true, id: 5, groups: ['Volunteer'] };
const other = { authenticated: true, id: 7, groups: ['Volunteer'] };
const advocate = { authenticated: true, id: 6, groups: ['Advocate'] };
const row = (status: string, extra = {}) => ({ id: 1, status, created_by: 5, ...extra }) as unknown as Testimonial;

describe('who may do what with a testimonial', () => {
	it('the author edits a draft and a rejected one, not one in review', () => {
		expect(['draft', 'rejected', 'under_review', 'published'].map((s) => canEdit(row(s), author))).toEqual([
			true, true, false, false,
		]);
		expect(canEdit(row('draft'), other)).toBe(false);
		expect(canEdit(row('under_review'), advocate)).toBe(true);
	});

	it('only an advocate decides on a review', () => {
		expect(transitionsFor(row('under_review'), author)).toEqual([]);
		expect(transitionsFor(row('under_review'), advocate)).toEqual(['approve', 'reject']);
		expect(transitionsFor(row('rejected'), author)).toEqual(['submit']);
	});

	it('names the latest step', () => {
		const t = row('under_review', { submitted_at: '2026-10-03T10:00:00Z', reviewed_at: '2026-10-02T10:00:00Z' });
		expect(lastStep(t)?.label).toBe('Sent for review');
	});
});
