<!--
	A search box that lists cases while someone types, and reports the one they
	choose. <PersonPicker> and <PersonMultiPicker> show what was chosen.
-->
<script lang="ts">
	import { onDestroy } from 'svelte';
	import { getPersons } from '$lib/api';
	import { debounce } from '$lib/debounce';
	import { drop } from '$lib/motion';
	import type { PersonBrief } from '$lib/personNames.svelte';
	import { statusLabels } from '$lib/StatusBadge.svelte';

	interface Props {
		inputId: string;
		onPick: (person: PersonBrief) => void;
		/** Already chosen, shown with a check mark. */
		selected?: number[];
		/** Never offered, for example the case that is open. */
		excludeIds?: number[];
		disabled?: boolean;
		invalid?: boolean;
		describedBy?: string;
	}
	let {
		inputId,
		onPick,
		selected = [],
		excludeIds = [],
		disabled = false,
		invalid = false,
		describedBy,
	}: Props = $props();

	/** The server finds nothing for a shorter search. */
	const MIN_LENGTH = 2;

	let query = $state('');
	let found = $state<PersonBrief[]>([]);
	let more = $state(false);
	let open = $state(false);
	let highlight = $state(0);
	let searching = $state(false);
	let failed = $state(false);

	let term = $derived(query.trim());
	let options = $derived(found.filter((p) => !excludeIds.includes(p.id)));

	let request: AbortController | null = null;
	async function search() {
		request?.abort();
		request = null;
		if (term.length < MIN_LENGTH) return;
		const mine = (request = new AbortController());
		try {
			const page = await getPersons({ search: term }, { signal: mine.signal });
			if (mine !== request) return;
			found = page.results;
			more = !!page.next;
			failed = false;
		} catch {
			if (mine !== request) return;
			failed = true;
		}
		searching = false;
		highlight = 0;
	}
	const searchSoon = debounce(search, 200);
	onDestroy(() => {
		searchSoon.cancel();
		request?.abort();
	});

	function onInput() {
		open = true;
		found = [];
		more = false;
		failed = false;
		searching = term.length >= MIN_LENGTH;
		searchSoon();
	}

	function pick(person: PersonBrief) {
		searchSoon.cancel();
		request?.abort();
		request = null;
		query = '';
		found = [];
		open = false;
		onPick(person);
	}

	function onKeydown(e: KeyboardEvent) {
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
			e.preventDefault();
			open = true;
			const step = e.key === 'ArrowDown' ? 1 : -1;
			highlight = Math.max(0, Math.min(options.length - 1, highlight + step));
			document.getElementById(optionId(options[highlight]))?.scrollIntoView?.({ block: 'nearest' });
		} else if (e.key === 'Enter' && open) {
			// Never submit the form around it with a half-typed name.
			e.preventDefault();
			if (options[highlight]) pick(options[highlight]);
		} else if (e.key === 'Escape' && open) {
			// Close the list only, not a dialog around it.
			e.stopPropagation();
			e.preventDefault();
			open = false;
		}
	}

	const optionId = (person?: PersonBrief) => `${inputId}-option-${person?.id}`;
</script>

<div class="picker">
	<input
		id={inputId}
		type="text"
		role="combobox"
		autocomplete="off"
		spellcheck="false"
		dir="auto"
		placeholder="Search by name or country"
		aria-expanded={open}
		aria-autocomplete="list"
		aria-controls="{inputId}-list"
		aria-activedescendant={open && options[highlight] ? optionId(options[highlight]) : undefined}
		aria-invalid={invalid ? 'true' : undefined}
		aria-describedby={describedBy}
		{disabled}
		bind:value={query}
		oninput={onInput}
		onkeydown={onKeydown}
		onfocus={() => (open = true)}
		onblur={() => (open = false)}
	/>
	{#if open && term}
		<ul id="{inputId}-list" class="picker-options" role="listbox" aria-label="Cases found" transition:drop>
			{#if term.length < MIN_LENGTH}
				<li class="picker-note">Keep typing.</li>
			{:else if failed}
				<li class="picker-note">The search did not work. Type again to retry.</li>
			{:else if searching}
				<li class="picker-note" aria-busy="true">Searching…</li>
			{:else if options.length === 0}
				<li class="picker-note">No case found.</li>
			{/if}
			{#each options as person, i (person.id)}
				<!-- Keys are handled by the input, which keeps the focus. -->
				<!-- svelte-ignore a11y_click_events_have_key_events -->
				<li
					id={optionId(person)}
					class="picker-option"
					class:highlight={i === highlight}
					class:is-selected={selected.includes(person.id)}
					role="option"
					aria-selected={selected.includes(person.id)}
					onmousedown={(e) => e.preventDefault()}
					onclick={() => pick(person)}
				>
					<bdi>{person.name}</bdi>
					<span class="chip-meta">
						{[person.country, statusLabels[person.current_status ?? '']].filter(Boolean).join(' · ')}
					</span>
					{#if selected.includes(person.id)}<span aria-hidden="true">✓</span>{/if}
				</li>
			{/each}
			{#if more}
				<li class="picker-note">There are more. Type more of the name to narrow the list.</li>
			{/if}
		</ul>
	{/if}
</div>
