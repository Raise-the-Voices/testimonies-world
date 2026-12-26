<script lang="ts">
	/**
	 * FilterSelect — custom-chevron select matching the SearchInput
	 * height. Used in the floating toolbar for status / country / category
	 * / sort filters.
	 *
	 * Usage:
	 *   <FilterSelect
	 *     bind:value={filterStatus}
	 *     options={STATUS_VALUES.map(v => ({ value: v, label: statusLabels[v] }))}
	 *     placeholder="All statuses"
	 *     ariaLabel="Filter by status"
	 *   />
	 */
	import Icon from './Icon.svelte';

	type Option = { value: string; label: string };

	let {
		value = $bindable(''),
		options,
		placeholder,
		ariaLabel,
		label,
		onchange,
	}: {
		value?: string;
		options: Option[];
		placeholder?: string;
		ariaLabel: string;
		/** Visible label above the control. */
		label?: string;
		onchange?: (e: Event) => void;
	} = $props();
</script>

<label class="filter-select">
	{#if label}<span class="filter-label">{label}</span>{/if}
	<span class="filter-select-box">
	<select
		class="select--filter"
		bind:value
		{onchange}
		aria-label={ariaLabel}
	>
		{#if placeholder}
			<option value="">{placeholder}</option>
		{/if}
		{#each options as opt (opt.value)}
			<option value={opt.value}>{opt.label}</option>
		{/each}
	</select>
	<span class="filter-select-chevron" aria-hidden="true">
		<Icon name="chevron-down" size={16} />
	</span>
	</span>
</label>

<style>
	.filter-select {
		display: flex;
		flex-direction: column;
		gap: 0.35rem;
		min-width: 0;
		margin: 0;
		flex: 1 1 150px;
	}
	.filter-label {
		font-size: 0.94rem;
		font-weight: 700;
	}
	.filter-select-box {
		position: relative;
		display: flex;
		align-items: center;
	}
	.filter-select :global(.select--filter) {
		width: 100%;
		appearance: none;
		-webkit-appearance: none;
		padding-right: 2.25rem;
		cursor: pointer;
	}
	.filter-select-chevron {
		position: absolute;
		right: 0.75rem;
		top: 50%;
		transform: translateY(-50%);
		color: var(--color-text-muted);
		pointer-events: none;
		display: inline-flex;
	}
</style>
