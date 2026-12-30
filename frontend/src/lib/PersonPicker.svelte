<!-- Choose one case by searching for it. -->
<script lang="ts">
	import { tick } from 'svelte';
	import PersonSearch from '$lib/PersonSearch.svelte';
	import { needNames, personNames, rememberName } from '$lib/personNames.svelte';

	interface Props {
		value: number | null;
		onChange: (id: number | null) => void;
		disabled?: boolean;
		label?: string;
		inputId?: string;
		excludeIds?: number[];
		error?: string;
	}
	let {
		value,
		onChange,
		disabled = false,
		label = 'Linked case',
		inputId = 'person-picker',
		excludeIds = [],
		error,
	}: Props = $props();

	let chosen = $derived(value === null ? null : (personNames.get(value) ?? { id: value, name: `Case ${value}` }));
	$effect(() => {
		if (value !== null) needNames([value]);
	});

	async function clear() {
		onChange(null);
		await tick();
		document.getElementById(inputId)?.focus();
	}
</script>

<div class="field" class:has-error={!!error} data-testid="person-picker">
	{#if chosen}
		<span class="form-label">{label}</span>
		<div class="chip">
			<strong dir="auto">{chosen.name}</strong>
			{#if chosen.country}<span class="chip-meta">{chosen.country}</span>{/if}
			<button type="button" class="chip-remove" onclick={clear} {disabled} aria-label="Remove {chosen.name}">×</button>
		</div>
	{:else}
		<label for={inputId}>{label}</label>
		<PersonSearch
			{inputId}
			{excludeIds}
			{disabled}
			invalid={!!error}
			describedBy={error ? `${inputId}-error` : undefined}
			onPick={(person) => {
				rememberName(person);
				onChange(person.id);
			}}
		/>
	{/if}
	{#if error}<p class="field-error" id="{inputId}-error" role="alert">{error}</p>{/if}
</div>
