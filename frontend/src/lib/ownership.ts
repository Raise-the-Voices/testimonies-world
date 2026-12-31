import { isAdvocate, isVolunteer } from './session';
import type { User } from './types';

/** Volunteers change what they added themselves; advocates and admins everything. */
export function canChange(user: User, authorId: number | null | undefined): boolean {
	if (isAdvocate(user)) return true;
	return isVolunteer(user) && user.id !== undefined && authorId === user.id;
}
