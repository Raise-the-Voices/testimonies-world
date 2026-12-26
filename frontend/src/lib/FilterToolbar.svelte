<script lang="ts">
	/**
	 * FilterToolbar — the filters on /persons: the
	 * search box, three filter selects, the sort select, the view toggle,
	 * and a Clear-filters button. Hosts no state of its own — every prop
	 * is bindable so the parent page can keep its existing reactive
	 * filter logic intact.
	 *
	 * Usage:
	 *   <FilterToolbar
	 *     bind:search bind:filterCountry bind:filterStatus bind:filterCategory
	 *     bind:sort bind:viewMode
	 *     {countries} {categories} {hasActiveFilters}
	 *     onApply={applyFilters} onClear={clearFilters}
	 *     onSearchInput={debouncedSearch}
	 *   />
	 */
	import type { Snippet } from 'svelte';
	import { STATUS_VALUES, statusLabels } from './StatusBadge.svelte';
	import SearchInput from './SearchInput.svelte';
	import FilterSelect from './FilterSelect.svelte';
	import ViewToggle from './ViewToggle.svelte';

	type Mode = 'cards' | 'list';

	let {
		search = $bindable(''),
		filterCountry = $bindable(''),
		filterStatus = $bindable(''),
		filterCategory = $bindable(''),
		sort = $bindable('-created_at'),
		viewMode = $bindable<Mode>('cards'),
		countries,
		categories,
		sorts,
		hasActiveFilters,
		onApply,
		onClear,
		onSearchInput,
		summary,
		children,
	}: {
		search?: string;
		filterCountry?: string;
		filterStatus?: string;
		filterCategory?: string;
		sort?: string;
		viewMode?: Mode;
		countries: { country: string; count: number }[];
		categories: { id: number; name: string }[];
		sorts: { value: string; label: string }[];
		hasActiveFilters: boolean;
		onApply: () => void;
		onClear: () => void;
		onSearchInput?: (e: Event) => void;
		/** Result count, shown at the start of the second row. */
		summary?: Snippet;
		/** Extra filters appended to the first row. */
		children?: Snippet;
	} = $props();

	// Build option lists — countries dropdown shows "{country} ({count})"
	// so users see how many matches each filter would produce.
	let statusOptions = $derived(
		STATUS_VALUES.map((v) => ({ value: v, label: statusLabels[v] ?? v }))
	);
	let countryOptions = $derived(
		countries.map((c) => ({ value: c.country, label: `${c.country} (${c.count})` }))
	);
	let categoryOptions = $derived(categories.map((c) => ({ value: String(c.id), label: c.name })));
</script>

<section class="toolbar-card" aria-label="Filter and search cases">
	<form
		class="toolbar-row toolbar-row-primary"
		onsubmit={(e) => {
			e.preventDefault();
			onApply();
		}}
	>
		<SearchInput
			bind:value={search}
			oninput={onSearchInput}
			label="Name"
			placeholder="Search by name"
			ariaLabel="Search cases by name"
		/>
		<FilterSelect
			bind:value={filterStatus}
			options={statusOptions}
			label="Status"
			placeholder="All statuses"
			ariaLabel="Filter by status"
			onchange={onApply}
		/>
		<FilterSelect
			bind:value={filterCountry}
			options={countryOptions}
			label="Country"
			placeholder="All countries"
			ariaLabel="Filter by country"
			onchange={onApply}
		/>
		<FilterSelect
			bind:value={filterCategory}
			options={categoryOptions}
			label="Category"
			placeholder="All categories"
			ariaLabel="Filter by category"
			onchange={onApply}
		/>
		{@render children?.()}
		<button class="btn" type="submit">Search</button>
	</form>

	<div class="toolbar-row toolbar-row-secondary">
		<div class="toolbar-row-secondary-left">
			{@render summary?.()}
			<label class="toolbar-sort">
				<span class="toolbar-sort-label">Sort by</span>
				<FilterSelect
					bind:value={sort}
					options={sorts}
					ariaLabel="Sort cases"
					onchange={onApply}
				/>
			</label>
			{#if hasActiveFilters}
				<button type="button" class="link-btn" onclick={onClear}>
					Clear filters
				</button>
			{/if}
		</div>
		<ViewToggle bind:value={viewMode} />
	</div>
</section>

<style>
	.toolbar-card {
		display: flex;
		flex-direction: column;
		gap: 1.5rem;
	}
	.toolbar-row {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: 1rem;
	}
	.toolbar-row-secondary {
		justify-content: space-between;
		align-items: center;
		padding-top: 1.25rem;
		border-top: 1px solid var(--color-border-light);
	}
	.toolbar-row-secondary-left {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.6rem 1.75rem;
	}
	.toolbar-sort {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		margin: 0;
		font-weight: 400;
	}
	.toolbar-sort-label {
		font-size: 1rem;
		white-space: nowrap;
	}

	/* Phones: name on its own row, then the filters two by two. */
	@media (max-width: 640px) {
		.toolbar-row-primary {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
		.toolbar-row-primary > :global(.search-input),
		.toolbar-row-primary > .btn {
			grid-column: 1 / -1;
		}
	}
</style>
