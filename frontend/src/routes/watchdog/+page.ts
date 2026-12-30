import { request } from '$lib/api';
import type { Person } from '$lib/types';

export async function load({ fetch }) {
	try {
		return { persons: await request<Person[]>('/persons/watchdog/', { fetch }), error: null };
	} catch (e) {
		return { persons: [] as Person[], error: (e as Error).message };
	}
}
