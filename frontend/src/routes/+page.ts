// Universal load for the landing page: the platform totals for the opening
// sentence, and the most recently updated cases for the portraits. Both are
// public, read-only endpoints. The recent cases are an extra: if that call
// fails the page still renders without them.
import { base } from '$app/paths';
import type { Paginated, Person, Statistics } from '$lib/types';

type Fetch = typeof globalThis.fetch;

async function recentCases(fetch: Fetch): Promise<Person[]> {
	try {
		const res = await fetch(`${base}/api/persons/?ordering=-updated_at`);
		if (!res.ok) return [];
		return ((await res.json()) as Paginated<Person>).results ?? [];
	} catch {
		return [];
	}
}

export async function load({ fetch }) {
	const [recent, stats] = await Promise.all([
		recentCases(fetch),
		(async () => {
			try {
				const res = await fetch(`${base}/api/persons/statistics/`);
				if (!res.ok) return { statistics: null, error: `HTTP ${res.status}` };
				return { statistics: (await res.json()) as Statistics, error: null };
			} catch (e) {
				return {
					statistics: null,
					error: e instanceof Error ? e.message : 'Could not load platform statistics.',
				};
			}
		})(),
	]);
	return { ...stats, recent };
}
