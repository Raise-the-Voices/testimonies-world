<!--
	Further sources behind a report, one entry each. The form around it sends
	them together with the report.
-->
<script lang="ts">
	import FormField from '$lib/FormField.svelte';
	import { sourceTypeHelp, sourceTypeLabels } from '$lib/labels';
	import { newSource, type SourceEntry } from '$lib/reportForm';

	interface Props {
		entries: SourceEntry[];
		/** Keyed `sources.0.source_type`. */
		errors?: Record<string, string>;
	}
	let { entries = $bindable(), errors = {} }: Props = $props();
</script>

{#each entries as entry, i (entry.uid)}
	{@const id = `source-${entry.uid}`}
	<div class="repeatable-entry">
		<div class="repeatable-entry-header">
			<h3 class="repeatable-entry-title">Source {i + 1}</h3>
			<button
				type="button"
				class="repeatable-entry-remove"
				aria-label="Remove source {i + 1}"
				onclick={() => (entries = entries.filter((other) => other !== entry))}>Remove</button
			>
		</div>

		<div class="grid-2">
			<FormField
				id="{id}-type"
				label="Source type"
				required
				error={errors[`sources.${i}.source_type`]}
				help={entry.source_type && sourceTypeHelp[entry.source_type]}
			>
				{#snippet children(a)}
					<select {...a} bind:value={entry.source_type}>
						<option value="" disabled>Choose one</option>
						{#each Object.entries(sourceTypeLabels) as [value, label] (value)}
							<option {value}>{label}</option>
						{/each}
					</select>
				{/snippet}
			</FormField>

			<FormField
				id="{id}-attr"
				label="Source attribution"
				visibility={entry.is_private ? 'private' : 'public'}
				error={errors[`sources.${i}.source_attribution`]}
				help="For example “family member” or a newspaper’s name."
			>
				{#snippet children(a)}
					<input {...a} bind:value={entry.source_attribution} dir="auto" autocomplete="off" />
				{/snippet}
			</FormField>

			<FormField id="{id}-date" label="Date" error={errors[`sources.${i}.date_start`]}>
				{#snippet children(a)}
					<input {...a} type="date" bind:value={entry.date_start} />
				{/snippet}
			</FormField>

			<FormField
				id="{id}-narrative"
				label="What this source says"
				visibility={entry.is_private ? 'private' : 'public'}
				full
				error={errors[`sources.${i}.narrative`]}
			>
				{#snippet children(a)}
					<textarea {...a} rows="3" bind:value={entry.narrative} dir="auto"></textarea>
				{/snippet}
			</FormField>

			<div class="field field-full">
				<label class="check-row">
					<input type="checkbox" bind:checked={entry.is_private} />
					<span>Keep this source private</span>
				</label>
			</div>
		</div>
	</div>
{/each}

<button type="button" class="repeatable-add" onclick={() => (entries = [...entries, newSource()])}
	>{entries.length ? '+ Add another source' : '+ Add a source'}</button
>
