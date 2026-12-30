<!--
	Every question about the person, shared by the submit and edit pages. It
	changes the bound values only; loading, saving and drafts belong to the page.
-->
<script lang="ts">
	import FormField from '$lib/FormField.svelte';
	import MediaImage from '$lib/MediaImage.svelte';
	import { STATUS_VALUES, statusLabels } from '$lib/StatusBadge.svelte';
	import { genderLabels, medicalStatusLabels } from '$lib/labels';
	import { PERSON_LIMITS, splitAliases, type PersonForm, type Portrait } from '$lib/personForm';
	import type { PersonCategory } from '$lib/types';

	interface Props {
		form: PersonForm;
		portrait: Portrait;
		/** Address of the stored portrait, when editing. */
		storedPortrait?: string | null;
		errors: Record<string, string>;
		categories: PersonCategory[];
		categoriesError?: string;
		/** Advocates and admins decide whether a case is public. */
		canPublish: boolean;
	}
	let {
		form = $bindable(),
		portrait = $bindable(),
		storedPortrait = null,
		errors,
		categories,
		categoriesError = '',
		canPublish,
	}: Props = $props();

	const MAX_PORTRAIT_MB = 5;

	let aliasText = $state('');
	let fileInput: HTMLInputElement | null = $state(null);
	let fileProblem = $state('');
	let preview = $state<string | null>(null);

	// A case can carry a status from the documentation form.
	let statuses = $derived(
		(STATUS_VALUES as readonly string[]).includes(form.current_status)
			? [...STATUS_VALUES]
			: [...STATUS_VALUES, form.current_status],
	);
	let picture = $derived(preview ?? (portrait.removed ? null : storedPortrait));

	function addAliases() {
		form.aliases = splitAliases([...form.aliases, aliasText].join(','));
		aliasText = '';
	}

	function onAliasKey(e: KeyboardEvent) {
		if (e.key === 'Enter' || e.key === ',' || e.key === '،') {
			e.preventDefault();
			addAliases();
		}
	}

	$effect(() => {
		if (!portrait.file) {
			preview = null;
			return;
		}
		const url = URL.createObjectURL(portrait.file);
		preview = url;
		return () => URL.revokeObjectURL(url);
	});

	function onFile(e: Event & { currentTarget: HTMLInputElement }) {
		const file = e.currentTarget.files?.[0] ?? null;
		fileProblem = '';
		if (file && file.size > MAX_PORTRAIT_MB * 1024 * 1024) {
			fileProblem = `This image is larger than ${MAX_PORTRAIT_MB} MB. Choose a smaller one.`;
			e.currentTarget.value = '';
			return;
		}
		portrait = { file, removed: false };
	}

	function removePicture() {
		if (fileInput) fileInput.value = '';
		// First take back the new file; a second press removes the stored one.
		portrait = portrait.file ? { file: null, removed: false } : { file: null, removed: true };
	}
</script>

<section class="form-section" aria-labelledby="sec-person">
	<h2 id="sec-person" class="form-section-title">About the person</h2>
	<p class="form-section-desc">
		Readers can see these answers, except the ones marked private.
	</p>
	<div class="form-grid">
		<FormField id="name" label="Name" required error={errors.name} help="A full name, part of it, or an alias.">
			{#snippet children(a)}
				<input {...a} bind:value={form.name} required dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField id="country" label="Country" required error={errors.country} help="Where the case is happening.">
			{#snippet children(a)}
				<input {...a} bind:value={form.country} required dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField
			id="legal_name"
			label="Legal name"
			visibility="private"
			error={errors.legal_name}
			help="Only for checking who this is. Fill it in if it differs from the name above."
		>
			{#snippet children(a)}
				<input {...a} bind:value={form.legal_name} dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField
			id="aliases-input"
			label="Aliases"
			visibility="public"
			full
			error={errors.aliases}
			help="Other names or spellings. Press Enter or type a comma after each one."
		>
			{#snippet children(a)}
				<input
					{...a}
					bind:value={aliasText}
					onkeydown={onAliasKey}
					onblur={addAliases}
					dir="auto"
					autocomplete="off"
				/>
				{#if form.aliases.length > 0}
					<ul class="chips" aria-label="Aliases">
						{#each form.aliases as alias (alias)}
							<li class="chip">
								<span dir="auto">{alias}</span>
								<button
									type="button"
									class="chip-remove"
									aria-label="Remove alias {alias}"
									onclick={() => (form.aliases = form.aliases.filter((other) => other !== alias))}
									>×</button
								>
							</li>
						{/each}
					</ul>
				{/if}
			{/snippet}
		</FormField>

		<FormField id="occupation" label="Occupation" visibility="public" error={errors.occupation} help="At the time it happened.">
			{#snippet children(a)}
				<input {...a} bind:value={form.occupation} dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField id="status" label="Current status" error={errors.current_status}>
			{#snippet children(a)}
				<select {...a} bind:value={form.current_status}>
					{#each statuses as value (value)}
						<option {value}>{statusLabels[value] ?? value}</option>
					{/each}
				</select>
			{/snippet}
		</FormField>

		<FormField id="medical" label="Medical status" visibility="public" error={errors.medical_status}>
			{#snippet children(a)}
				<select {...a} bind:value={form.medical_status}>
					{#each Object.entries(medicalStatusLabels) as [value, label] (value)}
						<option {value}>{label}</option>
					{/each}
				</select>
			{/snippet}
		</FormField>

		<FormField id="rough_location" label="Location" visibility="public" error={errors.rough_location} help="The region or city only.">
			{#snippet children(a)}
				<input {...a} bind:value={form.rough_location} dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField id="precise_location" label="Precise location" visibility="private" error={errors.precise_location} help="Address or coordinates.">
			{#snippet children(a)}
				<input {...a} bind:value={form.precise_location} dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField id="last_known_date" label="Last known month" error={errors.last_known_date} help="The last month there was news of them.">
			{#snippet children(a)}
				<input {...a} type="month" min="1900-01" max="2100-12" placeholder="YYYY-MM" bind:value={form.last_known_month} />
			{/snippet}
		</FormField>

		<FormField id="ethnicity" label="Ethnicity" visibility="public" error={errors.ethnicity}>
			{#snippet children(a)}
				<input {...a} bind:value={form.ethnicity} dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField id="gender" label="Gender" error={errors.gender}>
			{#snippet children(a)}
				<select {...a} bind:value={form.gender}>
					<option value="">Not answered</option>
					{#each Object.entries(genderLabels) as [value, label] (value)}
						<option {value}>{label}</option>
					{/each}
				</select>
			{/snippet}
		</FormField>

		<FormField id="age_at_incident" label="Age at the time" error={errors.age_at_incident} help="Approximate is fine. Leave it empty if unknown.">
			{#snippet children(a)}
				<input {...a} type="number" inputmode="numeric" min="0" max="150" step="1" bind:value={form.age_at_incident} />
			{/snippet}
		</FormField>

		<FormField id="quality_tier" label="Evidence" error={errors.quality_tier} help="How well the facts of this case are supported.">
			{#snippet children(a)}
				<select {...a} bind:value={form.quality_tier}>
					<option value={null}>Not yet rated</option>
					<option value={1}>Tier 1: strong evidence</option>
					<option value={2}>Tier 2: average evidence</option>
					<option value={3}>Tier 3: weak evidence</option>
				</select>
			{/snippet}
		</FormField>

		<FormField
			id="profile_image"
			label="Photo of the person"
			visibility="public"
			full
			error={fileProblem || errors.profile_image}
			help="JPEG or PNG, up to {MAX_PORTRAIT_MB} MB."
		>
			{#snippet children(a)}
				<div class="profile-image-row">
					{#if picture}
						<MediaImage src={picture} alt="" class="profile-image-preview" width="96" height="96" />
					{/if}
					<div class="profile-image-controls">
						<input {...a} type="file" accept="image/*" bind:this={fileInput} onchange={onFile} />
						{#if picture}
							<button type="button" class="btn btn-secondary" onclick={removePicture}>Remove photo</button>
						{:else if portrait.removed && storedPortrait}
							<p class="field-help">
								The photo will be removed when you save.
								<button type="button" class="link-btn" onclick={() => (portrait = { file: null, removed: false })}
									>Keep it</button
								>
							</p>
						{/if}
					</div>
				</div>
			{/snippet}
		</FormField>
	</div>
</section>

<section class="form-section" aria-labelledby="sec-health">
	<h2 id="sec-health" class="form-section-title">Health</h2>
	<FormField
		id="medical_notes"
		label="Medical notes"
		visibility="private"
		error={errors.medical_notes}
		help="Conditions, medication, treatment. Seen by volunteers, advocates and admins only."
		count={{ used: form.medical_notes.length, max: PERSON_LIMITS.medical_notes }}
	>
		{#snippet children(a)}
			<textarea {...a} rows="4" bind:value={form.medical_notes} dir="auto"></textarea>
		{/snippet}
	</FormField>
</section>

<section class="form-section" aria-labelledby="sec-verify">
	<h2 id="sec-verify" class="form-section-title">Where the case is documented</h2>
	<p class="form-section-desc">If another database or organization already lists it.</p>
	<div class="form-grid">
		<FormField
			id="authoritative_source"
			label="Source"
			visibility="public"
			error={errors.authoritative_source}
			help="Name of the database or organization."
		>
			{#snippet children(a)}
				<input {...a} bind:value={form.authoritative_source} dir="auto" autocomplete="off" />
			{/snippet}
		</FormField>

		<FormField id="authoritative_url" label="Link" visibility="public" error={errors.authoritative_url}>
			{#snippet children(a)}
				<input {...a} type="url" bind:value={form.authoritative_url} placeholder="https://" autocomplete="off" />
			{/snippet}
		</FormField>

		{#if canPublish}
			<div class="field field-full">
				<label class="check-row">
					<input id="is_published" type="checkbox" bind:checked={form.is_published} />
					<span>
						<strong>Public case</strong>
						<span class="field-help">When this is off, only the team can open or find the case.</span>
					</span>
				</label>
			</div>
		{/if}
	</div>
</section>

<section class="form-section" aria-labelledby="sec-summary">
	<h2 id="sec-summary" class="form-section-title">Summary and categories</h2>
	<div class="field-stack">
		<FormField
			id="summary"
			label="Summary"
			visibility="public"
			error={errors.summary_narrative}
			help="A few sentences. Details belong in a report."
			count={{ used: form.summary_narrative.length, max: PERSON_LIMITS.summary_narrative }}
		>
			{#snippet children(a)}
				<textarea {...a} bind:value={form.summary_narrative} dir="auto"></textarea>
			{/snippet}
		</FormField>

		<fieldset class="categories">
			<legend class="form-label">Categories</legend>
			{#if categoriesError}
				<p class="field-help" role="status">{categoriesError}</p>
			{:else if categories.length > 0}
				<div class="check-grid">
					{#each categories as category (category.id)}
						<label class="check-row">
							<input type="checkbox" value={category.id} bind:group={form.category_ids} />
							<span>{category.name}</span>
						</label>
					{/each}
				</div>
			{/if}
		</fieldset>
	</div>
</section>

<style>
	.categories {
		min-width: 0;
		margin: 0;
		padding: 0;
		border: 0;
	}
	.categories legend {
		padding: 0;
	}
</style>
