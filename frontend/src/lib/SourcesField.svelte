<!--
  SourcesField — repeating-row list of `Source` entries for a Report.

  Extracted from ReportForm.svelte's inline sections (originally lines
  130-198, 233-244, 737-847) so the same UX powers both the
  `/reports` modal and the `/submit` form. The component emits only
  the repeating rows + the "Add another source" button; the parent wraps it
  in its own section chrome (fieldset on ReportForm, div+h2 on /submit).

  Data model: each SourceEntry mirrors the backend `Source` writable
  fields (`source_type`, `source_attribution`, `date_start`, `narrative`,
  `is_private`). The parent filters out empty rows before submit; see
  ReportForm.handleSubmit for the filter rule.

  Props:
    entries  — bound array of SourceEntry. The parent reads it on
               submit; the component owns add/remove mutations.
    disabled — disables inputs and the Add button (used during save).
-->
<script lang="ts">
	import type { Report } from '$lib/types';

	export interface SourceEntry {
		/** Monotonic local id for keyed `{#each}`. Not the backend id. */
		uid: number;
		source_type: Report['source_type'];
		source_attribution: string;
		date_start: string;
		narrative: string;
		is_private: boolean;
	}

	interface Props {
		entries: SourceEntry[];
		disabled?: boolean;
	}
	let { entries = $bindable(), disabled = false }: Props = $props();

	// Mirrors backend `Report.SourceType.choices` + the per-type help
	// strings used by the existing report-create form. Kept here (not
	// in api.ts) so the source-of-truth for display stays next to the
	// form that renders it.
	const sourceTypeLabels: Record<Report['source_type'], string> = {
		firsthand: 'Firsthand',
		secondhand: 'Secondhand',
		news: 'News report',
		document: 'Document',
	};
	const sourceTypeHelp: Record<Report['source_type'], string> = {
		firsthand: 'From someone who directly witnessed or experienced the event.',
		secondhand: 'From someone close to the event (family, neighbor, colleague).',
		news: 'From a media report — link the source in the attribution field.',
		document: 'From an official document, court filing, or organizational report.',
	};

	// Field ceilings — kept in sync with backend model fields.
	const MAX_NARRATIVE = 5000;
	const MAX_SHORT = 500;

	// Module-local counter so successive `+ Add another` clicks produce
	// distinct uids even if entries are added/removed across mounts.
	let nextLocalUid = 1;
	function makeEntry(): SourceEntry {
		return {
			uid: nextLocalUid++,
			source_type: 'firsthand',
			source_attribution: '',
			date_start: '',
			narrative: '',
			is_private: false,
		};
	}
	function add() {
		entries = [...entries, makeEntry()];
	}
	function remove(idx: number) {
		entries = entries.filter((_, i) => i !== idx);
	}
</script>

{#each entries as entry, i (entry.uid)}
	<div class="repeatable-entry" data-index={i}>
		<div class="repeatable-entry-header">
			<h4 class="repeatable-entry-title">Source {i + 1}</h4>
			<button
				type="button"
				class="repeatable-entry-remove"
				aria-label="Remove source {i + 1}"
				onclick={() => remove(i)}
				disabled={disabled}
			>Remove</button>
		</div>

		<div class="grid-2">
			<div class="field">
				<label for="src-{entry.uid}-type">Source type</label>
				<select
					id="src-{entry.uid}-type"
					class="input--search"
					bind:value={entry.source_type}
					disabled={disabled}
				>
					{#each Object.entries(sourceTypeLabels) as [value, label] (value)}
						<option {value}>{label}</option>
					{/each}
				</select>
				<p class="field-hint">{sourceTypeHelp[entry.source_type]}</p>
			</div>

			<div class="field">
				<label for="src-{entry.uid}-attr">
					Source attribution
					<span class="optional-mark">public</span>
				</label>
				<input
					id="src-{entry.uid}-attr"
					type="text"
					class="input--search"
					bind:value={entry.source_attribution}
					placeholder='e.g. "family member", "BBC article"'
					maxlength={MAX_SHORT}
					autocomplete="off"
					disabled={disabled}
				/>
			</div>

			<div class="field">
				<label for="src-{entry.uid}-date">Date start</label>
				<input
					id="src-{entry.uid}-date"
					type="date"
					class="input--search"
					bind:value={entry.date_start}
					disabled={disabled}
				/>
			</div>

			<div class="field">
				<label class="check-row">
					<input
						type="checkbox"
						bind:checked={entry.is_private}
						disabled={disabled}
					/>
					<span>Mark this source as private</span>
				</label>
				<p class="field-hint">
					Private sources are hidden from public reads,
					even on a public report.
				</p>
			</div>
		</div>

		<div class="field field-full">
			<label for="src-{entry.uid}-narrative">Narrative</label>
			<textarea
				id="src-{entry.uid}-narrative"
				class="input--search"
				bind:value={entry.narrative}
				maxlength={MAX_NARRATIVE}
				placeholder="What does this source say happened? Dates, places, context."
				disabled={disabled}
			></textarea>
			<div class="field-counter" aria-live="polite">
				{entry.narrative.length} / {MAX_NARRATIVE}
			</div>
		</div>
	</div>
{/each}

<button
	type="button"
	class="repeatable-add"
	onclick={add}
	disabled={disabled}
>Add another source</button>
