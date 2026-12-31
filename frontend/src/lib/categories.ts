import { getCategories } from './api';
import type { PersonCategory } from './types';

export const CATEGORIES_FAILED =
	'The categories could not be loaded. You can save without them and add them later.';

export async function loadCategories(): Promise<PersonCategory[]> {
	const answer = await getCategories();
	return Array.isArray(answer) ? answer : answer.results;
}
