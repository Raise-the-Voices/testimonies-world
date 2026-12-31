<!-- Choose any number of cases by searching for them. -->
<script lang="ts">
	import PersonSearch from '$lib/PersonSearch.svelte';
	import { needNames, personNames, rememberName } from '$lib/personNames.svelte';

	interface Props {
		value: number[];
		onChange: (ids: number[]) => void;
		disabled?: boolean;
		label?: string;
		inputId?: string;
		error?: string;
	}
	let {
		value,
		onChange,
		disabled = false,
		label = 'Linked cases',
		inputId = 'person-multi-picker',
		error,
	}: Props = $props();

	$effect(() => needNames(value));

	const nameOf = (id: number) => personNames.get(id)?.name ?? `Case ${id}`;
	const remove = (id: number) => onChange(value.filter((other) => other !== id));
</script>

<div class="field" class:has-error={!!error} data-testid="person-multi-picker">
	<label for={inputId}>{label}</label>
	{#if value.length > 0}
		<ul class="chips" aria-label="Chosen cases">
			{#each value as id (id)}
				<li class="chip">
					<span dir="auto">{nameOf(id)}</span>
					{#if personNames.get(id)?.country}<span class="chip-meta">{personNames.get(id)?.country}</span>{/if}
					<button type="button" class="chip-remove" onclick={() => remove(id)} {disabled} aria-label="Remove {nameOf(id)}">×</button>
				</li>
			{/each}
		</ul>
	{/if}
	<PersonSearch
		{inputId}
		selected={value}
		{disabled}
		invalid={!!error}
		describedBy={error ? `${inputId}-error` : undefined}
		onPick={(person) => {
			rememberName(person);
			if (value.includes(person.id)) remove(person.id);
			else onChange([...value, person.id]);
		}}
	/>
	{#if error}<p class="field-error" id="{inputId}-error" role="alert">{error}</p>{/if}
</div>

<style>
	.chips {
		margin: 0 0 0.6rem;
	}
</style>
