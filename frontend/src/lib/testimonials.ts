import type { TestimonialPublic, TestimonialWrite } from './api/generated/endpoints.schemas';
import { isAdvocate, isVolunteer } from './session';
import type { User } from './types';

/** A testimonial as the team reads it; readers get none of the extra fields. */
export type Testimonial = TestimonialPublic &
	Pick<TestimonialWrite, 'source_visibility' | 'location_visibility'> & {
		readonly created_by?: number | null;
		readonly submitted_at?: string | null;
		readonly reviewed_at?: string | null;
		readonly approved_at?: string | null;
		readonly archived_at?: string | null;
		readonly review_notes?: string;
	};

const isAuthor = (t: Testimonial, user: User) =>
	isVolunteer(user) && (user.id === undefined || t.created_by === user.id);

/**
 * Who may change the text, as the API decides it: an author until it is sent
 * for review and again once it is rejected, an advocate until it is archived.
 */
export function canEdit(t: Testimonial, user: User): boolean {
	if (isAdvocate(user)) return t.status !== 'archived';
	return isAuthor(t, user) && (t.status === 'draft' || t.status === 'rejected');
}

export type Transition = 'submit' | 'approve' | 'reject' | 'archive';

/** The next steps this person may take. */
export function transitionsFor(t: Testimonial, user: User): Transition[] {
	const advocate = isAdvocate(user);
	if (t.status === 'draft' || t.status === 'rejected')
		return advocate || isAuthor(t, user) ? ['submit'] : [];
	if (t.status === 'under_review' && advocate) return ['approve', 'reject'];
	if (t.status === 'published' && advocate) return ['archive'];
	return [];
}

/** The latest step, or null for a draft nobody has sent yet. */
export function lastStep(t: Testimonial): { label: string; at: string } | null {
	const steps = [
		{ label: 'Sent for review', at: t.submitted_at },
		{ label: 'Reviewed', at: t.reviewed_at },
		{ label: 'Approved', at: t.approved_at },
		{ label: 'Archived', at: t.archived_at },
	].filter((step): step is { label: string; at: string } => !!step.at);
	return steps.sort((a, b) => Date.parse(b.at) - Date.parse(a.at))[0] ?? null;
}
