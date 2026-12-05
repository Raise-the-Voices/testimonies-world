// @vitest-environment jsdom
/**
 * The cases catalog must be able to sort on the last-known date.
 *
 * The last-known date is the date a person was last known to be alive
 * — the field the case page shows as "Oct 2025". Sorting on it is how
 * an advocate finds the most recent disappearances first.
 *
 * What this pins:
 *   - the SORT BY control offers both directions;
 *   - choosing one sends `ordering=` to the API (the catalog URL keeps
 *     the sort too, so the view is shareable);
 *   - "Clear filters" puts the sort back to the default AND stops
 *     sending `ordering=` — the API applies its own default ordering
 *     when the parameter is absent, and sending `-created_at`
 *     explicitly would replace that default and pull the deceased
 *     cases back onto the first page.
 *
 * The page under test is the real one; only the network is stubbed, at
 * the `fetch` layer, so a mock of the API client can't hide the query
 * string the server actually receives.
 */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { cleanup, render, waitFor, fireEvent } from '@testing-library/svelte';
import CasesPage from './+page.svelte';
import { page } from '../../test-stubs/app-state';
import type { Person } from '$lib/types';

/** One case, as the list endpoint returns it. */
const wirePerson: Person = {
	id: 1,
	name: 'Yawar Habib',
	country: 'Afghanistan',
	rough_location: 'Kabul',
	current_status: 'disappeared',
	medical_status: 'unknown',
	last_known_date: '2026-01-15',
	report_count: 2,
	profile_image_url: null,
	created_at: '2026-02-01T09:00:00Z',
	updated_at: '2026-02-01T09:00:00Z'
};

function jsonResponse(body: unknown): Response {
	return {
		ok: true,
		status: 200,
		statusText: 'OK',
		headers: { get: () => 'application/json' },
		text: async () => JSON.stringify(body)
	} as unknown as Response;
}

// jsdom implements no Web Animations API and the page fades its result
// list in. Svelte's transition calls element.animate(); the stub keeps
// the test on the behaviour under test instead of on a jsdom gap.
if (typeof Element !== 'undefined' && !Element.prototype.animate) {
	Element.prototype.animate = function animateStub(): Animation {
		return {
			onfinish: null,
			cancel: () => {},
			finish: () => {},
			currentTime: 0,
			playState: 'finished'
		} as unknown as Animation;
	};
}

/** Every URL the page asked the API for, in order. */
let requestedUrls: string[] = [];

beforeEach(() => {
	requestedUrls = [];
	page.url = new URL('http://localhost/persons');
	// jsdom has no layout, so the scroll call is a no-op.
	window.scrollTo = () => {};

	vi.stubGlobal(
		'fetch',
		vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			requestedUrls.push(url);
			if (url.includes('/persons/countries/')) {
				return jsonResponse([{ country: 'Afghanistan', count: 1 }]);
			}
			if (url.includes('/api/persons/')) {
				return jsonResponse({
					results: [wirePerson],
					count: 1,
					next: null,
					previous: null
				});
			}
			if (url.includes('/categories/')) return jsonResponse([]);
			throw new Error(`unexpected request: ${url}`);
		})
	);
});

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
	requestedUrls = [];
});

/** Render the catalog with the SSR payload a deep link would have produced. */
async function openCatalog() {
	const { container } = render(CasesPage, {
		props: {
			data: {
				user: { authenticated: false },
				persons: [wirePerson],
				personsCount: 1,
				countries: [{ country: 'Afghanistan', count: 1 }],
				categories: [],
				error: null
			}
		}
	});
	await waitFor(() => {
		expect(container.querySelector('[aria-label="Sort cases"]')).not.toBeNull();
	});
	return container;
}

function sortSelect(container: HTMLElement): HTMLSelectElement {
	const select = container.querySelector<HTMLSelectElement>('[aria-label="Sort cases"]');
	expect(select).not.toBeNull();
	return select as HTMLSelectElement;
}

/** The URL of the last call the page made to the persons list endpoint. */
function lastListRequest(): string {
	const calls = requestedUrls.filter((u) => u.includes('/api/persons/') && !u.includes('/countries/'));
	return calls[calls.length - 1] ?? '';
}

describe('sorting the cases catalog by last known date', () => {
	it('offers both directions in the sort control', async () => {
		const container = await openCatalog();
		const labels = Array.from(sortSelect(container).options).map((o) => o.textContent?.trim());

		expect(labels).toContain('Last known (newest first)');
		expect(labels).toContain('Last known (oldest first)');
		// The default is unchanged — existing links and the API's own
		// default ordering still apply.
		expect(sortSelect(container).value).toBe('-created_at');
	});

	it('asks the API for the newest last known first', async () => {
		const container = await openCatalog();

		await fireEvent.change(sortSelect(container), { target: { value: '-last_known_date' } });

		await waitFor(() => {
			expect(lastListRequest()).toContain('ordering=-last_known_date');
		});
	});

	it('asks the API for the oldest last known first', async () => {
		const container = await openCatalog();

		await fireEvent.change(sortSelect(container), { target: { value: 'last_known_date' } });

		await waitFor(() => {
			expect(lastListRequest()).toContain('ordering=last_known_date');
		});
	});

	it('puts the sort back to the default when filters are cleared', async () => {
		const container = await openCatalog();

		await fireEvent.change(sortSelect(container), { target: { value: '-last_known_date' } });
		await waitFor(() => {
			expect(lastListRequest()).toContain('ordering=-last_known_date');
		});

		const clear = Array.from(container.querySelectorAll('button')).find(
			(b) => b.textContent?.trim() === 'Clear filters'
		);
		expect(clear).not.toBeUndefined();
		await fireEvent.click(clear as HTMLButtonElement);

		await waitFor(() => {
			expect(sortSelect(container).value).toBe('-created_at');
		});
		// The parameter is dropped, not sent as the default — the API
		// applies its own default ordering when it is absent.
		expect(lastListRequest()).not.toContain('ordering=');
	});
});
