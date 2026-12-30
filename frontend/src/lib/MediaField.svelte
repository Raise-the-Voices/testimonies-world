<!--
	Links to evidence kept somewhere else: articles, documents, videos. No file
	is uploaded here.
-->
<script lang="ts">
	import FormField from '$lib/FormField.svelte';
	import { visibilitiesFor, visibilityLabels } from '$lib/labels';
	import { newLink, type LinkEntry } from '$lib/reportForm';

	interface Props {
		entries: LinkEntry[];
		/** Only advocates and admins may add sensitive media. */
		canMarkSensitive: boolean;
		/** Keyed `links.0.url`. */
		errors?: Record<string, string>;
	}
	let { entries = $bindable(), canMarkSensitive, errors = {} }: Props = $props();
</script>

{#each entries as entry, i (entry.uid)}
	{@const id = `link-${entry.uid}`}
	<div class="repeatable-entry">
		<div class="repeatable-entry-header">
			<h3 class="repeatable-entry-title">Link {i + 1}</h3>
			<button
				type="button"
				class="repeatable-entry-remove"
				aria-label="Remove link {i + 1}"
				onclick={() => (entries = entries.filter((other) => other !== entry))}>Remove</button
			>
		</div>

		<div class="grid-2">
			<FormField id="{id}-url" label="Web address" required full error={errors[`links.${i}.url`]}>
				{#snippet children(a)}
					<input {...a} type="url" bind:value={entry.url} placeholder="https://" maxlength="1000" autocomplete="off" />
				{/snippet}
			</FormField>
			<FormField id="{id}-desc" label="Description" full help="What the link shows.">
				{#snippet children(a)}
					<input {...a} bind:value={entry.description} maxlength="500" dir="auto" autocomplete="off" />
				{/snippet}
			</FormField>
			<FormField id="{id}-vis" label="Who can see it">
				{#snippet children(a)}
					<select {...a} bind:value={entry.visibility}>
						{#each visibilitiesFor(canMarkSensitive) as value (value)}
							<option {value}>{visibilityLabels[value]}</option>
						{/each}
					</select>
				{/snippet}
			</FormField>
		</div>
	</div>
{/each}

<button type="button" class="repeatable-add" onclick={() => (entries = [...entries, newLink()])}
	>{entries.length ? '+ Add another link' : '+ Add a link'}</button
>
