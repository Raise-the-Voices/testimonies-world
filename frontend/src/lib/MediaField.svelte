<!--
  MediaField — link-only media row component used on /submit.

  Per the 2026-10-02 product decision, the volunteer-facing surface
  accepts external URLs only. No file/binary uploads, no storage,
  no nginx serving — the media row stores `url` and the browser
  fetches the destination directly. The repeated row UI on /submit is
  the second place where the choice lives; this file mirrors the
  simplification in MediaUploadModal.svelte.

  The `allowFileUpload` prop has been removed: file uploads are no
  longer a volunteer option, so there is no second surface to gate.
-->
<script lang="ts">
	import type { Visibility } from '$lib/types';

	export interface MediaEntry {
		/** Monotonic local id for keyed `{#each}`. Not the backend id. */
		uid: number;
		media_type: 'link';
		visibility: Visibility;
		description: string;
		url: string;
	}

	interface Props {
		entries: MediaEntry[];
		disabled?: boolean;
		canMarkSensitive?: boolean;
	}
	let {
		entries = $bindable(),
		disabled = false,
		canMarkSensitive = true,
	}: Props = $props();

	const visibilityLabels: Record<Visibility, string> = {
		public: 'Public — anyone can view',
		restricted: 'Restricted — authenticated users only',
		sensitive: 'Sensitive — advocates/admin only',
	};
	const visibilities = $derived<Visibility[]>(
		canMarkSensitive
			? ['public', 'restricted', 'sensitive']
			: ['public', 'restricted'],
	);

	const MAX_DESC = 500;

	let moduleLocalUid = 1;
	function makeEntry(): MediaEntry {
		return {
			uid: moduleLocalUid++,
			media_type: 'link',
			visibility: 'public',
			description: '',
			url: '',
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
			<h4 class="repeatable-entry-title">Media #{i + 1}</h4>
			<button
				type="button"
				class="repeatable-entry-remove"
				aria-label="Remove media {i + 1}"
				onclick={() => remove(i)}
				disabled={disabled}
			>✕ Remove</button>
		</div>

		<div class="grid-2">
			<div class="field">
				<label for="med-{entry.uid}-vis">Visibility</label>
				<select
					id="med-{entry.uid}-vis"
					class="input--search"
					bind:value={entry.visibility}
					disabled={disabled}
				>
					{#each visibilities as v (v)}
						<option value={v}>{visibilityLabels[v]}</option>
					{/each}
				</select>
			</div>

			<div class="field field-full">
				<label for="med-{entry.uid}-url">URL</label>
				<input
					id="med-{entry.uid}-url"
					type="url"
					class="input--search"
					bind:value={entry.url}
					placeholder="https://example.org/document.pdf"
					maxlength={1000}
					autocomplete="off"
					disabled={disabled}
					required
				/>
			</div>

			<div class="field field-full">
				<label for="med-{entry.uid}-desc">
					Description <span class="optional-mark">(optional)</span>
				</label>
				<input
					id="med-{entry.uid}-desc"
					type="text"
					class="input--search"
					bind:value={entry.description}
					placeholder="What is this link? Alt text for images."
					maxlength={MAX_DESC}
					autocomplete="off"
					disabled={disabled}
				/>
			</div>
		</div>
	</div>
{/each}

<button
	type="button"
	class="repeatable-add"
	onclick={add}
	disabled={disabled}
>+ Add another Media</button>
