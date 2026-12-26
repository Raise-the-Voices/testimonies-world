<!--
  PersonPicker — accessible typeahead combobox for picking one Person.

  Why this exists:
    The TestimonialForm previously had no UI for the testimonial's
    `person` FK (the API accepts `person: number | null` on write,
    but the form dropped it). The operator was expected to know
    a Person ID by heart. For a single-pick UX we replace that
    with this component.

  UX contract:
    - Type to search; debounced 200ms; results fetched from
      `${base}/api/persons/?search=<q>&page_size=10`.
    - Search fires at 3 characters (`MIN_SEARCH_LENGTH`, mirroring
      `PersonSearchFilter.MIN_LENGTH` in cases/search.py). Under that
      the server returns nothing, so we prompt instead of showing a
      false "No matches."
    - Up to 10 matches shown. Each row: name · country · current_status.
      `excludeIds` hides rows (e.g. the case you're linking from).
    - Keyboard nav: ArrowDown / ArrowUp / Enter / Escape.
    - Selected value rendered as a removable badge ("Asma Khan
      · Pakistan ×"). Click × to clear.
    - ARIA combobox pattern: input is the combobox, options live
      in role="listbox", each option has aria-selected.

  Security / RBAC:
    - Hits `GET /api/persons/`. RBAC is enforced server-side via
      `IsAuthenticatedOrReadOnly` plus per-field gates on the
      serializer (medical_notes / precise_location / encrypted
      columns are server-side stripped for unprivileged viewers).
      We never request `source_encrypted` or any ciphertext —
      the open API serializer doesn't expose them.
    - No person IDs are logged or echoed to the page outside the
      ARIA wiring.
    - The picker does NOT load the encrypted-source fields from
      `/api/testimonials/{id}/source/` even if the user has
      `CanViewEncryptedSource` — that's a separate code path and
      out of scope for a UI picker.

  Performance:
    - 200ms debounce on input.
    - Aborts in-flight requests when the query changes (race-free).
    - Page size capped at 10 so the DOM never balloons. The previous
      "129 static checkboxes" failure mode (which motivated this
      component) is impossible here regardless of catalog size.

  Out of scope (intentionally):
    - Linking a testimonial to MULTIPLE persons. The data model only
      supports `person` (singular FK). Multi-link would require a
      schema change, an export-contract bump, and a separate review.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { drop } from '$lib/motion';

	interface Person {
		id: number;
		name: string;
		country: string | null;
		current_status: string | null;
	}

	interface Props {
		/** Currently-selected Person id (the FK stored on the testimonial). */
		value: number | null;
		/** Fires when the user picks a person or clears the selection. */
		onChange: (id: number | null) => void;
		disabled?: boolean;
		label?: string;
		inputId?: string;
		/** Optional cap on results. Default 10 keeps the DOM small. */
		pageSize?: number;
		/**
		 * Person ids to hide from the results. Used where a person
		 * can't be linked to themselves (the family-link form on
		 * /persons/[id]/ hides the case you're already looking at).
		 * Defaults to empty — every other caller sees the full list.
		 */
		excludeIds?: number[];
	}

	let {
		value,
		onChange,
		disabled = false,
		label = 'Linked Person',
		inputId = 'person-picker',
		pageSize = 10,
		excludeIds = [],
	}: Props = $props();

	// --- Local state ---
	let query = $state('');
	let options = $state<Person[]>([]);
	let open = $state(false);
	let loading = $state(false);
	let highlight = $state(0);
	let selected = $state<Person | null>(null);
	let inputEl: HTMLInputElement | null = $state(null);
	let listEl: HTMLUListElement | null = $state(null);

	// Debounce + race-free fetch. We keep an AbortController per request;
	// a newer keystroke aborts the older one so the dropdown never shows
	// stale results that landed after the user typed past them.
	let debounceTimer: ReturnType<typeof setTimeout> | null = null;
	let inFlight: AbortController | null = null;

	// Mirrors `PersonSearchFilter.MIN_LENGTH` in cases/search.py.
	const MIN_SEARCH_LENGTH = 3;

	function debouncedSearch(q: string) {
		if (debounceTimer) clearTimeout(debounceTimer);
		debounceTimer = setTimeout(() => {
			void runSearch(q);
		}, 200);
	}

	async function runSearch(q: string) {
		const term = q.trim();
		// A newer keystroke always cancels the older request — including
		// when the newer query is too short to search. Otherwise a
		// 3-character response could land after the user deleted back to
		// 2 and repopulate the list under a query that never ran.
		if (inFlight) inFlight.abort();
		// `PersonSearchFilter.MIN_LENGTH` (cases/search.py) is 3 — below
		// that the server returns `queryset.none()`, which used to read
		// as a bare "No matches." We say why instead.
		if (term.length < MIN_SEARCH_LENGTH) {
			options = [];
			loading = false;
			return;
		}
		const ctrl = new AbortController();
		inFlight = ctrl;
		loading = true;
		try {
			// `base` prefixes the path for sub-path deploys
			// (PUBLIC_BASE_PATH=/testimonies in .env.production) —
			// mirrors API_BASE in $lib/api.ts.
			const url = `${base}/api/persons/?search=${encodeURIComponent(term)}&page_size=${pageSize}`;
			const res = await fetch(url, {
				credentials: 'include',
				signal: ctrl.signal,
			});
			if (!res.ok) {
				options = [];
				return;
			}
			const data = (await res.json()) as { results?: Array<Record<string, unknown>> };
			options = (data.results ?? [])
				.map((r) => ({
					id: Number(r.id),
					name: String(r.name ?? ''),
					country: (r.country as string | null | undefined) ?? null,
					current_status:
						(r.current_status as string | null | undefined) ?? null,
				}))
				.filter((p) => !excludeIds.includes(p.id));
		} catch (err) {
			// AbortError from our own cancel; silent. Anything else is
			// network — the dropdown just stays empty.
			if ((err as { name?: string })?.name !== 'AbortError') {
				options = [];
			}
		} finally {
			if (inFlight === ctrl) {
				loading = false;
				inFlight = null;
			}
		}
	}

	// Fetch the selected Person by id when the parent supplies a value
	// (edit-mode hydration) — gives us the badge text without the
	// parent having to pre-load the full Person row.
	$effect(() => {
		if (value === null) {
			selected = null;
			return;
		}
		if (selected && selected.id === value) return;
		void (async () => {
			try {
				const res = await fetch(`${base}/api/persons/${value}/`, {
					credentials: 'include',
				});
				if (!res.ok) return;
				const r = (await res.json()) as Record<string, unknown>;
				selected = {
					id: Number(r.id),
					name: String(r.name ?? ''),
					country: (r.country as string | null | undefined) ?? null,
					current_status:
						(r.current_status as string | null | undefined) ?? null,
				};
			} catch {
				/* ignore — badge stays empty if the fetch fails */
			}
		})();
	});

	// --- Input handlers ---

	function onInput(e: Event) {
		const v = (e.target as HTMLInputElement).value;
		query = v;
		open = true;
		highlight = 0;
		debouncedSearch(v);
	}

	function pick(p: Person) {
		onChange(p.id);
		selected = p;
		query = '';
		options = [];
		open = false;
		highlight = 0;
		if (inFlight) inFlight.abort();
		inputEl?.blur();
	}

	function clear() {
		onChange(null);
		selected = null;
		query = '';
		options = [];
		open = false;
		highlight = 0;
		if (inFlight) inFlight.abort();
		inputEl?.focus();
	}

	function onKeydown(e: KeyboardEvent) {
		// Open the menu on first interaction even if the user hasn't typed.
		if (!open && (e.key === 'ArrowDown' || e.key === 'Enter')) {
			open = true;
			if (e.key === 'ArrowDown') e.preventDefault();
			return;
		}
		if (e.key === 'ArrowDown') {
			e.preventDefault();
			highlight = Math.min(highlight + 1, options.length - 1);
			scrollHighlightIntoView();
		} else if (e.key === 'ArrowUp') {
			e.preventDefault();
			highlight = Math.max(highlight - 1, 0);
			scrollHighlightIntoView();
		} else if (e.key === 'Enter') {
			if (options[highlight]) {
				e.preventDefault();
				pick(options[highlight]);
			}
		} else if (e.key === 'Escape') {
			open = false;
		}
	}

	function scrollHighlightIntoView() {
		queueMicrotask(() => {
			const el = listEl?.querySelector<HTMLElement>(
				`[data-index="${highlight}"]`,
			);
			el?.scrollIntoView({ block: 'nearest' });
		});
	}

	function onFocus() {
		open = true;
	}

	function onBlur() {
		// Delay closing so a mousedown on an option has time to land
		// before the listbox unmounts (browsers fire blur before click).
		setTimeout(() => {
			open = false;
		}, 120);
	}
</script>

<div class="field picker" data-testid="person-picker">
	<label for={inputId}>
		{label}
		<span class="field-help">Type to search by name or country</span>
	</label>

	{#if selected && !open}
		<div class="chip" role="status">
			<strong>{selected.name}</strong>
			{#if selected.country || selected.current_status}
				<span class="chip-meta">
					{#if selected.country}{selected.country}{/if}
					{#if selected.country && selected.current_status} · {/if}
					{#if selected.current_status}{selected.current_status}{/if}
				</span>
			{/if}
			<button
				type="button"
				class="chip-remove"
				onclick={clear}
				disabled={disabled}
				aria-label="Clear selection"
			>
				×
			</button>
		</div>
	{:else}
		<input
			id={inputId}
			bind:this={inputEl}
			type="text"
			autocomplete="off"
			spellcheck="false"
			role="combobox"
			aria-expanded={open}
			aria-autocomplete="list"
			aria-controls={`${inputId}-listbox`}
			aria-activedescendant={
				open && options[highlight] ? `${inputId}-opt-${options[highlight].id}` : undefined
			}
			{disabled}
			value={query}
			placeholder="e.g. Khuzdar, Pakistan, or a name…"
			oninput={onInput}
			onkeydown={onKeydown}
			onfocus={onFocus}
			onblur={onBlur}
		/>

		{#if open}
			<ul
				id={`${inputId}-listbox`}
				role="listbox"
				class="picker-options"
				bind:this={listEl}
				transition:drop
			>
				{#if loading && options.length === 0}
					<li class="picker-note" aria-busy="true">Loading…</li>
				{/if}
				{#if !loading && query.trim().length >= MIN_SEARCH_LENGTH && options.length === 0}
					<li class="picker-note">No matches.</li>
				{/if}
				{#if query.trim().length > 0 && query.trim().length < MIN_SEARCH_LENGTH}
					<li class="picker-note">Keep typing — {MIN_SEARCH_LENGTH}+ characters.</li>
				{/if}
				{#each options as opt, i (opt.id)}
					<li
						id={`${inputId}-opt-${opt.id}`}
						role="option"
						data-index={i}
						aria-selected={i === highlight}
						class="picker-option"
						class:highlight={i === highlight}
						onmousedown={(e) => {
							e.preventDefault();
							pick(opt);
						}}
					>
						<strong>{opt.name}</strong>
						{#if opt.country || opt.current_status}
							<span class="chip-meta">
								{#if opt.country}{opt.country}{/if}
								{#if opt.country && opt.current_status} · {/if}
								{#if opt.current_status}{opt.current_status}{/if}
							</span>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
	{/if}
</div>
