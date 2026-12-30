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
 *     cases back onto the first page;
 *   - the sort rides along with the other filters, the search, the
 *     pager and the cards/list toggle instead of replacing them;
 *   - the pager counts against the page size the API actually serves
 *     (ten rows), so the tail of the catalog — where the oldest and
 *     the undated cases land under this sort — stays reachable.
 *
 * The page under test is the real one; only the network is stubbed, at
 * the `fetch` layer, so a mock of the API client can't hide the query
 * string the server actually receives.
 */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { cleanup, render, waitFor, fireEvent } from '@testing-library/svelte';
import CasesPage from './+page.svelte';
import { load } from './+page';
import { replacedUrls, router } from '../../test-stubs/app-navigation';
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

/** A full page of cases — ten rows, the size the API serves. */
function pageOfCases(count: number): Person[] {
	return Array.from({ length: count }, (_, i) => ({
		...wirePerson,
		id: i + 1,
		name: `Case ${i + 1}`
	}));
}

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

/** What the stubbed list endpoint returns. */
let apiState: { count: number; results: Person[] } = { count: 1, results: [wirePerson] };

beforeEach(() => {
	requestedUrls = [];
	apiState = { count: 1, results: [wirePerson] };
	visit('/persons');
	// jsdom has no layout, so the scroll call is a no-op.
	window.scrollTo = () => {};
	// The view toggle persists its choice in localStorage; a stale
	// value would start the catalog in the list view.
	window.localStorage.clear();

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
					results: apiState.results,
					count: apiState.count,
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

/** Put an address in the bar and tell SvelteKit's `page` about it. */
function visit(path: string) {
	window.history.replaceState(null, '', path);
	page.url = new URL(path, 'http://localhost');
}

/** Render the catalog with the SSR payload a deep link would have produced. */
async function openCatalog(overrides: { persons?: Person[]; count?: number; page?: number } = {}) {
	const persons = overrides.persons ?? [wirePerson];
	const { container } = render(CasesPage, {
		props: {
			data: {
				user: { authenticated: false },
				page: overrides.page ?? 1,
				persons,
				personsCount: overrides.count ?? persons.length,
				countries: [{ country: 'Afghanistan', count: 1 }],
				categories: [{ id: 7, name: 'Enforced disappearance' }],
				error: null
			}
		}
	});
	await waitFor(() => {
		expect(container.querySelector('[aria-label="Sort cases"]')).not.toBeNull();
	});
	return container;
}

function selectByLabel(container: HTMLElement, label: string): HTMLSelectElement {
	const select = container.querySelector<HTMLSelectElement>(`[aria-label="${label}"]`);
	expect(select).not.toBeNull();
	return select as HTMLSelectElement;
}

function sortSelect(container: HTMLElement): HTMLSelectElement {
	return selectByLabel(container, 'Sort cases');
}

/** The URL of the last call the page made to the persons list endpoint. */
function lastListRequest(): string {
	const calls = requestedUrls.filter((u) => u.includes('/api/persons/') && !u.includes('/countries/'));
	return calls[calls.length - 1] ?? '';
}

/** A button by its visible label. */
function buttonByText(container: HTMLElement, text: string): HTMLButtonElement {
	const button = Array.from(container.querySelectorAll('button')).find(
		(b) => b.textContent?.trim() === text
	);
	expect(button, `button "${text}" not found`).not.toBeUndefined();
	return button as HTMLButtonElement;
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

		await fireEvent.click(buttonByText(container, 'Clear filters'));

		await waitFor(() => {
			expect(sortSelect(container).value).toBe('-created_at');
		});
		// The parameter is dropped, not sent as the default — the API
		// applies its own default ordering when it is absent.
		expect(lastListRequest()).not.toContain('ordering=');
	});
});

describe('the last known sort alongside the rest of the catalog', () => {
	it('keeps the country, status, category and activity filters', async () => {
		const container = await openCatalog();

		await fireEvent.change(selectByLabel(container, 'Filter by country'), {
			target: { value: 'Afghanistan' }
		});
		await fireEvent.change(selectByLabel(container, 'Filter by status'), {
			target: { value: 'disappeared' }
		});
		await fireEvent.change(selectByLabel(container, 'Filter by category'), {
			target: { value: '7' }
		});
		await fireEvent.click(buttonByText(container, 'Inactive 90+ d'));
		await fireEvent.change(sortSelect(container), { target: { value: '-last_known_date' } });

		await waitFor(() => {
			const request = lastListRequest();
			expect(request).toContain('ordering=-last_known_date');
			expect(request).toContain('country=Afghanistan');
			expect(request).toContain('current_status=disappeared');
			expect(request).toContain('category=7');
			expect(request).toContain('stale=90');
		});
	});

	it('keeps the search next to the sort', async () => {
		const container = await openCatalog();

		const search = container.querySelector<HTMLInputElement>(
			'[aria-label="Search cases by name"]'
		);
		expect(search).not.toBeNull();
		await fireEvent.input(search as HTMLInputElement, { target: { value: 'Yawar' } });

		await waitFor(() => {
			expect(lastListRequest()).toContain('search=Yawar');
		}, { timeout: 2000 });

		await fireEvent.change(sortSelect(container), { target: { value: 'last_known_date' } });

		await waitFor(() => {
			const request = lastListRequest();
			expect(request).toContain('search=Yawar');
			expect(request).toContain('ordering=last_known_date');
		});
	});

	it('returns to the first page when the sort changes', async () => {
		apiState = { count: 25, results: pageOfCases(10) };
		const container = await openCatalog({ persons: pageOfCases(10), count: 25 });

		await fireEvent.click(buttonByText(container, 'Next ›'));
		await waitFor(() => {
			expect(lastListRequest()).toContain('page=2');
		});

		await fireEvent.change(sortSelect(container), { target: { value: '-last_known_date' } });

		await waitFor(() => {
			const request = lastListRequest();
			expect(request).toContain('ordering=-last_known_date');
			expect(request).toContain('page=1');
		});
	});

	it('keeps the cards and list views working after a sort change', async () => {
		const container = await openCatalog();

		await fireEvent.change(sortSelect(container), { target: { value: '-last_known_date' } });
		await waitFor(() => {
			expect(lastListRequest()).toContain('ordering=-last_known_date');
		});

		await fireEvent.click(buttonByText(container, 'List'));

		await waitFor(() => {
			expect(container.querySelector('.cases-table')).not.toBeNull();
		});
		// The sort survives the view switch.
		expect(sortSelect(container).value).toBe('-last_known_date');
	});

	it('clears every filter and the sort together', async () => {
		const container = await openCatalog();

		await fireEvent.change(selectByLabel(container, 'Filter by country'), {
			target: { value: 'Afghanistan' }
		});
		await fireEvent.click(buttonByText(container, 'Inactive 90+ d'));
		await fireEvent.change(sortSelect(container), { target: { value: '-last_known_date' } });
		await waitFor(() => {
			expect(lastListRequest()).toContain('ordering=-last_known_date');
		});

		await fireEvent.click(buttonByText(container, 'Clear filters'));

		await waitFor(() => {
			const request = lastListRequest();
			expect(request).not.toContain('ordering=');
			expect(request).not.toContain('country=');
			expect(request).not.toContain('stale=');
		});
		expect(selectByLabel(container, 'Filter by country').value).toBe('');
		expect(sortSelect(container).value).toBe('-created_at');
	});

	it('counts the pager against the ten rows the API serves', async () => {
		apiState = { count: 25, results: pageOfCases(10) };
		const container = await openCatalog({ persons: pageOfCases(10), count: 25 });

		await waitFor(() => {
			const indicator = container.querySelector('.page-indicator');
			expect(indicator).not.toBeNull();
			const text = indicator?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
			expect(text).toContain('Page 1 of 3');
			expect(text).toMatch(/showing\s+1\D10\s+of\s+25/);
		});
	});
});

describe('the page number', () => {
	it('is taken from the address and kept in it, so Back from a case returns to it', async () => {
		apiState = { count: 25, results: pageOfCases(10) };
		visit('/persons?page=2');
		const container = await openCatalog({ persons: pageOfCases(10), count: 25, page: 2 });
		expect(container.querySelector('.page-indicator')?.textContent).toMatch(/Page\s+2/);

		replacedUrls.length = 0;
		await fireEvent.click(buttonByText(container, 'Next ›'));
		await waitFor(() => expect(replacedUrls).toEqual(['?page=3']));
	});

	it('comes back after Back, when SvelteKit loaded the list for the older address', async () => {
		apiState = { count: 25, results: pageOfCases(10) };
		visit('/persons');
		window.history.replaceState(null, '', '/persons?country=Syria&page=2');
		await openCatalog({ persons: pageOfCases(10), count: 25 });
		await waitFor(() => expect(lastListRequest()).toMatch(/country=Syria.*page=2/));
	});

	it('that no longer exists starts the list over instead of failing', async () => {
		const asked: string[] = [];
		const fetch = async (url: string) => {
			asked.push(url);
			if (url.includes('page=9')) return new Response('{}', { status: 404 });
			return new Response(JSON.stringify({ count: 1, results: [wirePerson] }));
		};
		const data = await load({ url: new URL('http://localhost/persons?country=Syria&page=9'), fetch } as never);
		expect(data).toMatchObject({ page: 1, personsCount: 1, error: null });
		expect(asked.at(-1)).toBe('/api/persons/?country=Syria');
	});
});

describe('the address', () => {
	const bar = () => window.location.pathname + window.location.search;

	it('loses a filter that is taken away again', async () => {
		const container = await openCatalog();
		const status = selectByLabel(container, 'Filter by status');
		await fireEvent.change(status, { target: { value: 'disappeared' } });
		await waitFor(() => expect(bar()).toBe('/persons?current_status=disappeared'));
		await fireEvent.change(status, { target: { value: '' } });
		await waitFor(() => expect(bar()).toBe('/persons'));
	});

	it('goes back to the first page when the list does', async () => {
		apiState = { count: 25, results: pageOfCases(10) };
		const container = await openCatalog({ persons: pageOfCases(10), count: 25 });
		await fireEvent.click(buttonByText(container, 'Next ›'));
		await waitFor(() => expect(bar()).toBe('/persons?page=2'));
		await fireEvent.click(buttonByText(container, '‹ Prev'));
		await waitFor(() => expect(bar()).toBe('/persons'));
	});

	it('says that a case was deleted once, after the router is ready, and reads the filters', async () => {
		router.ready = false;
		visit('/persons?deleted=1&country=Afghanistan');
		const container = await openCatalog();
		expect(container.textContent).toContain('Case deleted.');
		await waitFor(() => expect(bar()).toBe('/persons?country=Afghanistan'));
		expect(selectByLabel(container, 'Filter by country').value).toBe('Afghanistan');
	});

	it('cannot put words on the page', async () => {
		visit('/persons?error=Call+this+number');
		const container = await openCatalog();
		expect(container.textContent).not.toContain('Call this number');
	});
});

describe('the line above the list', () => {
	it('does not say that nothing is recorded when a search finds nothing', async () => {
		apiState = { count: 0, results: [] };
		const container = await openCatalog();
		await fireEvent.change(selectByLabel(container, 'Filter by status'), { target: { value: 'found_dead' } });
		await waitFor(() => expect(container.querySelector('header')?.textContent).toMatch(/0 cases\s+match your search/));
	});
});
