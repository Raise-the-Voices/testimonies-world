<!--
	Add a link to a case, or change the description and visibility of one of its
	media items. The address of an uploaded file cannot be changed.
-->
<script lang="ts">
	import { untrack } from 'svelte';
	import { updateMediaJson, uploadMediaJson, type MediaPayloadJson } from '$lib/api';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import FormField from '$lib/FormField.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import { visibilitiesFor, visibilityLabels } from '$lib/labels';
	import Modal from '$lib/Modal.svelte';
	import type { Media, Visibility } from '$lib/types';
	import { trackUnsaved } from '$lib/unsavedChanges';

	interface Props {
		open: boolean;
		/** The item to edit; without it a link is added. */
		media?: Media | null;
		/** The case a new link belongs to. */
		personId?: number;
		canMarkSensitive: boolean;
		onSaved: (m: Media) => void;
		onClose: () => void;
	}
	let { open, media = null, personId, canMarkSensitive, onSaved, onClose }: Props = $props();

	const MAX = 500;
	const start = () => ({
		url: media?.url ?? '',
		description: media?.description ?? '',
		visibility: (media?.visibility ?? 'restricted') as Visibility,
	});
	let form = $state(untrack(start));
	let initial = $state(untrack(() => JSON.stringify(start())));
	let isLink = $derived(!media || media.media_type === 'link' || !media.file);

	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);
	let errors = $derived(failure?.fieldErrors ?? {});
	let formEl: HTMLFormElement | null = $state(null);

	$effect(() => {
		if (!open) return;
		void media;
		untrack(() => {
			form = start();
			initial = JSON.stringify(start());
			failure = null;
		});
	});

	const dirty = () => JSON.stringify(form) !== initial;
	trackUnsaved(() => open && dirty());

	async function save() {
		if (saving) return;
		const problems: Record<string, string> = {};
		const url = form.url.trim();
		if (isLink && !/^https?:\/\/\S+$/i.test(url)) problems.url = 'Enter an address that starts with http:// or https://';
		if (form.description.length > MAX) problems.description = `Shorten this to ${MAX} characters.`;
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		saving = true;
		failure = null;
		try {
			const body: Partial<MediaPayloadJson> & Pick<MediaPayloadJson, 'visibility'> = { visibility: form.visibility, description: form.description.trim() };
			if (isLink) body.url = url;
			const saved = media
				? await updateMediaJson(media.id, body)
				: await uploadMediaJson({ ...body, media_type: 'link', person: personId });
			onSaved(saved);
			onClose();
		} catch (e) {
			failure = await describeFailure(e);
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = false;
		}
	}
</script>

<Modal
	{open}
	title={media ? 'Edit media' : 'Add a link'}
	dismissable={!saving}
	canClose={() => !dirty() || confirm('Close and lose your changes?')}
	{onClose}
>
	<form
		class="modal-body"
		bind:this={formEl}
		onsubmit={(e) => {
			e.preventDefault();
			save();
		}}
		novalidate
	>
		{#if isLink}
			<FormField id="media-url" label="Address" required error={errors.url} help="An article, document, video or picture on another site.">
				{#snippet children(a)}<input {...a} type="url" bind:value={form.url} autocomplete="off" placeholder="https://" />{/snippet}
			</FormField>
		{/if}
		<FormField id="media-description" label="Description" error={errors.description} count={{ used: form.description.length, max: MAX }}>
			{#snippet children(a)}<input {...a} bind:value={form.description} autocomplete="off" dir="auto" />{/snippet}
		</FormField>
		<FormField id="media-visibility" label="Who can see it" error={errors.visibility}>
			{#snippet children(a)}
				<select {...a} bind:value={form.visibility}>
					{#each visibilitiesFor(canMarkSensitive) as value (value)}<option {value}>{visibilityLabels[value]}</option>{/each}
				</select>
			{/snippet}
		</FormField>

		<FormErrorBanner {failure} shownFields={['url', 'description', 'visibility']} />
		<div class="modal-actions">
			<button type="button" class="btn btn-secondary" onclick={onClose} disabled={saving}>Cancel</button>
			<button type="submit" class="btn" disabled={saving}>{saving ? 'Saving…' : media ? 'Save changes' : 'Add link'}</button>
		</div>
	</form>
</Modal>
