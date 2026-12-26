<!--
  MediaUploadModal — link-only media entry form.

  Per the 2026-10-02 product decision, the volunteer-facing surface
  accepts external URLs only. No file/binary uploads, no storage,
  no nginx serving — the media row stores `url` and the browser
  fetches the destination directly. This sidesteps the upload-
  pipeline complexity that was making fills flicker behind a 403/404
  nginx path on the dev VM.

  Backend still accepts the `file` column for any future admin /
  import path, but the volunteer form never sets it.
-->
<script lang="ts">
	import { drop, fade } from '$lib/motion';
	import { uploadMediaJson, updateMediaJson, ApiError } from '$lib/api';
	import type { Media, Visibility } from '$lib/types';

	interface Props {
		open: boolean;
		/** Optional existing media to edit; omit for create. */
		media?: Media | null;
		/** Required for create; ignored on edit (the row already has a person). */
		personId?: number;
		/** Hide the person field entirely (e.g. when uploading from a person page). */
		hidePerson?: boolean;
		/** Disable the 'sensitive' visibility option for non-advocate users. */
		canMarkSensitive: boolean;
		onSaved: (m: Media) => void;
		onClose: () => void;
	}

	let {
		open,
		media = null,
		personId,
		hidePerson = false,
		canMarkSensitive,
		onSaved,
		onClose,
	}: Props = $props();

	const isEdit = $derived(!!media);

	const visibilityLabels: Record<Visibility, string> = {
		public: 'Public — anyone can see',
		restricted: 'Restricted — volunteers and above',
		sensitive: 'Sensitive — advocates and admins only',
	};
	const visibilities = $derived<Visibility[]>(
		canMarkSensitive
			? ['public', 'restricted', 'sensitive']
			: ['public', 'restricted'],
	);

	// Link-only — the modal never lets the volunteer pick a type.
	const mediaType = 'link';
	let visibility = $state<Visibility>('public');
	let urlValue = $state('');
	let description = $state('');
	let saving = $state(false);
	let formError = $state('');
	let errors = $state<Record<string, string>>({});

	const MAX_DESC = 500;

	$effect(() => {
		if (!open) return;
		if (media) {
			visibility = media.visibility ?? 'public';
			description = media.description ?? '';
			urlValue = media.url ?? '';
		} else {
			visibility = 'public';
			description = '';
			urlValue = '';
		}
		formError = '';
		errors = {};
	});

	$effect(() => {
		if (!open) return;
		const handler = (e: KeyboardEvent) => {
			if (e.key === 'Escape' && open) {
				e.preventDefault();
				close();
			}
		};
		document.addEventListener('keydown', handler);
		return () => document.removeEventListener('keydown', handler);
	});

	function close() {
		if (saving) return;
		onClose();
	}

	function validate(): boolean {
		const e: Record<string, string> = {};
		const trimmed = urlValue.trim();
		if (!trimmed) {
			e.url = 'A URL is required.';
		} else if (!/^https?:\/\//i.test(trimmed)) {
			e.url = 'URL must start with http:// or https://';
		}
		if (description.length > MAX_DESC) {
			e.description = `Description too long (max ${MAX_DESC} characters).`;
		}
		errors = e;
		return Object.keys(e).length === 0;
	}

	async function save() {
		if (!validate()) return;
		formError = '';
		saving = true;

		try {
			const payload: Parameters<typeof uploadMediaJson>[0] = {
				media_type: mediaType,
				visibility,
				description: description.trim(),
				url: urlValue.trim(),
			};
			// Attach person when personId is set on a non-edit. `hidePerson`
			// only controls whether the picker UI is rendered — it must
			// not skip the binding, otherwise /persons/[id]/ would create
			// orphan rows with person_id=NULL.
			if (!isEdit && personId !== undefined) {
				payload.person = personId;
			}

			const result = isEdit && media
				? await updateMediaJson(media.id, payload)
				: await uploadMediaJson(payload);
			onSaved(result);
			onClose();
		} catch (e: unknown) {
			if (e instanceof ApiError) {
				if (e.fieldErrors && Object.keys(e.fieldErrors).length) {
					const flat: Record<string, string> = {};
					for (const [k, v] of Object.entries(e.fieldErrors)) {
						flat[k] = Array.isArray(v) ? v[0] ?? '' : String(v);
					}
					errors = { ...flat, ...errors };
					formError = 'Please correct the highlighted fields.';
				} else {
					formError = e.message;
				}
			} else {
				formError = e instanceof Error ? e.message : 'Something went wrong.';
			}
		} finally {
			saving = false;
		}
	}
</script>

{#if open}
	<div class="modal-overlay" onclick={close} role="presentation" transition:fade></div>

	<div
		class="modal"
		role="dialog"
		aria-modal="true"
		aria-labelledby="media-modal-title"
		transition:drop
	>
		<header class="modal-header">
			<h2 id="media-modal-title">{isEdit ? 'Edit media link' : 'Add a media link'}</h2>
			<button
				type="button"
				class="modal-close"
				aria-label="Close"
				onclick={close}
				disabled={saving}
			>×</button>
		</header>

		<form class="modal-body" onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
			{#if formError}
				<div class="form-error" role="alert">
					<span>{formError}</span>
				</div>
			{/if}

			<p class="field-hint">
				Paste a URL to an external article, document, video, or image. The link is stored
				on the case; no file is uploaded.
			</p>

			<div class="field">
				<label for="media-url">URL</label>
				<input
					id="media-url"
					type="url"
					class="input--search"
					class:has-error={!!errors.url}
					bind:value={urlValue}
					placeholder="https://example.org/document.pdf"
					autocomplete="off"
					required
				/>
				{#if errors.url}
					<p class="field-error">{errors.url}</p>
				{/if}
			</div>

			<div class="field">
				<label for="media-description">Description</label>
				<input
					id="media-description"
					type="text"
					class="input--search"
					class:has-error={!!errors.description}
					bind:value={description}
					autocomplete="off"
					maxlength={MAX_DESC}
					placeholder="What is this link? Any context that matters."
				/>
				<div class="field-counter" aria-live="polite">
					{description.length} / {MAX_DESC}
				</div>
				{#if errors.description}
					<p class="field-error">{errors.description}</p>
				{/if}
			</div>

			<div class="field">
				<label for="media-visibility">Visibility</label>
				<select
					id="media-visibility"
					class="select--filter"
					class:has-error={!!errors.visibility}
					bind:value={visibility}
				>
					{#each visibilities as v (v)}
						<option value={v}>{visibilityLabels[v]}</option>
					{/each}
				</select>
				{#if errors.visibility}
					<p class="field-error">{errors.visibility}</p>
				{/if}
			</div>

			<div class="modal-actions">
				<button
					type="button"
					class="btn btn-secondary"
					onclick={close}
					disabled={saving}
				>Cancel</button>
				<button
					type="submit"
					class="btn btn-primary"
					disabled={saving}
				>{saving ? 'Saving…' : isEdit ? 'Save changes' : 'Add'}</button>
			</div>
		</form>
	</div>
{/if}
