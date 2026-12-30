<script lang="ts">
	/**
	 * /persons — the cases catalog page.
	 *
	 * Composes the FilterToolbar + the PersonCard grid + a
	 * list-view table for users who prefer tabular browsing.
	 * Owns all filter / sort / pagination state; view-mode persistence
	 * is delegated to <ViewToggle>.
	 *
	 * Initial paint: +page.ts universal load reads `?search=...&country=...`
	 * from the URL and fetches the first page server-side, so deep
	 * links render with results instead of a skeleton. Client-side
	 * filter changes still call applyFilters() (no re-run of load()).
	 */
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { afterNavigate, replaceState } from '$app/navigation';
	import { getPersons, getCountries, getCategories } from '$lib/api';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import { debounce } from '$lib/debounce';
	import Banner from '$lib/Banner.svelte';
	import FilterToolbar from '$lib/FilterToolbar.svelte';
	import PersonCard from '$lib/PersonCard.svelte';
	import DateText from '$lib/DateText.svelte';
	import { prefersReducedMotion, fade } from '$lib/motion';
	import Skeleton from '$lib/Skeleton.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import type { PageData } from './$types';
	import type { Paginated, Person, PersonCategory } from '$lib/types';

	let { data }: { data: PageData } = $props();

	const SEARCH_DEBOUNCE_MS = 300;
	// PersonSearchFilter.MIN_LENGTH on the backend: a shorter search finds
	// nothing, so the list stays as it is until there are enough letters.
	const MIN_SEARCH_LENGTH = 2;
	// Must match the API's page size (settings.py REST_FRAMEWORK
	// PAGE_SIZE = 10). This endpoint has no `page_size` parameter, so
	// the page size is the server's — assuming a different one here
	// makes the pager count pages the API never serves, mislabels the
	// "showing X–Y" range, and leaves the tail of the catalog
	// unreachable. The audit-logs page does the same thing (see its
	// PAGE_SIZE_OPTIONS, which sends the size explicitly).
	const PAGE_SIZE = 10;
	const SKELETON_CARD_COUNT = 10;

	// The API's default ordering, which the catalog sends as "no
	// ?ordering= at all" rather than spelling it out — see
	// currentFilterParams().
	const DEFAULT_SORT = '-created_at';

	// Seed local state from the SSR load. data.persons / data.countries /
	// data.categories / data.personsCount come back filled if the load
	// succeeded; on failure they're empty and the client refetches via
	// applyFilters() on mount.
	let persons: Person[] = $state(untrack(() => data.persons ?? []));
	let countries: { country: string; count: number }[] = $state(untrack(() => data.countries ?? []));
	let categories: PersonCategory[] = $state(untrack(() => data.categories ?? []));
	// The filters change the address without a navigation. After Back from a
	// case SvelteKit still reports the address from before those changes, and
	// loaded the list for it; the browser's own address is the right one.
	const address = () => new URLSearchParams(window.location.search);
	const staleData = () => window.location.search !== page.url.search;

	let loading = $state(typeof window !== 'undefined' && staleData());
	let error: string | null = $state(untrack(() => data.error));
	let totalCount = $state(untrack(() => data.personsCount ?? 0));
	let currentPage = $state(untrack(() => data.page));
	// Becomes true after the first loadPersons() settles. The skeleton
	// only renders on the very first load (when we have nothing to show);
	// every subsequent search goes straight from "loading" to either
	// results or the empty state. This stops the "search gibberish →
	// skeleton forever" loop, and also prevents the skeleton from
	// flickering over already-loaded results when the user keeps typing.
	let initialLoadComplete = $state(false);

	// Single counter for loadPersons; bumped on every load() and on
	// unmount. Any async path that captured the previous value sees
	// `myToken !== loadToken` and bails. Together with the
	// AbortController below this stops an older in-flight request from
	// clobbering a newer one when the user types fast (the source of
	// "results flicker" between consecutive searches).
	let loadToken = 0;
	let loadController: AbortController | null = null;

	// Initialize filter state from URL so the controls reflect the deep
	// link. Without this, a user landing on /persons?country=USA would
	// see the right results but the toolbar dropdown would still say
	// "All countries".
	function readFiltersFromUrl() {
		const sp = address();
		search = sp.get('search') ?? '';
		filterCountry = sp.get('country') ?? '';
		filterStatus = sp.get('current_status') ?? '';
		filterCategory = sp.get('category') ?? '';
		sort = sp.get('ordering') ?? DEFAULT_SORT;
		stale = sp.get('stale') ?? '';
	}
	const pageFromUrl = () => Math.max(1, Number(address().get('page')) || 1);

	// Filters
	let search = $state('');
	let filterCountry = $state('');
	let filterStatus = $state('');
	let filterCategory = $state('');
	let sort = $state(DEFAULT_SORT);
	// Recency / staleness quick-filter. `''` means "All"; a positive
	// integer is the "inactive N+ days" threshold. Empty string is
	// the URL-default and is what makes the segmented control
	// "All" the default selection.
	let stale = $state('');

	const sorts = $derived([
		// A search without a chosen order is sorted by how well it matches.
		{ value: '-created_at', label: search ? 'Best match' : 'Newest submitted' },
		{ value: 'created_at', label: 'Oldest submitted' },
		{ value: '-updated_at', label: 'Recently updated' },
		// `last_known_date` is the date the person was last known to be
		// alive — the field the case page shows as "Oct 2025". Sorting
		// on it surfaces the most recent disappearances first, for
		// outreach triage. The cases whose date was never recorded
		// sort last in both directions (server-side NULLS LAST).
		{ value: '-last_known_date', label: 'Last known (newest first)' },
		{ value: 'last_known_date', label: 'Last known (oldest first)' },
		{ value: 'name', label: 'Name (A–Z)' },
		{ value: 'country', label: 'Country' },
		{ value: 'current_status', label: 'Status' },
	]);

	// Stale quick-filter options — empty string ("All") plus four
	// commonly-used thresholds. Living as a constant (not a fetch)
	// because these are UI-side buckets, not API enum values.
	const staleOptions: Array<{ value: string; label: string }> = [
		{ value: '', label: 'All' },
		{ value: '30', label: 'Inactive 30+ d' },
		{ value: '90', label: 'Inactive 90+ d' },
		{ value: '180', label: 'Inactive 180+ d' },
		{ value: '365', label: 'Inactive 1y+' },
	];

	// Sync the URL to the current filter state. replaceState updates the
	// address bar WITHOUT re-running load() — every keystroke used to
	// call goto(), which re-fetched /api/persons on the server,
	// re-rendered the page, and stole focus from the search input
	// (the "double-Enter / focus loss" bug). replaceState keeps the
	// SearchInput DOM node alive and skips the redundant server
	// round-trip on every keystroke.
	async function syncUrl() {
		const sp = new URLSearchParams();
		if (search) sp.set('search', search);
		if (filterCountry) sp.set('country', filterCountry);
		if (filterStatus) sp.set('current_status', filterStatus);
		if (filterCategory) sp.set('category', filterCategory);
		if (stale) sp.set('stale', stale);
		if (sort && sort !== DEFAULT_SORT) sp.set('ordering', sort);
		// Kept in the address so Back from a case returns to the same page.
		if (currentPage > 1) sp.set('page', String(currentPage));
		const qs = sp.toString();
		const target = qs ? `?${qs}` : page.url.pathname;
		// Only update if the URL would actually change — avoids
		// unnecessary history churn when re-renders fire.
		if (target !== page.url.pathname + page.url.search) {
			await replaceState(target, {});
		}
	}

	// View mode is owned by <ViewToggle>; we read it for the conditional
	// markup but never write to localStorage directly here.
	let viewMode: 'cards' | 'list' = $state('cards');

	// --- Top-of-page banner (deleted=1 from /persons/[id] redirect) -------
	// The detail page redirects here after a successful delete. We surface a
	// transient banner mirroring /contacts/+page.svelte's pattern, then
	// strip the query string so a refresh doesn't replay it.
	type BannerKind = 'success' | 'error';
	let bannerMsg = $state('');
	let bannerKind = $state<BannerKind>('success');

	async function consumeUrlBanner() {
		const url = page.url;
		const deleted = url.searchParams.get('deleted');
		const err = url.searchParams.get('error');
		if (deleted === '1') {
			bannerKind = 'success';
			bannerMsg = 'Case deleted.';
		} else if (err) {
			bannerKind = 'error';
			bannerMsg = err;
		}
		if (deleted || err) {
			const clean = new URL(url);
			clean.searchParams.delete('deleted');
			clean.searchParams.delete('error');
			// Use $app/navigation's replaceState so SvelteKit's internal
			// history.state is preserved by API contract — direct
			// history.replaceState could lose it on a future refactor.
			await replaceState(clean.pathname + clean.search, {});
		}
	}

	// Derived pagination + filter flag
	let totalPages = $derived(Math.max(1, Math.ceil(totalCount / PAGE_SIZE)));
	let pageStart = $derived(((currentPage - 1) * PAGE_SIZE) + 1);
	let pageEnd = $derived(Math.min(currentPage * PAGE_SIZE, totalCount));
	let canPrev = $derived(currentPage > 1);
	let canNext = $derived(currentPage < totalPages);
	let hasActiveFilters = $derived(
		Boolean(search || filterCountry || filterStatus || filterCategory || stale || sort !== DEFAULT_SORT),
	);

	const narrowed = $derived(Boolean(search || filterCountry || filterStatus || filterCategory || stale));

	// Memoized signature for the countries-dropdown query — refetches only
	// when the *other* filters change, not when `filterCountry` itself does.
	let lastCountryParamKey = '';

	async function loadCountries(countryParams: Record<string, string> = {}) {
		try {
			countries = await getCountries(countryParams);
		} catch (e) {
			console.error(e);
		}
	}

	async function loadPersons(
		params: Record<string, string> = {},
		page: number = currentPage,
	) {
		const myToken = ++loadToken;
		loadController?.abort();
		loadController = new AbortController();
		const { signal } = loadController;

		loading = true;
		error = null;
		try {
			const pageParams = { ...params, page: String(page) };
			const data: Paginated<Person> = await getPersons(pageParams, { signal });
			// If a newer load() (or unmount) has happened, drop the result.
			if (myToken !== loadToken) return;
			persons = data.results;
			totalCount = data.count;
			currentPage = page;
			if (typeof window !== 'undefined') {
				window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
			}
		} catch (e: unknown) {
			// AbortError is the expected outcome of cancellation; the caller
			// (and the user) treat it the same as a dropped result so we
			// don't render an error banner for a request they've moved past.
			if (e instanceof DOMException && e.name === 'AbortError') return;
			console.error(e);
			error =
				e instanceof Error
					? `Could not load cases: ${e.message}`
					: 'Could not load cases. Please try again.';
		} finally {
			// Only flip loading=false if we're still the latest request; an
			// in-flight newer one owns the spinner.
			if (myToken === loadToken) loading = false;
			initialLoadComplete = true;
		}
	}

	function currentFilterParams(): Record<string, string> {
		const params: Record<string, string> = {};
		// Below MIN_SEARCH_LENGTH the backend returns nothing regardless,
		// so suppress the key entirely (defensive — applyFilters also
		// early-returns for short queries, but a direct filter-select
		// change could still land here).
		if (search && search.length >= MIN_SEARCH_LENGTH) params.search = search;
		if (filterCountry) params.country = filterCountry;
		if (filterStatus) params.current_status = filterStatus;
		if (filterCategory) params.category = filterCategory;
		if (stale) params.stale = stale;
		// Omit the default so the API applies its own default ordering
		// (deceased cases last, then newest first). Sending
		// `ordering=-created_at` explicitly would replace both keys and
		// pull deceased cases back onto the first page. Mirrors the same
		// omission in syncUrl().
		if (sort && sort !== DEFAULT_SORT) params.ordering = sort;
		return params;
	}

	// Same as currentFilterParams() but omits `country` so the dropdown
	// still shows every option alongside the per-country match counts.
	function currentCountryParams(): Record<string, string> {
		const params = currentFilterParams();
		delete params.country;
		return params;
	}

	async function applyFilters() {
		// Drop any pending debounced search so a synchronous submit
		// (Enter / Search button / filter select) doesn't fire again 300ms
		// later with stale args. No-op when called from the debounce
		// itself (timer is already null by then).
		debouncedSearch.cancel();
		// Mid-type guard: while the query is below MIN_SEARCH_LENGTH the
		// backend would return nothing, so don't fire a fetch, don't
		// touch the URL, and don't re-run the countries dropdown — just
		// keep the previous list + URL on screen until the user crosses
		// the threshold (or clears the input). The "Keep typing — search
		// needs at least 2 characters" hint in the template makes the
		// state visible.
		if (search.length > 0 && search.length < MIN_SEARCH_LENGTH) return;
		await loadPersons(currentFilterParams(), 1);
		const newKey = JSON.stringify(
			Object.entries(currentCountryParams()).sort(([a], [b]) => a.localeCompare(b)),
		);
		if (newKey !== lastCountryParamKey) {
			lastCountryParamKey = newKey;
			loadCountries(currentCountryParams());
		}
		// Mirror filter state → URL so users can share/bookmark.
		// replaceState avoids re-running load() and re-rendering the page,
		// which was the source of the focus-loss bug.
		await syncUrl();
	}

	async function goToPage(page: number) {
		if (page < 1 || page > totalPages || page === currentPage) return;
		await loadPersons(currentFilterParams(), page);
		await syncUrl();
	}

	function clearFilters() {
		search = '';
		filterCountry = '';
		filterStatus = '';
		filterCategory = '';
		stale = '';
		sort = DEFAULT_SORT;
		applyFilters();
	}

	const debouncedSearch = debounce(() => applyFilters(), SEARCH_DEBOUNCE_MS);

	// Re-sync filter state on same-route Back/Forward (e.g. /persons?country=USA
	// → /persons?country=FR → Back). SvelteKit re-runs `+page.ts` load() but
	// keeps this component mounted, so without this block the bound <select>
	// values would stay on the old filter and the rendered list would not
	// reflect the URL. Cross-route navigation unmounts the component and
	// onMount handles initial state, so we filter on from.url.pathname.
	afterNavigate(({ from, to }) => {
		if (!from || !to) return;
		if (from.url.pathname !== to.url.pathname) return;
		readFiltersFromUrl();
		void loadPersons(currentFilterParams(), pageFromUrl());
		void loadCountries(currentCountryParams());
	});

	onMount(async () => {
		// Pull any `?deleted=1` / `?error=...` banner param first so the
		// banner appears as soon as the catalog renders.
		await consumeUrlBanner();
		// Sync filter controls from URL (the load() already used these to
		// fetch, but the bound <select>/<input> values still reflect
		// their initial $state defaults unless we copy them across).
		readFiltersFromUrl();
		// If the SSR load returned an error (data.persons is empty AND
		// data.error is set), fall back to a client-side fetch so the
		// Retry button still works. Otherwise trust the SSR data.
		if (data.error || staleData()) {
			const initial = currentFilterParams();
			await Promise.all([
				loadPersons(initial, pageFromUrl()),
				loadCountries(currentCountryParams()),
				getCategories()
					.then((d) => {
						categories = Array.isArray(d) ? d : d.results ?? [];
					})
					.catch((e: unknown) => console.error(e)),
			]);
		}
		lastCountryParamKey = JSON.stringify(
			Object.entries(currentCountryParams()).sort(([a], [b]) => a.localeCompare(b)),
		);
	});

	// Stale-filter change handler. Setting `stale` directly is enough
	// to drive applyFilters via the existing change flow; we wrap it
	// in a named function so the inline onclick stays readable.
	function onStaleChange(value: string) {
		stale = value;
		void applyFilters();
	}
</script>

<svelte:head>
	<title>Cases — Testimonies.world</title>
	<meta name="description" content="Browse and search the full catalog of persons documented by volunteers. Filter by country, status, category." />
	<meta property="og:description" content="Browse and search the full catalog of persons documented by volunteers. Filter by country, status, category." />
	<meta property="og:type" content="website" />
</svelte:head>

<div class="page-surface">
	<header class="catalog-header">
		<h1>Cases</h1>
		<p class="muted">
			{#if !initialLoadComplete && loading}
				<Skeleton variant="text" width="8rem" />
			{:else}
				{totalCount} case{totalCount !== 1 ? 's' : ''}
				{narrowed ? `match${totalCount === 1 ? 'es' : ''} your search` : 'recorded'}
			{/if}
		</p>
		{#if search.length > 0 && search.length < MIN_SEARCH_LENGTH}
			<!--
				Mid-type guard hint. Tells the user the search isn't
				firing yet, which matches what they're seeing (the list
				stays on the previous results). role="status" + polite
				live region so screen readers announce the transition.
			-->
			<p class="muted" role="status" aria-live="polite">
				Keep typing — search needs at least {MIN_SEARCH_LENGTH} characters.
			</p>
		{/if}
	</header>

	{#if bannerMsg}
		<Banner
			kind={bannerKind}
			message={bannerMsg}
			onDismiss={() => (bannerMsg = '')}
		/>
	{/if}

	{#if error}
		<ErrorCard
			title="Couldn't load the case list"
			message={error}
			kind="network"
			retry={applyFilters}
		/>
	{/if}

	<FilterToolbar
		bind:search
		bind:filterCountry
		bind:filterStatus
		bind:filterCategory
		bind:sort
		bind:viewMode
		{countries}
		{categories}
		{sorts}
		{hasActiveFilters}
		onApply={applyFilters}
		onClear={clearFilters}
		onSearchInput={debouncedSearch}
	/>

	<!-- Activity is specific to the case list: contacts and casework have no
	     activity date to filter on. -->
	<div class="stale-filter" role="group" aria-label="Inactivity quick filter">
		<strong>Activity</strong>
		<div class="text-tabs">
			{#each staleOptions as opt (opt.value)}
				<button
					type="button"
					aria-pressed={stale === opt.value}
					onclick={() => onStaleChange(opt.value)}
				>
					{opt.label}
				</button>
			{/each}
		</div>
	</div>

	{#if !initialLoadComplete && loading}
		{#if viewMode === 'list'}
			<div class="data-table-wrap" aria-busy="true" role="status" aria-label="Loading cases">
				<div class="cases-table-skeleton">
					{#each Array.from({ length: PAGE_SIZE }, (_, i) => i) as i (i)}
						<Skeleton variant="table-row" cols={7} />
					{/each}
				</div>
			</div>
		{:else}
			<div class="cases-grid" aria-busy="true" role="status" aria-label="Loading cases">
				{#each Array.from({ length: SKELETON_CARD_COUNT }, (_, i) => i) as i (i)}
					<Skeleton variant="card" />
				{/each}
			</div>
		{/if}
	{:else if persons.length === 0}
		<!--
			Empty state — covers both "no cases exist yet" and
			"search returned nothing". The Clear-filters CTA only shows
			when the user has applied filters; otherwise it would be a
			dead button. role="status" + aria-live="polite" so screen
			readers announce the transition once the search settles.
		-->
		<div class="empty-state" role="status" aria-live="polite" in:fade>
			<p>{narrowed ? 'No case matches your search and filters.' : 'No cases are published yet.'}</p>
			{#if hasActiveFilters}
				<button type="button" class="btn" onclick={clearFilters}>
					Clear filters
				</button>
			{/if}
		</div>
	{:else if viewMode === 'list'}
		<div class="data-table-wrap" in:fade>
			<table class="data-table cases-table">
				<thead>
					<tr>
						<th>Name</th>
						<th>Country</th>
						<th>Location</th>
						<th>Status</th>
						<th>Last known</th>
						<th>Reports</th>
						<th><span class="sr-only">Open the case</span></th>
					</tr>
				</thead>
				<tbody>
					{#each persons as person (person.id)}
						<tr>
							<td data-label="Name"><strong><a href="{base}/persons/{person.id}" dir="auto">{person.name}</a></strong></td>
							<td data-label="Country"><bdi>{person.country || '—'}</bdi></td>
							<td data-label="Location"><bdi>{person.rough_location || '—'}</bdi></td>
							<td data-label="Status" class="cell-key">
								{#if person.current_status}
									<StatusBadge status={person.current_status} />
								{/if}
							</td>
							<td data-label="Last known" class="cell-labelled"><DateText value={person.last_known_date} precision="month" empty="—" /></td>
							<td data-label="Reports" class="cell-labelled">{person.report_count ?? 0}</td>
							<td data-label="" class="cell-actions"><a href="{base}/persons/{person.id}">View »</a></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="cases-grid" in:fade>
			{#each persons as person, i (person.id)}
				<PersonCard {person} index={i} />
			{/each}
		</div>
	{/if}

	{#if totalCount > 0 && totalPages > 1}
		<nav class="pagination" aria-label="Pagination">
			<button
				type="button"
				class="btn btn-secondary"
				disabled={!canPrev || loading}
				onclick={() => goToPage(currentPage - 1)}
			>
				‹ Prev
			</button>
			<div class="page-indicator">
				Page <strong>{currentPage}</strong> of {totalPages}
				<span class="muted">— showing {pageStart}–{pageEnd} of {totalCount}</span>
			</div>
			<button
				type="button"
				class="btn btn-secondary"
				disabled={!canNext || loading}
				onclick={() => goToPage(currentPage + 1)}
			>
				Next ›
			</button>
		</nav>
	{/if}
</div>

<style>
	.page-surface {
		display: flex;
		flex-direction: column;
		gap: 1.75rem;
	}
	.catalog-header h1 {
		margin: 0;
	}
	.stale-filter {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0 1.5rem;
	}
	.stale-filter .text-tabs {
		margin: 0;
		border: 0;
	}
	.catalog-header p {
		margin: 0.4rem 0 0;
	}

	.cases-table-skeleton {
		display: flex;
		flex-direction: column;
	}

	.empty-state p {
		margin: 0;
	}
</style>
